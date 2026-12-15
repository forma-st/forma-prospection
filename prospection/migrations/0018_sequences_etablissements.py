from django.db import migrations

# Séquences pour les bases importées (EHPAD, foyers…) : faits issus du profil FORMA'ST uniquement.
REPRISE_1 = """{salutation}

Nous avions échangé il y a quelque temps au sujet des formations sécurité de {entreprise}.

Je reviens vers vous pour faire le point. Vos besoins ont peut-être changé depuis : nouvelles équipes, recyclages SST à prévoir, exercice d'évacuation à organiser.

FORMA'ST forme au secourisme (SST et MAC SST), à l'incendie et à l'évacuation, et aux gestes et postures. Nos formateurs sont sapeurs-pompiers.

Seriez-vous d'accord pour un échange de 15 minutes dans les prochaines semaines ?

Bien cordialement,
{signature}"""

REPRISE_2 = """{salutation}

Je me permets de revenir vers vous. Si le sujet n'est pas d'actualité, dites-le-moi simplement : je vous recontacterai plus tard.

Si c'est le bon moment, je peux vous proposer des dates pour une session SST, incendie ou évacuation dans votre établissement.

Bien cordialement,
{signature}"""

EHPAD_1 = """{salutation}

Dans un établissement qui accueille des personnes peu autonomes, l'évacuation se joue souvent la nuit, avec une petite équipe. Chacun doit savoir guider, transférer et fermer les portes au bon moment.

FORMA'ST forme vos équipes à l'incendie et à l'évacuation, au secourisme (SST et recyclage MAC SST) et aux gestes et postures. Nos formateurs sont sapeurs-pompiers.

Seriez-vous disponible 15 minutes pour en parler ?

Bien cordialement,
{signature}"""

EHPAD_2 = """{salutation}

Je reviens vers vous au sujet de la sécurité incendie de {entreprise}. Un exercice d'évacuation est à organiser tous les 6 mois. Nous pouvons le préparer avec vous, y compris pour l'équipe de nuit.

Est-ce le bon moment, ou préférez-vous que je vous recontacte plus tard ?

Bien cordialement,
{signature}"""

# (nom, description, mode, [(type, délai, canal, objet, corps, intitulé)])
SEQUENCES = [
    ("Reprise de contact", "Établissements déjà contactés : reprendre le fil des échanges passés", "brouillon", [
        ("email", 0, "email", "Formations sécurité : reprenons contact", REPRISE_1, ""),
        ("appel", 4, "", "", "", "Appeler pour faire le point (relire l'historique de la fiche avant)"),
        ("email", 3, "relance", "RE: Formations sécurité : reprenons contact", REPRISE_2, ""),
        ("tache", 7, "", "", "", "Décider : « Pas maintenant » avec une date de reprise, ou écarter"),
    ]),
    ("EHPAD et médico-social", "Résidents peu autonomes, équipes de nuit : évacuation, SST, manutention", "premier", [
        ("email", 0, "email", "Évacuation et secourisme dans votre établissement", EHPAD_1, ""),
        ("appel", 3, "", "", "", "Appeler la direction : dernier exercice d'évacuation, équipe de nuit, SST en poste"),
        ("email", 2, "relance", "RE: Évacuation et secourisme dans votre établissement", EHPAD_2, ""),
    ]),
    ("Appels seulement", "Contacts sans e-mail : deux appels, puis décision", "brouillon", [
        ("appel", 0, "", "", "", "Premier appel : trouver le bon interlocuteur et son e-mail"),
        ("appel", 5, "", "", "", "Deuxième appel, à un autre moment de la journée"),
        ("tache", 7, "", "", "", "Décider : rappeler plus tard ou écarter"),
    ]),
]


def creer(apps, schema_editor):
    Sequence = apps.get_model("prospection", "Sequence")
    Etape = apps.get_model("prospection", "EtapeSequence")
    for nom, desc, mode, etapes in SEQUENCES:
        if Sequence.objects.filter(nom=nom).exists():
            continue
        s = Sequence.objects.create(nom=nom, description=desc, mode_validation=mode)
        for i, (type_, delai, canal, objet, corps, intitule) in enumerate(etapes, start=1):
            Etape.objects.create(sequence=s, ordre=i, type=type_, delai_jours=delai, canal_redaction=canal or "email",
                                 objet=objet, corps=corps, intitule=intitule)


def retirer(apps, schema_editor):
    apps.get_model("prospection", "Sequence").objects.filter(nom__in=[x[0] for x in SEQUENCES], inscriptions__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("prospection", "0017_effectif_connu")]
    operations = [migrations.RunPython(creer, retirer)]
