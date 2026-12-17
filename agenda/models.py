import secrets
import uuid
from datetime import date

from django.conf import settings
from django.db import models


def _uid() -> str:
    return f"{uuid.uuid4()}@forma-prospect"


class Evenement(models.Model):
    """Un rendez-vous, un appel ou un créneau de l'agenda commercial. Pas de planning des formateurs (Planif ST)."""

    TYPES = [("rdv", "Rendez-vous client"), ("appel", "Appel"), ("bloc", "Créneau de travail"),
             ("interne", "Réunion interne"), ("perso", "Personnel"), ("autre", "Autre")]
    REPETITIONS = [("", "Ne se répète pas"), ("jours", "Chaque jour ouvré"), ("semaine", "Chaque semaine")]
    RAPPELS = [(None, "Aucun rappel"), (10, "10 minutes avant"), (30, "30 minutes avant"), (60, "1 heure avant"), (1440, "La veille")]

    titre = models.CharField(max_length=200)
    type = models.CharField(max_length=10, choices=TYPES, default="rdv")
    debut = models.DateTimeField()
    fin = models.DateTimeField()
    journee_entiere = models.BooleanField("Toute la journée", default=False)
    lieu = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)
    compte = models.ForeignKey("prospection.Compte", null=True, blank=True, on_delete=models.SET_NULL, related_name="evenements")
    affaire = models.ForeignKey("suivi.Affaire", null=True, blank=True, on_delete=models.SET_NULL, related_name="evenements")
    utilisateur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="evenements",
                                    verbose_name="Agenda de")
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="evenements_invite",
                                          help_text="Collègues présents : l'événement apparaît aussi dans leur agenda.")
    rappel = models.PositiveSmallIntegerField("Rappel (minutes avant)", null=True, blank=True)
    repetition = models.CharField(max_length=10, choices=REPETITIONS, blank=True)
    repetition_fin = models.DateField("Se répète jusqu'au", null=True, blank=True)
    exceptions = models.JSONField(default=list, blank=True, help_text="Dates (AAAA-MM-JJ) des occurrences supprimées.")
    uid = models.CharField(max_length=255, unique=True, default=_uid)
    importe = models.BooleanField(default=False, help_text="Repris d'un fichier .ics (Outlook, Google).")
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["debut"]
        verbose_name = "événement"
        indexes = [models.Index(fields=["utilisateur", "debut"])]

    def __str__(self):
        return f"{self.titre} ({self.debut:%d/%m %H:%M})"

    @property
    def duree(self):
        return self.fin - self.debut

    def exclu(self, jour: date) -> bool:
        return jour.isoformat() in (self.exceptions or [])


class JetonAgenda(models.Model):
    """Adresse secrète d'abonnement (.ics) pour voir son agenda sur le téléphone ou dans Outlook."""

    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jeton_agenda")
    jeton = models.CharField(max_length=64, unique=True)
    cree_le = models.DateTimeField(auto_now=True)

    @classmethod
    def pour(cls, utilisateur, renouveler: bool = False) -> "JetonAgenda":
        j = cls.objects.filter(utilisateur=utilisateur).first()
        if j is None or renouveler:
            j = j or cls(utilisateur=utilisateur)
            j.jeton = secrets.token_urlsafe(32)
            j.save()
        return j
