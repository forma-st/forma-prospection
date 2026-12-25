import json
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from prospection.models import Activite, Compte, Tache
from prospection.services.imports import lire_fichier
from prospection.views import _ctx, _retour_sur

from . import regles, vente
from .models import Affaire, Budget, ChargeFixe, Facture, ImportFactures, ReglagesSuivi, Solde
from .services import activite, affaires, demandes as demandes_service, factures, impayes, objections, tableau_bord
from .services import chiffres as chiffres_service
from .services import pilotage as pilotage_service


def _date(v: str):
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


@login_required
def pipeline(request):
    qui = request.GET.get("qui", "")
    personne = get_user_model().objects.filter(pk=qui).first() if qui.isdigit() else None
    if qui == "moi":
        personne = request.user
    return render(request, "suivi/pipeline.html", _ctx(
        request, p=affaires.pipeline(personne, a_attribuer=qui == "aucun"), qui=qui, personne=personne,
        personnes=get_user_model().objects.filter(is_active=True).order_by("first_name", "username"),
    ))


@login_required
def nouvelle(request):
    compte = Compte.objects.filter(pk=request.GET.get("compte") or request.POST.get("compte")).first() if (request.GET.get("compte") or request.POST.get("compte", "")).isdigit() else None
    if request.method == "POST":
        if not compte:
            messages.error(request, "Choisissez l'établissement concerné.")
        elif not request.POST.get("action_titre", "").strip():
            messages.error(request, "Indiquez la prochaine action : une affaire sans action finit par dormir.")
        else:
            a = affaires.creer(compte, request.POST.get("intitule", ""), request.user, request.POST.get("montant"),
                               _date(request.POST.get("signature", "")), request.POST["action_titre"],
                               _date(request.POST.get("action_le", "")), request.POST.get("action_type", "appel"))
            if request.POST.get("origine") in regles.LIBELLES_ORIGINES:
                a.origine = request.POST["origine"]
                a.save(update_fields=["origine"])
            messages.success(request, "Affaire créée. Sa prochaine action apparaît dans Ma journée.")
            return redirect("suivi:affaire", pk=a.pk)
    candidats = None if compte else Compte.objects.filter(statut__in=["RDV fixé", "A répondu", "En contact", "Client"]).order_by("nom")[:300]
    return render(request, "suivi/nouvelle.html", _ctx(
        request, compte=compte, candidats=candidats, post=request.POST,
        demain=timezone.localdate() + timedelta(days=1), types=Tache.TYPES, origines=regles.ORIGINES,
    ))


@login_required
def signaler(request):
    """Formulaire court, pensé pour le téléphone : tout le monde peut repérer une opportunité."""
    if request.method == "POST":
        nom, demande = request.POST.get("etablissement", "").strip(), request.POST.get("demande", "").strip()
        if not nom or not demande:
            messages.error(request, "Indiquez l'établissement et ce qui est demandé.")
        else:
            a = affaires.signaler(nom, demande, request.user, request.POST.get("ville", ""), request.POST.get("contact", ""),
                                  request.POST.get("origine", "signalement"))
            if a.origine != "signalement":
                messages.success(request, f"Demande notée : « Rappeler {a.compte.nom} » est dans Ma journée, pour aujourd'hui. "
                                          f"Objectif : rappeler dans les {regles.RAPPEL_RAPIDE_HEURES} heures.")
            else:
                messages.success(request, f"Merci, c'est transmis : « {a.compte.nom} » est dans les affaires à attribuer.")
            return redirect("suivi:signaler")
    return render(request, "suivi/signaler.html", _ctx(
        request, post=request.POST, noms=Compte.objects.exclude(statut="Opposé").order_by("nom").values_list("nom", flat=True)[:2000],
        mes=Affaire.objects.filter(apporteur=request.user).select_related("compte").order_by("-cree_le")[:8],
        origines=regles.ORIGINES,
    ))


