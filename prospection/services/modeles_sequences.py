"""Bibliothèque de séquences prêtes à l'emploi, création par l'IA, aperçu et contrôle des variables.

Les modèles ne citent que des faits du profil FORMA'ST (SST et MAC SST, incendie et évacuation, gestes et postures,
UMFI, formateurs expérimentés dont des sapeurs-pompiers). Ils sont copiés dans une séquence que vous modifiez librement.
"""

from __future__ import annotations

import re
import string

from pydantic import BaseModel, Field

from ..models import Compte, EtapeSequence, Sequence

VARIABLES = [
    ("salutation", "Bonjour Prénom Nom, (ou Bonjour,)"), ("prenom", "Prénom du contact"), ("nom", "Nom du contact"),
    ("entreprise", "Nom de l'entreprise"), ("ville", "Ville"), ("besoin_sst", "Nombre de SST conseillé"),
    ("signal", "Signal principal de la fiche"), ("signature", "Votre signature"),
    ("rappel_formation", "Reconquête : « Votre dernière formation avec nous : … »"), ("recyclage", "Reconquête : formation à recycler"),
    ("rappel_devis", "Reconquête : « Nous vous avions adressé un devis en … »"),
]
NOMS_VARIABLES = {v for v, _ in VARIABLES}

FIN = "\n\nBien cordialement,\n{signature}"


def _e(corps: str) -> str:
    return "{salutation}\n\n" + corps.strip() + FIN


