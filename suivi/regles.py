"""Étapes d'une affaire, probabilités par défaut, motifs de perte ; activités, factures et relances."""

import re

from prospection.services.texte import normaliser

# (clé, libellé, probabilité par défaut en %, ce que l'étape veut dire)
ETAPES = [
    ("qual", "Qualifiée", 10, "RDV fait, besoin à confirmer"),
    ("prop", "Proposition à faire", 25, "besoin validé, devis à préparer"),
    ("devis", "Devis envoyé", 50, "en attente de réponse"),
    ("nego", "Négociation", 75, "dates ou prix en discussion"),
    ("gagnee", "Gagnée", 100, "signée"),
    ("perdue", "Perdue", 0, "close sans suite"),
]
EN_COURS = ["qual", "prop", "devis", "nego"]
LIBELLES = {k: lib for k, lib, _, _ in ETAPES}
PROBABILITES = {k: p for k, _, p, _ in ETAPES}
ETAPE_CHOICES = [(k, lib) for k, lib, _, _ in ETAPES]

# D'où vient une opportunité. « signalement » : repérée par l'équipe ; les autres sont des demandes entrantes,
# à rappeler le jour même.
ORIGINES = [
    ("signalement", "Repérée par l'équipe"),
    ("site", "Formulaire du site"),
    ("appel", "Appel entrant"),
    ("email", "E-mail entrant"),
    ("linkedin", "LinkedIn (post ou message)"),
    ("publicite", "Publicité en ligne"),
    ("recommandation", "Recommandation d'un client"),
    ("partenaire", "Partenaire prescripteur"),
    ("salon", "Salon, événement"),
    ("autre", "Autre"),
]
LIBELLES_ORIGINES = dict(ORIGINES)
ENTRANTES = [k for k, _ in ORIGINES if k != "signalement"]
RAPPEL_RAPIDE_HEURES = 2  # objectif : rappeler une demande entrante dans les deux heures

MOTIFS_PERTE = [
    ("prix", "Prix"),
    ("concurrent", "Concurrent retenu"),
    ("report", "Projet reporté"),
    ("interne", "Fait en interne"),
    ("sans_reponse", "Sans réponse"),
    ("autre", "Autre"),
]

# Une affaire perdue relance le prospect en nurturing à 11 mois (cahier des charges, scénario 8).
MOIS_REPRISE_APRES_PERTE = 11

# ---- Lot 2 : chiffres, impayés ----

ACTIVITES = [
    ("sst", "SST initial"),
    ("mac", "MAC SST"),
    ("incendie", "Incendie et évacuation"),
    ("gestes", "Gestes et postures"),
    ("autre", "Autre"),
]
LIBELLES_ACTIVITES = dict(ACTIVITES)

STATUTS_FACTURE = [("emise", "À payer"), ("partielle", "Partiellement payée"), ("payee", "Payée"), ("annulee", "Annulée")]

# Relances graduées, en jours de retard après l'échéance (pratique courante en France).
PALIERS_RELANCE = [
    (1, 7, "Relance courtoise", "courriel"),
    (2, 15, "Relance ferme et appel", "courriel et téléphone"),
    (3, 30, "Mise en demeure", "lettre recommandée avec accusé de réception"),
    (4, 90, "Recouvrement", "injonction de payer ou société de recouvrement"),
]
JOURS_PALIER = {n: j for n, j, _, _ in PALIERS_RELANCE}
LIBELLES_PALIER = {n: lib for n, _, lib, _ in PALIERS_RELANCE}

# Quand Pennylane envoie déjà les relances par courriel : J+7 lui revient, J+15 devient un appel.
PALIERS_AVEC_PENNYLANE = {
    1: ("Relance courtoise", "courriel envoyé par Pennylane"),
    2: ("Appel de relance", "téléphone, après les courriels de Pennylane"),
}


def paliers(pennylane: bool) -> list[tuple[int, int, str, str]]:
    return [(n, j, *PALIERS_AVEC_PENNYLANE[n]) if pennylane and n in PALIERS_AVEC_PENNYLANE else (n, j, lib, canal)
            for n, j, lib, canal in PALIERS_RELANCE]


def libelle_palier(n: int, pennylane: bool) -> str:
    return {x[0]: x[2] for x in paliers(pennylane)}.get(n, "")

# Délai de paiement appliqué quand l'export ne donne pas l'échéance.
DELAI_PRIVE = 30
DELAI_PUBLIC = 30
DELAI_PUBLIC_SANTE = 50  # établissements publics de santé (Code de la commande publique, R2192-11)

_PUBLIC = r"\b(mairie|commune|ville de|communaut[ea]|metropole|departement|conseil departemental|region|prefecture|sdis|ccas|cias|syndicat intercommunal|lycee|college|universite|rectorat|centre hospitalier|chu|chr|ch |hopital|ehpad public|epsm|gip|ministere)\b"
_SANTE_PUBLIQUE = r"\b(centre hospitalier|chu|chr|ch |hopital|epsm)\b"


def activite_de(libelle: str) -> str:
    """Activité devinée d'après le libellé de la facture ; « autre » si rien ne correspond."""
    n = normaliser(libelle)
    if "mac" in n or "recycl" in n or "maintien" in n:
        return "mac"
    if "sst" in n or "secour" in n:
        return "sst"
    if any(m in n for m in ("incendie", "evacu", "extinct", "feu", "epi", "serre-file", "serre file")):
        return "incendie"
    if any(m in n for m in ("geste", "posture", "tms", "prap", "manutention")):
        return "gestes"
    return "autre"


def est_public(nom_client: str) -> bool:
    return bool(re.search(_PUBLIC, normaliser(nom_client) + " "))


def delai_paiement(nom_client: str) -> int:
    n = normaliser(nom_client) + " "
    if re.search(_SANTE_PUBLIQUE, n):
        return DELAI_PUBLIC_SANTE
    return DELAI_PUBLIC if re.search(_PUBLIC, n) else DELAI_PRIVE


# Reconquête : année de référence « rien signé depuis » (priorité janvier), (voir services/reconquete.lignes).
ANNEE_SANS_SIGNATURE = 2025
