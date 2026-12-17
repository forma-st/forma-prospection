"""Impayés et relances graduées : J+7 courtois, J+15 ferme et appel, J+30 mise en demeure, J+90 recouvrement.

Les textes sont des brouillons, faits uniquement des données de la facture : on les relit, on les envoie soi-même.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Max, Sum
from django.utils import timezone

from prospection.models import Activite

from .. import regles
from ..models import Facture, Relance, ReglagesSuivi
from .affaires import en_euros, nom


@dataclass
class Impaye:
    facture: Facture
    retard: int
    fait: int  # dernier niveau de relance fait (0 = aucune)
    derniere: Relance | None
    a_faire: int | None  # niveau dû maintenant, s'il n'est pas déjà fait
    pennylane: bool = False

    @property
    def libelle_a_faire(self) -> str:
        return regles.libelle_palier(self.a_faire, self.pennylane)


def pennylane() -> bool:
    return ReglagesSuivi.actuels().relances_pennylane


def niveau_du(retard: int, par_pennylane: bool = False) -> int:
    """Niveau atteint par le retard ; J+7 ne revient pas à l'équipe si Pennylane envoie les courriels."""
    n = max([n for n, j, _, _ in regles.PALIERS_RELANCE if retard >= j], default=0)
    return 0 if par_pennylane and n == 1 else n


def ouvertes():
    return Facture.objects.filter(reste_du__gt=0).exclude(statut__in=["annulee", "payee"])


def liste(jour: date | None = None, seulement_retard: bool = True) -> list[Impaye]:
    jour, pl = jour or timezone.localdate(), pennylane()
    qs = ouvertes().select_related("compte").annotate(fait=Max("relances__niveau"))
    if seulement_retard:
        qs = qs.filter(echeance__lt=jour)
    sortie = []
    for f in qs:
        retard, fait = (jour - f.echeance).days, f.fait or 0
        du = niveau_du(retard, pl)
        sortie.append(Impaye(f, retard, fait, f.relances.first() if fait else None, du if du > fait else None, pl))
    return sorted(sortie, key=lambda x: (x.a_faire is None, -(x.a_faire or 0), -float(x.facture.reste_du)))


def totaux(jour: date | None = None) -> dict:
    jour = jour or timezone.localdate()
    o = ouvertes()
    return {
        "a_encaisser": o.aggregate(s=Sum("reste_du"))["s"] or Decimal("0"),
        "en_retard": o.filter(echeance__lt=jour).aggregate(s=Sum("reste_du"))["s"] or Decimal("0"),
        "nb_retard": o.filter(echeance__lt=jour).count(),
    }


