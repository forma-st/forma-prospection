import json
from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from prospection.models import Activite, Compte, Tache
from prospection.views import _ctx, _retour_sur
from suivi.models import Affaire
from suivi.vente import ROUTINE

from .models import Evenement, JetonAgenda
from .services import calendrier as cal
from .services import ics

VUES = [("jour", "Jour"), ("semaine", "Semaine"), ("mois", "Mois")]
BLOCS_ROUTINE = [(d, f, "Bloc d'appels") for d, f, ou, _ in ROUTINE if ou == "Feuille d'appels"]


def _date(v: str, defaut: date | None = None) -> date | None:
    try:
        return date.fromisoformat(v) if v else defaut
    except ValueError:
        return defaut


def _heure(v: str) -> time | None:
    try:
        return time.fromisoformat(v) if v else None
    except ValueError:
        return None


def _qui(request):
    """Agenda affiché : le mien (défaut), toute l'équipe, ou celui d'un collègue."""
    q = request.GET.get("qui", "moi")
    if q == "equipe":
        return q, None
    if q.isdigit():
        u = get_user_model().objects.filter(pk=q, is_active=True).first()
        if u:
            return q, u
    return "moi", request.user


def _peut_modifier(ev: Evenement, u) -> bool:
    """Mêmes droits pour tous, sauf les événements personnels, réservés à leur auteur."""
    return ev.type != "perso" or ev.utilisateur_id == u.pk


@login_required
def agenda(request):
    vue = request.GET.get("vue", "semaine")
    if vue not in dict(VUES):
        vue = "semaine"
    ref = _date(request.GET.get("date", ""), timezone.localdate())
    qui, personne = _qui(request)
    premier, dernier = cal.periode(vue, ref)
    debut, fin = cal.debut_jour(premier), cal.debut_jour(dernier + timedelta(days=1))
    occs = cal.occurrences(cal.evenements_de(personne), debut, fin, request.user)
    taches = Tache.objects.filter(faite_le__isnull=True, echeance__range=(premier, dernier)).select_related("compte")
    if personne is not None:
        taches = taches.filter(assignee=personne) if personne != request.user else taches.filter(assignee__in=[request.user, None])
    h0, h1 = cal.plage_horaire(occs)
    jours = cal.jours(vue, ref, occs, list(taches), h0, h1)
    if vue == "semaine":
        jours = cal.avec_week_end(jours, request.GET.get("we") == "1")
    # Pré-remplissage depuis une fiche ou une affaire : « Planifier un RDV ».
    compte = Compte.objects.filter(pk=request.GET.get("compte")).first() if request.GET.get("compte", "").isdigit() else None
    affaire = Affaire.objects.select_related("compte").filter(pk=request.GET.get("affaire")).first() if request.GET.get("affaire", "").isdigit() else None
    if affaire and not compte:
        compte = affaire.compte
    prerempli = None
    if request.GET.get("nouveau") or compte:
        prerempli = {"type": request.GET.get("nouveau") if request.GET.get("nouveau") in dict(Evenement.TYPES) else "rdv",
                     "titre": f"RDV {compte.nom}" if compte else "",
                     "lieu": ", ".join(x for x in [compte.adresse, compte.ville] if x) if compte else "",
                     "compte": compte.pk if compte else "", "compte_nom": compte.nom if compte else "",
                     "affaire": affaire.pk if affaire else "", "affaire_nom": affaire.intitule if affaire else ""}
    occs_json = {o.cle: _occ_json(o, request.user) for j in jours for o in (j.horaires + j.journee)}
    if vue == "mois":
        occs_json = {o.cle: _occ_json(o, request.user) for o in occs}
    jeton = JetonAgenda.pour(request.user)
    return render(request, "agenda/agenda.html", _ctx(
        request, vue=vue, vues=VUES, ref=ref, jours=jours, semaines=[jours[i:i + 7] for i in range(0, len(jours), 7)] if vue == "mois" else [],
        titre=cal.titre_periode(vue, ref), precedent=cal.deplacer_periode(vue, ref, -1), suivant=cal.deplacer_periode(vue, ref, 1),
        aujourdhui=timezone.localdate(), heures=list(range(h0, h1)), h0=h0, h1=h1, qui=qui, personne=personne,
        personnes=get_user_model().objects.filter(is_active=True).order_by("first_name", "username"),
        types=Evenement.TYPES, repetitions=Evenement.REPETITIONS, rappels=[(30, "30 minutes avant"), (10, "10 minutes avant"), (60, "1 heure avant"), (1440, "La veille"), ("", "Aucun rappel")],
        occs_json=occs_json, prerempli=prerempli, prerempli_json=prerempli, week_end=request.GET.get("we") == "1",
        a_venir=[o for o in occs if o.debut >= timezone.now()][:6] if vue == "jour" else [],
        flux_url=request.build_absolute_uri(reverse("agenda:flux", args=[jeton.jeton])),
        routine_posee=Evenement.objects.filter(utilisateur=request.user, type="bloc", repetition="jours", titre="Bloc d'appels").exists(),
    ))


