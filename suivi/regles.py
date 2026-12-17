"""Étapes d'une affaire, probabilités par défaut et motifs de perte."""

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
