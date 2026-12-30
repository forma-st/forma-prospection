"""Contenu des aides à la vente : découverte BEBEDC, objections, négociation, argumentation.

Rédigé pour FORMA'ST, avec nos mots. La partie négociation reprend des techniques connues
(inspirées de Chris Voss, « Ne coupez jamais la poire en deux », 2016) sans recopier le livre.
Les seules références réglementaires citées sont des articles du Code du travail, vérifiables.
Les preuves (clients, chiffres) ne sont jamais inventées : `[À COMPLÉTER : …]`.
"""

# ---- Découverte : BEBEDC ----
# (clé, lettre, titre, ce qu'on cherche, questions)
BEBEDC = [
    ("besoin", "B", "Besoin",
     "Ce qu'il faut former, pourquoi maintenant, et ce qui se passe si rien n'est fait.",
     ["Qu'est-ce qui vous amène à regarder la formation en ce moment ?",
      "Combien de personnes sont concernées, et sur quels postes ?",
      "Où en sont vos secouristes : formés, à recycler, à remplacer ?",
      "Qu'est-ce qui vous inquiète le plus si rien ne change ?"]),
    ("environnement", "E", "Environnement",
     "Le site, les contraintes d'organisation, l'historique avec la formation.",
     ["Comment s'organisent vos équipes : horaires, roulements, plusieurs sites ?",
      "Comment s'est passée votre dernière formation sécurité ?",
      "Avez-vous une salle sur place, ou faut-il l'organiser ailleurs ?",
      "Un document unique ou un audit récent a-t-il pointé quelque chose ?"]),
    ("budget", "B", "Budget",
     "Le montant prévu, qui paie, et si un financement entre en jeu.",
     ["Comment ce type de formation est-il budgété chez vous ?",
      "Passez-vous par votre OPCO, ou sur le plan de développement des compétences ?",
      "Quel ordre de grandeur aviez-vous en tête ?"]),
    ("echeance", "É", "Échéance",
     "Pour quand, et ce qui fixe cette date.",
     ["Pour quand faut-il que ce soit fait ?",
      "Qu'est-ce qui fixe cette date : un audit, une ouverture, une échéance de recyclage ?",
      "Quelles périodes sont à éviter pour vos équipes ?"]),
    ("decideurs", "D", "Décideurs",
     "Qui décide, qui influence, qui signe, et comment.",
     ["En dehors de vous, qui participe à la décision ?",
      "Comment se passe une décision comme celle-ci, de la demande à la signature ?",
      "Qu'est-ce qui sera important pour la personne qui signe ?"]),
    ("concurrence", "C", "Concurrence",
     "Les autres options : un organisme en place, d'autres devis, le faire en interne, ne rien faire.",
     ["Travaillez-vous déjà avec un organisme ? Qu'est-ce qui vous plaît, et qu'est-ce qui manque ?",
      "Consultez-vous d'autres organismes pour ce projet ?",
      "Qu'est-ce qui ferait pencher la balance d'un côté ?"]),
]
CLES_BEBEDC = [c for c, *_ in BEBEDC]


def decouverte_remplie(d: dict) -> int:
    """Nombre de rubriques BEBEDC renseignées."""
    return sum(1 for k in CLES_BEBEDC if (d or {}).get(k, "").strip())