def _occ_json(o: cal.Occurrence, u) -> dict:
    ev = o.ev
    if o.masque:
        return {"masque": True, "debut": timezone.localtime(o.debut).isoformat(), "fin": timezone.localtime(o.fin).isoformat(),
                "qui": ev.utilisateur.get_full_name() or ev.utilisateur.username}
    return {
        "pk": ev.pk, "titre": ev.titre, "type": ev.type, "type_lib": ev.get_type_display(), "lieu": ev.lieu, "notes": ev.notes,
        "debut": timezone.localtime(o.debut).isoformat(), "fin": timezone.localtime(o.fin).isoformat(),
        "journee": ev.journee_entiere, "repetition": ev.repetition, "repetition_fin": ev.repetition_fin.isoformat() if ev.repetition_fin else "",
        "occurrence": o.jour.isoformat(), "rappel": ev.rappel if ev.rappel is not None else "",
        "compte": ev.compte_id or "", "compte_nom": ev.compte.nom if ev.compte_id else "",
        "compte_url": reverse("prospection:compte", args=[ev.compte_id]) if ev.compte_id else "",
        "affaire": ev.affaire_id or "", "affaire_url": reverse("suivi:affaire", args=[ev.affaire_id]) if ev.affaire_id else "",
        "participants": [p.pk for p in ev.participants.all()],
        "qui": ev.utilisateur.get_full_name() or ev.utilisateur.username, "modifiable": _peut_modifier(ev, u),
        "ics": reverse("agenda:invitation", args=[ev.pk]),
    }


