"""Import de bases fournies et de l'historique des formations (cahier des charges §3.1.2 et §3.17)."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone

from .. import regles
from ..models import Activite, Compte, Contact, HistoriqueFormation, ImportFichier
from .rgpd import est_oppose
from .scoring import recalculer

CHAMPS_PROSPECTS = {
    "": "— ignorer —", "nom": "Raison sociale", "siret": "SIRET / SIREN", "code_postal": "Code postal", "ville": "Ville",
    "naf": "Code NAF", "effectif": "Effectif", "contact": "Nom du contact", "prenom": "Prénom du contact",
    "fonction": "Fonction", "email": "E-mail", "telephone": "Téléphone", "site_web": "Site web", "linkedin": "LinkedIn",
    "adresse": "Adresse", "tel_standard": "Téléphone du standard", "email_standard": "E-mail générique (accueil, direction…)",
    "segment": "Segment", "statut": "Statut", "remarques": "Remarques / historique des échanges",
}
SYNONYMES = {
    "tel_standard": r"standard.*t[ée]l|t[ée]l.*(standard|accueil|g[ée]n[ée]ral)",
    "email_standard": r"mail.*(standard|g[ée]n[ée]rique|accueil)|(standard|g[ée]n[ée]rique).*mail",
    "remarques": r"remarque|commentaire|historique|suivi|[ée]changes",
    "segment": r"segment|secteur",
    "statut": r"^statut\s*$|^[ée]tat$",
    "adresse": r"^adresse(?!.*mail)|^rue|^voie",
    "nom": r"raison|soci[ée]t[ée]|entreprise|company|denomination|^client$|^prospect$|^[ée]tablissement$|^organisme$|^structure$",
    "siret": r"siret|siren",
    "code_postal": r"code.?postal|^cp$|zip",
    "ville": r"ville|commune|city|localit",
    "naf": r"naf|ape",
    "effectif": r"effectif|salari|employ",
    "prenom": r"pr[ée]nom|first",
    "contact": r"^(?!.*(e-?mail\b|courriel|t[ée]l|phone|portable|poste|job|fonction|pr[ée]nom|civilit)).*(contact|interlocuteur)|^nom$|^last",
    "fonction": r"fonction|poste|titre|job",
    "email": r"e-?mail\b|^mail|courriel",
    "telephone": r"t[ée]l|phone|portable",
    "site_web": r"site|web|url",
    "linkedin": r"linkedin",
}
CHAMPS_HISTORIQUE = {
    "": "— ignorer —", "siren": "SIREN", "nom_client": "Raison sociale", "prestation": "Prestation", "date_session": "Date de session",
    "nb_stagiaires": "Nombre de stagiaires", "formateur": "Formateur", "reference_planif_st": "Référence Planif ST",
}
SYNONYMES_HISTO = {
    "siren": r"siren|siret", "nom_client": r"raison|client|soci[ée]t[ée]|entreprise", "prestation": r"prestation|formation|intitul",
    "date_session": r"date", "nb_stagiaires": r"stagiaire|participant|nombre", "formateur": r"formateur|intervenant",
    "reference_planif_st": r"planif|r[ée]f",
}


def luhn(numero: str) -> bool:
    n = re.sub(r"\s", "", numero or "")
    if not re.fullmatch(r"\d{9}|\d{14}", n):
        return False
    if n.startswith("356000000"):  # La Poste : exception connue
        return True
    total = 0
    for i, ch in enumerate(reversed(n)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def lire_fichier(nom: str, contenu: bytes) -> tuple[list[str], list[list[str]]]:
    """Renvoie (en-têtes, lignes) d'un CSV (séparateur et encodage détectés) ou d'un XLSX."""
    if nom.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True).active
        rows = [["" if v is None else (v.strftime("%Y-%m-%d") if isinstance(v, (date, datetime)) else str(v)).strip() for v in r]
                for r in ws.iter_rows(values_only=True)]
    else:
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texte = contenu.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        premiere = texte.splitlines()[0] if texte else ""
        sep = ";" if premiere.count(";") >= premiere.count(",") else ","
        if premiere.count("\t") > max(premiere.count(";"), premiere.count(",")):
            sep = "\t"
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(texte), delimiter=sep)]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return [], []
    # Ligne d'en-têtes : la première bien remplie (un export commence parfois par une ligne de titre).
    plein = max(sum(1 for c in r if c) for r in rows[:10])
    debut = next(i for i, r in enumerate(rows[:10]) if sum(1 for c in r if c) >= max(2, plein // 2))
    rows = rows[debut:]
    largeur = len(rows[0])
    return rows[0], [(r + [""] * largeur)[:largeur] for r in rows[1:]]


def deviner_correspondance(entetes: list[str], type_: str = "prospects") -> list[str]:
    syn = SYNONYMES if type_ == "prospects" else SYNONYMES_HISTO
    corr, pris = [], set()
    for h in entetes:
        trouve = ""
        if re.match(r"(?i)\s*(id|code tiers)\b|.*civilit", h or ""):  # identifiants internes, civilité : ignorés
            corr.append("")
            continue
        for champ, motif in syn.items():
            if champ not in pris and re.search(motif, h or "", re.I):
                trouve = champ
                break
        corr.append(trouve)
        if trouve and trouve not in ("telephone", "remarques"):  # fixe et portable, plusieurs colonnes de notes
            pris.add(trouve)
    return corr


def _ligne(imp: ImportFichier, r: list[str]) -> dict:
    """Valeurs de la ligne par champ. Plusieurs colonnes sur un même champ : la première remplie l'emporte
    (une cellule vide n'efface rien) ; les remarques s'ajoutent les unes aux autres."""
    o = {}
    for i, champ in enumerate(imp.correspondance):
        if not champ or i >= len(r):
            continue
        v = r[i].strip()
        if not v:
            o.setdefault(champ, "")
        elif champ == "remarques" and o.get(champ):
            o[champ] = f"{o[champ]}\n{imp.entetes[i]} : {v}"
        elif not o.get(champ):
            o[champ] = v
    return o


def apercu_colonnes(imp: ImportFichier) -> list[tuple[str, int]]:
    """Par colonne : premier exemple rempli et nombre de lignes remplies, pour choisir la correspondance à coup sûr."""
    res = []
    for i in range(len(imp.entetes)):
        valeurs = [r[i].strip() for r in imp.lignes if i < len(r) and r[i].strip()]
        res.append((valeurs[0][:60] if valeurs else "", len(valeurs)))
    return res


def _entier(v: str, defaut: int = 0) -> int:
    m = re.search(r"\d+", (v or "").replace(" ", ""))
    return int(m.group()) if m else defaut


def analyser(imp: ImportFichier) -> list[dict]:
    """Contrôle chaque ligne sans rien écrire. Renvoie une liste de {donnees, etat, classe, note, doublon_id}."""
    resultats, vus = [], set()
    for r in imp.lignes:
        o = _ligne(imp, r)
        nom = o.get("nom", "")
        siret = re.sub(r"\s", "", o.get("siret", ""))
        trouves = re.findall(EMAIL, o.get("email", "") + " " + o.get("contact", ""))
        email = trouves[0].lower() if len(trouves) == 1 else ""  # plusieurs adresses : contrôlées une par une à l'import
        from .texte import normaliser
        n = re.sub(r"[^a-z0-9]+", " ", re.sub(r"\b(sas|sarl|sa|sasu|eurl|sci|snc|et cie|cie)\b", " ", normaliser(nom))).strip()
        doublon = None
        if siret[:9].isdigit() and len(siret) >= 9:
            doublon = Compte.objects.filter(siren=siret[:9]).first()
        if not doublon and n:
            doublon = Compte.objects.filter(nom_normalise=n).first()
        etat, classe, note = "Nouveau", "ok", ""
        if not nom:
            etat, classe, note = "Rejeté", "bad", "raison sociale vide"
        elif doublon:
            etat, classe, note = "Doublon", "", f"déjà présent : {doublon.nom} (complété, pas dupliqué)"
        elif n in vus:
            etat, classe, note = "Doublon", "", "doublon dans le fichier"
        elif email and est_oppose(email):
            etat, classe, note = "Opposé", "bad", "sur la liste d'opposition : contact non importé"
        elif siret and not luhn(siret):
            etat, classe, note = "À vérifier", "warn", "SIRET invalide : rapprochement avec l'annuaire par nom et commune"
        elif email and email.split("@")[-1].startswith(regles.DOMAINES_PERSONNELS):
            etat, classe, note = "À vérifier", "warn", "e-mail personnel : à remplacer par une adresse professionnelle"
        elif not (o.get("contact") or o.get("prenom") or email):
            etat, classe, note = "Nouveau", "info", "sans contact : à enrichir"
        vus.add(n)
        resultats.append({"donnees": o, "etat": etat, "classe": classe, "note": note, "doublon_id": doublon.pk if doublon else None})
    return resultats


@transaction.atomic
def appliquer(imp: ImportFichier, utilisateur=None) -> dict:
    res = analyser(imp)
    crees = completes = 0
    for x in res:
        o = x["donnees"]
        if x["etat"] in ("Rejeté", "Opposé") or (x["etat"] == "Doublon" and not x["doublon_id"]):
            continue
        siret = re.sub(r"\s", "", o.get("siret", ""))
        valide = luhn(siret)
        if x["doublon_id"]:
            c = Compte.objects.get(pk=x["doublon_id"])
            adresse, cp, ville = _adresse(o.get("adresse", ""), o.get("code_postal", ""), o.get("ville", ""))
            naf = o.get("naf", "").replace(" ", "")
            if re.fullmatch(r"\d{4}[A-Z]", naf):
                naf = naf[:2] + "." + naf[2:]
            nouveaux = {"adresse": adresse[:255], "code_postal": cp[:5], "ville": ville, "naf": naf,
                        "site_web": o.get("site_web", "") if o.get("site_web", "").startswith("http") else "",
                        "siren": siret[:9] if valide else "", "siret": siret if valide and len(siret) == 14 else ""}
            champs = [k for k, v in nouveaux.items() if v and not getattr(c, k)]  # on complète, on n'écrase jamais
            for k in champs:
                setattr(c, k, nouveaux[k])
            if _entier(o.get("effectif", "")) and not c.effectif_connu:
                c.effectif, c.effectif_connu = _entier(o["effectif"]), True
                champs += ["effectif", "effectif_connu"]
            if champs:
                if "code_postal" in champs and not c.departement:
                    c.departement = c.code_postal[:2]
                    champs.append("departement")
                c.save(update_fields=champs)
            completes += 1
        else:
            nom = o.get("nom", "")
            if nom.isupper():
                nom = re.sub(r"(^|[\s\-'])(\w)", lambda m: m.group(1) + m.group(2).upper(), nom.lower())
            naf = o.get("naf", "").replace(" ", "")
            if re.fullmatch(r"\d{4}[A-Z]", naf):
                naf = naf[:2] + "." + naf[2:]
            segment = _segment(o.get("segment", "")) or regles.segment_depuis_naf(naf)
            statut = o.get("statut", "").strip()
            if statut not in regles.STATUTS or statut in ("Opposé", "Client"):
                statut = "À qualifier" if x["etat"] == "À vérifier" else "Nouveau"
            adresse, cp, ville = _adresse(o.get("adresse", ""), o.get("code_postal", ""), o.get("ville", ""))
            c = Compte(
                nom=nom, adresse=adresse[:255], siret=siret if valide and len(siret) == 14 else "", siren=siret[:9] if valide else "",
                code_postal=cp[:5], ville=ville, naf=naf, segment=segment,
                effectif=_entier(o.get("effectif", ""), 20) or 20, effectif_connu=bool(_entier(o.get("effectif", ""))), site_web=o.get("site_web", "") if o.get("site_web", "").startswith("http") else "",
                statut=statut, source=f"Import {imp.nom_fichier}", import_fichier=imp,
            )
            c.save()
            crees += 1
            Activite.objects.create(compte=c, type="systeme", texte=f"Créé par l'import « {imp.nom_fichier} ».", utilisateur=utilisateur)
        personnes, restantes = _personnes_de(o)
        for nom_contact, prenom, email in personnes:
            if email and est_oppose(email):
                email = ""
            perso = email.split("@")[-1].startswith(regles.DOMAINES_PERSONNELS) if email else False
            complet = f"{prenom} {nom_contact}".strip().lower()
            existe = any((email and k.email.lower() == email) or k.nom_complet.lower() == complet for k in c.contacts.all())
            if not existe:
                fonction = o.get("fonction", "")
                Contact.objects.create(
                    compte=c, prenom=prenom, nom=nom_contact or prenom, fonction=fonction,
                    role="decideur" if re.search(r"qse|hse|drh|dir|g[ée]rant|responsable|pr[ée]sident", fonction, re.I) else "utilisateur",
                    email="" if perso else email, statut_email="probable" if email and not perso else "absent",
                    telephone=o.get("telephone", ""), linkedin_url=o.get("linkedin", "") if o.get("linkedin", "").startswith("http") else "",
                )
        for email in restantes:
            _sans_nom(c, email, o.get("telephone", ""), o.get("fonction", ""))
        _standard(c, o.get("tel_standard", ""), o.get("email_standard", ""))
        if o.get("remarques", "").strip():
            Activite.objects.create(compte=c, type="note", utilisateur=utilisateur,
                                    texte=f"Historique importé (« {imp.nom_fichier} ») : {o['remarques'].strip()}")
        recalculer(c)
    imp.applique_le = timezone.now()
    imp.rapport = {"crees": crees, "completes": completes, "lignes": len(res),
                   "rejetes": sum(1 for x in res if x["etat"] in ("Rejeté", "Opposé"))}
    imp.importe_par = utilisateur
    imp.save()
    return imp.rapport


@transaction.atomic
def annuler(imp: ImportFichier) -> int:
    n = imp.comptes.count()
    imp.comptes.all().delete()
    imp.annule_le = timezone.now()
    imp.save(update_fields=["annule_le"])
    return n


def _segment(v: str) -> str:
    """Accepte la clé (« sante ») ou le libellé (« Santé et médico-social »)."""
    from .texte import normaliser
    v = normaliser(v or "").strip()
    for cle, d in regles.SEGMENTS.items():
        if v and (v == cle or v == normaliser(d["libelle"]) or v == normaliser(d["libelle"]).split(" ")[0]):
            return cle
    return ""


def _adresse(adresse: str, cp: str, ville: str) -> tuple[str, str, str]:
    """« 15 rue X, 91590 LA FERTE-ALAIS » : code postal et commune repris de l'adresse quand leurs colonnes sont vides."""
    adresse = re.sub(r"(?i)[,\s]+france$", "", adresse.strip())
    cp, ville = cp.strip(), ville.strip()
    m = re.search(r",?\s*\b(\d{5})\s+([^,\d][^,]*)$", adresse)
    if m and not cp:
        cp, ville = m.group(1), ville or m.group(2).strip()
        adresse = adresse[:m.start()].strip(" ,")
    if ville.isupper():
        from .sirene import _titre
        ville = _titre(ville)
    return adresse, cp, ville


EMAIL = r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+"


def _personnes_de(o: dict) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Personnes (nom, prénom, e-mail) d'une ligne, et e-mails sans nom. Une cellule peut en contenir plusieurs,
    séparés par « ; », une barre ou un retour à la ligne : ils sont appariés dans l'ordre quand leur nombre concorde."""
    emails = list(dict.fromkeys(e.lower() for e in re.findall(EMAIL, o.get("email", "") + " " + o.get("contact", ""))))
    noms = [x.strip() for x in re.split(r"[;\n/]", re.sub(EMAIL, "", o.get("contact", ""))) if len(x.strip()) > 1]
    prenoms = [x.strip() for x in re.split(r"[;\n/]", o.get("prenom", ""))]
    personnes = []
    for i, nom_contact in enumerate(noms or ([""] if o.get("prenom", "").strip() else [])):
        prenom = prenoms[i] if i < len(prenoms) else ""
        civilite = re.match(r"(?i)(m\.?|mr\.?|mme\.?|mlle\.?|monsieur|madame|mademoiselle)\s+", nom_contact)
        if civilite:  # « Mme Van Rechem » : tout ce qui suit la civilité est le nom
            nom_contact = nom_contact[civilite.end():].strip()
        elif nom_contact and not prenom and " " in nom_contact:
            prenom, nom_contact = nom_contact.split(" ", 1)
        if nom_contact or prenom:
            personnes.append([nom_contact, prenom, ""])
    if personnes and len(personnes) == len(emails):
        for p, e in zip(personnes, emails):
            p[2] = e
        emails = []
    elif personnes and emails and len(personnes) == 1:  # une personne, plusieurs adresses : la première est la sienne
        personnes[0][2], emails = emails[0], emails[1:]
    return [tuple(p) for p in personnes], emails


def _sans_nom(c: Compte, email: str, tel: str, fonction: str, garder_perso: bool = False) -> None:
    """E-mail fourni sans nom de personne : adresse générique (contact@, accueil@…) sur le standard, sinon un contact
    « à identifier » qui garde l'adresse. Le nom n'est jamais deviné à partir de l'e-mail."""
    from .coordonnees import _adresse_de_service, mots_du_nom
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", email) or est_oppose(email):
        return
    if (not garder_perso and email.split("@")[-1].startswith(regles.DOMAINES_PERSONNELS)
            and not _adresse_de_service(email.split("@")[0], mots_du_nom(c.nom))):
        return
    if any(k.email.lower() == email for k in c.contacts.all()):
        return
    if _adresse_de_service(email.split("@")[0], mots_du_nom(c.nom)):
        _standard(c, tel, email)
        if any(k.email.lower() == email for k in c.contacts.all()):
            return  # sinon le standard a déjà une adresse : on garde celle-ci à part
    Contact.objects.create(compte=c, nom="À identifier", fonction=fonction.strip(), role="utilisateur", email=email,
                           statut_email="probable", telephone=tel.strip())


def _standard(c: Compte, tel: str, email: str) -> None:
    """Standard de l'établissement : une boîte générique sur un webmail (ehpad.x@orange.fr) est gardée, car elle n'est pas nominative."""
    tel, email = tel.strip(), email.strip().lower()
    if email and (not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", email) or est_oppose(email)):
        email = ""
    if not (tel or email):
        return
    std = c.contacts.filter(role="standard").first() or Contact(compte=c, nom="Standard", fonction="Accueil", role="standard")
    if tel and not std.telephone:
        std.telephone = tel[:30]
    if email and not std.email:
        std.email, std.statut_email = email, "probable"
    std.save()


def _date(v: str) -> date | None:
    v = (v or "").strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v[:10], f).date()
        except ValueError:
            continue
    return None


def _prestation(v: str) -> str | None:
    from .texte import normaliser
    n = normaliser(v)
    if "mac" in n or "recycl" in n:
        return "MAC SST"
    if "sst" in n or "secour" in n:
        return "SST initial"
    if "evacu" in n:
        return "Exercice d'évacuation"
    if "extinct" in n or "incendie" in n or "feu" in n:
        return "Manipulation des extincteurs"
    if "geste" in n or "posture" in n or "tms" in n:
        return "Gestes et postures"
    return None


@transaction.atomic
def appliquer_historique(imp: ImportFichier) -> dict:
    crees, rejets = 0, []
    for i, r in enumerate(imp.lignes, start=2):
        o = _ligne(imp, r)
        d, pr = _date(o.get("date_session", "")), _prestation(o.get("prestation", ""))
        if not d or not pr or not o.get("nom_client"):
            rejets.append(i)
            continue
        siren = re.sub(r"\D", "", o.get("siren", ""))[:9]
        compte = (Compte.objects.filter(siren=siren).first() if siren else None)
        if not compte:
            from .texte import normaliser
            n = re.sub(r"[^a-z0-9]+", " ", normaliser(o["nom_client"])).strip()
            compte = Compte.objects.filter(nom_normalise=n).first()
        HistoriqueFormation.objects.create(
            compte=compte, siren=siren, nom_client=o["nom_client"], prestation=pr, date_session=d,
            nb_stagiaires=_entier(o.get("nb_stagiaires", ""), 1) or 1, formateur=o.get("formateur", ""),
            reference_planif_st=o.get("reference_planif_st", ""), source="import",
        )
        crees += 1
    imp.applique_le = timezone.now()
    imp.rapport = {"crees": crees, "rejets": rejets}
    imp.save()
    return imp.rapport