# (clé, nom, description, mode, [(type, délai, canal, objet, corps, intitulé)])
MODELES = [
    ("petite_enfance", "Crèches et petite enfance", "Crèches, micro-crèches, multi-accueil : évacuation des tout-petits, premiers secours, portage",
     "premier", [
         ("email", 0, "email", "Évacuation et premiers secours dans votre structure", _e("""
Dans une crèche, l'évacuation ne ressemble à aucune autre : des enfants qui ne marchent pas encore, des siestes, une équipe réduite en début et en fin de journée.

FORMA'ST forme vos équipes à l'incendie et à l'évacuation, au secourisme (SST et recyclage MAC SST) et aux gestes et postures, utiles quand on porte des enfants toute la journée. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Seriez-vous d'accord pour un échange de 15 minutes ?""")),
         ("appel", 3, "", "", "", "Appeler la direction : dernier exercice d'évacuation, nombre de SST, douleurs de dos dans l'équipe"),
         ("email", 4, "relance", "RE: Évacuation et premiers secours dans votre structure", _e("""
Je reviens vers vous au sujet de la sécurité de {entreprise}. Nous pouvons former l'équipe sur place, sur une journée pédagogique ou en deux demi-journées.

Est-ce le bon moment, ou préférez-vous que je vous recontacte plus tard ?""")),
         ("tache", 7, "", "", "", "Décider : « Pas maintenant » avec une date de reprise, ou écarter"),
     ]),
    ("hotellerie", "Hôtels et restaurants", "Clients la nuit, cuisines, équipes saisonnières : incendie, évacuation, SST", "premier", [
        ("email", 0, "email", "Sécurité incendie et secourisme de vos équipes", _e("""
Dans un hôtel ou un restaurant, un départ de feu arrive souvent en cuisine, et une évacuation peut avoir lieu la nuit avec du public. Les équipes changent vite, surtout en saison.

FORMA'ST forme à l'incendie et à l'évacuation, au secourisme (SST et MAC SST) et aux gestes et postures. Notre unité mobile se déplace pour des exercices sur feux réels. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Pouvons-nous en parler 15 minutes, avant votre prochaine saison ?""")),
        ("appel", 3, "", "", "", "Appeler : effectif en saison, dernier exercice, SST en poste le soir"),
        ("email", 4, "relance", "RE: Sécurité incendie et secourisme de vos équipes", _e("""
Je me permets de revenir vers vous. Si le sujet n'est pas d'actualité, dites-le-moi simplement.

Sinon, je peux vous proposer des dates avant l'arrivée des saisonniers.""")),
    ]),
    ("saison", "Saison touristique : campings, clubs, loisirs", "Saisonniers recrutés au printemps : accueil sécurité, évacuation, SST avant l'ouverture", "premier", [
        ("email", 0, "email", "Vos saisonniers formés avant l'ouverture", _e("""
Chaque printemps, vous accueillez de nouvelles recrues : animation, accueil, entretien, restauration. Le Code du travail demande de former chaque nouvel embauché à la sécurité (article L4141-2). Avec des familles sur le site, savoir donner l'alerte, évacuer et porter les premiers secours compte dès le premier jour.

FORMA'ST forme sur votre site, avant l'ouverture : évacuation et manipulation des extincteurs, secourisme (SST), gestes et postures. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Quand arrivent vos saisonniers cette année ? Je peux vous proposer une date juste après.""")),
        ("appel", 3, "", "", "", "Appeler : date d'ouverture, nombre de saisonniers, SST en poste, dernier exercice d'évacuation"),
        ("email", 4, "relance", "RE: Vos saisonniers formés avant l'ouverture", _e("""
Je reviens vers vous avant le début de saison. Nous calons les sessions sur l'arrivée de vos équipes, en petits groupes, sur votre site. Le SST initial dure deux jours (14 heures).

Souhaitez-vous que je vous propose une date ?""")),
        ("email", 7, "relance", "Dernière question avant la saison", _e("""
Dernier message de ma part sur ce sujet. Si la formation de vos saisonniers est déjà prévue, tant mieux.

Sinon, un simple « oui » en réponse et je vous rappelle pour fixer une date.""")),
    ]),
    ("logistique", "Entrepôts et transport", "Manutention, quais, équipes postées : gestes et postures, SST, incendie", "premier", [
        ("email", 0, "email", "Manutention et secourisme sur votre site", _e("""
Sur un site logistique, les ports de charge et les gestes répétés pèsent sur les équipes. Les équipes postées ont aussi besoin d'un SST présent à chaque poste.

FORMA'ST forme aux gestes et postures, au secourisme (SST et MAC SST) et à l'incendie. Nos formateurs, professionnels expérimentés de la sécurité dont des sapeurs-pompiers, interviennent sur votre site, par petits groupes.

Seriez-vous d'accord pour un échange de 15 minutes ?""")),
        ("appel", 3, "", "", "", "Appeler le responsable de site ou QSE : effectif par équipe, SST par poste, recyclages à venir"),
        ("email", 4, "relance", "RE: Manutention et secourisme sur votre site", _e("""
Je reviens vers vous au sujet des formations de {entreprise}. Nous organisons les sessions selon vos horaires d'équipe, y compris tôt le matin.

Est-ce le bon moment pour en parler ?""")),
        ("linkedin", 3, "", "", "", "Repérer le responsable QSE ou RH sur LinkedIn et l'ajouter à la fiche (à la main)"),
    ]),
    ("industrie", "Sites industriels", "Risques incendie, équipiers d'intervention, SST : exercices sur feux réels", "premier", [
        ("email", 0, "email", "Équipiers incendie et SST de votre site", _e("""
Sur un site industriel, vos équipiers doivent savoir intervenir vite sur un départ de feu, et vos SST réagir à un accident.

FORMA'ST forme à l'incendie et à l'évacuation, avec une unité mobile qui se déplace sur votre site pour des exercices sur feux réels, au secourisme (SST et MAC SST) et aux gestes et postures. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Pouvons-nous en parler 15 minutes ?""")),
        ("appel", 3, "", "", "", "Appeler le responsable HSE : équipiers formés, date du dernier exercice, recyclages SST"),
        ("email", 4, "relance", "RE: Équipiers incendie et SST de votre site", _e("""
Je reviens vers vous au sujet de {entreprise}. Une demi-journée suffit pour un exercice sur feux réels avec notre unité mobile, sans immobiliser vos équipes.

Souhaitez-vous que je vous propose des dates ?""")),
    ]),
    ("btp", "BTP", "Chantiers, équipes dispersées : SST, gestes et postures", "premier", [
        ("email", 0, "email", "Secourisme et gestes et postures pour vos chantiers", _e("""
Sur un chantier, les secours mettent du temps à arriver. Un sauveteur secouriste du travail dans chaque équipe fait la différence.

FORMA'ST forme au secourisme (SST et recyclage MAC SST), aux gestes et postures et à l'incendie. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers. Nous adaptons les dates à vos plannings de chantier.

Seriez-vous d'accord pour un échange de 15 minutes ?""")),
        ("appel", 3, "", "", "", "Appeler : nombre d'équipes, SST par équipe, recyclages à prévoir"),
        ("email", 4, "relance", "RE: Secourisme et gestes et postures pour vos chantiers", _e("""
Je reviens vers vous. Les périodes creuses sont souvent le bon moment pour former les équipes.

Voulez-vous que je vous propose des dates ?""")),
    ]),
    ("commerce", "Commerces et réseaux de magasins", "Public, rotation du personnel, plusieurs sites : incendie, évacuation, SST", "premier", [
        ("email", 0, "email", "Évacuation et secourisme dans vos magasins", _e("""
Dans un magasin, vos équipes doivent pouvoir évacuer le public et réagir à un malaise, avec un personnel qui change souvent.

FORMA'ST forme à l'incendie et à l'évacuation, au secourisme (SST et MAC SST) et aux gestes et postures. Nous intervenons partout en France avec un interlocuteur unique pour tous vos sites.

Pouvons-nous en parler 15 minutes ?""")),
        ("appel", 3, "", "", "", "Appeler : nombre de sites, personne qui décide des formations, calendrier"),
        ("email", 4, "relance", "RE: Évacuation et secourisme dans vos magasins", _e("""
Je reviens vers vous au sujet de vos sites. Nous pouvons planifier les sessions en dehors des périodes chargées.

Est-ce le bon moment pour en parler ?""")),
    ]),
    ("collectivite", "Collectivités et bailleurs", "Agents, écoles, équipements recevant du public : SST, incendie, évacuation", "brouillon", [
        ("email", 0, "email", "Formations sécurité de vos agents", _e("""
Vos agents travaillent dans des lieux très différents : écoles, équipements sportifs, services techniques. Chacun doit savoir réagir à un accident et évacuer un bâtiment.

FORMA'ST forme au secourisme (SST et MAC SST), à l'incendie et à l'évacuation et aux gestes et postures. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers. Nous répondons aussi aux consultations publiques.

Seriez-vous d'accord pour un échange de 15 minutes ?""")),
        ("appel", 4, "", "", "", "Appeler le service RH ou prévention : plan de formation, calendrier budgétaire"),
        ("email", 5, "relance", "RE: Formations sécurité de vos agents", _e("""
Je reviens vers vous. Si votre plan de formation est en préparation, je peux vous transmettre une proposition pour l'an prochain.

Est-ce utile ?""")),
    ]),
    ("nouveau_site", "Nouvel établissement", "Ouverture ou déménagement récent : tout est à organiser", "premier", [
        ("email", 0, "email", "Sécurité de votre nouvel établissement", _e("""
Un nouvel établissement, c'est une équipe à former : qui guide l'évacuation, qui intervient sur un départ de feu, qui porte secours.

FORMA'ST forme à l'incendie et à l'évacuation, au secourisme (SST et MAC SST) et aux gestes et postures. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Pouvons-nous en parler 15 minutes ?""")),
        ("appel", 3, "", "", "", "Appeler : date d'ouverture, effectif, consignes incendie déjà en place"),
        ("email", 4, "relance", "RE: Sécurité de votre nouvel établissement", _e("""
Je reviens vers vous au sujet de {entreprise}. Nous pouvons organiser un premier exercice d'évacuation dès les premières semaines.

Est-ce le bon moment ?""")),
    ]),
    ("recyclage_client", "Clients : recyclage MAC SST", "Clients formés il y a près de deux ans : recyclage et autres formations", "brouillon", [
        ("email", 0, "email", "Recyclage de vos sauveteurs secouristes", _e("""
Le certificat SST se maintient par un recyclage (MAC SST) tous les 24 mois. Vos salariés formés avec nous arrivent bientôt à cette échéance.

Nous pouvons planifier la session avec vous, et en profiter pour former de nouveaux salariés, ou organiser un exercice d'évacuation le même jour.

Quelles dates vous conviendraient ?""")),
        ("appel", 5, "", "", "", "Appeler le client : dates du recyclage, nouveaux arrivants à former"),
    ]),
    ("prescripteur", "Partenaires prescripteurs", "Experts-comptables, courtiers, installateurs : proposer un partenariat", "brouillon", [
        ("email", 0, "email", "Formations sécurité pour vos clients", _e("""
Vos clients vous interrogent peut-être sur leurs obligations de formation à la sécurité : secourisme, incendie, évacuation.

FORMA'ST forme au secourisme (SST et MAC SST), à l'incendie et à l'évacuation et aux gestes et postures, partout en France. Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.

Seriez-vous ouvert à un échange de 15 minutes, pour voir comment nous pourrions aider vos clients ensemble ?""")),
        ("appel", 4, "", "", "", "Appeler : type de clients, besoins entendus, façon de travailler ensemble"),
        ("tache", 7, "", "", "", "Si intérêt : envoyer une présentation courte et noter le partenaire sur sa fiche"),
    ]),
]
# Les e-mails n'ont pas d'intitulé : on complète chaque étape à six champs.
MODELES = [(cle, nom, desc, mode, [tuple(e) + ("",) * (6 - len(e)) for e in etapes]) for cle, nom, desc, mode, etapes in MODELES]