@login_required
@require_POST
def enregistrer(request):
    p = request.POST
    ev = get_object_or_404(Evenement, pk=p["pk"]) if p.get("pk", "").isdigit() else None
    retour = _retour_sur(request, reverse("agenda:agenda"))
    if ev and not _peut_modifier(ev, request.user):
        messages.error(request, "Cet événement personnel appartient à un collègue.")
        return redirect(retour)
    jour, fin_jour = _date(p.get("jour", "")), _date(p.get("jour_fin", "")) or _date(p.get("jour", ""))
    journee = p.get("journee") == "1"
    h_debut, h_fin = _heure(p.get("heure_debut", "")), _heure(p.get("heure_fin", ""))
    titre = p.get("titre", "").strip()[:200]
    if not titre or not jour or (not journee and (not h_debut or not h_fin)):
        messages.error(request, "Indiquez un titre, le jour et les heures.")
        return redirect(retour)
    if journee:
        debut = cal.debut_jour(jour)
        fin = cal.debut_jour(max(fin_jour, jour) + timedelta(days=1))
    else:
        debut = timezone.make_aware(datetime.combine(jour, h_debut))
        fin = timezone.make_aware(datetime.combine(fin_jour if fin_jour and fin_jour >= jour else jour, h_fin))
        if fin <= debut:
            messages.error(request, "La fin doit être après le début.")
            return redirect(retour)
    nouveau, detache = ev is None, False
    if nouveau:
        ev = Evenement(utilisateur=request.user)
    elif ev.repetition and p.get("portee") == "occurrence" and _date(p.get("occurrence", "")):
        # Modifier une seule occurrence : on la retire de la série et on en fait un événement à part.
        serie = ev
        serie.exceptions = sorted(set((serie.exceptions or []) + [p["occurrence"]]))
        serie.save(update_fields=["exceptions", "modifie_le"])
        ev = Evenement(utilisateur=serie.utilisateur, compte=serie.compte, affaire=serie.affaire)
        detache = True
    ev.titre, ev.debut, ev.fin, ev.journee_entiere = titre, debut, fin, journee
    ev.type = p.get("type") if p.get("type") in dict(Evenement.TYPES) else "autre"
    ev.lieu, ev.notes = p.get("lieu", "").strip()[:255], p.get("notes", "").strip()[:5000]
    ev.rappel = int(p["rappel"]) if p.get("rappel", "").isdigit() else None
    ev.repetition = "" if detache else (p.get("repetition") if p.get("repetition") in dict(Evenement.REPETITIONS) else "")
    ev.repetition_fin = _date(p.get("repetition_fin", "")) if ev.repetition else None
    if p.get("compte", "").isdigit():
        ev.compte = Compte.objects.filter(pk=p["compte"]).first()
    elif "compte" in p:
        ev.compte = None
    if p.get("affaire", "").isdigit():
        ev.affaire = Affaire.objects.filter(pk=p["affaire"]).first()
        ev.compte = ev.compte or (ev.affaire.compte if ev.affaire else None)
    ev.save()
    ids = [int(x) for x in p.getlist("participants") if x.isdigit() and int(x) != ev.utilisateur_id]
    ev.participants.set(get_user_model().objects.filter(pk__in=ids))
    if nouveau and not detache and ev.compte and ev.type in ("rdv", "appel"):
        quand = timezone.localtime(ev.debut)
        Activite.objects.create(compte=ev.compte, type="note", utilisateur=request.user,
                                texte=f"{ev.get_type_display()} planifié le {quand:%d/%m/%Y} à {quand:%H:%M} : {ev.titre}.")
    messages.success(request, "Cette occurrence est modifiée. Le reste de la série ne change pas." if detache
                     else "Événement ajouté à l'agenda." if nouveau else "Événement modifié.")
    return redirect(retour)


@login_required
@require_POST
def deplacer(request, pk):
    """Glisser-déposer : nouvelle heure de début et de fin. Une série se décale en entier."""
    ev = get_object_or_404(Evenement, pk=pk)
    if not _peut_modifier(ev, request.user):
        return JsonResponse({"erreur": "Cet événement personnel appartient à un collègue."}, status=403)
    try:
        d = json.loads(request.body or b"{}")
        debut, fin = datetime.fromisoformat(d["debut"]), datetime.fromisoformat(d["fin"])
        origine = datetime.fromisoformat(d["origine"]) if d.get("origine") else None
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"erreur": "Heure invalide."}, status=400)
    debut = timezone.make_aware(debut) if timezone.is_naive(debut) else debut
    fin = timezone.make_aware(fin) if timezone.is_naive(fin) else fin
    if fin <= debut:
        return JsonResponse({"erreur": "La fin doit être après le début."}, status=400)
    if ev.repetition and origine:
        origine = timezone.make_aware(origine) if timezone.is_naive(origine) else origine
        decalage = debut - origine
        ev.debut, ev.fin = ev.debut + decalage, ev.debut + decalage + (fin - debut)
    else:
        ev.debut, ev.fin = debut, fin
    ev.save(update_fields=["debut", "fin", "modifie_le"])
    q = timezone.localtime(debut)
    return JsonResponse({"ok": True, "message": f"Déplacé au {cal.JOURS[q.weekday()]} {q.day} {cal.MOIS[q.month - 1]}, {q:%H:%M}."
                         + (" Toute la série a été décalée." if ev.repetition else "")})


@login_required
@require_POST
def supprimer(request, pk):
    ev = get_object_or_404(Evenement, pk=pk)
    retour = _retour_sur(request, reverse("agenda:agenda"))
    if not _peut_modifier(ev, request.user):
        messages.error(request, "Cet événement personnel appartient à un collègue.")
    elif ev.repetition and request.POST.get("portee") == "occurrence" and _date(request.POST.get("occurrence", "")):
        ev.exceptions = sorted(set((ev.exceptions or []) + [request.POST["occurrence"]]))
        ev.save(update_fields=["exceptions", "modifie_le"])
        messages.success(request, "Cette occurrence est supprimée. Les autres restent.")
    else:
        ev.delete()
        messages.success(request, "Événement supprimé.")
    return redirect(retour)


