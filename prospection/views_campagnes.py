"""Écrans des campagnes de prospection : création guidée, puis suivi des fiches jusqu'au rendez-vous."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import Campagne, Parametres, Sequence
from .services import activites, campagnes as svc, enrichissement, visuels
from .services.francetravail import configure as ft_configure
from .views import _ctx


def _lancer_campagne(c: Campagne) -> None:
    """Les recherches de la campagne l'une après l'autre : la liste Atout France d'abord (fiches avec site web),
    puis l'annuaire, qui complète sans créer de doublon."""
    import threading

    from django.db import close_old_connections

    from .services import recherche
    recherches = sorted(c.recherches.all(), key=lambda r: r.source != "atoutfrance")

    def cible():
        close_old_connections()
        try:
            for r in recherches:
                recherche.executer(r)
        finally:
            close_old_connections()
    threading.Thread(target=cible, daemon=True).start()


@login_required
def campagnes(request):
    if request.method == "POST" and not request.user.is_staff:
        messages.error(request, "La création d'une campagne est réservée aux administrateurs, comme les recherches automatiques.")
    elif request.method == "POST":
        try:
            eff = int(request.POST.get("effectif_min") or 0)
        except ValueError:
            eff = 0
        seq = Sequence.objects.filter(pk=request.POST.get("sequence"), actif=True).first() if request.POST.get("sequence", "").isdigit() else None
        modele = request.POST.get("modele", "")
        if not seq and request.POST.get("sequence") == "modele":
            seq = svc.sequence_du_modele(svc.PAR_CLE.get(modele, {}).get("sequence", ""))
        try:
            c = svc.creer(request.POST.get("nom", ""), request.POST.getlist("activite"), request.POST.get("departements", ""), eff,
                          request.user, modele, seq, request.POST.get("recrutements") == "1", request.POST.get("objectif", ""))
        except ValueError as e:
            messages.error(request, str(e))
        else:
            _lancer_campagne(c)
            messages.success(request, f"Campagne « {c.nom} » créée. La recherche tourne en arrière-plan, puis chaque nuit : "
                                      "les premières fiches arrivent d'ici quelques minutes.")
            return redirect("prospection:campagne", pk=c.pk)
    m = svc.PAR_CLE.get(request.GET.get("modele", ""))
    liste = visuels.campagnes([(c, svc.bilan(c)) for c in Campagne.objects.prefetch_related("recherches")])
    return render(request, "prospection/campagnes.html", _ctx(
        request, liste=liste, modeles=svc.MODELES, modele=m, sur_mesure=request.GET.get("modele") == "sur_mesure",
        familles=activites.familles_cochees(m["activites"] if m else []),
        departements=Parametres.get().departements_prioritaires, sequences=Sequence.objects.filter(actif=True).order_by("nom"),
        ft_configure=ft_configure(), annee=timezone.localdate().year + (1 if timezone.localdate().month >= 9 else 0),
    ))


@login_required
def campagne(request, pk):
    c = get_object_or_404(Campagne.objects.prefetch_related("recherches"), pk=pk)
    if request.method == "POST" and request.user.is_staff:
        a = request.POST.get("action")
        if a == "lancer":
            _lancer_campagne(c)
            messages.success(request, "Recherche relancée. Les nouvelles fiches arrivent d'ici quelques minutes.")
        elif a == "basculer":
            c.actif = not c.actif
            c.save(update_fields=["actif"])
            c.recherches.update(actif=c.actif)
            messages.success(request, "Campagne reprise : ses recherches tournent de nouveau chaque nuit." if c.actif
                             else "Campagne en pause : ses recherches ne tournent plus. Les fiches restent dans votre base.")
        elif a == "sequence":
            c.sequence = Sequence.objects.filter(pk=request.POST.get("sequence"), actif=True).first()
            c.save(update_fields=["sequence"])
        return redirect("prospection:campagne", pk=c.pk)
    b = svc.bilan(c)
    fiches = svc.comptes(c).prefetch_related("contacts").order_by("-score", "nom")[:200]
    return render(request, "prospection/campagne.html", _ctx(
        request, c=c, b=b, fiches=fiches, cible=activites.decrire(c.liste_naf()), a_jour=svc.a_jour(c),
        sequences=Sequence.objects.filter(actif=True).order_by("nom"), retour=request.path, etat_coord=enrichissement.etat(),
        viz=visuels.campagne(b),
    ))