# Les textes d'origine restent dans MODELES_ORIGINAUX (corrections des séquences déjà créées) ; chaque premier e-mail reçoit
# le rappel réglementaire.
MODELES_ORIGINAUX = MODELES


def _avec_rappel(etapes: list) -> list:
    from ..formulations import ajouter_rappel
    out, premier = [], True
    for type_, delai, canal, objet, corps, intitule in etapes:
        if type_ == "email" and premier:
            corps, premier = ajouter_rappel(corps), False
        out.append((type_, delai, canal, objet, corps, intitule))
    return out


MODELES = [(cle, nom, desc, mode, _avec_rappel(etapes)) for cle, nom, desc, mode, etapes in MODELES_ORIGINAUX]

PAR_CLE = {m[0]: m for m in MODELES}


class VariablesInconnues(ValueError):
    pass


def variables_inconnues(*textes: str) -> list[str]:
    """Les {variables} qui ne seront pas remplacées (fautes de frappe, accolades isolées)."""
    trouvees = []
    for t in textes:
        try:
            noms = [champ for _, champ, _, _ in string.Formatter().parse(t or "") if champ is not None]
        except ValueError:
            return ["accolade non fermée"]
        trouvees += [n or "{}" for n in noms if n not in NOMS_VARIABLES]
    return sorted(set(trouvees))


