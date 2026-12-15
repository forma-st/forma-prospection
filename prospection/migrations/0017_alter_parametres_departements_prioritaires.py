from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("prospection", "0016_coordonnees")]

    operations = [
        migrations.AlterField(
            model_name="parametres",
            name="departements_prioritaires",
            field=models.CharField(
                blank=True,
                default="95,78,92,93,94,75,77,91,60",
                help_text="Séparés par des virgules. Vide = France entière.",
                max_length=200,
            ),
        ),
    ]
