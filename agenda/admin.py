from django.contrib import admin

from .models import Evenement


@admin.register(Evenement)
class EvenementAdmin(admin.ModelAdmin):
    list_display = ("titre", "type", "debut", "fin", "utilisateur", "compte")
    list_filter = ("type", "utilisateur")
    search_fields = ("titre", "lieu", "compte__nom")
    raw_id_fields = ("compte", "affaire")
