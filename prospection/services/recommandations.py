"""Recommandations : demander à un client satisfait de vous recommander, juste après sa formation.

C'est le moment où la satisfaction est la plus haute. Une tâche est créée quelques jours après la session,
une fois par client et par semestre au plus : demander un avis Google et le nom d'un contact (autre site du groupe,
fournisseur, confrère) qui aurait les mêmes obligations. Rien n'est envoyé automatiquement.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from .. import regles
from ..models import HistoriqueFormation, Tache

APRES_JOURS = 3  # laisser passer la session
FENETRE_JOURS = 30  # au-delà, le moment est passé
INTERVALLE_JOURS = 180
ORIGINE = "Recommandation"


def creer_demandes(aujourd_hui=None) -> int:
    aujourd_hui = aujourd_hui or timezone.localdate()
    n, vus = 0, set()
    qs = (HistoriqueFormation.objects.filter(compte__isnull=False, date_session__lte=aujourd_hui - timedelta(days=APRES_JOURS),
                                             date_session__gte=aujourd_hui - timedelta(days=FENETRE_JOURS))
          .select_related("compte").order_by("-date_session"))
    for h in qs:
        c = h.compte
        if c.pk in vus or c.statut in ("Opposé", "Écarté"):
            continue
        vus.add(c.pk)
        if Tache.objects.filter(compte=c, origine=ORIGINE, echeance__gte=aujourd_hui - timedelta(days=INTERVALLE_JOURS)).exists():
            continue
        prestation = dict(regles.PRESTATION_CHOICES).get(h.prestation, h.prestation)
        Tache.objects.create(compte=c, type="appel", echeance=aujourd_hui, origine=ORIGINE,
                             titre=f"Demander une recommandation à {c.nom} ({prestation} du {h.date_session:%d/%m}) : avis Google, "
                                   f"et un contact qui aurait les mêmes obligations (autre site, partenaire, confrère)")
        n += 1
    return n