def brouillon(f: Facture, niveau: int, utilisateur=None, jour: date | None = None) -> tuple[str, str]:
    """(objet, texte) du courriel, de la lettre ou de la note de recouvrement."""
    jour = jour or timezone.localdate()
    retard = (jour - f.echeance).days
    signe = f"{nom(utilisateur) if utilisateur else '[À COMPLÉTER : votre nom]'}\nFORMA'ST"
    ref = f"la facture n° {f.numero} du {f.date:%d/%m/%Y}, d'un montant de {en_euros(f.montant_ttc)} TTC"
    reste = en_euros(f.reste_du)
    if niveau == 1:
        return (f"Facture {f.numero} : rappel d'échéance",
                f"Madame, Monsieur,\n\nSauf erreur de notre part, {ref} était payable le {f.echeance:%d/%m/%Y}. "
                f"Le solde de {reste} ne nous est pas encore parvenu.\n\nIl s'agit peut-être d'un simple oubli : "
                f"pourriez-vous vérifier de votre côté ? Si le règlement est en cours, merci de ne pas tenir compte de ce message.\n\n"
                f"Nous restons à votre disposition pour toute question.\n\nBien cordialement,\n{signe}")
    if niveau == 2 and pennylane():
        return (f"Appel : facture {f.numero}",
                f"Appel de relance : {f.client_nom}\n\n{ref.capitalize()}, échue le {f.echeance:%d/%m/%Y}, reste impayée "
                f"({reste}, {retard} jours de retard). Pennylane a déjà envoyé les relances par courriel.\n\n"
                f"À dire :\n- rappeler la facture et le montant ;\n- demander si elle a bien été reçue et validée, "
                f"et s'il manque un document (bon de commande, attestation, feuille d'émargement) ;\n"
                f"- obtenir une date de paiement et le nom de la personne qui s'en occupe.\n\n"
                f"Notez la réponse ci-dessous en marquant l'appel comme fait.")
    if niveau == 2:
        return (f"Facture {f.numero} : second rappel",
                f"Madame, Monsieur,\n\nMalgré notre premier rappel, {ref}, échue le {f.echeance:%d/%m/%Y}, reste impayée "
                f"({reste}, {retard} jours de retard).\n\nMerci de procéder au règlement sous huit jours, ou de nous indiquer "
                f"la date de paiement prévue. Nous vous appellerons dans les prochains jours pour en parler.\n\n"
                f"Bien cordialement,\n{signe}\n\n"
                f"— À dire au téléphone : rappeler la facture et le montant, demander si elle a bien été reçue et validée, "
                f"obtenir une date de paiement et le nom de la personne qui s'en occupe. Noter la réponse.")
    if niveau == 3:
        if f.public:
            fondement = ("Conformément au Code de la commande publique (article L2192-13), ce retard fait courir de plein droit "
                         "des intérêts moratoires et une indemnité forfaitaire de 40 € pour frais de recouvrement.")
        else:
            fondement = ("Conformément à l'article L441-10 du Code de commerce, ce retard entraîne de plein droit l'application "
                         "des pénalités de retard prévues à nos conditions générales de vente et d'une indemnité forfaitaire "
                         "de 40 € pour frais de recouvrement.")
        return (f"Mise en demeure : facture {f.numero}",
                f"Lettre recommandée avec accusé de réception\n\nMadame, Monsieur,\n\nMalgré nos relances, {ref}, échue le "
                f"{f.echeance:%d/%m/%Y}, reste impayée à ce jour pour {reste}.\n\nPar la présente, nous vous mettons en demeure "
                f"de nous régler cette somme dans un délai de huit jours à compter de la réception de ce courrier.\n\n{fondement}\n\n"
                f"À défaut de règlement dans ce délai, nous engagerons les démarches de recouvrement nécessaires.\n\n"
                f"Veuillez agréer, Madame, Monsieur, nos salutations distinguées.\n\n{signe}")
    if f.public:
        suite = ("1. Écrire au comptable public assignataire (trésorerie) avec la facture et la mise en demeure.\n"
                 "2. Si rien ne bouge : saisir le Médiateur des entreprises (gratuit).\n"
                 "3. En dernier recours : référé-provision devant le tribunal administratif.")
    else:
        suite = ("1. Vérifier que la mise en demeure a bien été reçue (accusé de réception).\n"
                 "2. Requête en injonction de payer au tribunal de commerce (en ligne, sans avocat, coût réduit),\n"
                 "   ou confier le dossier à une société de recouvrement.\n"
                 "3. Pour un petit montant : procédure simplifiée de recouvrement des petites créances par un commissaire de justice.")
    return (f"Recouvrement : facture {f.numero}",
            f"{f.client_nom} : {reste} impayés depuis {retard} jours ({ref}).\n\nSuite possible :\n{suite}\n\n"
            f"Décision à prendre avec la direction avant d'engager des frais.")


def marquer_faite(f: Facture, niveau: int, utilisateur=None, note: str = "") -> Relance:
    r = Relance.objects.create(facture=f, niveau=niveau, par=utilisateur, note=note.strip()[:300])
    if f.compte_id:
        Activite.objects.create(compte=f.compte, type="note", utilisateur=utilisateur,
                                texte=f"Impayé, facture {f.numero} ({en_euros(f.reste_du)}) : {regles.libelle_palier(niveau, pennylane()).lower()}, c'est fait."
                                      f"{' ' + r.note if r.note else ''}")
    return r