def _creer(nom: str, description: str, mode: str, etapes: list) -> Sequence:
    base, n = nom[:110], 2
    while Sequence.objects.filter(nom=nom).exists():
        nom, n = f"{base} ({n})", n + 1
    s = Sequence.objects.create(nom=nom, description=description[:255], mode_validation=mode)
    for i, (type_, delai, canal, objet, corps, intitule) in enumerate(etapes, start=1):
        EtapeSequence.objects.create(sequence=s, ordre=i, type=type_, delai_jours=delai, canal_redaction=canal or "email",
                                     objet=objet[:200], corps=corps, intitule=intitule[:200])
    return s


def creer_depuis_modele(cle: str) -> Sequence:
    _, nom, desc, mode, etapes = PAR_CLE[cle]
    return _creer(nom, desc, mode, etapes)


def dupliquer(s: Sequence) -> Sequence:
    etapes = [(e.type, e.delai_jours, e.canal_redaction, e.objet, e.corps, e.intitule) for e in s.etapes.order_by("ordre")]
    return _creer(f"{s.nom} (copie)", s.description, s.mode_validation, etapes)


def comptes_apercu(s: Sequence, limite: int = 15) -> list[Compte]:
    """Prospects pour l'aperçu : inscrits à la séquence, puis prospects récents qui ont un contact."""
    ids = list(s.inscriptions.values_list("contact__compte_id", flat=True)[:limite])
    autres = Compte.objects.filter(contacts__isnull=False).exclude(pk__in=ids).exclude(statut__in=["Opposé", "Écarté"]) \
        .distinct().order_by("-id").values_list("pk", flat=True)[:limite]
    ordre = ids + [i for i in autres if i not in ids]
    par_id = Compte.objects.in_bulk(ordre[:limite])
    return [par_id[i] for i in ordre[:limite] if i in par_id]


def apercu(s: Sequence, c: Compte, utilisateur=None) -> list[dict]:
    """Chaque e-mail tel qu'il partirait pour ce prospect (variables, signature et mention d'information comprises)."""
    from . import messagerie
    from .sequences import contact_pour, rediger_etape
    k = contact_pour(s, c)
    if not k:
        return []
    boite = messagerie.boite_par_defaut(utilisateur)
    res = []
    for e in s.etapes.order_by("ordre"):
        if e.type != "email":
            continue
        objet, corps = rediger_etape(e, k)
        res.append({"etape": e, "objet": objet, "corps": messagerie.finaliser_signature(corps, boite, utilisateur), "contact": k})
    return res


# ------------------------------------------------------------------ création par l'IA


