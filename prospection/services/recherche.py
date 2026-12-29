"""Recherche automatique de prospects (cahier des charges §3.1, phase 3).

Chaque nuit, chaque recherche active interroge une source publique gratuite, filtre selon la cible, écarte les doublons,
les clients, les opposés et les entreprises fermées, calcule le score et ne garde que les prospects au-dessus du palier
minimum. Les nouveaux prospects arrivent « À qualifier » : rien n'est contacté sans validation.

Sources :
- sirene     : API Recherche d'entreprises (DINUM) — entreprises correspondant à la cible (NAF, départements, effectif) ;
- bodacc     : annonces BODACC de création d'établissement — signal « nouvel établissement » ;
- georisques : installations classées (ICPE) — sites industriels à fort besoin incendie / évacuation ;
- francetravail : offres d'emploi (recrutements QSE ou en nombre) ;
- labonneboite : entreprises à fort potentiel d'embauche dans les 6 mois (France Travail), par métier ROME et par département ;
- finess : fichier national des établissements sanitaires et médico-sociaux (EHPAD, foyers, MAS, IME, hôpitaux…), avec le
  standard téléphonique publié ; signal « nouvel établissement » pour une ouverture de moins d'un an ;
- jumeaux : entreprises de même activité que vos clients actuels, dans leurs départements (annuaire officiel).

Les réponses de BODACC et de Géorisques sont lues de façon tolérante (plusieurs noms de champs possibles) :
une source qui change de format est signalée dans le journal, sans bloquer les autres.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, timedelta

from django.utils import timezone

from .. import regles
from ..models import Activite, Compte, ExecutionRecherche, RechercheAuto, Signal
from .http import get_json
from .scoring import recalculer
from .sirene import URL as URL_SIRENE, appliquer as appliquer_sirene
from .texte import normaliser

log = logging.getLogger("prospection.recherche")

URL_FINESS = "https://github.com/Irreductix/referentiels-sante/releases/download/donnees-du-mois/finess-etablissements.csv"
# Catégories FINESS retenues par défaut : hébergement ou personnel nombreux. Valeur : (libellé court, ERP).
CATEGORIES_FINESS = {
    "500": ("EHPAD", True), "202": ("Résidence autonomie", True), "255": ("MAS", True), "448": ("EAM", True), "449": ("EANM", True),
    "382": ("Foyer de vie", True), "252": ("Foyer d'hébergement", True), "183": ("IME", True), "186": ("ITEP", True),
    "177": ("MECS", True), "214": ("CHRS", True), "246": ("ESAT", False), "355": ("Centre hospitalier", True),
    "365": ("Clinique", True), "109": ("SSR", True), "362": ("Soins longue durée", True), "292": ("Centre hospitalier spécialisé", True),
}
FINESS_MAX_JOURS = 28  # le fichier est republié chaque mois
# Hébergements touristiques classés par Atout France (data.gouv.fr) : campings, hôtels, villages vacances, avec leur site web.
URL_ATOUT_FRANCE = "https://data.classement.atout-france.fr/static/exportHebergementsClasses/hebergements_classes.csv"
TYPOLOGIES_ATOUT = {  # code NAF -> typologies du fichier
    "55.30Z": ["CAMPING"],
    "55.20Z": ["VILLAGE DE VACANCES", "RÉSIDENCE DE TOURISME", "PARC RÉSIDENTIEL DE LOISIRS", "AUBERGE COLLECTIVE"],
    "55.10Z": ["HÔTEL DE TOURISME"],
}
NAF_ATOUT = {t: naf for naf, ts in TYPOLOGIES_ATOUT.items() for t in ts}

URL_BODACC = "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records"
URL_GEORISQUES = "https://georisques.gouv.fr/api/v1/installations_classees"

# Tranches INSEE dont le bas est au moins l'effectif demandé
TRANCHES_MIN = [("11", 10), ("12", 20), ("21", 50), ("22", 100), ("31", 200), ("32", 250), ("41", 500), ("42", 1000), ("51", 2000), ("52", 5000), ("53", 10000)]
SECTIONS = [(10, 33, "C"), (35, 35, "D"), (36, 39, "E"), (41, 43, "F"), (45, 47, "G"), (49, 53, "H"), (55, 56, "I"), (58, 63, "J"),
            (64, 66, "K"), (68, 68, "L"), (69, 75, "M"), (77, 82, "N"), (84, 84, "O"), (85, 85, "P"), (86, 88, "Q"), (90, 93, "R"), (94, 96, "S")]
PAUSE = 0.25  # l'annuaire accepte environ 7 requêtes par seconde
PAGES_PAR_NUIT = 8
# Un prospect tout juste trouvé n'a ni contact ni signal : on le juge sur son adéquation à la cible.
ADEQUATION_MIN = {"A": 80, "B": 65, "C": 0}


def tranches_depuis(effectif_min: int, effectif_max: int = 0) -> list[str]:
    t = [code for code, bas in TRANCHES_MIN if bas >= effectif_min and (not effectif_max or bas < effectif_max)]
    return t or [code for code, _ in TRANCHES_MIN[-3:]]


def section_de(division: str) -> str | None:
    try:
        d = int(division[:2])
    except ValueError:
        return None
    return next((s for a, b, s in SECTIONS if a <= d <= b), None)


def correspond_naf(naf: str, filtres: list[str]) -> bool:
    if not filtres:
        return True
    n = (naf or "").upper()
    return any(n == f or (len(f) <= 3 and n.replace(".", "").startswith(f.replace(".", ""))) for f in filtres)


def _existe(siren: str, nom: str) -> Compte | None:
    if siren:
        c = Compte.objects.filter(siren=siren).first()
        if c:
            return c
    n = re.sub(r"[^a-z0-9]+", " ", normaliser(nom or "")).strip()
    return Compte.objects.filter(nom_normalise=n).first() if n else None


MOTS_VIDES = {"camping", "campings", "camp", "club", "domaine", "residence", "residences", "village", "villages", "vacances", "hotel",
              "le", "la", "les", "de", "du", "des", "d", "l", "et", "au", "aux", "a", "en", "sur", "sas", "sarl", "saint", "st"}


def _mots(nom: str) -> set[str]:
    return {m for m in re.findall(r"[a-z0-9]+", normaliser(nom or "")) if m not in MOTS_VIDES and len(m) > 1}


def _meme_etablissement(nom: str, code_postal: str) -> Compte | None:
    """Même établissement déjà en base, sous un nom un peu différent (« Camping Aunis Club Vendée » et « Aunis Club Vendee »)."""
    a = _mots(nom)
    if not a or not code_postal:
        return None
    for c in Compte.objects.filter(code_postal=code_postal):
        b = _mots(c.nom)
        if b and (a <= b or b <= a or len(a & b) / len(a | b) >= 0.6):
            return c
    return None


def _garder(c: Compte, r: RechercheAuto) -> bool:
    return c.score_adequation >= ADEQUATION_MIN[r.palier_min]


def _creer_depuis_sirene(res: dict, r: RechercheAuto, ex: ExecutionRecherche, signal: tuple | None = None) -> Compte | None:
    """Crée le prospect à partir d'un résultat de l'annuaire, le note, et le supprime s'il est sous le palier minimum."""
    siege = res.get("siege") or {}
    c = Compte(nom=res.get("nom_complet") or res.get("nom_raison_sociale") or "?", siren=res.get("siren", ""),
               code_postal=siege.get("code_postal") or "", segment=r.segment or regles.segment_depuis_naf(res.get("activite_principale", "")),
               statut="À qualifier", source=f"Recherche auto : {r.nom}")
    c.save()
    appliquer_sirene(c, res, 100)
    if r.segment:
        c.segment = r.segment
        c.save(update_fields=["segment"])
    if signal:
        type_, texte, src, url, d = signal
        Signal.objects.create(compte=c, type=type_, texte=texte[:300], source=src, url=url or "", date_signal=d or timezone.localdate())
    recalculer(c)
    if not _garder(c, r) or c.statut == "Écarté":
        c.delete()
        ex.ignores += 1
        return None
    Activite.objects.create(compte=c, type="systeme", texte=f"Trouvé par la recherche automatique « {r.nom} » ({c.explication})")
    ex.crees += 1
    ex.comptes.add(c)
    return c


