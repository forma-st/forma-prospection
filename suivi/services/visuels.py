"""Données des graphiques des écrans de suivi (Affaires, Équipe, Impayés, Reconquête, Demandes).
Calculées ici, jamais dans les gabarits ; uniquement les données de l'outil."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from django.utils import timezone

from .. import regles
from ..models import Affaire
from . import graphiques, impayes

TEINTE_ETAPE = {"qual": "s4", "prop": "s2", "devis": "s1", "nego": "s3"}  # liée à l'étape, jamais à son rang


def pipeline(p: dict) -> dict:
    """Montants en cours par étape (barre segmentée), et part pondérée."""
    parts = [{"txt": c.libelle, "v": float(c.total), "teinte": TEINTE_ETAPE.get(c.cle, "gris")} for c in p["colonnes"]]
    return {"etapes": graphiques.segments(parts)}


def equipe(compteurs: list[dict]) -> dict:
    """Une liste à barres par mesure (appels, RDV, signé) : chacune sa propre échelle."""
    def bl(cle, teinte):
        lignes = sorted(({"txt": c["utilisateur"].first_name or c["utilisateur"].username, "v": c[cle], "teinte": teinte} for c in compteurs), key=lambda x: -float(x["v"] or 0))
        return graphiques.barlist(lignes)
    return {"appels": bl("appels", "s1"), "rdv": bl("rdv", "s2"), "signe": bl("signe", "s3"),
            "vide": not any(c["appels"] or c["rdv"] or c["signe"] for c in compteurs)}


TRANCHES = [(0, 15, "1 à 15 j"), (16, 30, "16 à 30 j"), (31, 60, "31 à 60 j"), (61, 90, "61 à 90 j"), (91, 10 ** 6, "Plus de 90 j")]


def impayes_anciennete(jour: date | None = None) -> dict:
    """Reste dû en retard par ancienneté (colonnes en euros) : plus c'est vieux, plus c'est dur à encaisser."""
    jour = jour or timezone.localdate()
    vals = [0.0] * len(TRANCHES)
    for i in impayes.liste(jour, seulement_retard=True):
        for k, (a, b, _) in enumerate(TRANCHES):
            if a <= i.retard <= b:
                vals[k] += float(i.facture.reste_du)
                break
    g = graphiques.colonnes([t[2] for t in TRANCHES], vals, cle="r", nom="Reste dû TTC", unite="eur")
    return g


def reconquete(etats: Counter) -> dict:
    """Avancement de la liste de reconquête (barre segmentée)."""
    return {"etats": graphiques.segments([
        {"txt": "À relancer", "v": etats["a_relancer"], "teinte": "gris", "url": "?etat=a_relancer"},
        {"txt": "Contactés", "v": etats["contacte"], "teinte": "s1", "url": "?etat=contacte"},
        {"txt": "RDV ou besoin", "v": etats["rdv"], "teinte": "s2", "url": "?etat=rdv"},
        {"txt": "Devis envoyés", "v": etats["devis"], "teinte": "s4", "url": "?etat=devis"},
        {"txt": "Signés", "v": etats["signe"], "teinte": "ok", "url": "?etat=signe"},
        {"txt": "Pas maintenant ou sans suite", "v": etats["plus_tard"] + etats["perdu"], "teinte": "s5"},
    ])}


def demandes(lignes: list[dict], jour: date | None = None, semaines: int = 12) -> dict:
    """Demandes par semaine (12 semaines) et CA signé par origine."""
    jour = jour or timezone.localdate()
    lundi = jour - timedelta(days=jour.weekday())
    lundis = [lundi - timedelta(weeks=semaines - 1 - i) for i in range(semaines)]
    n = [0] * semaines
    qs = Affaire.objects.filter(cree_le__date__gte=lundis[0], origine__in=[k for k, _ in regles.ORIGINES])
    for d in qs.values_list("cree_le", flat=True):
        n[min(max((timezone.localtime(d).date() - lundis[0]).days // 7, 0), semaines - 1)] += 1
    g = graphiques.colonnes([f"{x:%d/%m}" for x in lundis], n, nom="Demandes", courant=semaines - 1)
    ca = graphiques.barlist(sorted(({"txt": l["libelle"], "v": float(l.get("ca") or 0), "teinte": "s3"} for l in lignes), key=lambda x: -x["v"]))
    return {"semaines": g, "ca": ca}
