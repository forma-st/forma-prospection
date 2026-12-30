"""Formulations validées par FORMA'ST, partagées par les modèles d'e-mails, l'IA et les migrations de données.

Tous les formateurs ne sont pas sapeurs-pompiers : on parle de professionnels expérimentés, dont des sapeurs-pompiers.
"""

# (ancienne formulation, nouvelle), appliquées dans l'ordre : les plus longues d'abord.
FORMATEURS = [
    ("Nos formateurs sont sapeurs-pompiers et interviennent sur votre site",
     "Nos formateurs, professionnels expérimentés de la sécurité dont des sapeurs-pompiers, interviennent sur votre site"),
    ("Nos formateurs sont sapeurs-pompiers.",
     "Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers."),
    ("avec nos formateurs sapeurs-pompiers", "avec nos formateurs expérimentés, dont des sapeurs-pompiers"),
    ("des formateurs sapeurs-pompiers et une unité mobile", "des formateurs expérimentés (dont des sapeurs-pompiers) et une unité mobile"),
    ("Formateurs sapeurs-pompiers", "Formateurs expérimentés en sécurité incendie, secourisme et prévention, dont des sapeurs-pompiers"),
    ("Ce que font les formateurs sapeurs-pompiers différemment", "Ce que l'expérience de terrain de nos formateurs change en formation"),
]
REGLE_IA = "Ne dis jamais que tous les formateurs sont sapeurs-pompiers : ce sont des professionnels expérimentés, dont des sapeurs-pompiers."


def corriger(texte: str) -> str:
    for avant, apres in FORMATEURS:
        texte = texte.replace(avant, apres)
    return texte
