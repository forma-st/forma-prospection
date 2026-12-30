"""Géométrie des graphiques, calculée côté serveur : le gabarit n'a plus qu'à dessiner.

La zone de tracé est un SVG en coordonnées 0–100 étiré à la taille du widget ; les libellés, points
et infobulles sont en HTML, positionnés en %, pour rester nets à toutes les tailles.
"""
from __future__ import annotations

import math
from decimal import Decimal


def _f(v) -> float | None:
    return None if v is None else float(v)


def graduations(vmin: float, vmax: float, n: int = 4) -> list[float]:
    """Graduations « rondes » (1, 2, 2,5, 5 × 10^k) couvrant [vmin, vmax], zéro compris."""
    vmin, vmax = min(0.0, vmin), max(0.0, vmax)
    if vmax == vmin:
        vmax = vmin + 1
    brut = (vmax - vmin) / n
    puiss = 10 ** math.floor(math.log10(brut))
    pas = next(m * puiss for m in (1, 2, 2.5, 5, 10) if m * puiss >= brut)
    bas, haut = math.floor(vmin / pas) * pas, math.ceil(vmax / pas) * pas
    return [round(bas + i * pas, 6) for i in range(int(round((haut - bas) / pas)) + 1)]


def serie_temporelle(libelles: list[str], series: list[dict], courant: int | None = None, unite: str = "eur") -> dict:
    """Barres groupées, lignes et aires sur un même axe (une seule échelle, jamais deux).

    series : [{"cle", "nom", "valeurs": [nombre ou None], "forme": "barre" | "ligne" | "aire" | "pointille"}]
    courant : index de la période en cours (barre hachurée, partielle).
    """
    n = len(libelles)
    vals = [_f(v) for s in series for v in s["valeurs"] if v is not None]
    ticks = graduations(min(vals, default=0), max(vals, default=0))
    lo, hi = ticks[0], ticks[-1]

    def y(v: float) -> float:
        return 100 - (v - lo) / (hi - lo) * 100

    zero = y(0)
    barres_series = [s for s in series if s["forme"] == "barre"]
    nb = len(barres_series) or 1
    largeur_groupe = 100 / n * 0.64
    sortie = {"unite": unite, "courant": courant, "libelles": [{"txt": l, "x": (i + 0.5) / n * 100, "courant": i == courant} for i, l in enumerate(libelles)],
              "ticks": [{"v": t, "y": y(t)} for t in ticks], "zero": zero, "barres": [], "lignes": [], "points": [], "colonnes": []}
    for k, s in enumerate(barres_series):
        for i, v in enumerate(s["valeurs"]):
            v = _f(v)
            if v is None or v == 0:
                continue
            haut, bas = (y(v), zero) if v >= 0 else (zero, y(v))
            sortie["barres"].append({"cle": s["cle"], "x": i / n * 100 + (100 / n - largeur_groupe) / 2 + k * largeur_groupe / nb,
                                     "l": largeur_groupe / nb, "haut": haut, "h": bas - haut, "partiel": i == courant, "neg": v < 0})
    for s in series:
        if s["forme"] == "barre":
            continue
        d, segment, pts = [], [], []
        for i, v in enumerate(s["valeurs"]):
            v = _f(v)
            x = (i + 0.5) / n * 100
            if v is None:
                if segment:
                    d.append(segment)
                segment = []
                continue
            segment.append((x, y(v)))
            pts.append({"x": x, "y": y(v), "cle": s["cle"]})
        if segment:
            d.append(segment)
        chemin = " ".join("M" + " L".join(f"{x:.2f},{yy:.2f}" for x, yy in seg) for seg in d)
        aire = ""
        if s["forme"] == "aire":
            aire = " ".join(f"M{seg[0][0]:.2f},{zero:.2f} L" + " L".join(f"{x:.2f},{yy:.2f}" for x, yy in seg) + f" L{seg[-1][0]:.2f},{zero:.2f} Z"
                            for seg in d if seg)
        sortie["lignes"].append({"cle": s["cle"], "d": chemin, "aire": aire, "pointille": s["forme"] == "pointille"})
        if s["forme"] != "pointille":
            sortie["points"] += pts
    for i, l in enumerate(libelles):
        sortie["colonnes"].append({"txt": l, "x": i / n * 100, "l": 100 / n,
                                   "valeurs": [{"cle": s["cle"], "nom": s["nom"], "v": s["valeurs"][i]} for s in series if s["valeurs"][i] is not None]})
    # La légende suit l'ordre de lecture (an dernier, cette année, budget), pas l'ordre de tracé.
    rang = {"n1": 0, "r": 1, "bu": 2}
    sortie["legende"] = [{"cle": s["cle"], "nom": s["nom"], "forme": s["forme"]}
                         for s in sorted(series, key=lambda s: rang.get(s["cle"], 3))]
    sortie["table"] = {"tete": [s["nom"] for s in series], "lignes": [(l, [s["valeurs"][i] for s in series]) for i, l in enumerate(libelles)]}
    return sortie