def _sirene_par_siren(siren: str) -> dict | None:
    data = get_json(URL_SIRENE, params={"q": siren, "per_page": 1})
    time.sleep(PAUSE)
    return next((x for x in data.get("results", []) if x.get("siren") == siren), None)


def _filtre_entreprise(res: dict, r: RechercheAuto) -> bool:
    if res.get("etat_administratif") == "C":
        return False
    if not correspond_naf(res.get("activite_principale") or "", r.liste_naf()):
        return False
    t = res.get("tranche_effectif_salarie") or (res.get("siege") or {}).get("tranche_effectif_salarie")
    eff = regles.TRANCHES.get(t or "", 0)
    if eff < r.effectif_min or (r.effectif_max and eff > r.effectif_max):
        return False
    if (res.get("nombre_etablissements_ouverts") or 1) < r.etablissements_min:
        return False
    deps = r.liste_departements()
    if deps:
        siege = res.get("siege") or {}
        dep = siege.get("departement") or (siege.get("code_postal") or "")[:2]
        etabs = [e.get("departement") or (e.get("code_postal") or "")[:2] for e in (res.get("matching_etablissements") or [])]
        if dep not in deps and not any(d in deps for d in etabs):
            return False
    return True


def _etablissements_locaux(res: dict, r: RechercheAuto, ex: ExecutionRecherche) -> None:
    """Une fiche par établissement ouvert dans les départements visés (le camping de Vendée, pas le siège parisien du groupe)."""
    from .sirene import _titre
    if res.get("etat_administratif") == "C":
        return
    t = res.get("tranche_effectif_salarie") or (res.get("siege") or {}).get("tranche_effectif_salarie")
    eff = regles.TRANCHES.get(t or "", 0)
    if eff < r.effectif_min or (r.effectif_max and eff > r.effectif_max):
        return
    deps, groupe = r.liste_departements(), res.get("nom_complet") or res.get("nom_raison_sociale") or "?"
    for e in res.get("matching_etablissements") or []:
        if ex.crees >= r.max_par_nuit:
            return
        cp, siret = e.get("code_postal") or "", e.get("siret") or ""
        if e.get("etat_administratif") != "A" or not siret or (deps and (e.get("departement") or cp[:2]) not in deps):
            continue
        if not correspond_naf(e.get("activite_principale") or res.get("activite_principale") or "", r.liste_naf()):
            continue
        ex.examines += 1
        enseigne = e.get("nom_commercial") or next(iter(e.get("liste_enseignes") or []), "")
        court = _titre(re.sub(r"\s*\(.*?\)", "", groupe).strip()) if groupe.isupper() else groupe
        nom = _titre(enseigne) if enseigne else (groupe if (res.get("nombre_etablissements_ouverts") or 1) == 1
                                                 else f"{court} – {_titre(e.get('libelle_commune') or '')}")
        if Compte.objects.filter(siret=siret).exists() or _existe("", nom) or _meme_etablissement(nom, cp):
            ex.ignores += 1
            continue
        tranche = e.get("tranche_effectif_salarie")
        local = {**res, "nom_complet": nom, "siege": {**e, "departement": e.get("departement") or cp[:2]},
                 "tranche_effectif_salarie": tranche if regles.TRANCHES.get(tranche or "") else None}
        c = _creer_depuis_sirene(local, r, ex)
        if c:
            c.adresse = _titre(e.get("adresse") or "")[:255]
            c.effectif_connu = bool(regles.TRANCHES.get(tranche or ""))
            c.save(update_fields=["adresse", "effectif_connu"])
            if nom != groupe:
                Activite.objects.create(compte=c, type="systeme", texte=f"Établissement de {groupe} (SIREN {res.get('siren', '')}).")


