"""Reconquête : relancer les anciens clients et les devis sans suite, pour les transformer en devis puis en signatures.

Sécurité et RGPD :
- le classeur est lu en mémoire, jamais enregistré : seules les données utiles à la relance sont gardées ;
- chaque fiche concernée est marquée « Hors IA » : rien de ce fichier n'est envoyé à l'IA ;
- l'opposition est vérifiée à l'import et à l'envoi ; la mention d'information est ajoutée à chaque e-mail ;
- les données sans échange depuis plus de trois ans (repère CNIL pour la prospection) sont signalées, exclues des
  relances, et peuvent être supprimées en un clic.
"""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from prospection.models import Activite, Compte, Contact, Parametres, Tache
from prospection.services import activites, sequences
from prospection.services.imports import _sans_nom
from prospection.services.rgpd import est_oppose
from prospection.services.texte import normaliser

from .. import regles
from ..models import Reconquete
from . import affaires

SOURCE = "nos échanges commerciaux passés (formation ou devis FORMA'ST)"
AUTRES = "Bureaux, associations et autres"
TYPOLOGIES = [fam for fam, _ in activites.FAMILLES] + [AUTRES]
# Mots du nom, quand le code NAF n'est pas encore connu. L'ordre compte : « résidence » est médico-social avant tout.
MOTS = [
    ("Santé et médico-social", r"ehpad|ehpa\b|r[ée]sidence|foyer|clinique|h[ôo]pital|hospitalier|\bch\b|\bchu\b|ssiad|\bime\b|esat|"
                               r"\bmas\b|\bfam\b|apei|adapei|m[ée]dic|sant[ée]|pharmac|laborat|retraite|senior|handicap|soins|korian|"
                               r"domusvi|orpea|emeis|arpavie|mutualit|croix rouge"),
    ("Petite enfance et enseignement", r"cr[èe]che|enfance|[ée]cole|coll[èe]ge|lyc[ée]e|universit|ogec|\bcfa\b|scolaire|campus|institut|school|formation|academ"),
    ("Collectivités", r"mairie|commune|ville d|\bccas\b|communaut|agglo|d[ée]partement|r[ée]gion|sdis|syndicat|intercommunal|"
                      r"m[ée]tropole|habitat|logement|pr[ée]fecture"),
    ("Tourisme et loisirs", r"h[ôo]tel|ibis|novotel|mercure|campanile|camping|restaurant|vacances|g[îi]te|golf|piscine|loisir|mus[ée]e|parc |tourisme"),
    ("Industrie et logistique", r"transport|logisti|industri|usine|m[ée]tal|plast|m[ée]cani|chimi|\bbtp\b|b[âa]timent|construction|"
                                r"travaux|agro|aliment|[ée]nergie"),
    ("Commerce et services", r"magasin|super|hyper|carrefour|leclerc|intermarch|auchan|commerce|distribution|nettoyage|propret[ée]|"
                             r"s[ée]curit[ée]|banque|assurance|garage|auto"),
]
SEGMENT_DE = {"Santé et médico-social": "sante", "Collectivités": "collectivite", "Tourisme et loisirs": "hotellerie",
              "Industrie et logistique": "industrie", "Commerce et services": "commerce"}
DELAI_RGPD_ANS = 3


# ---------- Lecture du classeur ----------

def _cle(h) -> str:
    return re.sub(r"[^a-z0-9]+", " ", normaliser(str(h or ""))).strip()


def _date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    if m and 1 <= int(m[1]) <= 12:
        return date(int(m[2]), int(m[1]), 1)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}).*", s)
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def _montant(v) -> Decimal:
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(round(float(v), 2)))
    s = re.sub(r"[^\d,.-]", "", str(v or "")).replace(",", ".")
    try:
        return Decimal(s) if s else Decimal(0)
    except Exception:
        return Decimal(0)


