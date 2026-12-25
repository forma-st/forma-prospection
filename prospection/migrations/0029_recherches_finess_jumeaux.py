from django.db import migrations
from django.db.models import Q


def creer(apps, schema_editor):
    """Deux recherches prêtes à l'emploi : établissements FINESS des départements prioritaires, jumeaux des clients."""
    RechercheAuto, Parametres, Compte = apps.get_model("prospection", "RechercheAuto"), apps.get_model("prospection", "Parametres"), apps.get_model("prospection", "Compte")
    p = Parametres.objects.first()
    deps = ",".join(d.strip() for d in (p.departements_prioritaires if p else "").replace(";", ",").split(",") if d.strip())
    if not RechercheAuto.objects.filter(source="finess").exists():
        RechercheAuto.objects.create(nom="Établissements médico-sociaux et de santé (FINESS)", source="finess", departements=deps,
                                     effectif_min=0, palier_min="B", max_par_nuit=20, actif=bool(deps))
    if not RechercheAuto.objects.filter(source="jumeaux").exists():
        clients = Compte.objects.filter(Q(est_client=True) | Q(statut="Client")).exclude(naf="").exists()
        RechercheAuto.objects.create(nom="Jumeaux de vos clients", source="jumeaux", effectif_min=20, palier_min="B", max_par_nuit=15, actif=clients)


class Migration(migrations.Migration):
    dependencies = [("prospection", "0028_sources_finess_jumeaux")]
    operations = [migrations.RunPython(creer, migrations.RunPython.noop)]
