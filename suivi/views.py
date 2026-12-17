from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from prospection.models import Activite, Compte, Tache
from prospection.views import _ctx, _retour_sur

from . import regles
from .models import Affaire
from .services import activite, affaires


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
            messages.success(request, "Affaire créée. Sa prochaine action apparaît dans Ma journée.")
            return redirect("suivi:affaire", pk=a.pk)
    candidats = None if compte else Compte.objects.filter(statut__in=["RDV fixé", "A répondu", "En contact", "Client"]).order_by("nom")[:300]
    return render(request, "suivi/nouvelle.html", _ctx(
        request, compte=compte, candidats=candidats, post=request.POST,
        demain=timezone.localdate() + timedelta(days=1), types=Tache.TYPES,
    ))


@login_required
def signaler(request):
    """Formulaire court, pensé pour le téléphone : tout le monde peut repérer une opportunité."""
    if request.method == "POST":
        nom, demande = request.POST.get("etablissement", "").strip(), request.POST.get("demande", "").strip()
        if not nom or not demande:
            messages.error(request, "Indiquez l'établissement et ce qui est demandé.")
        else:
            a = affaires.signaler(nom, demande, request.user, request.POST.get("ville", ""), request.POST.get("contact", ""))
            messages.success(request, f"Merci, c'est transmis : « {a.compte.nom} » est dans les affaires à attribuer.")
            return redirect("suivi:signaler")
    return render(request, "suivi/signaler.html", _ctx(
        request, post=request.POST, noms=Compte.objects.exclude(statut="Opposé").order_by("nom").values_list("nom", flat=True)[:2000],
        mes=Affaire.objects.filter(apporteur=request.user).select_related("compte").order_by("-cree_le")[:8],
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