def anneau(parts: list[dict]) -> dict:
    """Répartition en anneau : chaque part est un arc (stroke-dasharray sur un cercle de périmètre 100)."""
    total = sum(float(p["v"]) for p in parts) or 1.0
    debut, arcs = 0.0, []
    for p in parts:
        part = float(p["v"]) / total * 100
        arcs.append({**p, "part": part, "debut": debut, "trace": max(part - 0.6, 0.0)})  # 0,6 : espace entre les parts
        debut += part
    return {"arcs": arcs, "total": Decimal(str(total)) if parts else Decimal("0")}


def barres_horizontales(lignes: list[dict], cles: list[str]) -> dict:
    """Barres horizontales sur une échelle commune ; lignes : [{"txt", <cle>: valeur, ...}]."""
    haut = max([float(l.get(c) or 0) for l in lignes for c in cles] + [1.0])
    return {"lignes": [{**l, "pct": {c: float(l.get(c) or 0) / haut * 100 for c in cles}} for l in lignes], "max": haut}


def tendance(valeurs: list) -> dict | None:
    """Petite courbe de tendance (sans axe) pour une carte de chiffre clé : viewBox 0 0 100 32."""
    pts = [(i, float(v)) for i, v in enumerate(valeurs) if v is not None]
    if len(pts) < 2:
        return None
    n = max(len(valeurs) - 1, 1)
    bas, haut = min(0.0, min(v for _, v in pts)), max(v for _, v in pts) or 1.0
    xy = [(i / n * 100, 30 - (v - bas) / ((haut - bas) or 1) * 26) for i, v in pts]
    d = "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in xy)
    return {"d": d, "aire": f"{d} L{xy[-1][0]:.2f} 32 L{xy[0][0]:.2f} 32 Z", "fin": {"x": xy[-1][0], "y": xy[-1][1]}}


def segments(parts: list[dict]) -> dict:
    """Barre segmentée à 100 % : parts [{"txt", "v", "teinte"}] (teinte : s1..s5, ok, warn, bad, gris).
    Les parts nulles restent dans la légende (avec 0) mais pas dans la barre."""
    total = sum(float(p["v"] or 0) for p in parts)
    res = [{**p, "pct": (float(p["v"] or 0) / total * 100) if total else 0.0} for p in parts]
    return {"parts": res, "total": total, "vide": not total}


def colonnes(libelles: list[str], valeurs: list, cle: str = "ap", nom: str = "", courant: int | None = None, unite: str = "nb") -> dict:
    """Une seule série en colonnes (comptages par jour, semaine ou mois)."""
    g = serie_temporelle(libelles, [{"cle": cle, "nom": nom, "forme": "barre", "valeurs": valeurs}], courant=courant, unite=unite)
    g["vide"] = not any(float(v or 0) for v in valeurs)
    g["total"] = sum(float(v or 0) for v in valeurs)
    return g


def barlist(lignes: list[dict]) -> dict:
    """Liste à barres (BarList) : lignes [{"txt", "v", "teinte"?, "url"?, "note"?}], triées par l'appelant."""
    haut = max([float(l["v"] or 0) for l in lignes] + [1.0])
    return {"lignes": [{**l, "pct": float(l["v"] or 0) / haut * 100} for l in lignes], "vide": not any(float(l["v"] or 0) for l in lignes)}
