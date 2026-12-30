from django.apps import AppConfig


class SuiviConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "suivi"
    verbose_name = "Suivi commercial"

    def ready(self):
        from prospection.services import sequences

        from .services import reconquete
        if reconquete.variables not in sequences.VARIABLES_EN_PLUS:
            sequences.VARIABLES_EN_PLUS.append(reconquete.variables)