# ------------------------------------------------------------------ sources


def chercher_sirene(r: RechercheAuto, ex: ExecutionRecherche) -> None:
    naf = r.liste_naf()
    exacts = [n for n in naf if re.fullmatch(r"\d{2}\.\d{2}[A-Z]", n)]
    divisions = [n for n in naf if n not in exacts]
    params = {"per_page": 25, "tranche_effectif_salarie": ",".join(tranches_depuis(r.effectif_min, r.effectif_max)), "etat_administratif": "A"}
    if exacts and not divisions:
        params["activite_principale"] = ",".join(exacts)
    elif divisions:
        sections = sorted({s for s in (section_de(d) for d in divisions) if s})
        if sections:
            params["section_activite_principale"] = ",".join(sections)
    if r.liste_departements():
        params["departement"] = ",".join(r.liste_departements())
    page = r.page_suivante
    for _ in range(PAGES_PAR_NUIT):
        data = get_json(URL_SIRENE, params={**params, "page": page})
        time.sleep(PAUSE)
        resultats = data.get("results", [])
        for res in resultats:
            if r.par_etablissement:
                _etablissements_locaux(res, r, ex)
                if ex.crees >= r.max_par_nuit:
                    break
                continue
            ex.examines += 1
            if not _filtre_entreprise(res, r) or _existe(res.get("siren", ""), res.get("nom_complet", "")):
                ex.ignores += 1
                continue
            _creer_depuis_sirene(res, r, ex)
            if ex.crees >= r.max_par_nuit:
                break
        total_pages = data.get("total_pages") or 1
        fin = page >= total_pages
        page = 1 if fin else page + 1
        if ex.crees >= r.max_par_nuit or not resultats or fin:
            break
    r.page_suivante = page


def chercher_bodacc(r: RechercheAuto, ex: ExecutionRecherche, depuis: date | None = None) -> None:
    depuis = depuis or (timezone.localdate() - timedelta(days=7))
    where = [f'familleavis="creation"', f'dateparution>="{depuis.isoformat()}"']
    if r.liste_departements():
        where.append("(" + " or ".join(f'numerodepartement="{d}"' for d in r.liste_departements()) + ")")
    offset, vus = 0, set()
    while offset < 1000 and ex.crees < r.max_par_nuit:
        data = get_json(URL_BODACC, params={"where": " and ".join(where), "order_by": "dateparution desc", "limit": 100, "offset": offset})
        lignes = data.get("results", [])
        if not lignes:
            break
        for a in lignes:
            sirens = a.get("registre") or []
            sirens = sirens if isinstance(sirens, list) else [sirens]
            siren = next((re.sub(r"\D", "", s)[:9] for s in sirens if len(re.sub(r"\D", "", s)) >= 9), "")
            if not siren or siren in vus:
                continue
            vus.add(siren)
            ex.examines += 1
            texte = f"Création d'établissement publiée au BODACC ({a.get('ville') or a.get('numerodepartement') or ''})".replace(" ()", "")
            d = a.get("dateparution")
            signal = ("site", texte, "BODACC", a.get("url_complete") or "", date.fromisoformat(d[:10]) if d else None)
            existant = Compte.objects.filter(siren=siren).first()
            if existant:
                if not existant.signaux.filter(type="site", source="BODACC", date_signal=signal[4] or timezone.localdate()).exists():
                    Signal.objects.create(compte=existant, type="site", texte=texte, source="BODACC", url=signal[3], date_signal=signal[4] or timezone.localdate())
                    recalculer(existant)
                    ex.signaux += 1
                continue
            res = _sirene_par_siren(siren)
            if not res or not _filtre_entreprise(res, r):
                ex.ignores += 1
                continue
            _creer_depuis_sirene(res, r, ex, signal)
            if ex.crees >= r.max_par_nuit:
                break
        offset += 100