@login_required
def demandes(request):
    """Demandes entrantes : qui attend un rappel, en combien de temps on rappelle, et ce que rapporte chaque origine."""
    try:
        jours = max(30, min(int(request.GET.get("jours") or 90), 365))
    except ValueError:
        jours = 90
    recentes = demandes_service.recentes(30)
    return render(request, "suivi/demandes.html", _ctx(
        request, recentes=recentes, attente=[d for d in recentes if d.etat == "attente"], lignes=demandes_service.par_origine(jours),
        jours=jours, periodes=[30, 90, 180, 365], objectif=regles.RAPPEL_RAPIDE_HEURES,
    ))


@login_required
def affaire(request, pk):
    a = get_object_or_404(Affaire.objects.select_related("compte", "responsable", "apporteur", "prochaine_tache"), pk=pk)
    etapes = [(k, lib, p) for k, lib, p, _ in regles.ETAPES if k in regles.EN_COURS]
    rang = regles.EN_COURS.index(a.etape) if a.en_cours else len(etapes)
    contact = a.compte.contact_principal()
    return render(request, "suivi/affaire.html", _ctx(
        request, a=a, etat=affaires.etat_action(a), etapes=etapes, rang=rang, contact=contact,
        fil=Activite.objects.filter(compte=a.compte).select_related("utilisateur").order_by("-cree_le")[:40],
        motifs=regles.MOTIFS_PERTE, types=Tache.TYPES, demain=timezone.localdate() + timedelta(days=1),
        personnes=get_user_model().objects.filter(is_active=True).order_by("first_name", "username"),
        aujourd_hui=timezone.localdate(),
        bebedc=[(k, l, t, quoi, qs, (a.decouverte or {}).get(k, "")) for k, l, t, quoi, qs in vente.BEBEDC],
        bebedc_rempli=vente.decouverte_remplie(a.decouverte), aide=vente.aide_etape(a.etape),
    ))


@login_required
@require_POST
def affaire_action(request, pk):
    a = get_object_or_404(Affaire, pk=pk)
    quoi, u = request.POST.get("quoi", ""), request.user
    retour = _retour_sur(request, reverse("suivi:affaire", args=[a.pk]))
    try:
        if quoi == "etape":
            messages.success(request, affaires.changer_etape(a, request.POST.get("etape", ""), u, request.POST.get("motif", "")))
        elif quoi == "action":
            echeance = _date(request.POST.get("echeance", ""))
            if not request.POST.get("titre", "").strip() or not echeance:
                messages.error(request, "Indiquez l'action et sa date.")
            else:
                affaires.planifier(a, request.POST["titre"], echeance, u, request.POST.get("type", "appel"))
                messages.success(request, "Prochaine action planifiée. Elle apparaît dans Ma journée.")
        elif quoi == "devis":
            messages.success(request, affaires.renseigner_devis(a, request.POST.get("numero", ""), _date(request.POST.get("le", "")), request.POST.get("montant"), u))
        elif quoi == "modifier":
            a.intitule = request.POST.get("intitule", a.intitule).strip()[:200] or a.intitule
            a.montant = affaires.montant(request.POST.get("montant", a.montant))
            a.signature_prevue = _date(request.POST.get("signature", "")) or a.signature_prevue
            p = request.POST.get("probabilite", "").strip()
            a.probabilite = max(0, min(100, int(p))) if p.isdigit() else None
            r = request.POST.get("responsable", "")
            if r == "aucun":
                a.responsable = None
            elif r.isdigit():
                a.responsable = get_user_model().objects.filter(pk=r).first() or a.responsable
            a.save()
            messages.success(request, "Affaire mise à jour.")
        elif quoi == "decouverte":
            a.decouverte = {k: request.POST.get(k, "").strip()[:2000] for k in vente.CLES_BEBEDC if request.POST.get(k, "").strip()}
            a.save(update_fields=["decouverte", "modifie_le"])
            messages.success(request, f"Découverte enregistrée : {vente.decouverte_remplie(a.decouverte)} rubrique(s) sur 6.")
            retour += "#decouverte"
        elif quoi == "note" and request.POST.get("texte", "").strip():
            Activite.objects.create(compte=a.compte, type="note", texte=request.POST["texte"].strip(), utilisateur=u)
            messages.success(request, "Note ajoutée.")
    except ValueError as e:
        messages.error(request, "Choisissez le motif de la perte." if str(e) == "motif" else "Étape inconnue.")
    return redirect(retour)


