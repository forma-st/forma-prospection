"""Inscriptions restées « en cours » alors que tous leurs e-mails ont été annulés dans Messagerie : elles sont arrêtées,
pour que le contact puisse être inscrit ailleurs et qu'aucune relance ne parte."""

from django.db import migrations


def appliquer(apps, schema_editor):
    Inscription = apps.get_model("prospection", "Inscription")
    for ins in Inscription.objects.filter(statut__in=["active", "pause"]):
        sortants = ins.messages.filter(sens="sortant")
        if sortants.exists() and not sortants.exclude(statut="annule").exists():
            ins.statut, ins.motif_arret = "arretee", "E-mail annulé dans Messagerie"
            ins.save(update_fields=["statut", "motif_arret"])


class Migration(migrations.Migration):
    dependencies = [("prospection", "0039_rappel_sequences_modeles")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
