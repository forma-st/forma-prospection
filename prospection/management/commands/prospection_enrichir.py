"""Traite la file de recherche des coordonnées (fiches demandées après un import ou en masse). Lancé toutes les 5 minutes."""

from django.core.management.base import BaseCommand

from prospection.services import enrichissement


class Command(BaseCommand):
    help = "Recherche les coordonnées des fiches en attente (annuaire, site web, standard)."

    def add_arguments(self, parser):
        parser.add_argument("--max", type=int, default=40)
        parser.add_argument("--budget", type=int, default=200, help="Durée maximale en secondes.")

    def handle(self, *args, **opts):
        enrichissement.demander_nouvelles()
        if not enrichissement.en_attente().exists():
            return
        b = enrichissement.traiter_avec_verrou(maximum=opts["max"], budget_s=opts["budget"])
        if b is None:
            self.stdout.write("Coordonnées : une recherche est déjà en cours.")
            return
        self.stdout.write(f"Coordonnées : {b['examines']} fiches examinées, {b['completes']} complétées, "
                          f"{b['erreurs']} erreurs, {b['restants']} en attente.")
