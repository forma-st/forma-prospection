from django.db import migrations

NAF_TOURISME = {"55.30Z", "55.20Z", "55.10Z"}


def ajouter(apps, schema_editor):
    Campagne = apps.get_model("prospection", "Campagne")
    RechercheAuto = apps.get_model("prospection", "RechercheAuto")
    for c in Campagne.objects.all():
        naf = [x.strip().upper() for x in c.codes_naf.replace(",", "\n").splitlines() if x.strip()]
        if c.departements and NAF_TOURISME & set(naf) and not c.recherches.filter(source="atoutfrance").exists():
            sirene = c.recherches.filter(source="sirene").first()
            r = RechercheAuto.objects.create(nom=f"{c.nom} : hébergements classés", source="atoutfrance", codes_naf=c.codes_naf,
                                             departements=c.departements, effectif_min=c.effectif_min, palier_min="C", max_par_nuit=600,
                                             mois_actifs=sirene.mois_actifs if sirene else "", actif=c.actif)
            c.recherches.add(r)
        c.recherches.filter(source="sirene", max_par_nuit__lt=100).update(max_par_nuit=100)


class Migration(migrations.Migration):
    dependencies = [("prospection", "0033_source_atout_france")]
    operations = [migrations.RunPython(ajouter, migrations.RunPython.noop)]
