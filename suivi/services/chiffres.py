"""Chiffres de facturation : mois, cumul, M-1, N-1, écart au budget, prévision de fin d'année, détail par activité."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.db.models.functions import ExtractMonth
from django.utils import timezone

from .. import regles
from ..models import Affaire, Budget, Facture

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
ZERO = Decimal("0")


def facture_par_mois(annee: int, activite: str = "") -> list[Decimal]:
    qs = Facture.objects.filter(date__year=annee).exclude(statut="annulee")
    if activite:
        qs = qs.filter(activite=activite)
    par = dict(qs.annotate(m=ExtractMonth("date")).values("m").annotate(s=Sum("montant_ht")).values_list("m", "s"))
    return [par.get(m, ZERO) or ZERO for m in range(1, 13)]


def budget_par_mois(annee: int, activite: str = "") -> list[Decimal]:
    """Budget d'une activité ; au total : la ligne « total » si elle est saisie, sinon la somme des activités."""
    lignes = Budget.objects.filter(annee=annee)
    if activite:
        par = {b.mois: b.montant for b in lignes.filter(activite=activite)}
        return [par.get(m, ZERO) for m in range(1, 13)]
    total = {b.mois: b.montant for b in lignes.filter(activite="")}
    detail = {}
    for b in lignes.exclude(activite=""):
        detail[b.mois] = detail.get(b.mois, ZERO) + b.montant
    return [total.get(m) or detail.get(m, ZERO) for m in range(1, 13)]


def a_un_budget(annee: int) -> bool:
    return Budget.objects.filter(annee=annee, montant__gt=0).exists()


def _cumul(serie: list[Decimal], mois: int) -> Decimal:
    return sum(serie[:mois], ZERO)


def ecart(v: Decimal, ref: Decimal) -> int | None:
    return round(float((v - ref) / ref * 100)) if ref else None


def signe_a_facturer(jour: date | None = None) -> Decimal:
    """Affaires gagnées depuis 6 mois, moins ce qui a déjà été facturé au même client depuis la signature."""
    jour = jour or timezone.localdate()
    total = ZERO
    for a in Affaire.objects.filter(etape="gagnee", close_le__gte=jour - timedelta(days=183)):
        deja = Facture.objects.filter(compte=a.compte, date__gte=a.close_le).exclude(statut="annulee").aggregate(s=Sum("montant_ht"))["s"] or ZERO
        total += max(ZERO, a.montant - deja)
    return total


def pondere(etapes, fin: date | None = None) -> Decimal:
    qs = Affaire.objects.filter(etape__in=etapes)
    if fin:
        qs = qs.filter(Q(signature_prevue__isnull=True) | Q(signature_prevue__lte=fin))
    return sum((Decimal(str(a.pondere)) for a in qs), ZERO)


def tableau(annee: int, mois: int, periode: str = "mois", comparer: str = "budget", activite: str = "", jour: date | None = None) -> dict:
    """Tout ce qu'affiche l'écran Chiffres pour une année, un mois, une période et une référence."""
    jour = jour or timezone.localdate()
    cumul = periode == "cumul"
    r, n1, bu = facture_par_mois(annee, activite), facture_par_mois(annee - 1, activite), budget_par_mois(annee, activite)
    valeur = _cumul(r, mois) if cumul else r[mois - 1]
    if comparer == "n1":
        ref, lib = (_cumul(n1, mois) if cumul else n1[mois - 1]), f"à {MOIS[mois - 1]} {annee - 1}" if not cumul else f"à la même période {annee - 1}"
    elif comparer == "m1":
        if cumul:
            ref, lib = _cumul(r, mois - 1), f"au cumul à fin {MOIS[mois - 2]}" if mois > 1 else "—"
        elif mois > 1:
            ref, lib = r[mois - 2], f"à {MOIS[mois - 2]}"
        else:
            ref, lib = facture_par_mois(annee - 1, activite)[11], f"à décembre {annee - 1}"
    else:
        ref, lib = (_cumul(bu, mois) if cumul else bu[mois - 1]), "au budget"
    partiel = annee == jour.year and mois == jour.month
    haut = max(r + n1 + bu + [Decimal("1")])
    barres = [{
        "mois": i + 1, "court": MOIS_COURTS[i], "r": r[i], "n1": n1[i], "bu": bu[i],
        "h_r": int(r[i] / haut * 100) if r[i] > 0 else 0, "h_n1": int(n1[i] / haut * 100) if n1[i] > 0 else 0,
        "h_bu": int(bu[i] / haut * 100) if bu[i] > 0 else 0, "partiel": annee == jour.year and i + 1 == jour.month,
        "futur": (annee, i + 1) > (jour.year, jour.month),
    } for i in range(12)]
    acts = []
    for k, libelle in regles.ACTIVITES:
        if activite and k != activite:
            continue
        ra, ba, na = facture_par_mois(annee, k), budget_par_mois(annee, k), facture_par_mois(annee - 1, k)
        v = _cumul(ra, mois) if cumul else ra[mois - 1]
        b = _cumul(ba, mois) if cumul else ba[mois - 1]
        nn = _cumul(na, mois) if cumul else na[mois - 1]
        if v or b or nn:
            acts.append({"cle": k, "libelle": libelle, "facture": v, "budget": b, "ecart": ecart(v, b), "n1": nn, "evol": ecart(v, nn)})
    titre = (f"Cumul de janvier à {MOIS[mois - 1]} {annee}" if mois > 1 else f"Janvier {annee}") if cumul else f"{MOIS[mois - 1].capitalize()} {annee}"
    return {
        "annee": annee, "mois": mois, "periode": periode, "comparer": comparer, "activite": activite, "titre": titre,
        "valeur": valeur, "ref": ref, "ref_libelle": lib, "ecart": ecart(valeur, ref), "partiel": partiel,
        "barres": barres, "activites": acts, "a_budget": any(bu), "total_annee": sum(r, ZERO), "budget_annee": sum(bu, ZERO),
        "prevision": prevision(annee, jour) if annee == jour.year and not activite else None,
    }


def prevision(annee: int, jour: date | None = None) -> dict:
    """Comme les catégories de prévision des CRM : facturé, signé, probable (devis, négociation), possible (le reste)."""
    jour = jour or timezone.localdate()
    fin = date(annee, 12, 31)
    facture = sum(facture_par_mois(annee), ZERO)
    signe = signe_a_facturer(jour)
    probable = pondere(["devis", "nego"], fin)
    possible = pondere(["qual", "prop"], fin)
    budget = sum(budget_par_mois(annee), ZERO)
    total = facture + signe + probable + possible or Decimal("1")
    segments = [(facture, "facture", "Facturé"), (signe, "signe", "Signé, à facturer"), (probable, "probable", "Probable"), (possible, "possible", "Possible")]
    return {
        "segments": [{"montant": m, "cle": c, "libelle": lib, "part": float(m / total * 100)} for m, c, lib in segments],
        "sur": facture + signe, "budget": budget, "taux": round(float((facture + signe) / budget * 100)) if budget else None,
        "attendu": facture + signe + probable + possible,
    }


def annees_disponibles() -> list[int]:
    an = timezone.localdate().year
    premiere = Facture.objects.order_by("date").values_list("date__year", flat=True).first() or an
    return list(range(an + 1, min(premiere, an) - 1, -1))
