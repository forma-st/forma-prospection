from django.contrib import admin

from .models import Affaire


@admin.register(Affaire)
class AffaireAdmin(admin.ModelAdmin):
    list_display = ("compte", "intitule", "montant", "etape", "signature_prevue", "responsable")
    list_filter = ("etape", "responsable")
    search_fields = ("compte__nom", "intitule", "devis_numero")
    raw_id_fields = ("compte", "prochaine_tache")
