"""Ce qui se fait : fil d'activité de l'équipe, compteurs par personne, affaires à surveiller.

Lit les activités et tâches de la prospection (appels, e-mails, RDV, notes) : rien n'est ressaisi.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from prospection.models import Activite

from .. import regles
from ..models import Affaire
from .affaires import etat_action

TYPES_VISIBLES = ["appel", "email", "linkedin", "note", "statut"]
# Ce qui n'est pas du travail de la semaine : notes reprises d'un import, statuts posés automatiquement après un appel.
BRUIT = [("note", "Historique importé"), ("statut", "Statut → À contacter"), ("statut", "Statut → À qualifier")]


def debut_semaine(jour: date | None = None) -> date:
    jour = jour or timezone.localdate()
    return jour - timedelta(days=jour.weekday())


def _depuis(debut: date) -> datetime:
    return timezone.make_aware(datetime.combine(debut, time.min))


def fil_equipe(debut: date, limite: int = 60) -> list[Activite]:
    qs = Activite.objects.filter(cree_le__gte=_depuis(debut), type__in=TYPES_VISIBLES, utilisateur__isnull=False)
    for type_, debut_texte in BRUIT:
        qs = qs.exclude(type=type_, texte__startswith=debut_texte)
    return list(qs.select_related("compte", "utilisateur").order_by("-cree_le")[:limite])


def compteurs(debut: date) -> list[dict]:
    """Par personne : appels notés, RDV fixés, devis envoyés, montant signé, depuis `debut`."""
    depuis = _depuis(debut)
    lignes = []
    for u in get_user_model().objects.filter(is_active=True).order_by("first_name", "username"):
        acts = Activite.objects.filter(utilisateur=u, cree_le__gte=depuis)
        signe = sum(float(a.montant) for a in Affaire.objects.filter(responsable=u, etape="gagnee", close_le__gte=debut))
        lignes.append({
            "utilisateur": u,
            "appels": acts.filter(type="appel").count(),
            "rdv": acts.filter(Q(type="statut", texte__endswith="RDV fixé") | Q(type="appel", texte__startswith="Appel : rendez-vous fixé")).values("compte").distinct().count(),
            "devis": Affaire.objects.filter(responsable=u, devis_date__gte=debut).count(),
            "apportees": Affaire.objects.filter(apporteur=u, cree_le__gte=depuis).count(),
            "signe": signe,
        })
    return [x for x in lignes if x["appels"] or x["rdv"] or x["devis"] or x["signe"] or x["apportees"]] or lignes[:2]


def a_surveiller(aujourd_hui: date | None = None) -> list[tuple[str, Affaire, str]]:
    """Affaires en cours qui demandent un geste : sans action, action en retard, signature prévue dépassée."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    sortie = []
    for a in Affaire.objects.filter(etape__in=regles.EN_COURS).select_related("compte", "prochaine_tache", "responsable"):
        e = etat_action(a, aujourd_hui)
        if e.code == "aucune":
            sortie.append(("sans action", a, f"{regles.LIBELLES[a.etape]} depuis {a.jours_dans_etape} j, rien de prévu."))
        elif e.code == "retard":
            sortie.append(("en retard", a, f"{a.prochaine_tache.titre}, prévu le {a.prochaine_tache.echeance:%d/%m}."))
        elif a.signature_prevue and a.signature_prevue < aujourd_hui:
            sortie.append(("date dépassée", a, f"Signature prévue le {a.signature_prevue:%d/%m} : mettez la date à jour."))
    return sorted(sortie, key=lambda x: -float(x[1].montant))
