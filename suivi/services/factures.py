"""Import des factures clients depuis un export (Pennylane aujourd'hui, l'API de l'outil interne demain).

Seule la lecture des lignes dépend de la source : la suite (rattachement aux fiches, statuts, échéances) est commune.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from prospection.models import Activite
from prospection.services.imports import _date, lire_fichier
from prospection.services.texte import normaliser

from .. import regles
from ..models import Facture, ImportFactures
from .affaires import montant, trouver_compte

CHAMPS = {
    "": "— ignorer —", "numero": "N° de facture", "client": "Client", "siren": "SIREN / SIRET", "date": "Date de facture",
    "echeance": "Échéance", "libelle": "Libellé", "ht": "Montant HT", "ttc": "Montant TTC", "reste": "Reste à payer",
    "statut": "Statut",
}
OBLIGATOIRES = ("numero", "client", "date", "ht")
# Ordre important : « Date d'échéance » avant « Date », « Montant TTC » avant « Montant ».
SYNONYMES = [
    ("echeance", r"echeance|due|limite"),
    ("date", r"date"),
    ("reste", r"reste|restant|a payer|remaining|outstanding|impaye|solde du"),
    ("ttc", r"ttc|toutes taxes|total amount"),
    ("ht", r"\bht\b|hors tax|pre ?tax|\bnet\b|montant"),
    ("siren", r"siren|siret"),
    ("statut", r"statut|etat|status"),
    ("libelle", r"libelle|label|objet|description|designation|prestation|produit"),
    ("client", r"client|tiers|customer|raison sociale|societe|thirdparty"),
    ("numero", r"numero|\bn ?o\b|n°|invoice|facture|piece|\bref"),
]


def deviner(entetes: list[str]) -> list[str]:
    corr, pris = [], set()
    for h in entetes:
        n, trouve = normaliser(h), ""
        for champ, motif in SYNONYMES:
            if champ not in pris and re.search(motif, n):
                trouve = champ
                break
        corr.append(trouve)
        if trouve:
            pris.add(trouve)
    return corr


def manquants(corr: list[str]) -> list[str]:
    return [CHAMPS[c] for c in OBLIGATOIRES if c not in corr]


def _statut(texte: str, ttc: Decimal, reste: Decimal | None) -> tuple[str, Decimal]:
    """Statut et reste dû. Le reste à payer, quand l'export le donne, prime sur le libellé du statut."""
    t = normaliser(texte)
    if "annul" in t:
        return "annulee", Decimal("0")
    if reste is None:
        if re.search(r"\bpaye|regle|encaisse|paid", t) and "partiel" not in t and "non" not in t:
            return "payee", Decimal("0")
        reste = ttc
    if reste <= 0:
        return "payee", Decimal("0")
    return ("partielle" if 0 < reste < ttc else "emise"), reste


def lignes(imp: ImportFactures) -> list[dict]:
    """Lit le fichier avec la correspondance des colonnes ; chaque ligne : valeurs propres, ou « erreur »."""
    _, rows = lire_fichier(imp.nom, bytes(imp.contenu))
    corr = imp.correspondance
    sortie = []
    for r in rows:
        v = {c: r[i].strip() for i, c in enumerate(corr) if c and i < len(r)}
        d = _date(v.get("date", ""))
        if not v.get("numero") or not d:
            sortie.append({"erreur": "numéro ou date illisible", "brut": r})
            continue
        ht = montant(v.get("ht"))
        ttc = montant(v["ttc"]) if v.get("ttc") else (ht * Decimal("1.2")).quantize(Decimal("0.01"))
        statut, reste = _statut(v.get("statut", ""), ttc, montant(v["reste"]) if v.get("reste") else None)
        if ttc < 0:  # avoir : rien à encaisser
            reste = Decimal("0")
        client = v.get("client", "") or "?"
        echeance = _date(v.get("echeance", "")) or d + timedelta(days=regles.delai_paiement(client))
        sortie.append({
            "numero": v["numero"][:60], "client_nom": client[:255], "client_siren": re.sub(r"\D", "", v.get("siren", ""))[:9],
            "libelle": v.get("libelle", "")[:300], "activite": regles.activite_de(v.get("libelle", "")),
            "date": d, "echeance": echeance, "montant_ht": ht, "montant_ttc": ttc, "reste_du": reste, "statut": statut,
            "public": regles.est_public(client),
        })
    return sortie


def apercu(imp: ImportFactures) -> dict:
    ls = lignes(imp)
    ok = [x for x in ls if "erreur" not in x]
    dates = sorted(x["date"] for x in ok)
    connus = set(Facture.objects.filter(numero__in=[x["numero"] for x in ok]).values_list("numero", flat=True))
    return {
        "total": len(ls), "valides": len(ok), "erreurs": [x for x in ls if "erreur" in x][:10], "nb_erreurs": len(ls) - len(ok),
        "nouvelles": sum(1 for x in ok if x["numero"] not in connus), "du": dates[0] if dates else None, "au": dates[-1] if dates else None,
        "connues": len(ok) - sum(1 for x in ok if x["numero"] not in connus),
        "exemples": [dict(x, statut_lib=dict(regles.STATUTS_FACTURE)[x["statut"]], activite_lib=regles.LIBELLES_ACTIVITES[x["activite"]]) for x in ok[:5]],
    }


def _compte(siren: str, nom: str, cache: dict):
    cle = siren or normaliser(nom)
    if cle not in cache:
        from prospection.models import Compte
        cache[cle] = (Compte.objects.filter(siren=siren).first() if len(siren) == 9 else None) or trouver_compte(nom)
    return cache[cle]


@transaction.atomic
def appliquer(imp: ImportFactures, utilisateur=None) -> dict:
    """Crée ou met à jour chaque facture par son numéro : un nouvel export rafraîchit les paiements sans doublon."""
    cache, st = {}, {"creees": 0, "mises_a_jour": 0, "rattachees": 0, "rejets": 0}
    existantes = {f.numero: f for f in Facture.objects.all()}
    clients_marques = set()
    for x in lignes(imp):
        if "erreur" in x:
            st["rejets"] += 1
            continue
        c = _compte(x["client_siren"], x["client_nom"], cache)
        f = existantes.get(x["numero"])
        if f:
            for k, v in x.items():
                setattr(f, k, v)
            st["mises_a_jour"] += 1
        else:
            f = Facture(**x)
            st["creees"] += 1
        f.compte = c or f.compte
        f.source = imp
        f.save()
        if f.compte_id:
            st["rattachees"] += 1
            if not f.compte.est_client and f.compte_id not in clients_marques:
                clients_marques.add(f.compte_id)
                f.compte.est_client = True
                f.compte.save(update_fields=["est_client"])
                Activite.objects.create(compte=f.compte, type="systeme", texte="Marqué client : facture trouvée dans l'export.", utilisateur=utilisateur)
    for k, v in st.items():
        setattr(imp, k, v)
    imp.lignes = sum(st.values()) - st["rattachees"]
    imp.applique_le, imp.par = timezone.now(), utilisateur
    imp.save()
    return st


def derniere_mise_a_jour():
    return ImportFactures.objects.filter(applique_le__isnull=False).order_by("-applique_le").first()