def _champ(x: dict, *noms):
    for n in noms:
        v = x.get(n)
        if v:
            return v
    return ""


def chercher_georisques(r: RechercheAuto, ex: ExecutionRecherche) -> None:
    deps = r.liste_departements() or [f"{i:02d}" for i in range(1, 96) if i != 20] + ["2A", "2B"]
    # parcourt les départements nuit après nuit (page_suivante = rang du département)
    debut = (r.page_suivante - 1) % len(deps)
    for k in range(len(deps)):
        dep = deps[(debut + k) % len(deps)]
        data = get_json(URL_GEORISQUES, params={"departement": dep, "page": 1, "page_size": 100})
        time.sleep(PAUSE)
        for x in data.get("data", data.get("results", [])) if isinstance(data, dict) else []:
            ex.examines += 1
            siret = re.sub(r"\D", "", str(_champ(x, "siret", "numeroSiret", "siretEtablissement")))
            siren = siret[:9]
            regime = str(_champ(x, "regime", "regimeVigueur", "libelleRegime"))
            seveso = str(_champ(x, "statutSeveso", "seveso"))
            existant = Compte.objects.filter(siren=siren).first() if siren else None
            if existant:
                if not existant.icpe:
                    existant.icpe = True
                    existant.save(update_fields=["icpe"])
                    recalculer(existant)
                    ex.signaux += 1
                continue
            if not siren or not correspond_naf(str(_champ(x, "codeNaf", "naf", "activitePrincipale")).replace(" ", ""), r.liste_naf()):
                ex.ignores += 1
                continue
            res = _sirene_par_siren(siren)
            if not res or not _filtre_entreprise(res, r):
                ex.ignores += 1
                continue
            c = _creer_depuis_sirene(res, r, ex)
            if c:
                c.icpe = True
                c.notes = f"Site ICPE ({regime or 'régime ?'}{', Seveso ' + seveso if seveso and seveso.lower() not in ('non seveso', 'ns') else ''}) : {_champ(x, 'raisonSociale', 'nom')} – {_champ(x, 'commune', 'adresse3', 'libelleCommune')}"
                c.save(update_fields=["icpe", "notes"])
                recalculer(c)
            if ex.crees >= r.max_par_nuit:
                r.page_suivante = (debut + k) % len(deps) + 1
                return
    r.page_suivante = 1


INTERIM = re.compile(r"\b(adecco|manpower|randstad|synergie|crit|start people|proman|samsic emploi|partnaire|interim|int[ée]rim|supplay|gojob|staffmatch|temporis|actual)\b", re.I)


def _entreprise_offre(o: dict) -> tuple[str, str, str]:
    e = o.get("entreprise") or {}
    lieu = o.get("lieuTravail") or {}
    cp = (lieu.get("codePostal") or "").strip()
    dep = cp[:2] if cp else (lieu.get("libelle") or "")[:2]
    return (e.get("nom") or "").strip(), cp, dep if dep.isdigit() or dep in ("2A", "2B") else ""


def _sirene_par_nom(nom: str, cp: str, dep: str) -> dict | None:
    from .sirene import chercher
    temp = Compte(nom=nom, code_postal=cp, departement=dep)
    res, confiance = chercher(temp)
    time.sleep(PAUSE)
    return res if res and confiance >= 80 else None


