"""Objections entendues : on les note d'un clic, on les revoit le vendredi."""
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from .. import vente
from ..models import ObjectionEntendue


def noter(cle: str, utilisateur, compte=None) -> ObjectionEntendue:
    if cle not in vente.OBJECTIONS_PAR_CLE:
        raise ValueError("objection")
    return ObjectionEntendue.objects.create(cle=cle, par=utilisateur, compte=compte)


def recentes(jours: int = 7) -> list[dict]:
    """Objections des derniers jours, la plus fréquente d'abord, avec leur fiche."""
    depuis = timezone.now() - timedelta(days=jours)
    rangs = (ObjectionEntendue.objects.filter(le__gte=depuis).values("cle")
             .annotate(n=Count("id")).order_by("-n", "cle"))
    return [{**vente.OBJECTIONS_PAR_CLE[r["cle"]], "n": r["n"]} for r in rangs if r["cle"] in vente.OBJECTIONS_PAR_CLE]
