"""Menu latéral : groupes repliables, une icône par page, badges. Le gabarit ne fait qu'afficher ce qui est décrit ici.

Chaque page : (nom d'URL, libellé, icône, noms d'URL qui l'allument, clé de badge, condition).
Condition : "" (toujours), "staff" (administrateurs), "linkedin" (option LinkedIn active), "formao" (lien FORM'AO configuré).
"""

from __future__ import annotations

from django.urls import NoReverseMatch, reverse

MENU = [
    ("quotidien", "Au quotidien", "journee", True, [
        ("suivi:pilotage", "Pilotage", "pilotage", ["pilotage"], "", ""),
        ("prospection:journee", "Ma journée", "journee", ["journee"], "", ""),
        ("agenda:agenda", "Agenda", "agenda", ["agenda"], "", ""),
        ("prospection:taches", "Tâches", "taches", ["taches"], "nb_taches", ""),
        ("prospection:reponses", "Réponses", "reponses", ["reponses"], "nb_reponses", ""),
        ("prospection:messagerie", "Messagerie", "messagerie", ["messagerie"], "nb_a_valider", ""),
    ]),
    ("vendre", "Vendre", "affaires", True, [
        ("suivi:reconquete", "Reconquête", "reconquete", ["reconquete"], "", ""),
        ("suivi:pipeline", "Affaires", "affaires", ["pipeline", "affaire", "nouvelle"], "", ""),
        ("prospection:prospects", "Prospects", "prospects", ["prospects", "compte", "compte_nouveau"], "", ""),
        ("suivi:demandes", "Demandes entrantes", "demandes", ["demandes"], "", ""),
        ("suivi:signaler", "Noter une demande", "ajouter", ["signaler"], "", ""),
        ("suivi:guide", "Guide de vente", "guide", ["guide"], "", ""),
    ]),
    ("mesurer", "Mesurer", "chiffres", True, [
        ("suivi:chiffres", "Chiffres", "chiffres", ["chiffres"], "", ""),
        ("prospection:statistiques", "Statistiques", "stats", ["statistiques"], "", ""),
        ("suivi:equipe", "Équipe", "equipe", ["equipe"], "", ""),
        ("suivi:impayes", "Impayés", "impayes", ["impayes", "facture"], "", ""),
    ]),
    ("prospecter", "Prospecter", "sequences", False, [
        ("prospection:campagnes", "Campagnes", "campagnes", ["campagnes", "campagne"], "", ""),
        ("prospection:sequences", "Séquences", "sequences", ["sequences", "sequence"], "", ""),
        ("prospection:recherches", "Recherche automatique", "recherche", ["recherches"], "", ""),
        ("prospection:linkedin", "LinkedIn", "linkedin", ["linkedin"], "", "linkedin"),
    ]),
    ("donnees", "Données", "import", False, [
        ("prospection:import", "Import de fichiers", "import", ["import", "import_detail"], "", ""),
        ("suivi:importer", "Import des factures", "factures", ["importer", "import_apercu"], "", ""),
        ("prospection:historique", "Historique des formations", "historique", ["historique"], "nb_relances", ""),
    ]),
    ("reglages", "Réglages", "parametres", False, [
        ("prospection:oppositions", "Opposition (RGPD)", "opposition", ["oppositions"], "", ""),
        ("suivi:reglages", "Budget et trésorerie", "tresorerie", ["reglages"], "", ""),
        ("prospection:couts_ia", "Coûts IA", "couts", ["couts_ia"], "", ""),
        ("admin:prospection_parametres_change|1", "Paramètres", "parametres", [], "", "staff"),
        ("admin:prospection_prestation_changelist", "Catalogue et profil", "catalogue", [], "", "staff"),
        ("admin:auth_user_changelist", "Utilisateurs", "utilisateurs", [], "", "staff"),
    ]),
]


def _url(nom: str) -> str:
    nom, _, arg = nom.partition("|")
    try:
        return reverse(nom, args=[arg] if arg else None)
    except NoReverseMatch:
        return ""


def groupes(context) -> list[dict]:
    """Groupes à afficher pour la page en cours. Le groupe de la page en cours est toujours ouvert."""
    req = context.get("request")
    actuel = req.resolver_match.url_name if req and req.resolver_match else ""
    user = context.get("user")
    autorise = {"": True, "staff": bool(user and user.is_staff), "linkedin": bool(context.get("linkedin_actif")),
                "formao": bool(context.get("formao_url"))}
    sortie = []
    for cle, titre, icone, ouvert, pages in MENU:
        liens = []
        for nom, libelle, ic, allume, badge, cond in pages:
            url = _url(nom)
            if not url or not autorise.get(cond, False):
                continue
            liens.append({"url": url, "libelle": libelle, "icone": ic, "on": actuel in allume, "badge": context.get(badge) or 0 if badge else 0})
        if cle == "reglages" and autorise["formao"]:
            liens.append({"url": context["formao_url"].rstrip("/") + "/", "libelle": "FORM'AO", "icone": "lien", "on": False, "badge": 0,
                          "externe": True})
        if liens:
            actif = any(x["on"] for x in liens)
            sortie.append({"cle": cle, "titre": titre, "icone": icone, "ouvert": ouvert or actif, "actif": actif, "liens": liens,
                           "badge": sum(x["badge"] for x in liens)})
    return sortie
