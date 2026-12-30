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


# Rappel réglementaire : seulement des repères sûrs et vérifiables (Code du travail, référentiel SST de l'INRS).
REPERES_REGLEMENTAIRES = (
    "Code du travail, article L4141-2 : l'employeur organise une formation pratique et appropriée à la sécurité de ses salariés ; "
    "article R4227-39 : exercices d'évacuation au moins tous les six mois ; certificat SST : recyclage (MAC SST) tous les 24 mois."
)
RAPPEL_LEGAL = {
    "courtois": ("Pour mémoire, le Code du travail impose à l'employeur de former ses salariés à la sécurité (article L4141-2) et "
                 "d'organiser des exercices d'évacuation au moins tous les six mois (article R4227-39). Le certificat de sauveteur "
                 "secouriste du travail se maintient, quant à lui, par un recyclage tous les 24 mois."),
    "cordial": ("Petit rappel utile : le Code du travail demande de former les salariés à la sécurité (article L4141-2) et de faire un "
                "exercice d'évacuation au moins tous les six mois (article R4227-39). Les sauveteurs secouristes, eux, se recyclent "
                "tous les 24 mois."),
    "direct": ("Pour rappel : formation à la sécurité obligatoire (Code du travail, art. L4141-2), exercice d'évacuation au moins "
               "tous les six mois (art. R4227-39), recyclage SST tous les 24 mois."),
}


def ajouter_rappel(corps: str, ton: str = "courtois") -> str:
    """Ajoute le rappel réglementaire avant la dernière phrase d'appel à l'action, sauf si le texte cite déjà le Code du travail.
    Le corps peut se terminer par une formule de politesse et la signature : le rappel se place avant le dernier paragraphe utile."""
    if "Code du travail" in corps or not corps.strip():
        return corps
    rappel = RAPPEL_LEGAL.get(ton, RAPPEL_LEGAL["courtois"])
    paras = corps.split("\n\n")
    fin = len(paras)
    # remonter au-dessus de la formule de politesse et de la signature
    while fin > 1 and ("{signature}" in paras[fin - 1] or paras[fin - 1].strip().startswith(("Bien cordialement", "Cordialement", "Je vous prie"))):
        fin -= 1
    i = fin - 1  # avant la question finale
    if i < 2 or "{rappel_devis}" in paras[i]:  # e-mail très court : le rappel ne doit pas ouvrir le message
        i = fin
    return "\n\n".join(paras[:i] + [rappel] + paras[i:])
