"""Types d'activité simplifiés, traduits en codes NAF : personne n'a à connaître la nomenclature.

Chaque activité : clé, libellé, codes NAF (code exact « 55.30Z » ou division « 10 »), et les métiers ROME
recrutés en nombre (pour La Bonne Boîte : établissements qui vont embaucher).
"""

from __future__ import annotations

FAMILLES = [
    ("Tourisme et loisirs", [
        ("camping", "Campings", ["55.30Z"], ["G1202", "G1203", "G1204", "G1501", "G1803"]),
        ("villages_vacances", "Villages vacances, clubs, résidences de tourisme", ["55.20Z"], ["G1202", "G1203", "G1501", "G1803"]),
        ("hotels", "Hôtels", ["55.10Z"], ["G1703", "G1501", "G1803", "G1602"]),
        ("restaurants", "Restaurants, cafétérias", ["56.10A", "56.10B", "56.10C"], ["G1602", "G1803"]),
        ("parcs", "Parcs d'attractions et parcs à thème", ["93.21Z"], ["G1202", "G1803"]),
        ("loisirs", "Bases de loisirs, activités récréatives", ["93.29Z"], ["G1202", "G1204"]),
        ("sport", "Piscines, salles et installations sportives", ["93.11Z", "93.13Z"], ["G1204"]),
        ("sites_culturels", "Musées, sites touristiques, zoos", ["91.02Z", "91.03Z", "91.04Z"], []),
    ]),
    ("Santé et médico-social", [
        ("ehpad", "EHPAD, maisons de retraite", ["87.10A", "87.30A"], []),
        ("handicap", "Établissements pour personnes handicapées, ESAT", ["87.10B", "87.20A", "87.30B", "88.10B", "88.10C"], []),
        ("cliniques", "Cliniques et hôpitaux", ["86.10Z"], []),
        ("aide_domicile", "Aide à domicile", ["88.10A"], []),
    ]),
    ("Petite enfance et enseignement", [
        ("creches", "Crèches, micro-crèches", ["88.91A"], []),
        ("ecoles", "Écoles et établissements d'enseignement", ["85.10Z", "85.20Z", "85.31Z", "85.32Z"], []),
    ]),
    ("Industrie et logistique", [
        ("agroalimentaire", "Industrie agroalimentaire", ["10"], []),
        ("industrie", "Industrie : métal, plastique, chimie", ["20", "22", "24", "25"], []),
        ("entrepots", "Entrepôts, logistique", ["52.10A", "52.10B", "52.24B", "52.29A"], ["N1103", "N1105"]),
        ("transport", "Transport routier de marchandises", ["49.41A", "49.41B"], []),
        ("btp", "Bâtiment et travaux publics", ["41", "42", "43"], []),
    ]),
    ("Commerce et services", [
        ("grandes_surfaces", "Supermarchés, hypermarchés", ["47.11D", "47.11F"], ["D1507"]),
        ("commerce_gros", "Commerce de gros", ["46"], []),
        ("proprete", "Propreté, nettoyage", ["81.21Z", "81.22Z"], []),
        ("securite_privee", "Sécurité privée", ["80.10Z"], []),
    ]),
    ("Collectivités", [
        ("communes", "Communes, intercommunalités", ["84.11Z"], []),
        ("bailleurs", "Bailleurs sociaux", ["68.20A"], []),
    ]),
]

PAR_CLE = {cle: (lib, naf, rome) for _, acts in FAMILLES for cle, lib, naf, rome in acts}


def naf_depuis(cles) -> list[str]:
    codes: list[str] = []
    for k in cles:
        for n in PAR_CLE.get(k, ("", [], []))[1]:
            if n not in codes:
                codes.append(n)
    return codes


def rome_depuis(cles) -> list[str]:
    codes: list[str] = []
    for k in cles:
        for n in PAR_CLE.get(k, ("", [], []))[2]:
            if n not in codes:
                codes.append(n)
    return codes


def reconnaitre(codes: list[str]) -> tuple[list[str], list[str]]:
    """Activités entièrement couvertes par ces codes NAF, et codes qui restent hors catalogue."""
    s = {c.strip().upper() for c in codes if c.strip()}
    cles = [k for k, (_, naf, _) in PAR_CLE.items() if naf and set(naf) <= s]
    couverts = {n for k in cles for n in PAR_CLE[k][1]}
    return cles, [c for c in codes if c.strip().upper() not in couverts]


def decrire(codes: list[str]) -> str:
    """« Campings, Hôtels, 46.90Z » : ce que vise une recherche, en clair."""
    cles, reste = reconnaitre(codes)
    return ", ".join([PAR_CLE[k][0] for k in cles] + reste)


def familles_cochees(cochees) -> list[tuple[str, list[dict]]]:
    cochees = set(cochees)
    return [(fam, [{"cle": k, "libelle": lib, "naf": ", ".join(naf), "coche": k in cochees} for k, lib, naf, _ in acts])
            for fam, acts in FAMILLES]
