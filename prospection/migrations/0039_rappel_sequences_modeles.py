"""Complète 0038 : les séquences créées depuis un modèle (y compris les séquences installées d'office, comme « Reprise de contact »), ou par la reconquête, reçoivent aussi
le rappel réglementaire dans leur premier e-mail. On ajoute un paragraphe ; rien n'est supprimé ni réécrit."""

from django.db import migrations


def appliquer(apps, schema_editor):
    from prospection.formulations import ajouter_rappel
    from prospection.services.modeles_sequences import MODELES_ORIGINAUX
    import importlib
    graines = importlib.import_module("prospection.migrations.0018_sequences_etablissements").SEQUENCES
    noms = {nom for _, nom, _, _, _ in MODELES_ORIGINAUX} | {g[0] for g in graines}
    Sequence = apps.get_model("prospection", "Sequence")
    for s in Sequence.objects.all():
        if s.nom not in noms and not s.nom.startswith("Reconquête"):
            continue
        ton = "direct" if "(direct" in s.nom else "cordial" if "(cordial)" in s.nom else "courtois"
        e = s.etapes.filter(type="email").exclude(corps="").order_by("ordre").first()
        if e and "Code du travail" not in e.corps:
            e.corps = ajouter_rappel(e.corps, ton)
            e.save(update_fields=["corps"])


class Migration(migrations.Migration):
    dependencies = [("prospection", "0038_rappel_reglementaire")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