# ---- Objections fréquentes ----
# Chaque réponse suit le même fil : accueillir sans contredire, nommer ce qu'on entend, poser une question ouverte.
OBJECTIONS = [
    {"cle": "prestataire", "objection": "On a déjà un organisme.",
     "comprendre": "Rien n'est perdu : la personne est satisfaite, ou n'a pas envie de changer. Cherchez ce qui manque, sans critiquer l'autre organisme.",
     "reponse": "« Très bien, ça veut dire que la sécurité est prise au sérieux chez vous. Qu'est-ce qui vous plaît le plus dans ce qu'ils font ? »",
     "question": "« Et s'il y avait une chose à améliorer, ce serait quoi : les dates, les délais, le contenu ? »",
     "court": "Demandez ce qui leur plaît, puis la seule chose qu'ils amélioreraient."},
    {"cle": "budget", "objection": "On n'a pas le budget.",
     "comprendre": "Souvent « pas maintenant » ou « pas prévu ». Vérifiez l'échéance et les financements possibles.",
     "reponse": "« J'entends que le budget de cette année est déjà engagé. »",
     "question": "« Comment avez-vous financé vos dernières formations sécurité ? Et quand se prépare le budget de l'an prochain ? »",
     "court": "Nommez la contrainte, puis demandez comment c'est financé d'habitude et quand se prépare le budget suivant."},
    {"cle": "cher", "objection": "C'est trop cher.",
     "comprendre": "Comparé à quoi ? Ne baissez pas le prix d'emblée : faites préciser la référence.",
     "reponse": "« On dirait que le montant vous a surpris. »",
     "question": "« Par rapport à quoi le trouvez-vous élevé ? Qu'est-ce qui devrait figurer dans la proposition pour qu'elle vaille ce prix ? »",
     "court": "Faites préciser la comparaison. Aucune remise sans contrepartie (nombre de groupes, dates, engagement)."},
    {"cle": "documentation", "objection": "Envoyez-moi une documentation.",
     "comprendre": "Parfois une façon polie d'écourter. Acceptez, mais rendez l'envoi utile et prévoyez la suite.",
     "reponse": "« Avec plaisir. Pour vous envoyer la bonne, est-ce que je peux vous poser deux questions ? »",
     "question": "« Combien de personnes seraient concernées, et pour quand ? Je vous rappelle jeudi pour en parler, ça vous va ? »",
     "court": "Acceptez, posez deux questions pour cibler l'envoi, fixez le rappel tout de suite."},
    {"cle": "direction", "objection": "Je dois en parler à ma direction.",
     "comprendre": "Un autre décideur existe (rubrique D de la découverte). Aidez votre interlocuteur à porter le projet.",
     "reponse": "« C'est normal pour une décision comme celle-ci. »",
     "question": "« Qu'est-ce qui sera important pour votre direction ? Qu'est-ce qui vous aiderait à lui présenter le projet ? »",
     "court": "Demandez ce qui comptera pour la direction et proposez une synthèse d'une page à transmettre."},
    {"cle": "temps", "objection": "Mes équipes n'ont pas le temps de partir en formation.",
     "comprendre": "Une contrainte d'organisation, pas un refus. Parlez sessions sur site, dates découpées, petits groupes.",
     "reponse": "« Vous ne pouvez pas vous passer de vos équipes sur le terrain, je comprends. »",
     "question": "« Quel format gênerait le moins l'activité : sur site, en demi-journées, hors période chargée ? »",
     "court": "Proposez le format le moins gênant : sur site, demi-journées, hors saison haute."},
    {"cle": "interne", "objection": "On le fait en interne.",
     "comprendre": "Vérifiez de quelle formation il s'agit : certaines demandent un formateur habilité (SST : réseau INRS).",
     "reponse": "« C'est une bonne chose d'avoir les compétences en interne. »",
     "question": "« Comment gérez-vous les recyclages et les nouveaux arrivants ? Qui forme quand votre référent est absent ? »",
     "court": "Demandez comment sont gérés recyclages, nouveaux arrivants et absences du référent."},
    {"cle": "rappeler", "objection": "Rappelez-moi plus tard.",
     "comprendre": "Prenez un rendez-vous précis, sinon le rappel n'aboutira pas.",
     "reponse": "« Bien sûr. »",
     "question": "« Mardi à 10 h ou jeudi à 14 h, qu'est-ce qui vous arrange le mieux ? »",
     "court": "Proposez deux créneaux précis et notez-le dans l'agenda."},
    {"cle": "pas_concerne", "objection": "On n'est pas concernés.",
     "comprendre": "La personne ne voit pas l'obligation ou le risque. Restez factuel, sans faire peur.",
     "reponse": "« D'accord. Est-ce que je peux vous demander comment vous organisez les premiers secours aujourd'hui ? »",
     "question": "« Si quelqu'un se blesse demain dans vos locaux, qui intervient en attendant les secours ? »",
     "court": "Demandez qui intervient en cas d'accident aujourd'hui. Rappel : premiers secours (C. trav. R4224-15), exercices d'évacuation tous les 6 mois (R4227-39)."},
]
OBJECTIONS_PAR_CLE = {o["cle"]: o for o in OBJECTIONS}


