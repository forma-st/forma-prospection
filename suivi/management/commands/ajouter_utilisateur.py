"""Crée un accès à l'outil. Tous les accès ont les mêmes droits (décision du lot 1)."""

import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Crée ou réactive un accès avec tous les droits : python manage.py ajouter_utilisateur steven --prenom Steven"

    def add_arguments(self, parser):
        parser.add_argument("identifiant")
        parser.add_argument("--prenom", default="")
        parser.add_argument("--nom", default="")
        parser.add_argument("--email", default="")

    def handle(self, identifiant, prenom, nom, email, **_):
        U = get_user_model()
        u, cree = U.objects.get_or_create(username=identifiant)
        u.first_name = prenom or u.first_name or identifiant.capitalize()
        u.last_name = nom or u.last_name
        u.email = email or u.email
        u.is_active = u.is_staff = u.is_superuser = True
        mdp = getpass.getpass("Mot de passe (non affiché) : ")
        if mdp != getpass.getpass("Confirmez : "):
            raise CommandError("Les deux mots de passe ne correspondent pas. Rien n'a été modifié.")
        try:
            validate_password(mdp, u)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))
        u.set_password(mdp)
        u.save()
        self.stdout.write(self.style.SUCCESS(f"Accès {'créé' if cree else 'mis à jour'} : {u.username} ({u.first_name}), mêmes droits que tous les utilisateurs."))