@login_required
def equipe(request):
    mois = request.GET.get("periode") == "mois"
    debut = timezone.localdate().replace(day=1) if mois else activite.debut_semaine()
    return render(request, "suivi/equipe.html", _ctx(
        request, mois=mois, debut=debut, fil=activite.fil_equipe(debut), compteurs=activite.compteurs(debut), aujourd_hui=timezone.localdate(),
        surveiller=activite.a_surveiller(),
    ))


# ---- Lot 2 : pilotage, chiffres, impayés, import, réglages ----

def _entier(v, defaut, mini, maxi):
    try:
        return max(mini, min(maxi, int(v)))
    except (TypeError, ValueError):
        return defaut


@login_required
def pilotage(request):
    return render(request, "suivi/pilotage.html", _ctx(request, t=pilotage_service.tableau(), aujourd_hui=timezone.localdate()))


@login_required
def chiffres(request):
    j = timezone.localdate()
    g = request.GET
    annee = _entier(g.get("annee"), j.year, 2000, 2100)
    mois = _entier(g.get("mois"), j.month if annee == j.year else 12, 1, 12)
    t = chiffres_service.tableau(annee, mois, "cumul" if g.get("periode") == "cumul" else "mois",
                                 g.get("comparer") if g.get("comparer") in ("budget", "m1", "n1") else "budget",
                                 g.get("activite") if g.get("activite") in regles.LIBELLES_ACTIVITES else "", j)
    ws = tableau_bord.widgets(request.user, t, j)
    return render(request, "suivi/chiffres.html", _ctx(
        request, t=t, annees=chiffres_service.annees_disponibles(), activites=regles.ACTIVITES, mois_noms=chiffres_service.MOIS,
        maj=factures.derniere_mise_a_jour(), activite_libelle=regles.LIBELLES_ACTIVITES.get(t["activite"], ""),
        widgets=[w for w in ws if w["visible"]], masques=[w for w in ws if not w["visible"]],
        disposition=[{k: w[k] for k in ("id", "taille", "visible", "options")} for w in ws],
    ))


@login_required
@require_POST
def chiffres_disposition(request):
    """Enregistre la disposition du tableau de bord (JSON), ou la rétablit par défaut."""
    try:
        d = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"erreur": "Données illisibles."}, status=400)
    if d.get("retablir"):
        tableau_bord.retablir(request.user)
        return JsonResponse({"ok": True, "widgets": tableau_bord.disposition(request.user)})
    return JsonResponse({"ok": True, "widgets": tableau_bord.enregistrer(request.user, d.get("widgets"))})


@login_required
def impayes_liste(request):
    j = timezone.localdate()
    tout = request.GET.get("vue") == "tout"
    return render(request, "suivi/impayes.html", _ctx(
        request, lignes=impayes.liste(j, seulement_retard=not tout), tout=tout, totaux=impayes.totaux(j),
        paliers=regles.paliers(impayes.pennylane()), pennylane=impayes.pennylane(), maj=factures.derniere_mise_a_jour(),
    ))