def _feuilles(contenu: bytes) -> dict[str, list[dict]]:
    """{type: [ligne]} pour les feuilles reconnues à leurs en-têtes ; chaque ligne : {clé normalisée: valeur}."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
    res: dict[str, list[dict]] = {}
    for ws in wb.worksheets:
        rows = [r for r in ws.iter_rows(values_only=True) if any(c not in (None, "") for c in r)]
        if not rows:
            continue
        h = [_cle(x) for x in rows[0]]
        if "client" in h and "dernier achat" in h:
            t = "clients"
        elif "prospect" in h and "dernier devis" in h:
            t = "devis"
        elif "action proposee" in h:
            t = "verifier"
        else:
            continue
        res[t] = [{h[i]: v for i, v in enumerate(r) if i < len(h) and h[i]} for r in rows[1:]]
    return res


def _personnes(noms: str, emails: str) -> list[tuple[str, str]]:
    """[(nom complet, e-mail)] : noms et adresses appariés dans l'ordre quand leur nombre concorde."""
    adresses = re.findall(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", str(emails or "") + " " + str(noms or ""))
    adresses = list(dict.fromkeys(a.lower() for a in adresses))
    gens = [x.strip() for x in re.split(r"[;\n/]| et ", re.sub(r"[\w.+'-]+@[\w.-]+", "", str(noms or ""))) if len(x.strip()) > 2]
    if len(gens) == len(adresses):
        return list(zip(gens, adresses))
    return [(n, "") for n in gens] + [("", a) for a in adresses]


def _ajouter_contact(c: Compte, nom_complet: str, email: str, rapport: Counter) -> None:
    if email and est_oppose(email):
        rapport["opposes"] += 1
        return
    if not nom_complet:
        if email:  # adresse relevée dans vos propres échanges : gardée même sur un webmail
            _sans_nom(c, email, "", "", garder_perso=True)
        return
    nom_complet = re.sub(r"(?i)^(m\.?|mr\.?|mme\.?|mlle\.?|monsieur|madame)\s+", "", nom_complet).strip()
    prenom, _, nom = nom_complet.partition(" ")
    if not nom:
        prenom, nom = "", prenom
    existants = list(c.contacts.all())
    if any((email and k.email.lower() == email) or k.nom_complet.lower() == f"{prenom} {nom}".strip().lower() for k in existants):
        k = next((k for k in existants if k.nom_complet.lower() == f"{prenom} {nom}".strip().lower()), None)
        if k and email and not k.email:
            k.email, k.statut_email = email, "probable"
            k.save(update_fields=["email", "statut_email"])
        return
    Contact.objects.create(compte=c, prenom=prenom[:80], nom=nom[:120], role="decideur", email=email,
                           statut_email="probable" if email else "absent")
    rapport["contacts"] += 1


def _compte(nom: str, client: bool, rapport: Counter) -> Compte:
    c = affaires.trouver_compte(nom)
    if not c:
        nom_affiche = re.sub(r"(^|[\s\-'])(\w)", lambda m: m.group(1) + m.group(2).upper(), nom.lower()) if nom.isupper() else nom
        c = Compte.objects.create(nom=nom_affiche[:255], statut="À contacter", est_client=client, source=SOURCE, ia_exclue=True)
        rapport["crees"] += 1
        Activite.objects.create(compte=c, type="systeme", texte="Fiche créée par le fichier de reconquête.")
    else:
        rapport["completes"] += 1
        champs = []
        if not c.ia_exclue:
            c.ia_exclue = True
            champs.append("ia_exclue")
        if client and not c.est_client:
            c.est_client = True
            champs.append("est_client")
        if c.statut == "Client":  # pas d'achat récent : l'établissement redevient un prospect à reconquérir
            c.statut = "À contacter"
            champs.append("statut")
            Activite.objects.create(compte=c, type="statut", texte="Ancien client à reconquérir : repassé « À contacter ».")
        if champs:
            c.save(update_fields=champs)
    if c.segment == "autre":
        seg = SEGMENT_DE.get(typologie_nom(c.nom))
        if seg:
            c.segment = seg
            c.save(update_fields=["segment"])
    return c


def _ca(ligne: dict) -> tuple[Decimal, dict]:
    avant, par_annee = Decimal(0), {}
    for k, v in ligne.items():
        m = re.fullmatch(r"ca ht (\d{4})(?: (\d{4}))?", k)
        if not m:
            continue
        if m[2]:
            avant += _montant(v)
            par_annee[f"{m[1]}-{m[2]}"] = float(_montant(v))
        else:
            par_annee[m[1]] = float(_montant(v))
    return avant, par_annee


@transaction.atomic
def importer(contenu: bytes, utilisateur=None) -> dict:
    """Crée ou met à jour les fiches et les lignes de reconquête. L'état d'avancement déjà saisi est conservé."""
    f = _feuilles(contenu)
    if "clients" not in f and "devis" not in f:
        raise ValueError("Aucune feuille reconnue : il faut une feuille « Clients à relancer » (colonnes Client, Dernier achat…) "
                         "ou « Devis sans suite » (colonnes Prospect, Dernier devis…).")
    rapport, touches = Counter(), []
    for ligne in f.get("clients", []):
        nom = str(ligne.get("client") or "").strip()
        if not nom:
            continue
        c = _compte(nom, True, rapport)
        avant, par_annee = _ca(ligne)
        motif = "recyclage" if "recyclage" in _cle(ligne.get("priorite")) else "sans_achat"
        remarques = [str(ligne.get("remarque contact") or "").strip()]
        if ligne.get("chargee"):
            remarques.append(f"Chargée de clientèle : {ligne['chargee']}")
        r, cree = Reconquete.objects.get_or_create(compte=c, motif=motif)
        r.premier_achat, r.dernier_achat = _date(ligne.get("1er achat")), _date(ligne.get("dernier achat"))
        r.ca_avant, r.ca_par_annee = avant, par_annee
        r.formations = str(ligne.get("formations achetees derniere date") or "").strip()
        r.recyclage = str(ligne.get("prochain recyclage") or "").strip()[:80]
        r.echeance = _date(ligne.get("echeance"))
        r.dernier_echange = _date(ligne.get("dernier echange"))
        r.remarque = "\n".join(x for x in remarques if x)
        r.source = "Fichier de reconquête"
        r.save()
        rapport["clients"] += 1
        for n, e in _personnes(f"{ligne.get('contact trouve dans les mails') or ''} ; {ligne.get('contact s') or ''}", ligne.get("e mail")):
            _ajouter_contact(c, n, e, rapport)
        touches.append(c)
    for ligne in f.get("devis", []):
        nom = str(ligne.get("prospect") or "").strip()
        if not nom:
            continue
        c = _compte(nom, False, rapport)
        r, _ = Reconquete.objects.get_or_create(compte=c, motif="devis")
        r.nb_devis = int(_montant(ligne.get("devis")) or 1)
        r.dernier_devis = _date(ligne.get("dernier devis"))
        r.montant_devis = _montant(ligne.get("montant ht des devis"))
        r.formations_proposees = str(ligne.get("formations proposees") or "").strip()[:255]
        r.source = "Fichier de reconquête"
        r.save()
        rapport["devis"] += 1
        for n, e in _personnes(ligne.get("contact s"), ""):
            _ajouter_contact(c, n, e, rapport)
        touches.append(c)
    for ligne in f.get("verifier", []):
        c = affaires.trouver_compte(str(ligne.get("client nom du fichier") or "").strip())
        if not c:
            continue
        constat = " · ".join(str(ligne.get(k) or "").strip() for k in ligne if k.startswith("constat") and ligne.get(k))
        action = str(ligne.get("action proposee") or "").strip()
        for r in Reconquete.objects.filter(compte=c).exclude(motif="devis"):
            r.a_verifier = f"{constat}\n{action}".strip()
            if action.lower().startswith("retir") and r.etat == "a_relancer":
                r.etat = "retire"
                rapport["retires"] += 1
            else:
                rapport["a_verifier"] += 1
            r.save(update_fields=["a_verifier", "etat"])
    if Parametres.get().coordonnees_auto:  # NAF, téléphone et site : annuaire public des entreprises (nom seul)
        from prospection.services import enrichissement
        if enrichissement.demander([c for c in touches if not c.siren]):
            enrichissement.lancer()
    return dict(rapport)


# ---------- Lecture pour l'écran ----------

def famille_naf(naf: str) -> str:
    naf = (naf or "").upper()
    if not naf:
        return ""
    for fam, acts in activites.FAMILLES:
        for _, _, codes, _ in acts:
            if any(naf == n or (len(n) <= 2 and naf.startswith(n)) for n in codes):
                return fam
    return ""


def typologie_nom(nom: str) -> str:
    n = normaliser(nom)
    return next((fam for fam, motif in MOTS if re.search(motif, n)), AUTRES)


def typologie(r: Reconquete) -> str:
    return r.typologie or famille_naf(r.compte.naf) or typologie_nom(r.compte.nom)


def reference(r: Reconquete) -> date | None:
    """Dernier échange connu : achat, devis ou échange noté."""
    ds = [d for d in (r.dernier_achat, r.dernier_devis, r.dernier_echange) if d]
    return max(ds) if ds else None


def hors_delai(r: Reconquete, aujourd_hui: date) -> bool:
    ref = reference(r)
    return bool(ref and ref < aujourd_hui.replace(year=aujourd_hui.year - DELAI_RGPD_ANS))


def potentiel(r: Reconquete) -> Decimal:
    """Ce qu'on peut espérer signer : le CA annuel moyen du client, ou le montant moyen de ses devis."""
    if r.motif == "devis":
        return (r.montant_devis / max(1, r.nb_devis)).quantize(Decimal("1"))
    total = r.ca_avant + sum(Decimal(str(v)) for k, v in (r.ca_par_annee or {}).items() if "-" not in k)
    debut = r.premier_achat.year if r.premier_achat else (r.dernier_achat.year if r.dernier_achat else timezone.localdate().year)
    fin = r.dernier_achat.year if r.dernier_achat else debut
    return (total / max(1, min(5, fin - debut + 1))).quantize(Decimal("1"))


def sans_signature(r: Reconquete, annee: int) -> bool:
    """Rien signé cette année-là ni après (les devis sans suite n'ont, par définition, rien signé)."""
    if r.motif == "devis":
        return True
    return not any(v for k, v in (r.ca_par_annee or {}).items() if "-" not in k and int(k) >= annee)


def score(r: Reconquete, aujourd_hui: date, annee: int) -> int:
    s = {"recyclage": 30, "sans_achat": 18, "devis": 22}[r.motif]
    if r.motif != "devis" and sans_signature(r, annee):
        s += 25
    if r.echeance and r.echeance < aujourd_hui:
        s += min(12, (aujourd_hui - r.echeance).days // 60)
    if r.motif == "devis" and r.dernier_devis and r.dernier_devis.year >= annee - 1:
        s += 22  # devis récent resté sans réponse : le besoin existe encore
    p = float(potentiel(r))
    s += min(20, int(6 * math.log10(1 + p / 100))) if p > 0 else 0
    return min(100, s)


def premiere_formation(r: Reconquete) -> tuple[str, str]:
    """(« Incendie / évacuation », « 09/2022 ») : la formation la plus récente notée dans le fichier."""
    meilleure, quand = ("", ""), date.min
    for bout in re.split(r"\s*;\s*", r.formations or ""):
        m = re.search(r"^(.*?)\s*(\d{1,2})/(\d{4})\s*$", bout.strip())
        if m:
            d = date(int(m[3]), int(m[2]), 1) if 1 <= int(m[2]) <= 12 else date.min
            if d >= quand:
                meilleure, quand = (re.sub(r"\s+", " ", m[1]).strip(" :-"), f"{m[2].zfill(2)}/{m[3]}"), d
    return meilleure


def lignes(aujourd_hui: date | None = None, annee: int | None = None) -> list[dict]:
    aujourd_hui = aujourd_hui or timezone.localdate()
    annee = annee or regles.ANNEE_SANS_SIGNATURE
    res = []
    qs = Reconquete.objects.select_related("compte", "affaire").prefetch_related("compte__contacts")
    for r in qs:
        c = r.compte
        contacts = [k for k in c.contacts.all() if not k.oppose]
        avec_email = next((k for k in contacts if k.email and k.role != "standard"), None) or next((k for k in contacts if k.email), None)
        hd = hors_delai(r, aujourd_hui)
        sc = 0 if hd or r.etat in ("retire", "signe", "perdu") else score(r, aujourd_hui, annee)
        ss = sans_signature(r, annee)
        actif = r.etat not in ("retire", "signe", "perdu") and not hd
        # Priorité janvier : anciens clients sans signature depuis l'année de référence, et devis récents restés sans réponse
        prio = actif and r.etat in ("a_relancer", "contacte") and (
            (r.motif != "devis" and ss) or (r.motif == "devis" and bool(r.dernier_devis) and r.dernier_devis.year >= annee - 1))
        res.append({
            "r": r, "c": c, "typo": typologie(r), "potentiel": potentiel(r), "score": sc, "hors_delai": hd, "prio": prio,
            "sans_signature": ss, "contact": avec_email or (contacts[0] if contacts else None),
            "email": bool(avec_email), "tel": bool(any(k.telephone for k in contacts)), "formation": premiere_formation(r),
            "retard": r.echeance is not None and r.echeance < aujourd_hui, "reference": reference(r),
            "actif": actif,
        })
    res.sort(key=lambda x: (not x["prio"], -x["score"], -float(x["potentiel"])))
    return res


def filtrer(ls: list[dict], typo: str = "", motif: str = "", etat: str = "", sans_sign: bool = False, tri: str = "") -> list[dict]:
    out = [x for x in ls if (not typo or x["typo"] == typo) and (not motif or x["r"].motif == motif)
           and (x["r"].etat == etat if etat else x["actif"]) and (not sans_sign or x["sans_signature"])]
    if tri == "potentiel":
        out.sort(key=lambda x: -float(x["potentiel"]))
    elif tri == "echeance":
        out.sort(key=lambda x: (x["r"].echeance or x["r"].dernier_devis or date.max))
    elif tri == "nom":
        out.sort(key=lambda x: x["c"].nom.lower())
    return out


def synthese(ls: list[dict], annee: int | None = None) -> dict:
    annee = annee or regles.ANNEE_SANS_SIGNATURE
    actifs = [x for x in ls if x["actif"]]
    prio = [x for x in actifs if x["prio"]]
    clients = [x for x in ls if x["r"].motif != "devis"]
    etats = Counter(x["r"].etat for x in ls)
    contactes = sum(etats[e] for e in ("contacte", "rdv", "devis", "signe", "plus_tard", "perdu"))
    signes = [x for x in ls if x["r"].etat == "signe"]
    return {
        "total": len(ls), "actifs": len(actifs), "prio": prio, "nb_prio": len(prio),
        "prio_email": sum(1 for x in prio if x["email"]), "annee": annee,
        "sans_signature": sum(1 for x in actifs if x["r"].motif != "devis" and x["sans_signature"]),
        "ca_historique": sum((x["r"].ca_avant + sum(Decimal(str(v)) for k, v in (x["r"].ca_par_annee or {}).items() if "-" not in k)
                              for x in clients), Decimal(0)),
        "potentiel": sum((x["potentiel"] for x in actifs), Decimal(0)),
        "potentiel_prio": sum((x["potentiel"] for x in prio), Decimal(0)),
        "recyclages": sum(1 for x in actifs if x["r"].motif == "recyclage"),
        "devis_nb": sum(1 for x in actifs if x["r"].motif == "devis"),
        "devis_montant": sum((x["r"].montant_devis for x in actifs if x["r"].motif == "devis"), Decimal(0)),
        "etats": etats, "contactes": contactes, "rdv": etats["rdv"] + etats["devis"] + etats["signe"], "devis_envoyes": etats["devis"] + etats["signe"],
        "signes": len(signes), "taux": round(100 * len(signes) / contactes) if contactes else 0,
        "ca_signe": sum((x["r"].affaire.montant for x in signes if x["r"].affaire), Decimal(0)),
        "hors_delai": [x for x in ls if x["hors_delai"] and x["r"].etat != "retire"],
        "a_verifier": [x for x in ls if x["r"].a_verifier and x["actif"]],
        "typologies": Counter(x["typo"] for x in actifs),
    }


# ---------- Actions ----------

def jours_ouvres(debut: date, n: int) -> list[date]:
    out, d = [], debut
    while len(out) < n:
        if d.weekday() < 5 and (d.month, d.day) not in ((1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)):
            out.append(d)
        d += timedelta(days=1)
    return out


def planifier(rs: list[Reconquete], par_jour: int, personnes: list, debut: date | None = None) -> int:
    """Un appel par fiche, réparti sur les jours ouvrés, en alternant entre les personnes choisies. Ignore les fiches
    qui ont déjà un appel de reconquête ouvert."""
    par_jour = max(1, min(40, par_jour))
    debut = debut or timezone.localdate() + timedelta(days=1)
    rs = [r for r in rs if not Tache.objects.filter(compte=r.compte, faite_le__isnull=True, origine="Reconquête").exists()]
    jours = jours_ouvres(debut, math.ceil(len(rs) / par_jour) if rs else 0)
    for i, r in enumerate(rs):
        quoi = {"recyclage": f"recyclage {r.recyclage or 'à prévoir'}", "sans_achat": "reprendre contact, besoins de l'année",
                "devis": f"devis sans suite ({r.formations_proposees or 'formation'})"}[r.motif]
        Tache.objects.create(compte=r.compte, contact=r.compte.contact_principal(), type="appel", echeance=jours[i // par_jour],
                             titre=f"Reconquête : {quoi}"[:255], origine="Reconquête",
                             assignee=personnes[i % len(personnes)] if personnes else None)
    return len(rs)


NOMS_SEQUENCES = {"recyclage": "Reconquête : renouvellement des formations", "sans_achat": "Reconquête : ancien client",
                  "devis": "Reconquête : devis sans suite"}
TONS = [("courtois", "Courtois"), ("cordial", "Cordial"), ("direct", "Direct et bref")]
FORMULES = {"courtois": "Je vous prie d'agréer l'expression de mes salutations distinguées.",
            "cordial": "Bien cordialement,", "direct": "Cordialement,"}
# Écrits du point de vue du client qui les reçoit : un remerciement sincère, une raison d'agir maintenant (le maintien des
# compétences), la facilité pour lui, une seule question. Aucune formation précise n'est citée pour les anciens clients :
# seuls des faits du profil FORMA'ST (formateurs expérimentés dont des sapeurs-pompiers, sessions sur site, dates adaptées).
TEXTES = {
    "recyclage": {
        "courtois": (
            "Renouvellement des formations de vos équipes", """
Vous avez fait confiance à FORMA'ST pour former vos équipes, et nous vous en remercions.

Les compétences en sécurité s'entretiennent dans le temps : certaines formations doivent être renouvelées pour rester valables, et les nouveaux arrivants doivent être formés à leur tour. Il est temps de penser au renouvellement et au maintien des compétences de vos équipes.

Nous pouvons organiser cette session dans vos locaux, aux dates qui conviennent à votre organisation, avec nos formateurs expérimentés, dont des sapeurs-pompiers.

Pourriez-vous m'indiquer la période qui vous conviendrait le mieux ? Je vous proposerai volontiers deux dates.""",
            "RE: Renouvellement des formations de vos équipes", """
Je me permets de revenir vers vous au sujet du renouvellement des formations de vos équipes.

Une demi-journée suffit souvent. Si le moment n'est pas opportun, je vous recontacterai volontiers à la date de votre choix."""),
        "cordial": (
            "Le renouvellement des formations de vos équipes", """
Merci encore pour la confiance que vous nous avez accordée en formant vos équipes avec FORMA'ST.

C'est le bon moment pour penser au renouvellement et au maintien de leurs compétences : certaines formations se renouvellent pour rester valables, et vos nouveaux arrivants pourront être formés le même jour.

Nous venons dans vos locaux, aux dates qui vous arrangent, avec nos formateurs expérimentés, dont des sapeurs-pompiers.

Souhaitez-vous que je vous propose deux dates ?""",
            "RE: Le renouvellement des formations de vos équipes", """
Je reviens vers vous au sujet du renouvellement des formations de vos équipes. Quelle période vous arrangerait ?

Si ce n'est pas le moment, dites-le-moi simplement : je vous recontacterai plus tard."""),
        "direct": (
            "Renouveler les formations de vos équipes", """
Vous avez formé vos équipes avec FORMA'ST : merci pour votre confiance.

Il est temps de renouveler et de maintenir leurs compétences. Session dans vos locaux, à vos dates, avec nos formateurs expérimentés, dont des sapeurs-pompiers.

Je vous propose deux dates ?""",
            "RE: Renouveler les formations de vos équipes", """
Un mot de votre part et je vous envoie deux dates. Une demi-journée suffit souvent."""),
    },
    "sans_achat": {
        "courtois": (
            "Le maintien des compétences de vos équipes", """
Vous avez fait confiance à FORMA'ST pour une formation de vos équipes, et nous vous en remercions.

Depuis, vos équipes ont sans doute évolué : nouveaux arrivants, formations à renouveler, exercices à prévoir. Il est temps de penser au renouvellement et au maintien de leurs compétences.

Je vous propose un court échange d'un quart d'heure pour faire le point avec vous et établir un calendrier adapté à votre organisation.

Quel moment vous conviendrait ?""",
            "RE: Le maintien des compétences de vos équipes", """
Je me permets de revenir vers vous. Souhaitez-vous que je vous adresse une proposition de dates pour les mois à venir ?"""),
        "cordial": (
            "Où en sont les formations sécurité de vos équipes ?", """
Vous avez déjà formé vos équipes avec FORMA'ST, et nous vous en remercions.

Les équipes changent, les compétences s'entretiennent : c'est le bon moment pour penser au renouvellement et au maintien de leurs compétences.

Nous pouvons en parler un quart d'heure et vous proposer un calendrier simple, dans vos locaux, avec nos formateurs expérimentés, dont des sapeurs-pompiers.

Quel moment vous arrangerait ?""",
            "RE: Où en sont les formations sécurité de vos équipes ?", """
Je reviens vers vous : voulez-vous que je vous envoie quelques dates pour les mois à venir ?"""),
        "direct": (
            "Les formations sécurité de vos équipes", """
Merci d'avoir formé vos équipes avec FORMA'ST.

Il est temps de penser au renouvellement et au maintien de leurs compétences : nouveaux arrivants, formations à renouveler.

Un quart d'heure suffit pour faire le point. Quel moment vous convient ?""",
            "RE: Les formations sécurité de vos équipes", """
Je vous envoie quelques dates pour les mois à venir ?"""),
    },
    "devis": {
        "courtois": (
            "Votre projet de formation", """
{rappel_devis}Nous vous remercions de l'intérêt que vous avez porté à nos formations.

Votre projet est-il toujours d'actualité ? Je peux actualiser notre proposition et vous soumettre de nouvelles dates, dans vos locaux, avec nos formateurs expérimentés, dont des sapeurs-pompiers.""",
            "RE: Votre projet de formation", """
Je me permets de revenir vers vous au sujet de votre projet de formation. Une simple réponse, même pour un report, me permettra de vous recontacter au bon moment."""),
        "cordial": (
            "Votre projet de formation", """
{rappel_devis}Merci encore pour l'intérêt que vous avez porté à nos formations.

Votre projet est-il toujours d'actualité ? Je peux mettre la proposition à jour et vous donner de nouvelles dates.""",
            "RE: Votre projet de formation", """
Je reviens vers vous au sujet de votre projet de formation. Un simple « oui » ou « pas maintenant » m'aide à vous répondre au bon moment."""),
        "direct": (
            "Votre projet de formation", """
{rappel_devis}Votre besoin est-il toujours là ? Je peux mettre la proposition à jour et vous donner des dates.""",
            "RE: Votre projet de formation", """
Toujours d'actualité, ou à reporter ? Un mot suffit."""),
    },
}
APPELS = {"recyclage": (3, "Appeler : renouvellement, nombre de personnes, nouveaux arrivants, dates"),
          "sans_achat": (4, "Appeler : évolution des équipes, renouvellements à prévoir, calendrier"),
          "devis": (3, "Appeler : besoin toujours là ? qui décide ? quelles dates ?")}


def _e(corps: str, ton: str) -> str:
    return "{salutation}\n\n" + corps.strip() + f"\n\n{FORMULES[ton]}\n" + "{signature}"


def etapes_sequence(motif: str, ton: str = "courtois") -> list[tuple]:
    ton = ton if ton in FORMULES else "courtois"
    from prospection.formulations import ajouter_rappel
    o1, c1, o2, c2 = TEXTES[motif][ton]
    delai, appel = APPELS[motif]
    return [("email", 0, o1, ajouter_rappel(_e(c1, ton), ton), ""), ("appel", delai, "", "", appel), ("email", 5 if motif == "recyclage" else 6, o2, _e(c2, ton), "")]


def nom_sequence(motif: str, ton: str = "courtois") -> str:
    return f"{NOMS_SEQUENCES[motif]} ({dict(TONS).get(ton, 'Courtois').lower()})"


def sequence_pour(motif: str, ton: str = "courtois"):
    """La séquence du motif dans ce ton : créée une fois, puis librement modifiable dans Séquences."""
    from prospection.models import EtapeSequence, Sequence
    ton = ton if ton in FORMULES else "courtois"
    s = Sequence.objects.filter(nom=nom_sequence(motif, ton)).first()
    if s:
        return s
    s = Sequence.objects.create(nom=nom_sequence(motif, ton), description=f"Reconquête, ton {dict(TONS)[ton].lower()} : e-mail, appel, relance.",
                                mode_validation="brouillon")
    for i, (type_, delai, objet, corps, intitule) in enumerate(etapes_sequence(motif, ton), start=1):
        EtapeSequence.objects.create(sequence=s, ordre=i, type=type_, delai_jours=delai, canal_redaction="email",
                                     objet=objet, corps=corps, intitule=intitule)
    return s


def inscrire(rs: list[Reconquete], utilisateur=None, ton: str = "courtois") -> tuple[int, list[str]]:
    n, refus = 0, []
    for r in rs:
        s = sequence_pour(r.motif, ton)
        k = sequences.contact_pour(s, r.compte)
        if not k or not k.email:
            refus.append(f"{r.compte.nom} : pas d'e-mail")
            continue
        try:
            sequences.inscrire(s, k, utilisateur)
        except sequences.InscriptionImpossible as e:
            refus.append(str(e) if r.compte.nom in str(e) else f"{r.compte.nom} : {e}")
            continue
        n += 1
        if r.etat == "a_relancer":
            changer(r, "contacte", utilisateur)
    return n, refus


def changer(r: Reconquete, etat: str, utilisateur=None) -> str:
    """Change l'état. RDV et devis ouvrent une affaire (Suivi) au montant du potentiel ; signé la gagne."""
    if etat not in dict(Reconquete.ETATS):
        raise ValueError(etat)
    r.etat, r.etat_le = etat, timezone.now()
    suite = ""
    cible = {"rdv": "prop", "devis": "devis", "signe": "gagnee"}.get(etat)
    if cible and not r.affaire:
        quoi = r.recyclage or r.formations_proposees or "Formations sécurité"
        r.affaire = affaires.creer(r.compte, f"Reconquête : {quoi}", utilisateur, montant_ht=potentiel(r))
        suite = " Affaire créée dans le suivi."
    if cible and r.affaire and r.affaire.etape != cible:
        affaires.changer_etape(r.affaire, cible, utilisateur)
    if etat == "perdu" and r.affaire and r.affaire.en_cours:
        affaires.changer_etape(r.affaire, "perdue", utilisateur, "sans_reponse")
    if etat == "plus_tard":
        r.compte.statut, r.compte.date_reprise = "Pas maintenant", timezone.localdate() + timedelta(days=90)
        r.compte.save(update_fields=["statut", "date_reprise"])
        suite = f" Reprise prévue le {r.compte.date_reprise:%d/%m/%Y}."
    r.save()
    Activite.objects.create(compte=r.compte, type="statut", utilisateur=utilisateur,
                            texte=f"Reconquête ({r.get_motif_display().lower()}) : {r.get_etat_display()}.")
    return f"{r.compte.nom} : {r.get_etat_display()}.{suite}"


@transaction.atomic
def purger(rs: list[Reconquete], utilisateur=None) -> int:
    """Supprime les personnes (nom, e-mail, téléphone) et les données de reconquête des établissements sans échange depuis
    plus de trois ans. La fiche de l'établissement (donnée d'entreprise) reste, sans contact nominatif."""
    n = 0
    for r in rs:
        c = r.compte
        c.contacts.exclude(role="standard").delete()
        Activite.objects.create(compte=c, type="systeme", utilisateur=utilisateur,
                                texte=f"RGPD : contacts et données de reconquête supprimés (aucun échange depuis plus de {DELAI_RGPD_ANS} ans).")
        r.delete()
        n += 1
    return n


def variables(c: Compte, k: Contact) -> dict:
    """Variables des séquences de reconquête, à partir des seuls faits du fichier. Vides pour les autres fiches."""
    v = {"rappel_formation": "", "recyclage": "de vos formations sécurité", "rappel_devis": ""}
    rs = list(c.reconquetes.all()) if c.pk else []
    for r in rs:
        nom, quand = premiere_formation(r)
        if nom and quand and not v["rappel_formation"]:
            v["rappel_formation"] = f"Vos équipes ont suivi la formation {nom} avec FORMA'ST en {quand}. "
        if r.recyclage:
            v["recyclage"] = r.recyclage
        if r.motif == "devis" and r.dernier_devis:
            pour = f" pour {r.formations_proposees.lower()}" if r.formations_proposees else ""
            v["rappel_devis"] = f"Nous vous avions adressé un devis{pour} en {r.dernier_devis:%m/%Y}. "
    return v