# ---- Négociation : techniques, avec nos mots ----
# (titre, en une phrase, comment faire, exemple chez FORMA'ST)
NEGOCIATION = [
    ("Écouter d'abord",
     "Le but de la conversation est de comprendre ce que l'autre veut vraiment, pas de placer son argumentaire.",
     "Parlez peu, laissez des silences, notez les mots exacts de la personne.",
     "Pendant la découverte, comptez : si vous parlez plus de la moitié du temps, posez une question et taisez-vous."),
    ("Le miroir",
     "Répéter les trois derniers mots importants, sur un ton interrogatif, pour faire développer.",
     "Répétez, puis attendez au moins quatre secondes sans rien ajouter.",
     "« … surtout avec le turnover. » → « Le turnover ? » La personne explique d'elle-même son vrai problème."),
    ("Nommer l'émotion",
     "Mettre un mot sur ce que la personne ressent désamorce la tension et montre qu'on a compris.",
     "Commencez par « On dirait que… », « J'ai l'impression que… », jamais par « Je comprends que vous… ».",
     "« On dirait que la dernière formation n'a pas laissé un bon souvenir à vos équipes. »"),
    ("Désamorcer d'avance",
     "Dire soi-même, avant l'autre, les reproches qu'il pourrait faire. Ils perdent leur poids.",
     "Listez les deux ou trois critiques probables et formulez-les dès l'ouverture.",
     "« Vous allez sans doute trouver qu'on arrive tard dans votre calendrier, et que notre devis n'est pas le moins cher. »"),
    ("Les questions « comment » et « qu'est-ce que »",
     "Des questions ouvertes qui font réfléchir l'autre à votre problème, sans le braquer.",
     "Évitez « pourquoi » (ressenti comme un reproche) et les questions fermées. Commencez par « Comment » ou « Qu'est-ce que ».",
     "« Comment voyez-vous l'organisation des groupes ? » « Qu'est-ce qui vous empêcherait de signer ce mois-ci ? »"),
    ("Chercher le « c'est exactement ça »",
     "Un « oui » poli ne vaut rien. Le vrai accord arrive quand la personne reconnaît sa situation dans vos mots.",
     "Résumez sa situation, ses contraintes et ce qu'elle veut, jusqu'à obtenir « c'est exactement ça ».",
     "« Si je résume : 12 salariés à former avant l'audit de mars, sans arrêter l'atelier, et la direction veut un seul interlocuteur. »"),
    ("La question qui appelle un « non »",
     "Dire « non » rassure : on se sent maître de la décision. On répond plus volontiers.",
     "Tournez la question pour que « non » fasse avancer.",
     "« Est-ce que ce serait une mauvaise idée de caler une date avant les vacances ? » « Avez-vous renoncé au projet ? » (pour une relance sans réponse)."),
    ("Ne pas couper la poire en deux",
     "Une remise à mi-chemin récompense la pression et abîme le prix pour la suite.",
     "Chaque concession contre une contrepartie, de plus en plus petite, puis une dernière avec un montant précis (pas rond).",
     "« Je peux faire un geste si on regroupe les deux sites sur la même semaine. » Puis « 1 865 € HT, c'est notre meilleure proposition. »"),
    ("Le ton de voix",
     "Le ton compte autant que les mots, surtout au téléphone.",
     "Voix posée et grave pour les moments délicats ; ton souriant et détendu le reste du temps. Parlez plus lentement que d'habitude.",
     "Annoncer un prix : voix calme, une phrase, puis silence."),
]
SOURCE_NEGOCIATION = "Techniques inspirées de Chris Voss, « Ne coupez jamais la poire en deux » (2016), réécrites pour nos ventes de formation."


# ---- Argumenter ----
SONCAS = [
    ("S", "Sécurité", "Peur du risque, besoin d'être couvert.", "Conformité au Code du travail, formateurs habilités, attestations remises."),
    ("O", "Orgueil", "Envie d'être reconnu, de bien faire.", "Une démarche sécurité dont l'établissement peut être fier auprès des équipes."),
    ("N", "Nouveauté", "Attiré par ce qui change.", "Mises en situation réalistes, matériel récent."),
    ("C", "Confort", "Veut que ce soit simple.", "Un seul interlocuteur, formation sur site, documents administratifs fournis."),
    ("A", "Argent", "Regarde d'abord le coût.", "Groupes complets, sessions sur site sans frais de déplacement des salariés, financements possibles."),
    ("S", "Sympathie", "Achète à quelqu'un en qui il a confiance.", "Un formateur attitré, joignable, qui connaît le site."),
]
CAP = [
    ("C", "Caractéristique", "Ce que c'est.", "Formation SST sur votre site, groupes de 4 à 10."),
    ("A", "Avantage", "Ce que ça change pour lui.", "Vos équipes ne se déplacent pas, l'atelier tourne."),
    ("P", "Preuve", "Ce qui le démontre.", "[À COMPLÉTER : référence client citable de la fiche profil, ou chiffre vérifié]"),
]