def chercher_francetravail(r: RechercheAuto, ex: ExecutionRecherche, jours: int = 7) -> None:
    """Deux usages : avec des mots-clés (offres QSE / HSE → signal « recrutement QSE »),
    ou sans mot-clé, par secteur (beaucoup d'offres dans la même entreprise → signal « recrutement en nombre »)."""
    from . import francetravail as ft

    base = {"minCreationDate": ft.depuis(jours), "maxCreationDate": ft.maintenant()}
    requetes = []
    deps = r.liste_departements() or [""]
    if r.mots_cles.strip():
        for dep in deps:
            requetes.append({**base, "motsCles": ",".join(m.strip() for m in r.mots_cles.replace("\n", ",").split(",") if m.strip())[:255],
                             **({"departement": dep} if dep else {})})
    else:
        divisions = sorted({n.replace(".", "")[:2] for n in r.liste_naf() if n[:2].isdigit()})
        for div in divisions or [""]:
            for dep in deps:
                requetes.append({**base, **({"secteurActivite": div} if div else {}), **({"departement": dep} if dep else {})})
    par_entreprise: dict[str, list[dict]] = {}
    vues: set[str] = set()
    for q in requetes:
        for o in ft.offres(q):
            if o.get("id") in vues:  # la même offre peut revenir dans plusieurs requêtes
                continue
            vues.add(o.get("id"))
            nom, cp, dep = _entreprise_offre(o)
            if not nom or INTERIM.search(nom) or (o.get("codeNAF") or "").startswith("78"):
                continue
            par_entreprise.setdefault(normaliser(nom), []).append(o)
    seuil = 1 if r.mots_cles.strip() else max(2, r.seuil_offres)
    for liste in sorted(par_entreprise.values(), key=len, reverse=True):
        if ex.crees >= r.max_par_nuit:
            break
        ex.examines += 1
        if len(liste) < seuil:
            ex.ignores += 1
            continue
        o = liste[0]
        nom, cp, dep = _entreprise_offre(o)
        if r.mots_cles.strip():
            type_, texte = "qse", f"Offre d'emploi « {o.get('intitule', '')[:120]} » ({(o.get('lieuTravail') or {}).get('libelle', '')})"
        else:
            type_, texte = "recrut", f"{len(liste)} offres d'emploi publiées en {jours} jours (dont « {o.get('intitule', '')[:80]} »)"
        url = (o.get("origineOffre") or {}).get("urlOrigine") or (f"https://candidat.francetravail.fr/offres/recherche/detail/{o['id']}" if o.get("id") else "")
        d = (o.get("dateCreation") or "")[:10]
        signal = (type_, texte, "France Travail", url, date.fromisoformat(d) if d else None)
        existant = _existe("", nom)
        if existant:
            if not existant.signaux.filter(type=type_, source="France Travail", date_signal=signal[4] or timezone.localdate()).exists():
                Signal.objects.create(compte=existant, type=type_, texte=texte[:300], source="France Travail", url=url, date_signal=signal[4] or timezone.localdate())
                recalculer(existant)
                ex.signaux += 1
            continue
        res = _sirene_par_nom(nom, cp, dep)
        if not res:
            ex.ignores += 1
            continue
        existant = Compte.objects.filter(siren=res.get("siren", "")).first()
        if existant:
            Signal.objects.create(compte=existant, type=type_, texte=texte[:300], source="France Travail", url=url, date_signal=signal[4] or timezone.localdate())
            recalculer(existant)
            ex.signaux += 1
            continue
        if not _filtre_entreprise(res, r):
            ex.ignores += 1
            continue
        _creer_depuis_sirene(res, r, ex, signal)


DEPARTEMENTS = [f"{i:02d}" for i in range(1, 96) if i != 20] + ["2A", "2B", "971", "972", "973", "974", "976"]
URL_GEO = "https://geo.api.gouv.fr/communes"
DISTANCE_LBB = 50  # km autour de la commune la plus peuplée du département
_centres: dict[str, dict] = {}


def centre_departement(dep: str) -> dict | None:
    """Commune la plus peuplée du département (code INSEE et coordonnées), pour centrer la recherche La Bonne Boîte."""
    if dep not in _centres:
        communes = get_json(URL_GEO, params={"codeDepartement": dep, "fields": "code,nom,centre,population", "format": "json"}) or []
        time.sleep(PAUSE)
        c = max((x for x in communes if x.get("centre")), key=lambda x: x.get("population") or 0, default=None)
        if not c:
            return None
        lon, lat = c["centre"]["coordinates"]
        _centres[dep] = {"citycode": c["code"], "nom": c.get("nom", ""), "latitude": lat, "longitude": lon}
    return _centres[dep]


ROME = re.compile(r"\b[A-N]\d{4}\b")


def _naf_pointe(naf: str) -> str:
    n = (naf or "").replace(".", "").upper()
    return f"{n[:2]}.{n[2:]}" if len(n) == 5 else n


