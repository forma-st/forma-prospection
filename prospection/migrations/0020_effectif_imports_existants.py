from django.db import migrations


def marquer(apps, schema_editor):
    """Fiches déjà importées sans effectif (valeur par défaut 20, jamais rapprochées de l'annuaire) : effectif inconnu."""
    Compte = apps.get_model("prospection", "Compte")
    Compte.objects.filter(source__startswith="Import", effectif=20, sirene_le__isnull=True).update(effectif_connu=False)


class Migration(migrations.Migration):
    dependencies = [("prospection", "0019_aide_variables_sequences")]
    operations = [migrations.RunPython(marquer, migrations.RunPython.noop)]
