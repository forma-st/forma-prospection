"""Demandes entrantes : délai de premier contact et résultats par origine.

Le premier contact est la première trace d'échange après la demande : appel, e-mail ou action LinkedIn noté sur la fiche,
ou tâche de rappel cochée. Les chiffres portent sur les affaires créées pendant la période.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from django.utils import timezone

from prospection.models import Activite

from .. import regles
from ..models import Affaire

AVANCEES = ["prop", "devis", "nego", "gagnee"]


def premier_contact(a: Affaire) -> datetime | None:
    act = (Activite.objects.filter(compte_id=a.compte_id, type__in=["appel", "email", "linkedin"], cree_le__gte=a.cree_le,
                                   utilisateur__isnull=False).order_by("cree_le").values_list("cree_le", flat=True).first())
    tache = a.prochaine_tache.faite_le if a.prochaine_tache_id and a.prochaine_tache and a.prochaine_tache.faite_le else None
    dates = [d for d in (act, tache) if d]
    return min(dates) if dates else None


def delai_heures(a: Affaire, maintenant: datetime | None = None) -> float | None:
    d = premier_contact(a)
    return round((d - a.cree_le).total_seconds() / 3600, 1) if d else None


@dataclass
class Demande:
    affaire: Affaire
    contact_le: datetime | None
    delai_h: float | None
    attente_h: float

    @property
    def etat(self) -> str:
        if self.contact_le:
            return "ok" if self.delai_h is not None and self.delai_h <= regles.RAPPEL_RAPIDE_HEURES else "tard"
        return "attente"

    @property
    def libelle_delai(self) -> str:
        h = self.delai_h if self.contact_le else self.attente_h
        if h is None:
            return ""
        if h < 1:
            return f"{max(1, round(h * 60))} min"
        if h < 48:
            return f"{round(h)} h"
        return f"{round(h / 24)} jours"


def recentes(jours: int = 30, maintenant: datetime | None = None) -> list[Demande]:
    maintenant = maintenant or timezone.now()
    qs = (Affaire.objects.filter(origine__in=regles.ENTRANTES, cree_le__gte=maintenant - timedelta(days=jours))
          .select_related("compte", "responsable", "prochaine_tache").order_by("-cree_le"))
    res = []
    for a in qs:
        d = premier_contact(a)
        res.append(Demande(a, d, round((d - a.cree_le).total_seconds() / 3600, 1) if d else None,
                           round((maintenant - a.cree_le).total_seconds() / 3600, 1)))
    # Les demandes pas encore rappelées d'abord, les plus anciennes en tête.
    return sorted(res, key=lambda x: (x.contact_le is not None, -x.attente_h if x.contact_le is None else 0))


def par_origine(jours: int = 90, maintenant: datetime | None = None) -> list[dict]:
    """Une ligne par origine présente : demandes, rappel rapide, délai médian, affaires avancées, gagnées, CA signé."""
    maintenant = maintenant or timezone.now()
    lignes = []
    for cle, libelle in regles.ORIGINES:
        qs = list(Affaire.objects.filter(origine=cle, cree_le__gte=maintenant - timedelta(days=jours)).select_related("prochaine_tache"))
        if not qs:
            continue
        delais = [x for x in (delai_heures(a) for a in qs) if x is not None]
        gagnees = [a for a in qs if a.etape == "gagnee"]
        lignes.append({
            "cle": cle, "libelle": libelle, "entrante": cle != "signalement", "demandes": len(qs),
            "rappel_rapide": sum(1 for x in delais if x <= regles.RAPPEL_RAPIDE_HEURES),
            "delai_median": round(median(delais), 1) if delais else None,
            "avancees": sum(1 for a in qs if a.etape in AVANCEES), "gagnees": len(gagnees),
            "ca": sum(float(a.montant) for a in gagnees),
            "taux": round(len(gagnees) / len(qs) * 100) if qs else 0,
        })
    return sorted(lignes, key=lambda x: (-x["ca"], -x["demandes"]))
