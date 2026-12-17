"""Trésorerie estimée sur 8 semaines : dernier solde relevé, plus les factures à encaisser à leur échéance,
moins les charges fixes. Une estimation de pilotage, pas un rapprochement bancaire."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from ..models import ChargeFixe, Solde
from .activite import debut_semaine
from .impayes import ouvertes


def _dates_charge(jour_du_mois: int, debut: date, fin: date):
    d = debut.replace(day=1)
    while d <= fin:
        for j in (jour_du_mois, 30, 29, 28):
            try:
                x = d.replace(day=j)
                break
            except ValueError:
                continue
        if debut < x <= fin:
            yield x
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def semaines(jour: date | None = None, n: int = 8) -> dict | None:
    jour = jour or timezone.localdate()
    solde = Solde.objects.first()
    if not solde:
        return None
    debut = debut_semaine(jour)
    bornes = [debut + timedelta(weeks=i) for i in range(n + 1)]
    fin = bornes[-1] - timedelta(days=1)
    lignes = [{"debut": b, "entrees": Decimal("0"), "sorties": Decimal("0")} for b in bornes[:-1]]

    def case(d: date) -> int:
        return max(0, min(n - 1, (d - debut).days // 7))

    o = ouvertes()
    en_retard = sum((f.reste_du for f in o.filter(echeance__lt=jour)), Decimal("0"))
    for f in o.filter(echeance__gte=jour, echeance__lte=fin):
        lignes[case(f.echeance)]["entrees"] += f.reste_du
    for c in ChargeFixe.objects.all():
        for d in _dates_charge(c.jour, solde.au, fin):
            lignes[case(d)]["sorties"] += c.montant
    courant, plus_bas = solde.montant, None
    for x in lignes:
        courant += x["entrees"] - x["sorties"]
        x["solde"] = courant
        plus_bas = x if plus_bas is None or courant < plus_bas["solde"] else plus_bas
    haut = max([abs(x["solde"]) for x in lignes] + [abs(solde.montant), Decimal("1")])
    for x in lignes:
        x["hauteur"] = int(abs(x["solde"]) / haut * 100)
        x["negatif"] = x["solde"] < 0
    return {"solde": solde, "lignes": lignes, "en_retard_exclu": en_retard, "plus_bas": plus_bas,
            "premier_negatif": next((x for x in lignes if x["negatif"]), None)}