def chercher_labonneboite(r: RechercheAuto, ex: ExecutionRecherche) -> None:
    """Entreprises qui devraient recruter dans les 6 mois sur des métiers exposés (manutention, production, soins…) :
    signal « recrutements à venir ». Parcours des départements par lots, d'une nuit à l'autre."""
    from . import francetravail as ft

    romes = ROME.findall(r.mots_cles.upper())
    if not romes:
        raise ValueError("Indiquez au moins un code métier ROME dans « Mots-clés » (ex. N1103 pour le magasinage).")
    deps = r.liste_departements() or DEPARTEMENTS
    debut = (r.page_suivante - 1) % len(deps)
    lot = [deps[(debut + i) % len(deps)] for i in range(min(PAGES_PAR_NUIT, len(deps)))]
    r.page_suivante = (debut + len(lot)) % len(deps) + 1
    vus: dict[str, dict] = {}
    for dep in lot:
        centre = centre_departement(dep)
        if not centre:
            continue
        for rome in romes:
            for e in ft.labonneboite({"rome": rome, "citycode": centre["citycode"], "latitude": centre["latitude"],
                                      "longitude": centre["longitude"], "distance": DISTANCE_LBB}):
                siret = str(e.get("siret") or "")
                if len(siret) == 14 and (siret not in vus or (e.get("hiring_potential") or 0) > (vus[siret].get("hiring_potential") or 0)):
                    vus[siret] = e
            time.sleep(PAUSE)
    for e in sorted(vus.values(), key=lambda x: x.get("hiring_potential") or 0, reverse=True):
        if ex.crees >= r.max_par_nuit:
            break
        ex.examines += 1
        mini, maxi = e.get("headcount_min") or 0, e.get("headcount_max") or 0
        if (maxi and maxi < r.effectif_min) or (r.effectif_max and mini > r.effectif_max) \
                or not correspond_naf(_naf_pointe(e.get("naf", "")), r.liste_naf()) or (e.get("naf") or "").startswith("78"):
            ex.ignores += 1
            continue
        siren = e["siret"][:9]
        texte = (f"{'Très fort' if e.get('is_high_potential') else 'Fort'} potentiel d'embauche dans les 6 mois "
                 f"(métier {e.get('rome', '')}, établissement de {e.get('city', '?')})")
        signal = ("recrut", texte, "La Bonne Boîte", "https://labonneboite.francetravail.fr/", None)
        existant = _existe(siren, e.get("company_name", ""))
        if existant:
            depuis = timezone.localdate() - timedelta(days=60)
            if not existant.signaux.filter(source="La Bonne Boîte", date_signal__gte=depuis).exists():
                Signal.objects.create(compte=existant, type="recrut", texte=texte[:300], source="La Bonne Boîte", url=signal[3])
                recalculer(existant)
                ex.signaux += 1
            continue
        res = _sirene_par_siren(siren)
        if not res or not _filtre_entreprise(res, r):
            ex.ignores += 1
            continue
        _creer_depuis_sirene(res, r, ex, signal)


# ------------------------------------------------------------------ FINESS (sanitaire et médico-social)


def fichier_finess(client=None):
    """Copie locale du fichier FINESS, téléchargée au plus une fois par mois (environ 140 Mo)."""
    from pathlib import Path

    import httpx
    from django.conf import settings
    chemin = Path(settings.BASE_DIR) / "cache" / "finess-etablissements.csv"
    if chemin.exists() and (time.time() - chemin.stat().st_mtime) < FINESS_MAX_JOURS * 86400:
        return chemin
    chemin.parent.mkdir(exist_ok=True)
    tmp = chemin.with_suffix(".part")
    client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0), follow_redirects=True)
    with client.stream("GET", URL_FINESS) as rep:
        rep.raise_for_status()
        with open(tmp, "wb") as f:
            for bloc in rep.iter_bytes(1 << 20):
                f.write(bloc)
    tmp.replace(chemin)
    return chemin


def lignes_finess(chemin, departements: list[str], categories: list[str]):
    import csv
    with open(chemin, encoding="utf-8-sig", newline="") as f:
        for x in csv.DictReader(f, delimiter=";"):
            if x.get("etat") == "A" and x.get("categorie") in categories and (x.get("departement") or "") in departements:
                yield x


def _date_iso(v: str) -> date | None:
    try:
        return date.fromisoformat((v or "")[:10])
    except ValueError:
        return None


