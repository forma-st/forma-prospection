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
    origine = models.CharField("Origine", max_length=20, choices=regles.ORIGINES, default="signalement",
                               help_text="D'où vient l'opportunité : demande entrante (site, appel, LinkedIn, publicité…) ou repérée par l'équipe.")
    prochaine_tache = models.ForeignKey("prospection.Tache", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    devis_numero = models.CharField("N° de devis", max_length=40, blank=True)
    devis_date = models.DateField("Devis envoyé le", null=True, blank=True)
    devis_montant = models.DecimalField("Montant du devis HT (€)", max_digits=10, decimal_places=2, null=True, blank=True)
    motif_perte = models.CharField(max_length=20, choices=regles.MOTIFS_PERTE, blank=True)
    etape_depuis = models.DateTimeField(default=timezone.now)
    close_le = models.DateField(null=True, blank=True)
    decouverte = models.JSONField("Découverte (BEBEDC)", default=dict, blank=True,
                                  help_text="Besoin, environnement, budget, échéance, décideurs, concurrence : ce que le client a dit.")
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


# ---- Lot 2 : chiffres et pilotage ----

class ImportFactures(models.Model):
    """Un export de factures clients (Pennylane, ou plus tard l'outil interne). Le fichier est gardé pour pouvoir le relire."""

    nom = models.CharField(max_length=255)
    contenu = models.BinaryField()
    correspondance = models.JSONField(default=list, blank=True)
    lignes = models.PositiveIntegerField(default=0)
    creees = models.PositiveIntegerField(default=0)
    mises_a_jour = models.PositiveIntegerField(default=0)
    rattachees = models.PositiveIntegerField(default=0)
    rejets = models.PositiveIntegerField(default=0)
    applique_le = models.DateTimeField(null=True, blank=True)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "import de factures"
        verbose_name_plural = "imports de factures"


class Facture(models.Model):
    """Facture client, lue dans l'export. Elle fait foi ailleurs (outil interne, Pennylane) : ici, on la lit seulement."""

    numero = models.CharField("N° de facture", max_length=60, unique=True)
    client_nom = models.CharField("Client", max_length=255)
    client_siren = models.CharField(max_length=9, blank=True)
    compte = models.ForeignKey("prospection.Compte", null=True, blank=True, on_delete=models.SET_NULL, related_name="factures")
    libelle = models.CharField(max_length=300, blank=True)
    activite = models.CharField(max_length=10, choices=regles.ACTIVITES, default="autre")
    date = models.DateField()
    echeance = models.DateField()
    montant_ht = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    montant_ttc = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    reste_du = models.DecimalField("Reste dû TTC", max_digits=12, decimal_places=2, default=0)
    statut = models.CharField(max_length=10, choices=regles.STATUTS_FACTURE, default="emise")
    public = models.BooleanField("Acheteur public", default=False, help_text="Délai global de paiement et intérêts moratoires.")
    source = models.ForeignKey(ImportFactures, null=True, blank=True, on_delete=models.SET_NULL, related_name="factures")
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-numero"]
        indexes = [models.Index(fields=["date"]), models.Index(fields=["statut", "echeance"])]

    def __str__(self):
        return f"{self.numero} · {self.client_nom}"

    def retard(self, jour) -> int:
        return (jour - self.echeance).days if self.reste_du > 0 else 0


class Relance(models.Model):
    """Relance d'impayé faite (courriel, appel, mise en demeure, recouvrement), signée de son auteur."""

    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="relances")
    niveau = models.PositiveSmallIntegerField(choices=[(n, lib) for n, _, lib, _ in regles.PALIERS_RELANCE])
    le = models.DateField(default=timezone.localdate)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-le", "-niveau"]


class Budget(models.Model):
    """Objectif de facturation HT d'un mois, au total (activité vide) ou par activité."""

    annee = models.PositiveSmallIntegerField()
    mois = models.PositiveSmallIntegerField()
    activite = models.CharField(max_length=10, choices=regles.ACTIVITES, blank=True)
    montant = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["annee", "mois", "activite"], name="budget_unique")]
        ordering = ["annee", "mois", "activite"]