# ---- Journée type (recommandée) ----
# (début, fin, où, quoi)
ROUTINE = [
    ("08:30", "08:50", "Ma journée", "Réponses reçues, e-mails à valider. Cinq minutes, pas plus."),
    ("09:00", "10:30", "Feuille d'appels", "Bloc d'appels sans interruption, l'heure où l'on joint bien les décideurs."),
    ("10:30", "11:00", "Affaires", "Devis à envoyer, prochaine action sur chaque affaire touchée."),
    ("11:00", "16:00", "Agenda", "Rendez-vous, préparation des devis."),
    ("16:00", "16:45", "Feuille d'appels", "Deuxième essai des injoignables du matin."),
    ("16:45", "17:00", "Ma journée", "Tout noter, vérifier que demain est prêt."),
]
RITUELS = [
    ("Lundi", "30 min, avec Steven", "Pilotage : points à décider, impayés, affaires qui dorment."),
    ("Vendredi", "15 min", "Équipe et Statistiques : appels, RDV et devis de la semaine. Puis 20 min de jeu de rôle sur les objections entendues."),
]

# ---- Se former ----
FORMATIONS = [
    ("Coaching sur vos vrais appels", "Trois ou quatre séances avec un formateur commercial indépendant qui écoute vos appels et vos rendez-vous. Financement OPCO possible, à vérifier."),
    ("Formation courte en prospection téléphonique B2B", "Deux jours avec mises en situation, par exemple auprès de la CCI de votre département ou d'un organisme national."),
    ("Un livre", "« Ne coupez jamais la poire en deux », Chris Voss : la négociation et les objections. Les techniques sont résumées dans l'onglet Négocier."),
    ("Jeu de rôle hebdomadaire", "20 minutes le vendredi avec Steven, sur les objections entendues dans la semaine (comptées ci-dessus)."),
]


def creneau_routine(heure: str) -> int | None:
    """Indice du créneau de la journée type en cours à l'heure « HH:MM », ou None."""
    for i, (debut, fin, *_r) in enumerate(ROUTINE):
        if debut <= heure < fin:
            return i
    return None


def aide_etape(etape: str) -> str:
    """Onglet du guide le plus utile à l'étape de l'affaire."""
    return {"qual": "decouvrir", "prop": "argumenter", "devis": "objections", "nego": "negocier"}.get(etape, "objections")


# Reconquête : quoi dire selon le motif de relance, et réponses courtes aux objections les plus fréquentes.
RECONQUETE = [
    {"cle": "recyclage", "titre": "Recyclage dépassé",
     "ouverture": "« Vos équipes ont suivi une formation avec nous. Le recyclage est à prévoir : on cale une date ? »",
     "question": "Combien de personnes sont concernées, et y a-t-il des nouveaux arrivants ?",
     "objections": [
         ("« On verra plus tard. »", "Proposez de bloquer une date sans engagement : « Je vous réserve le 12 ou le 19 ? Vous pourrez la déplacer. »"),
         ("« On a changé de prestataire. »", "« Qu'est-ce qui vous a manqué chez nous ? » Écoutez, notez, puis proposez un exercice d'évacuation ou un public non couvert."),
     ]},
    {"cle": "sans_achat", "titre": "Ancien client sans achat récent",
     "ouverture": "« Nous avons déjà travaillé ensemble. Qu'est-ce qui a changé chez vous depuis ? »",
     "question": "Qui s'occupe aujourd'hui de la formation sécurité, et qu'avez-vous prévu cette année ?",
     "objections": [
         ("« Pas de budget. »", "« Votre OPCO peut parfois prendre en charge : je vous aide à le vérifier. » Proposez aussi un format court."),
         ("« Ce n'est plus moi qui gère. »", "Demandez le nom de la bonne personne et l'autorisation de dire qu'il vous envoie."),
     ]},
    {"cle": "devis", "titre": "Devis sans suite",
     "ouverture": "« Nous vous avions envoyé un devis. Le besoin est-il toujours là ? »",
     "question": "Qu'est-ce qui a bloqué : le prix, les dates, la décision ?",
     "objections": [
         ("« C'était trop cher. »", "Revoyez le format plutôt que le prix : groupes plus grands, demi-journée, intra sur site."),
         ("« Le projet est reporté. »", "« À quelle date en reparle-t-on ? » Notez-la : la relance revient toute seule dans Ma journée."),
     ]},
]
