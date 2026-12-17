from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from suivi.services.pilotage import resume_texte


class Command(BaseCommand):
    help = "Envoie le résumé de pilotage du lundi à chaque utilisateur qui a une adresse e-mail (lancé chaque matin, n'envoie que le lundi)."

    def add_arguments(self, parser):
        parser.add_argument("--forcer", action="store_true", help="Envoyer même si ce n'est pas lundi.")

    def handle(self, *args, forcer=False, **opts):
        jour = timezone.localdate()
        if jour.weekday() != 0 and not forcer:
            self.stdout.write("Pas lundi : aucun résumé envoyé.")
            return
        dest = list(get_user_model().objects.filter(is_active=True).exclude(email="").values_list("email", flat=True))
        if not dest:
            self.stdout.write("Aucun utilisateur avec une adresse e-mail.")
            return
        texte = resume_texte(jour)
        send_mail(f"Pilotage, semaine du {jour:%d/%m}", texte, getattr(settings, "DEFAULT_FROM_EMAIL", None), dest)
        self.stdout.write(f"Résumé envoyé à {len(dest)} personne(s).")
