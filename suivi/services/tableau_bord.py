"""Tableau de bord personnalisable de l'écran Chiffres : catalogue des widgets, disposition par personne, données."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal

from django.utils import timezone

from .. import regles
from ..models import TableauBord
from . import affaires, graphiques, tresorerie
from .chiffres import MOIS_COURTS, ZERO

# id : titre, description, taille par défaut (1 = demi-largeur, 2 = pleine largeur), options {nom: (défaut, [(valeur, libellé)])}
CATALOGUE = {
    "kpis": {"titre": "Chiffres clés", "desc": "Facturé, écart à la référence, signé et probable.", "taille": 2, "options": {}},
    "mensuel": {"titre": "Facturé par mois", "desc": "Chaque mois de l'année, avec l'année précédente et le budget.", "taille": 2,
                "options": {"forme": ("barre", [("barre", "Barres"), ("ligne", "Courbe"), ("aire", "Aire")]),
                            "n1": ("oui", [("oui", "Année précédente"), ("non", "Sans")]),
                            "budget": ("oui", [("oui", "Budget"), ("non", "Sans")])}},
    "cumul": {"titre": "Cumul de l'année", "desc": "Où vous en êtes depuis janvier, face au budget et à l'an dernier.", "taille": 1,
              "options": {"forme": ("aire", [("aire", "Aire"), ("ligne", "Courbe")])}},
    "prevision": {"titre": "Prévision de fin d'année", "desc": "Facturé, signé, probable et possible.", "taille": 1, "options": {}},
    "activites": {"titre": "Par activité", "desc": "SST, MAC SST, incendie, gestes et postures.", "taille": 1,
                  "options": {"forme": ("anneau", [("anneau", "Anneau"), ("barres", "Barres"), ("tableau", "Tableau")])}},
    "pipeline": {"titre": "Affaires en cours", "desc": "Montant et montant pondéré par étape.", "taille": 1, "options": {}},
    "tresorerie": {"titre": "Trésorerie à 8 semaines", "desc": "Solde estimé, encaissements et charges.", "taille": 2,
                   "options": {"forme": ("solde", [("solde", "Solde"), ("flux", "Entrées et sorties")])}},
}
ORDRE_DEFAUT = ["kpis", "mensuel", "cumul", "prevision", "activites", "pipeline", "tresorerie"]


def defaut() -> list[dict]:
    return [{"id": k, "taille": CATALOGUE[k]["taille"], "visible": True,
             "options": {o: d for o, (d, _) in CATALOGUE[k]["options"].items()}} for k in ORDRE_DEFAUT]


def _propre(w: dict) -> dict | None:
    """Une entrée de disposition valide, ou None : rien d'inconnu n'est gardé."""
    k = w.get("id") if isinstance(w, dict) else None
    if k not in CATALOGUE:
        return None
    opts = {}
    for o, (d, choix) in CATALOGUE[k]["options"].items():
        v = (w.get("options") or {}).get(o, d)
        opts[o] = v if v in dict(choix) else d
    return {"id": k, "taille": 2 if w.get("taille") in (2, "2") else 1, "visible": w.get("visible", True) is not False, "options": opts}


def disposition(utilisateur) -> list[dict]:
    """Disposition enregistrée, complétée des widgets apparus depuis (ajoutés à la fin)."""
    tb = TableauBord.objects.filter(utilisateur=utilisateur).first()
    if not tb or not tb.widgets:
        return defaut()
    vus, res = set(), []
    for w in tb.widgets:
        p = _propre(w)
        if p and p["id"] not in vus:
            vus.add(p["id"])
            res.append(p)
    res += [w for w in defaut() if w["id"] not in vus]
    return res


def enregistrer(utilisateur, widgets: list) -> list[dict]:
    propres, vus = [], set()
    for w in widgets if isinstance(widgets, list) else []:
        p = _propre(w)
        if p and p["id"] not in vus:
            vus.add(p["id"])
            propres.append(p)
    TableauBord.objects.update_or_create(utilisateur=utilisateur, defaults={"widgets": propres})
    return disposition(utilisateur)


def retablir(utilisateur) -> None:
    TableauBord.objects.filter(utilisateur=utilisateur).delete()


# ---- Données des widgets ----

def _cumuler(serie, jusqua: int | None = None):
    total, res = ZERO, []
    for i, v in enumerate(serie):
        if jusqua is not None and i >= jusqua:
            res.append(None)
            continue
        total += v or ZERO
        res.append(total)
    return res


def donnees(w: dict, t: dict, jour: date | None = None) -> dict | None:
    """Données d'un widget à partir du tableau de l'écran Chiffres (`chiffres.tableau`). None = rien à montrer."""
    jour = jour or timezone.localdate()
    o, k = w["options"], w["id"]
    an, b = t["annee"], t["barres"]
    en_cours = an == jour.year
    dernier = jour.month if en_cours else 12
    if k == "mensuel":
        series = [{"cle": "r", "nom": str(an), "forme": o["forme"],
                   "valeurs": [x["r"] if not x["futur"] else None for x in b]}]
        if o["n1"] == "oui":
            series.insert(0, {"cle": "n1", "nom": str(an - 1), "forme": "barre" if o["forme"] == "barre" else "ligne", "valeurs": [x["n1"] for x in b]})
        if o["budget"] == "oui" and t["a_budget"]:
            series.append({"cle": "bu", "nom": "Budget", "forme": "pointille", "valeurs": [x["bu"] for x in b]})
        g = graphiques.serie_temporelle(MOIS_COURTS, series, courant=jour.month - 1 if en_cours else None)
        g["vide"] = not any(x["r"] or x["n1"] for x in b)
        return g
    if k == "cumul":
        series = [{"cle": "n1", "nom": str(an - 1), "forme": "ligne", "valeurs": _cumuler([x["n1"] for x in b])}]
        if t["a_budget"]:
            series.append({"cle": "bu", "nom": "Budget", "forme": "pointille", "valeurs": _cumuler([x["bu"] for x in b])})
        series.append({"cle": "r", "nom": str(an), "forme": o["forme"], "valeurs": _cumuler([x["r"] for x in b], dernier)})
        g = graphiques.serie_temporelle(MOIS_COURTS, series)
        r = _cumuler([x["r"] for x in b], dernier)[dernier - 1] or ZERO
        bu = _cumuler([x["bu"] for x in b])[dernier - 1] if t["a_budget"] else None
        n1 = _cumuler([x["n1"] for x in b])[dernier - 1]
        g.update(vide=not any(x["r"] or x["n1"] for x in b), a_date=r, bu_a_date=bu, n1_a_date=n1,
                 ecart_bu=round(float((r - bu) / bu * 100)) if bu else None, ecart_n1=round(float((r - n1) / n1 * 100)) if n1 else None,
                 mois_lib=MOIS_COURTS[dernier - 1])
        return g
    if k == "activites":
        lignes = [a for a in t["activites"] if a["facture"]]
        rangs = {c: i + 1 for i, (c, _) in enumerate(regles.ACTIVITES)}  # couleur liée à l'activité, jamais à son rang
        parts = [{"cle": a["cle"], "txt": a["libelle"], "v": a["facture"], "slot": rangs.get(a["cle"], 5)} for a in lignes]
        g = graphiques.anneau(parts)
        g["barres"] = graphiques.barres_horizontales([{"txt": p["txt"], "v": p["v"], "slot": p["slot"]} for p in parts], ["v"])
        g["vide"] = not parts
        return g
    if k == "pipeline":
        p = affaires.pipeline()
        lignes = [{"txt": c.libelle, "montant": c.total, "pondere": sum(a.pondere for a in c.affaires), "nb": len(c.affaires), "proba": c.probabilite}
                  for c in p["colonnes"]]
        g = graphiques.barres_horizontales(lignes, ["montant", "pondere"])
        g.update(total=p["total"], pondere=p["pondere"], nb=p["nb"], vide=not p["nb"])
        return g
    if k == "tresorerie":
        s = tresorerie.semaines(jour)
        if not s:
            return {"vide": True, "sans_solde": True}
        libs = [f"{x['debut']:%d/%m}" for x in s["lignes"]]
        if o["forme"] == "flux":
            series = [{"cle": "ent", "nom": "Encaissements attendus", "forme": "barre", "valeurs": [x["entrees"] for x in s["lignes"]]},
                      {"cle": "sor", "nom": "Charges fixes", "forme": "barre", "valeurs": [-x["sorties"] for x in s["lignes"]]}]
        else:
            series = [{"cle": "sol", "nom": "Solde estimé", "forme": "aire", "valeurs": [x["solde"] for x in s["lignes"]]}]
        g = graphiques.serie_temporelle(libs, series)
        g.update(vide=False, s=s)
        return g
    return {}


def widgets(utilisateur, t: dict, jour: date | None = None) -> list[dict]:
    """Widgets visibles avec leurs données, et la liste des widgets masqués."""
    res = []
    for w in disposition(utilisateur):
        c = CATALOGUE[w["id"]]
        res.append({**w, "titre": c["titre"], "desc": c["desc"],
                    "choix": [(o, lib_choix) for o, (_, lib_choix) in c["options"].items()],
                    "g": donnees(w, t, jour) if w["visible"] else None})
    return res
