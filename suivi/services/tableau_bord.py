"""Tableau de bord personnalisable de l'écran Chiffres : catalogue des widgets, disposition par personne, données."""
from __future__ import annotations

from calendar import monthrange
from copy import deepcopy
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .. import regles
from ..models import Facture, TableauBord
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
    "objectif": {"titre": "Objectif de l'année", "desc": "Facturé face au budget annuel, et chaque mois face à son budget.", "taille": 1, "options": {}},
    "clients": {"titre": "Meilleurs clients", "desc": "Les clients qui ont le plus facturé sur l'année.", "taille": 1,
                "options": {"nb": ("5", [("5", "5"), ("10", "10")])}},
    "pipeline": {"titre": "Affaires en cours", "desc": "Montant et montant pondéré par étape.", "taille": 1, "options": {}},
    "tresorerie": {"titre": "Trésorerie à 8 semaines", "desc": "Solde estimé, encaissements et charges.", "taille": 2,
                   "options": {"forme": ("solde", [("solde", "Solde"), ("flux", "Entrées et sorties")])}},
}
ORDRE_DEFAUT = ["kpis", "mensuel", "cumul", "prevision", "objectif", "clients", "activites", "pipeline", "tresorerie"]
# Comparaison d'un mois à son budget : atteint, proche (90 % ou plus), en dessous.
SEUIL_PROCHE = Decimal("0.9")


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
    if k == "kpis":
        return {"tendance": graphiques.tendance([x["r"] for x in b[:dernier]]), "objectif": _objectif(t, jour)}
    if k == "objectif":
        mois = _frise(b, jour)
        return {**(_objectif(t, jour) or {}), "mois": mois, "encours": any(m["etat"] == "encours" for m in mois), "vide": not t["a_budget"]}
    if k == "clients":
        return _clients(an, t["activite"], int(o["nb"]))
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


def _objectif(t: dict, jour: date) -> dict | None:
    """Facturé de l'année / budget annuel, et le rythme attendu à date (part du budget des mois écoulés)."""
    budget = t["budget_annee"]
    if not budget:
        return None
    b = t["barres"]
    en_cours = t["annee"] == jour.year
    if en_cours:  # mois écoulés, plus le mois en cours au prorata des jours passés
        jours_mois = monthrange(jour.year, jour.month)[1]
        ecoules = sum((x["bu"] for x in b[:jour.month - 1]), ZERO) + b[jour.month - 1]["bu"] * jour.day / jours_mois
    else:
        ecoules = budget if t["annee"] < jour.year else ZERO
    fait = t["total_annee"]
    return {"fait": fait, "budget": budget, "pct": round(float(fait / budget * 100)),
            "barre": min(float(fait / budget * 100), 100.0), "rythme": min(float(ecoules / budget * 100), 100.0),
            "avance": fait >= ecoules, "reste": max(budget - fait, ZERO)}


def _frise(b: list[dict], jour: date) -> list[dict]:
    """Chaque mois face à son budget : état, libellé (jamais la couleur seule), montants."""
    res = []
    for x in b:
        if x["futur"]:
            etat, lib = "futur", "à venir"
        elif not x["bu"]:
            etat, lib = "sans", "pas de budget"
        elif x["r"] >= x["bu"]:
            etat, lib = "ok", "budget atteint"
        elif x["r"] >= x["bu"] * SEUIL_PROCHE:
            etat, lib = "proche", "à moins de 10 %"
        else:
            etat, lib = "sous", "sous le budget"
        if x["partiel"] and etat != "ok":
            etat, lib = "encours", "mois en cours"
        res.append({"court": x["court"], "etat": etat, "lib": lib, "r": x["r"], "bu": x["bu"]})
    return res


def _clients(annee: int, activite: str, nb: int) -> dict:
    """Clients classés par facturé HT sur l'année (BarList) ; regroupés par fiche, sinon par nom."""
    qs = Facture.objects.filter(date__year=annee).exclude(statut="annulee")
    if activite:
        qs = qs.filter(activite=activite)
    lignes = list(qs.values("compte_id", "compte__nom", "client_nom").annotate(v=Sum("montant_ht")).order_by("-v"))
    groupes: dict = {}
    for l in lignes:
        cle = l["compte_id"] or l["client_nom"].strip().lower()
        g = groupes.setdefault(cle, {"txt": l["compte__nom"] or l["client_nom"], "compte": l["compte_id"], "v": ZERO})
        g["v"] += l["v"] or ZERO
    tri = sorted(groupes.values(), key=lambda g: g["v"], reverse=True)
    total = sum((g["v"] for g in tri), ZERO)
    haut = tri[0]["v"] if tri else ZERO
    for g in tri:
        g["pct"] = float(g["v"] / haut * 100) if haut else 0.0
        g["part"] = round(float(g["v"] / total * 100)) if total else 0
    top = tri[:nb]
    return {"lignes": top, "nb_clients": len(tri), "total": total, "vide": not tri,
            "part_top": round(float(sum((g["v"] for g in top), ZERO) / total * 100)) if total else 0}


def widgets(utilisateur, t: dict, jour: date | None = None) -> list[dict]:
    """Widgets visibles avec leurs données, et la liste des widgets masqués."""
    res = []
    for w in disposition(utilisateur):
        c = CATALOGUE[w["id"]]
        res.append({**w, "titre": c["titre"], "desc": c["desc"],
                    "choix": [(o, lib_choix) for o, (_, lib_choix) in c["options"].items()],
                    "g": donnees(w, t, jour) if w["visible"] else None})
    return res