@login_required
def facture(request, pk):
    f = get_object_or_404(Facture.objects.select_related("compte"), pk=pk)
    j = timezone.localdate()
    if request.method == "POST":
        niveau = _entier(request.POST.get("niveau"), 0, 0, 4)
        if niveau:
            impayes.marquer_faite(f, niveau, request.user, request.POST.get("note", ""))
            messages.success(request, f"« {regles.libelle_palier(niveau, impayes.pennylane())} » noté comme fait. C'est dans le fil de la fiche client.")
        return redirect(_retour_sur(request, reverse("suivi:impayes")))
    retard = (j - f.echeance).days if f.reste_du > 0 else 0
    fait = max([r.niveau for r in f.relances.all()], default=0)
    pl = impayes.pennylane()
    du = impayes.niveau_du(retard, pl)
    propose = du if du > fait else fait + 1
    niveau = _entier(request.GET.get("niveau"), max(2 if pl else 1, min(4, propose)), 1, 4)
    objet, texte = impayes.brouillon(f, niveau, request.user, j)
    contact = f.compte.contact_principal() if f.compte_id else None
    return render(request, "suivi/facture.html", _ctx(
        request, f=f, retard=retard, fait=fait, du=du, niveau=niveau, objet=objet, texte=texte, contact=contact,
        paliers=regles.paliers(pl), pennylane=pl, relances=f.relances.select_related("par"),
    ))


@login_required
def importer(request):
    if request.method == "POST" and request.FILES.get("fichier"):
        fic = request.FILES["fichier"]
        if fic.size > 15 * 1024 * 1024:
            messages.error(request, "Fichier trop lourd (15 Mo au plus).")
            return redirect("suivi:importer")
        contenu = fic.read()
        try:
            entetes, _ = lire_fichier(fic.name, contenu)
        except Exception:
            entetes = []
        if not entetes:
            messages.error(request, "Fichier illisible. Déposez l'export des factures clients en Excel (.xlsx) ou CSV.")
            return redirect("suivi:importer")
        imp = ImportFactures.objects.create(nom=fic.name[:255], contenu=contenu, correspondance=factures.deviner(entetes), par=request.user)
        return redirect("suivi:import_apercu", pk=imp.pk)
    return render(request, "suivi/importer.html", _ctx(request, historique=ImportFactures.objects.filter(applique_le__isnull=False)[:12]))


@login_required
def import_apercu(request, pk):
    imp = get_object_or_404(ImportFactures, pk=pk)
    entetes, rows = lire_fichier(imp.nom, bytes(imp.contenu))
    if request.method == "POST":
        imp.correspondance = [c if c in factures.CHAMPS else "" for c in (request.POST.getlist("col") or imp.correspondance)][:len(entetes)]
        imp.save(update_fields=["correspondance"])
        if request.POST.get("quoi") == "appliquer":
            if factures.manquants(imp.correspondance):
                messages.error(request, "Indiquez d'abord les colonnes obligatoires.")
            else:
                st = factures.appliquer(imp, request.user)
                messages.success(request, f"{st['creees']} factures ajoutées, {st['mises_a_jour']} mises à jour, "
                                           f"{st['rattachees']} rattachées à une fiche client." + (f" {st['rejets']} lignes ignorées." if st["rejets"] else ""))
                return redirect("suivi:pilotage")
        return redirect("suivi:import_apercu", pk=imp.pk)
    manque = factures.manquants(imp.correspondance)
    colonnes = [{"entete": h, "champ": (imp.correspondance + [""] * len(entetes))[i], "exemple": next((r[i] for r in rows if r[i]), "")}
                for i, h in enumerate(entetes)]
    return render(request, "suivi/import_apercu.html", _ctx(
        request, imp=imp, colonnes=colonnes, champs=factures.CHAMPS, manque=manque, a=None if manque else factures.apercu(imp),
    ))


