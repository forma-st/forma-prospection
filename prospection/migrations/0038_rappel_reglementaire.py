"""Ajoute le rappel réglementaire au premier e-mail des séquences créées depuis un modèle (prospection ou reconquête).
Seuls les textes restés identiques au modèle sont remplacés : un texte retouché à la main est laissé tel quel."""

from django.db import migrations


def _correspondances() -> dict:
    from prospection.formulations import ajouter_rappel, corriger
    from prospection.services.modeles_sequences import MODELES_ORIGINAUX
    from suivi.services import reconquete as R
    table = {}
    for _, _, _, _, etapes in MODELES_ORIGINAUX:
        premiers = [e for e in etapes if e[0] == "email"]
        if premiers and premiers[0][4]:
            ancien = corriger(premiers[0][4])
            table[ancien] = ajouter_rappel(ancien)
    for motif in R.TEXTES:
        for ton, _ in R.TONS:
            ancien = corriger(R._e(R.TEXTES[motif][ton][1], ton))
            table[ancien] = ajouter_rappel(ancien, ton)
    return table


def appliquer(apps, schema_editor):
    table = _correspondances()
    for e in apps.get_model("prospection", "EtapeSequence").objects.filter(type="email").exclude(corps=""):
        if e.corps in table and table[e.corps] != e.corps:
            e.corps = table[e.corps]
            e.save(update_fields=["corps"])


class Migration(migrations.Migration):
    dependencies = [("prospection", "0037_profil_formateurs"), ("suivi", "0008_reconquete")]
    operations = [migrations.RunPython(appliquer, migrations.RunPython.noop)]