class EtapeIA(BaseModel):
    type: str = Field(description="email, appel, linkedin ou tache")
    delai_jours: int = Field(description="Jours après l'étape précédente (0 pour la première)")
    objet: str = Field(description="Objet de l'e-mail, 70 caractères au plus ; vide si ce n'est pas un e-mail")
    corps: str = Field(description="Corps de l'e-mail avec les variables ; vide si ce n'est pas un e-mail")
    intitule: str = Field(description="Pour un appel, LinkedIn ou une tâche : ce qu'il faut faire, en une phrase ; vide pour un e-mail")


class SequenceIA(BaseModel):
    nom: str = Field(description="Nom court de la séquence")
    description: str = Field(description="Une phrase : pour qui, et quel angle")
    etapes: list[EtapeIA]


CONSIGNES_SEQUENCE = """Tu conçois une séquence de prospection pour FORMA'ST, à partir du profil ci-dessus et du brief.
- Écris {salutation} sur la première ligne de chaque e-mail, et termine par « Bien cordialement, » puis {signature} sur la ligne suivante.
- Variables autorisées, et seulement celles-ci : {salutation} {prenom} {nom} {entreprise} {ville} {besoin_sst} {signal} {signature}. Aucune autre accolade.
- Ne cite que des formations et des faits du profil. N'invente aucun chiffre, aucune obligation réglementaire précise, aucune référence client : écris [À COMPLÉTER : …] si une information manque.
- E-mails de 60 à 150 mots, vouvoiement, phrases courtes, une seule question à la fin. Relances plus courtes que le premier e-mail, objet « RE: » suivi de l'objet du premier.
- Les étapes LinkedIn sont des tâches manuelles pour l'utilisateur : jamais de message automatique.
- N'ajoute ni mention RGPD ni lien de désinscription : le logiciel les ajoute."""

TYPES_IA = {"email", "appel", "linkedin", "tache"}


def _nettoyer(texte: str) -> str:
    """Remplace les variables non prévues par un champ à compléter, pour que rien ne parte avec des accolades."""
    def remplacer(m):
        return m.group(0) if m.group(1) in NOMS_VARIABLES else f"[À COMPLÉTER : {m.group(1)}]"
    return re.sub(r"\{([^{}]*)\}", remplacer, texte or "")


def generer_ia(cible: str, angle: str = "", nb_emails: int = 3, client=None, utilisateur=None) -> Sequence:
    import anthropic
    from django.conf import settings

    from ..models import ProfilEntreprise
    from . import couts_ia
    from .redaction import BudgetIAAtteint

    if couts_ia.budget_atteint():
        raise BudgetIAAtteint("Budget IA du mois atteint : l'IA reprendra le mois prochain (ou relevez le budget dans « Coûts IA »).")
    nb_emails = max(1, min(int(nb_emails or 3), 4))
    brief = (f"CIBLE : {cible}\nANGLE ou consigne : {angle or 'aucun'}\nNOMBRE D'E-MAILS : {nb_emails}, "
             "avec un appel entre deux e-mails et une tâche de décision à la fin.")
    client = client or anthropic.Anthropic()
    rep = client.beta.messages.parse(
        model=settings.CLAUDE_MODEL,
        max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=[{"type": "text", "text": f"{ProfilEntreprise.get().texte_pour_ia()}\n\n{CONSIGNES_SEQUENCE}", "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": brief}],
        output_format=SequenceIA,
    )
    couts_ia.enregistrer(rep, "sequence", None, utilisateur)
    if rep.parsed_output is None:
        raise RuntimeError(f"Réponse IA incomplète ({rep.stop_reason}).")
    m: SequenceIA = rep.parsed_output
    etapes, premier = [], True
    for e in m.etapes[:10]:
        t = e.type if e.type in TYPES_IA else "tache"
        if t == "email":
            corps = _nettoyer(e.corps).strip()
            if "{salutation}" not in corps:
                corps = "{salutation}\n\n" + corps
            if "{signature}" not in corps:
                corps += "\n\n{signature}"
            etapes.append(("email", max(0, e.delai_jours), "email" if premier else "relance", _nettoyer(e.objet), corps, ""))
            premier = False
        else:
            etapes.append((t, max(0, e.delai_jours), "", "", "", e.intitule or e.corps))
    if not etapes:
        raise RuntimeError("L'IA n'a proposé aucune étape.")
    # Chaque e-mail créé par l'IA est relu avant envoi.
    return _creer(m.nom or f"Séquence {cible}", m.description or cible, "brouillon", etapes)
