"""Posts LinkedIn d'expert rédigés par l'IA, toujours enregistrés en brouillon.

L'idée (contenu qui fait venir les prospects) vient des méthodes de « social selling » ; la publication reste manuelle,
par l'API officielle, après relecture. L'IA part du profil FORMA'ST et ne raconte aucun fait de terrain inventé :
une anecdote, un chiffre ou un client sans source devient [À COMPLÉTER : …], et le post ne peut pas partir ainsi.
"""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone
from pydantic import BaseModel, Field

from ..models import PublicationLinkedIn

FORMATS = [
    ("conseil", "Conseil pratique", "Un problème concret, puis trois conseils applicables dès demain."),
    ("idee_recue", "Idée reçue", "Une idée reçue répandue, pourquoi elle est fausse, ce qu'il faut faire à la place."),
    ("terrain", "Retour de terrain", "Une situation vécue en formation ou en exercice et la leçon à en tirer. L'anecdote vient de vous."),
    ("liste", "Liste de vérification", "Une liste courte de points à vérifier, qu'un dirigeant ou un responsable QSE peut reprendre."),
    ("question", "Question au réseau", "Un constat court et une question ouverte pour faire réagir."),
]
LIBELLES_FORMATS = {k: (libelle, consigne) for k, libelle, consigne in FORMATS}

# Sujets proposés : l'offre FORMA'ST croisée avec le calendrier des clients.
SUJETS = [
    "Combien de sauveteurs secouristes du travail prévoir, et quand les recycler",
    "Réussir un exercice d'évacuation : serre-files, guides, point de rassemblement",
    "Évacuer la nuit avec une petite équipe (EHPAD, hôtels, foyers)",
    "Évacuer une crèche : enfants qui ne marchent pas, siestes, équipe réduite",
    "Manipuler un extincteur sur feu réel : ce qu'un exercice change",
    "Gestes et postures : réduire les douleurs de dos sans arrêter l'activité",
    "Former les nouveaux arrivants et les saisonniers rapidement",
    "Préparer le plan de formation sécurité de l'année prochaine",
    "Utiliser les reliquats de budget formation en fin d'année",
    "Ce que l'expérience de terrain de nos formateurs change en formation",
]

CONSIGNES_POST = """Tu rédiges un post LinkedIn pour la personne qui publie, au nom de FORMA'ST (profil ci-dessus).
Règles absolues :
1. N'invente rien : aucun chiffre, aucune anecdote, aucun client, aucune obligation réglementaire dont tu n'es pas sûr. Ne dis jamais que tous les formateurs sont sapeurs-pompiers : ce sont des professionnels expérimentés, dont des sapeurs-pompiers.
   Une anecdote ou un détail à fournir par l'auteur s'écrit [À COMPLÉTER : ce qu'il faut ajouter].
2. Première ligne courte qui donne envie de lire la suite, sans « Saviez-vous que ».
3. 600 à 1 300 caractères, paragraphes de une ou deux phrases, vouvoiement, français courant.
4. Pas de lien dans le texte, pas d'emoji en série, au plus trois hashtags à la fin.
5. Aucune vente directe : on apporte un conseil utile. Une seule invitation discrète à échanger, à la fin, au plus.
6. Mots interdits : gratuit, urgent, promo, exceptionnel, garanti, incroyable."""


class PostIA(BaseModel):
    texte: str = Field(description="Le post complet, prêt à relire")
    a_completer: list[str] = Field(description="Informations à ajouter par l'auteur, signalées [À COMPLÉTER : …] dans le texte")


def a_completer(texte: str) -> bool:
    return "[À COMPLÉTER" in (texte or "")


def rediger(sujet: str, format_: str = "conseil", precision: str = "", client=None, utilisateur=None) -> PublicationLinkedIn:
    import anthropic

    from ..models import ProfilEntreprise
    from . import couts_ia
    from .redaction import BudgetIAAtteint

    if couts_ia.budget_atteint():
        raise BudgetIAAtteint("Budget IA du mois atteint : l'IA reprendra le mois prochain (ou relevez le budget dans « Coûts IA »).")
    libelle, consigne = LIBELLES_FORMATS.get(format_, LIBELLES_FORMATS["conseil"])
    auteur = (utilisateur.get_full_name() or utilisateur.get_username()) if utilisateur else "un membre de l'équipe"
    brief = (f"SUJET : {sujet}\nFORMAT : {libelle}. {consigne}\nPRÉCISION DE L'AUTEUR : {precision or 'aucune'}\n"
             f"AUTEUR : {auteur}\nMOIS : {timezone.localdate():%m/%Y}")
    client = client or anthropic.Anthropic()
    rep = client.beta.messages.parse(
        model=settings.CLAUDE_MODEL,
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=[{"type": "text", "text": f"{ProfilEntreprise.get().texte_pour_ia()}\n\n{CONSIGNES_POST}", "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": brief}],
        output_format=PostIA,
    )
    couts_ia.enregistrer(rep, "post", None, utilisateur)
    if rep.parsed_output is None:
        raise RuntimeError(f"Réponse IA incomplète ({rep.stop_reason}).")
    texte = rep.parsed_output.texte.strip()[:3000]
    if not texte:
        raise RuntimeError("L'IA n'a rien rédigé.")
    return PublicationLinkedIn.objects.create(utilisateur=utilisateur, texte=texte)