@login_required
def reglages(request):
    j = timezone.localdate()
    annee = _entier(request.GET.get("annee") or request.POST.get("annee"), j.year, 2000, 2100)
    if request.method == "POST":
        quoi = request.POST.get("quoi")
        if quoi == "budget":
            for cle in [""] + [k for k, _ in regles.ACTIVITES]:
                for m in range(1, 13):
                    v = request.POST.get(f"b_{cle or 'total'}_{m}", "").strip()
                    if v:
                        Budget.objects.update_or_create(annee=annee, mois=m, activite=cle, defaults={"montant": affaires.montant(v)})
                    else:
                        Budget.objects.filter(annee=annee, mois=m, activite=cle).delete()
            messages.success(request, f"Budget {annee} enregistré.")
        elif quoi == "proposer":
            taux = affaires.montant(request.POST.get("taux") or "0")
            base = chiffres_service.facture_par_mois(annee - 1)
            for m, v in enumerate(base, 1):
                Budget.objects.update_or_create(annee=annee, mois=m, activite="", defaults={"montant": (v * (1 + taux / 100)).quantize(Decimal("1"))})
            messages.success(request, f"Budget {annee} proposé : facturé {annee - 1} + {taux} %. Ajustez les mois si besoin.")
        elif quoi == "charge" and request.POST.get("libelle", "").strip():
            ChargeFixe.objects.create(libelle=request.POST["libelle"].strip()[:120], montant=affaires.montant(request.POST.get("montant")),
                                      jour=_entier(request.POST.get("jour"), 5, 1, 31))
            messages.success(request, "Charge ajoutée.")
        elif quoi == "suppr_charge":
            ChargeFixe.objects.filter(pk=request.POST.get("pk")).delete()
            messages.success(request, "Charge supprimée.")
        elif quoi == "relances":
            r = ReglagesSuivi.actuels()
            r.relances_pennylane = request.POST.get("pennylane") == "1"
            r.save()
            messages.success(request, "Réglage des relances enregistré.")
        elif quoi == "solde" and request.POST.get("montant", "").strip():
            Solde.objects.create(montant=affaires.montant(request.POST["montant"]), au=_date(request.POST.get("au", "")) or j, par=request.user)
            messages.success(request, "Solde enregistré. La trésorerie estimée repart de ce montant.")
        return redirect(f"{reverse('suivi:reglages')}?annee={annee}")
    lignes = [("total", "Total (si vous ne détaillez pas)")] + list(regles.ACTIVITES)
    valeurs = {(b.activite or "total", b.mois): b.montant for b in Budget.objects.filter(annee=annee)}
    grille = [{"cle": k, "libelle": lib, "mois": [(m, valeurs.get((k, m), "")) for m in range(1, 13)],
               "total": sum((valeurs.get((k, m), 0) for m in range(1, 13)), Decimal("0"))} for k, lib in lignes]
    return render(request, "suivi/reglages.html", _ctx(
        request, annee=annee, grille=grille, mois_courts=chiffres_service.MOIS_COURTS, charges=ChargeFixe.objects.all(),
        total_charges=sum((c.montant for c in ChargeFixe.objects.all()), Decimal("0")), solde=Solde.objects.first(), aujourd_hui=j,
        n1=sum(chiffres_service.facture_par_mois(annee - 1), Decimal("0")), pennylane=impayes.pennylane(),
    ))


ONGLETS_GUIDE = [("decouvrir", "Découvrir"), ("objections", "Objections"), ("negocier", "Négocier"),
                 ("argumenter", "Argumenter"), ("journee", "Journée type")]


@login_required
def guide(request):
    """Guide de vente : la méthode, à portée de main pendant l'appel ou le rendez-vous."""
    onglet = request.GET.get("onglet", "objections")
    if onglet not in dict(ONGLETS_GUIDE):
        onglet = "objections"
    return render(request, "suivi/guide.html", _ctx(
        request, onglet=onglet, onglets=ONGLETS_GUIDE, v=vente,
        semaine=objections.recentes(7), mois=objections.recentes(30),
    ))


@login_required
@require_POST
def objection_entendue(request):
    compte = Compte.objects.filter(pk=request.POST.get("compte")).first() if request.POST.get("compte", "").isdigit() else None
    try:
        o = objections.noter(request.POST.get("cle", ""), request.user, compte)
        messages.success(request, f"Objection notée : « {vente.OBJECTIONS_PAR_CLE[o.cle]['objection']} ». Elle servira au jeu de rôle du vendredi.")
    except ValueError:
        messages.error(request, "Objection inconnue.")
    return redirect(_retour_sur(request, reverse("suivi:guide") + "?onglet=objections"))