def chercher_finess(r: RechercheAuto, ex: ExecutionRecherche, chemin=None) -> None:
    from .coordonnees import format_tel
    from .rgpd import est_oppose
    from .sirene import _titre
    from ..models import Contact
    deps = r.liste_departements()
    if not deps:
        raise ValueError("Indiquez les départements à couvrir : le fichier FINESS compte plus de 100 000 établissements.")
    categories = re.findall(r"\b\d{3}\b", r.mots_cles or "") or list(CATEGORIES_FINESS)
    chemin = chemin or fichier_finess()
    for x in lignes_finess(chemin, deps, categories):
        ex.examines += 1
        siret = re.sub(r"\D", "", x.get("siret") or "")
        siret = siret if len(siret) == 14 else ""
        nom = _titre(x.get("nom_long") or x.get("nom_court") or "")
        if not nom or (siret and Compte.objects.filter(siret=siret).exists()) or _existe("", nom):
            ex.ignores += 1
            continue
        libelle, erp = CATEGORIES_FINESS.get(x["categorie"], (x.get("categorie_libelle", ""), True))
        try:
            lat, lon = float(x.get("latitude") or ""), float(x.get("longitude") or "")
        except ValueError:
            lat = lon = None
        c = Compte(nom=nom[:255], siret=siret, siren=siret[:9], adresse=_titre(x.get("adresse_ligne_4") or "")[:255],
                   code_postal=(x.get("code_postal") or "")[:5], ville=_titre(x.get("commune_acheminement") or ""),
                   departement=x.get("departement") or "", latitude=lat, longitude=lon, naf=(x.get("ej_code_ape") or "")[:6],
                   segment=r.segment or "sante", erp=erp, statut="À qualifier", source=f"Recherche auto : {r.nom}")
        c.save()
        tel, mail = format_tel(x.get("telephone") or ""), (x.get("courriel") or "").strip().lower()
        if mail and est_oppose(mail):
            mail = ""
        if tel or mail:
            Contact.objects.create(compte=c, nom="Standard", fonction="Accueil", role="standard", telephone=tel,
                                   email=mail, statut_email="probable" if mail else "absent")
        ouverture = _date_iso(x.get("date_ouverture"))
        if ouverture and ouverture >= timezone.localdate() - timedelta(days=365):
            Signal.objects.create(compte=c, type="site", texte=f"{libelle} ouvert le {ouverture:%d/%m/%Y} (FINESS)", source="FINESS",
                                  date_signal=ouverture)
            ex.signaux += 1
        recalculer(c)
        if not _garder(c, r):
            c.delete()
            ex.ignores += 1
            continue
        gestionnaire = _titre(x.get("ej_denomination") or "")
        Activite.objects.create(compte=c, type="systeme", texte=f"Trouvé dans FINESS : {x.get('categorie_libelle') or libelle}"
                                + (f", géré par {gestionnaire}" if gestionnaire else "") + f" (n° FINESS {x.get('finess_et')}).")
        ex.crees += 1
        ex.comptes.add(c)
        if ex.crees >= r.max_par_nuit:
            break


# ------------------------------------------------------------------ jumeaux de vos clients


def profil_clients() -> dict:
    """Activités (NAF) et départements de vos clients actuels."""
    from collections import Counter

    from django.db.models import Q
    clients = Compte.objects.filter(Q(est_client=True) | Q(statut="Client")).exclude(naf="")
    nafs = Counter(c.naf for c in clients)
    return {"nafs": [n for n, _ in nafs.most_common(12)], "departements": sorted({c.departement for c in clients if c.departement}),
            "par_naf": {n: [c.nom for c in clients if c.naf == n][:3] for n in nafs}}


def chercher_jumeaux(r: RechercheAuto, ex: ExecutionRecherche) -> None:
    prof = profil_clients()
    if not prof["nafs"]:
        raise ValueError("Aucun client avec un code d'activité (NAF) : rapprochez vos fiches clients de l'annuaire, puis relancez.")
    if not r.codes_naf.strip():  # en mémoire seulement : la recherche suit vos clients au fil du temps
        r.codes_naf = "\n".join(prof["nafs"])
    if not r.departements.strip():
        r.departements = ",".join(prof["departements"])
    chercher_sirene(r, ex)
    for c in ex.comptes.all():
        modeles = prof["par_naf"].get(c.naf)
        if modeles:
            Activite.objects.create(compte=c, type="systeme", texte=f"Même activité que vos clients : {', '.join(modeles)}.")


def fichier_atout_france(client=None):
    """Copie locale de la liste Atout France (environ 4 Mo), rafraîchie une fois par semaine."""
    from pathlib import Path

    import httpx
    from django.conf import settings
    chemin = Path(settings.BASE_DIR) / "cache" / "atout-france-hebergements.csv"
    if chemin.exists() and (time.time() - chemin.stat().st_mtime) < 7 * 86400:
        return chemin
    chemin.parent.mkdir(exist_ok=True)
    tmp = chemin.with_suffix(".part")
    client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0), follow_redirects=True)
    rep = client.get(URL_ATOUT_FRANCE)
    rep.raise_for_status()
    tmp.write_bytes(rep.content)
    tmp.replace(chemin)
    return chemin


def _entier(v) -> int:
    try:
        return int(str(v).replace(" ", ""))
    except ValueError:
        return 0