class ChargeFixe(models.Model):
    """Sortie de trésorerie qui revient chaque mois (salaires, loyer, URSSAF…), pour l'estimation à 8 semaines."""

    libelle = models.CharField(max_length=120)
    montant = models.DecimalField(max_digits=12, decimal_places=2)
    jour = models.PositiveSmallIntegerField("Jour du mois", default=5)

    class Meta:
        ordering = ["jour", "libelle"]
        verbose_name = "charge fixe"


class Solde(models.Model):
    """Solde bancaire relevé à une date : point de départ de la trésorerie estimée."""

    montant = models.DecimalField(max_digits=12, decimal_places=2)
    au = models.DateField(default=timezone.localdate)
    par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-au", "-pk"]


class ReglagesSuivi(models.Model):
    """Réglages du suivi commercial (un seul enregistrement)."""

    relances_pennylane = models.BooleanField(
        "Pennylane envoie les relances par courriel", default=True,
        help_text="Si coché, l'outil ne propose pas le courriel de J+7 et remplace celui de J+15 par un appel.")

    @classmethod
    def actuels(cls) -> "ReglagesSuivi":
        return cls.objects.get_or_create(pk=1)[0]


class ObjectionEntendue(models.Model):
    """Une objection rencontrée en appel ou en rendez-vous : sert au jeu de rôle du vendredi."""

    cle = models.CharField(max_length=20)
    compte = models.ForeignKey("prospection.Compte", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    le = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-le"]
        verbose_name = "objection entendue"
        verbose_name_plural = "objections entendues"


class TableauBord(models.Model):
    """Disposition personnelle de l'écran Chiffres : ordre, taille, options et widgets masqués."""

    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tableau_bord")
    widgets = models.JSONField(default=list, blank=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "tableau de bord"


class Reconquete(models.Model):
    """Un ancien client ou un devis sans suite à relancer (fichier de reconquête). Données chiffrées issues de la
    comptabilité : la fiche liée est marquée « Hors IA » et rien de ce fichier n'est envoyé à l'IA."""

    MOTIFS = [("recyclage", "Recyclage dépassé"), ("sans_achat", "Sans achat depuis plus d'un an"), ("devis", "Devis sans suite")]
    ETATS = [("a_relancer", "À relancer"), ("contacte", "Contacté"), ("rdv", "RDV ou besoin confirmé"), ("devis", "Devis envoyé"),
             ("signe", "Signé"), ("plus_tard", "Pas maintenant"), ("perdu", "Sans suite"), ("retire", "Retiré de la liste")]
    compte = models.ForeignKey("prospection.Compte", on_delete=models.CASCADE, related_name="reconquetes")
    motif = models.CharField(max_length=12, choices=MOTIFS)
    etat = models.CharField(max_length=12, choices=ETATS, default="a_relancer", db_index=True)
    typologie = models.CharField("Typologie (choisie à la main)", max_length=60, blank=True,
                                 help_text="Vide : déduite du code NAF ou du nom de l'établissement.")
    premier_achat = models.DateField(null=True, blank=True)
    dernier_achat = models.DateField(null=True, blank=True)
    ca_avant = models.DecimalField("CA HT 2021-2024", max_digits=11, decimal_places=2, default=0)
    ca_par_annee = models.JSONField("CA HT par année", default=dict, blank=True)
    formations = models.TextField("Formations achetées", blank=True)
    recyclage = models.CharField("Prochain recyclage", max_length=80, blank=True)
    echeance = models.DateField("Échéance du recyclage", null=True, blank=True)
    nb_devis = models.PositiveSmallIntegerField(default=0)
    dernier_devis = models.DateField(null=True, blank=True)
    montant_devis = models.DecimalField("Montant HT des devis", max_digits=11, decimal_places=2, default=0)
    formations_proposees = models.CharField(max_length=255, blank=True)
    dernier_echange = models.DateField(null=True, blank=True)
    remarque = models.TextField(blank=True)
    a_verifier = models.TextField("À vérifier (constat comptable)", blank=True)
    affaire = models.ForeignKey(Affaire, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    etat_le = models.DateTimeField(default=timezone.now)
    source = models.CharField(max_length=120, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "reconquête"
        constraints = [models.UniqueConstraint(fields=["compte", "motif"], name="reconquete_unique_par_motif")]

    def __str__(self):
        return f"{self.compte.nom} · {self.get_motif_display()}"
