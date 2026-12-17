from django.conf import settings
from django.db import models
from django.utils import timezone

from . import regles


class Affaire(models.Model):
    """Une opportunité, du rendez-vous à la signature. Le devis est émis ailleurs : on le référence seulement."""

    compte = models.ForeignKey("prospection.Compte", on_delete=models.CASCADE, related_name="affaires")
    intitule = models.CharField(max_length=200, help_text="Ce qui est vendu, en quelques mots : « SST initial, 2 groupes ».")
    montant = models.DecimalField("Montant HT (€)", max_digits=10, decimal_places=2, default=0)
    etape = models.CharField(max_length=10, choices=regles.ETAPE_CHOICES, default="qual")
    probabilite = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Vide = probabilité par défaut de l'étape.")
    signature_prevue = models.DateField("Signature prévue", null=True, blank=True)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="affaires",
                                    help_text="Qui suit l'affaire. Vide = à attribuer.")
    apporteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="affaires_apportees",
                                  verbose_name="Apportée par", help_text="Qui a repéré l'opportunité : administratif, formateur sur le terrain, commercial…")
    prochaine_tache = models.ForeignKey("prospection.Tache", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    devis_numero = models.CharField("N° de devis", max_length=40, blank=True)
    devis_date = models.DateField("Devis envoyé le", null=True, blank=True)
    devis_montant = models.DecimalField("Montant du devis HT (€)", max_digits=10, decimal_places=2, null=True, blank=True)
    motif_perte = models.CharField(max_length=20, choices=regles.MOTIFS_PERTE, blank=True)
    etape_depuis = models.DateTimeField(default=timezone.now)
    close_le = models.DateField(null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["signature_prevue", "-montant"]
        verbose_name = "affaire"

    def __str__(self):
        return f"{self.compte.nom} : {self.intitule}"

    @property
    def en_cours(self) -> bool:
        return self.etape in regles.EN_COURS

    @property
    def proba(self) -> int:
        if self.etape in ("gagnee", "perdue"):
            return regles.PROBABILITES[self.etape]
        return self.probabilite if self.probabilite is not None else regles.PROBABILITES[self.etape]

    @property
    def pondere(self) -> float:
        return float(self.montant) * self.proba / 100

    @property
    def jours_dans_etape(self) -> int:
        return (timezone.now() - self.etape_depuis).days