@login_required
@require_GET
def invitation(request, pk):
    """Fichier .ics d'un événement, à joindre à un e-mail ou à ouvrir dans Outlook."""
    ev = get_object_or_404(Evenement.objects.select_related("compte"), pk=pk)
    if ev.type == "perso" and ev.utilisateur_id != request.user.pk:
        raise Http404
    r = HttpResponse(ics.calendrier([ev], nom=ev.titre), content_type="text/calendar; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="rendez-vous-{ev.pk}.ics"'
    return r


@require_GET
def flux(request, jeton):
    """Abonnement en lecture seule (téléphone, Outlook). Accès par l'adresse secrète, sans connexion."""
    j = JetonAgenda.objects.select_related("utilisateur").filter(jeton=jeton, utilisateur__is_active=True).first()
    if not j:
        raise Http404
    depuis = timezone.now() - timedelta(days=60)
    evs = cal.evenements_de(j.utilisateur).exclude(repetition="", fin__lt=depuis)
    nom = f"Forma Prospect, {j.utilisateur.first_name or j.utilisateur.username}"
    r = HttpResponse(ics.calendrier(evs, nom=nom, lecteur=j.utilisateur), content_type="text/calendar; charset=utf-8")
    r["Cache-Control"] = "private, max-age=300"
    return r


@login_required
@require_POST
def jeton(request):
    JetonAgenda.pour(request.user, renouveler=True)
    messages.success(request, "Nouvelle adresse d'abonnement créée. L'ancienne ne fonctionne plus : mettez à jour votre téléphone.")
    return redirect(reverse("agenda:agenda") + "#abonnement")


@login_required
@require_POST
def importer(request):
    f = request.FILES.get("fichier")
    retour = reverse("agenda:agenda") + "#abonnement"
    if not f or f.size > 5 * 1024 * 1024:
        messages.error(request, "Choisissez un fichier .ics de moins de 5 Mo.")
        return redirect(retour)
    brut = f.read()
    try:
        texte = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        texte = brut.decode("latin-1")
    if "BEGIN:VCALENDAR" not in texte.upper():
        messages.error(request, "Ce fichier n'est pas un agenda .ics. Dans Outlook : Fichier, Enregistrer le calendrier.")
        return redirect(retour)
    b = ics.importer(texte, request.user)
    texte_bilan = f"Import terminé : {b.crees} événement(s) ajouté(s), {b.mis_a_jour} mis à jour"
    if b.ignores:
        texte_bilan += f", {b.ignores} ignoré(s) (annulés ou terminés depuis plus de 3 mois)"
    texte_bilan += "."
    if b.regles_ignorees:
        texte_bilan += f" {b.regles_ignorees} répétition(s) trop complexe(s) : seule la première date est reprise."
    messages.success(request, texte_bilan)
    return redirect(reverse("agenda:agenda"))


@login_required
@require_POST
def poser_routine(request):
    """Ajoute les créneaux d'appels de la journée type, chaque jour ouvré."""
    if Evenement.objects.filter(utilisateur=request.user, type="bloc", repetition="jours", titre="Bloc d'appels").exists():
        messages.info(request, "Vos créneaux d'appels sont déjà dans l'agenda.")
    else:
        lundi = cal.lundi(timezone.localdate())
        for d, f, titre in BLOCS_ROUTINE:
            Evenement.objects.create(
                utilisateur=request.user, titre=titre, type="bloc", repetition="jours",
                debut=timezone.make_aware(datetime.combine(lundi, time.fromisoformat(d))),
                fin=timezone.make_aware(datetime.combine(lundi, time.fromisoformat(f))),
                notes="Créneau protégé : appels seulement. Feuille d'appels dans Ma journée.")
        messages.success(request, "Créneaux d'appels ajoutés chaque jour ouvré. Déplacez-les ou supprimez une occurrence au besoin.")
    return redirect(_retour_sur(request, reverse("agenda:agenda")))
