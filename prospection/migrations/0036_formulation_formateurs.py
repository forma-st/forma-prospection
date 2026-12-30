"""Tous les formateurs ne sont pas sapeurs-pompiers : corrige les textes déjà enregistrés (séquences, e-mails pas encore
envoyés, profil de l'entreprise). Seules les formulations d'origine sont remplacées ; un texte retouché à la main est laissé."""

from django.db import migrations

from prospection.formulations import corriger


def appliquer(apps, schema_editor):
    for nom, champs, filtre in [("EtapeSequence", ["objet", "corps"], {}), ("Message", ["objet", "corps"], {"statut__in": ["a_valider", "programme"]}),
                                ("ProfilEntreprise", ["presentation", "points_forts"], {})]:
        for o in apps.get_model("prospection", nom).objects.filter(**filtre):
            modifies = [c for c in champs if corriger(getattr(o, c) or "") != (getattr(o, c) or "")]
            for c in modifies:
                setattr(o, c, corriger(getattr(o, c)))
            if modifies:
                o.save(update_fields=modifies)


class Migration(migrations.Migration):
    dependencies = [("prospection", "0035_reconquete")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