def chercher_atout_france(r: RechercheAuto, ex: ExecutionRecherche, chemin=None) -> None:
    """Campings, villages vacances et hôtels classés des départements visés, avec leur site web : l'e-mail et le téléphone
    sont ensuite lus sur le site. Une fiche déjà connue (trouvée par l'annuaire) est complétée avec son site."""
    import csv

    from . import enrichissement
    from .sirene import _titre
    deps = r.liste_departements()
    if not deps:
        raise ValueError("Indiquez les départements visés : la liste couvre toute la France.")
    typologies = {t for n in (r.liste_naf() or list(TYPOLOGIES_ATOUT)) for t in TYPOLOGIES_ATOUT.get(n, [])}
    if not typologies:
        raise ValueError("Choisissez campings, villages vacances ou hôtels : cette source ne couvre que les hébergements touristiques.")
    chemin = chemin or fichier_atout_france()
    with open(chemin, encoding="utf-8-sig", newline="") as f:
        lignes = [x for x in csv.DictReader(f, delimiter=";")
                  if x.get("TYPOLOGIE ÉTABLISSEMENT") in typologies and (x.get("CODE POSTAL") or "")[:2] in deps
                  and x.get("CLASSEMENT") != "Aire naturelle"]
    lignes.sort(key=lambda x: -_entier(x.get("CAPACITÉ D'ACCUEIL (PERSONNES)")))  # les plus grands d'abord
    a_chercher = []
    for x in lignes:
        if ex.crees >= r.max_par_nuit:
            break
        ex.examines += 1
        nom = _titre(" ".join((x.get("NOM COMMERCIAL") or "").split()))[:255]
        cp, ville = (x.get("CODE POSTAL") or "")[:5], _titre(x.get("COMMUNE") or "")
        site = (x.get("SITE INTERNET") or "").strip()
        if site and site != "-" and not site.startswith("http"):
            site = "https://" + site
        site = site if site.startswith("http") and len(site) <= 200 else ""
        capacite, emplacements = _entier(x.get("CAPACITÉ D'ACCUEIL (PERSONNES)")), _entier(x.get("NOMBRE D'EMPLACEMENTS"))
        classement = x.get("CLASSEMENT") if x.get("CLASSEMENT") not in ("", "-", None) else ""
        detail = ", ".join(p for p in [classement, f"{capacite} personnes" if capacite else "",
                                        f"{emplacements} emplacements" if emplacements else ""] if p)
        existant = _existe("", nom)
        if existant and existant.code_postal and existant.code_postal[:2] != cp[:2]:
            existant = None
        existant = existant or _meme_etablissement(nom, cp)
        if existant:
            if site and not existant.site_web:
                existant.site_web = site
                existant.coordonnees_le = None  # le site connu permet une nouvelle recherche de coordonnées
                existant.save(update_fields=["site_web", "coordonnees_le"])
                Activite.objects.create(compte=existant, type="systeme", texte=f"Site web trouvé dans la liste Atout France : {site} ({detail}).")
                a_chercher.append(existant.pk)
                ex.signaux += 1
                ex.comptes.add(existant)
            else:
                ex.ignores += 1
            continue
        typo = x.get("TYPOLOGIE ÉTABLISSEMENT") or ""
        c = Compte.objects.create(nom=nom or "?", adresse=_titre(x.get("ADRESSE") or "")[:255], code_postal=cp, ville=ville,
                                  naf=NAF_ATOUT.get(typo, ""), segment=r.segment or "hotellerie", site_web=site, effectif_connu=False,
                                  statut="À qualifier", source=f"Recherche auto : {r.nom}")
        recalculer(c)
        if not _garder(c, r):
            c.delete()
            ex.ignores += 1
            continue
        Activite.objects.create(compte=c, type="systeme", texte="Trouvé dans la liste des hébergements classés (Atout France) : "
                                                               f"{typo.lower()}{', ' + detail if detail else ''}.")
        ex.crees += 1
        ex.comptes.add(c)
        if site:
            a_chercher.append(c.pk)
    if a_chercher and enrichissement.demander(a_chercher):
        enrichissement.lancer()


SOURCES = {"sirene": chercher_sirene, "bodacc": chercher_bodacc, "georisques": chercher_georisques, "francetravail": chercher_francetravail,
           "labonneboite": chercher_labonneboite, "finess": chercher_finess, "jumeaux": chercher_jumeaux,
           "atoutfrance": chercher_atout_france}


def executer(r: RechercheAuto) -> ExecutionRecherche:
    ex = ExecutionRecherche.objects.create(recherche=r)
    try:
        SOURCES[r.source](r, ex)
    except Exception as e:  # une source en panne ne bloque pas les autres
        log.warning("Recherche « %s » : %s", r, e)
        ex.erreur = f"{e.__class__.__name__} : {e}"[:1000]
        if "invalid_scope" in str(e):  # l'application France Travail n'a pas accès à cette API : inutile de réessayer chaque nuit
            r.actif = False
            ex.erreur = (f"Recherche désactivée : votre application France Travail n'a pas accès à cette API. {ex.erreur}")[:1000]
    r.derniere_execution = timezone.now()
    r.save(update_fields=["page_suivante", "derniere_execution", "actif"])
    ex.save()
    return ex


def disponible(r: RechercheAuto) -> bool:
    if r.source in ("francetravail", "labonneboite"):
        from .francetravail import configure
        return configure()
    return True


def executer_tout(forcer: bool = False) -> list[ExecutionRecherche]:
    """Les recherches France Travail sont ignorées tant que les identifiants ne sont pas renseignés."""
    return [executer(r) for r in RechercheAuto.objects.filter(actif=True) if (forcer or r.active_ce_mois()) and disponible(r)]


def bilan_nuit(heures: int = 24) -> dict:
    qs = ExecutionRecherche.objects.filter(debut__gte=timezone.now() - timedelta(hours=heures))
    return {"crees": sum(e.crees for e in qs), "signaux": sum(e.signaux for e in qs), "examines": sum(e.examines for e in qs),
            "erreurs": [f"{e.recherche.nom} : {e.erreur}" for e in qs if e.erreur]}
