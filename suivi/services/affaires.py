"""Cycle de vie d'une affaire : création, étapes, devis, prochaine action, pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from prospection.models import Activite, Compte, Tache
from prospection.services.qualification import jours_ouvres
from prospection.services.scoring import recalculer
from prospection.services.texte import normaliser

from .. import regles
from ..models import Affaire


def montant(v) -> Decimal:
    """« 3 600,50 », « 3.600,50 », « 3600.5 », « (120,00) » ou « −120 » → Decimal ; vide ou illisible → 0."""
    s = str(v or "0")
    for x in ("\u202f", "\u00a0", " ", "€", "EUR"):
        s = s.replace(x, "")
    s = s.replace("\u2212", "-")
    negatif = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        d = Decimal(s or "0")
    except InvalidOperation:
        return Decimal("0")
    return -d if negatif else d


def en_euros(v) -> str:
    return f"{float(v):,.0f}".replace(",", "\u202f") + " €"


def ajouter_mois(d: date, n: int) -> date:
    m = d.month - 1 + n
    a, m = d.year + m // 12, m % 12 + 1
    for jour in (d.day, 30, 29, 28):
        try:
            return d.replace(year=a, month=m, day=jour)
        except ValueError:
            continue
    return d


def _tracer(a: Affaire, texte: str, utilisateur=None, type_="statut") -> None:
    Activite.objects.create(compte=a.compte, type=type_, texte=f"Affaire « {a.intitule} » : {texte}", utilisateur=utilisateur)


def creer(compte: Compte, intitule: str, utilisateur=None, montant_ht=0, signature=None,
          action_titre: str = "", action_le: date | None = None, action_type: str = "appel") -> Affaire:
    a = Affaire.objects.create(compte=compte, intitule=intitule.strip()[:200] or "Formation", montant=montant(montant_ht),
                               signature_prevue=signature, responsable=utilisateur, apporteur=utilisateur)
    _tracer(a, f"créée ({regles.LIBELLES[a.etape]}).", utilisateur)
    if action_titre.strip():
        planifier(a, action_titre, action_le or timezone.localdate(), utilisateur, action_type)
    return a


def planifier(a: Affaire, titre: str, echeance: date, utilisateur=None, type_: str = "appel") -> Tache:
    """Fixe la prochaine action. L'ancienne, si elle est encore ouverte, est considérée comme faite."""
    if a.prochaine_tache_id and not a.prochaine_tache.faite_le:
        Tache.objects.filter(pk=a.prochaine_tache_id).update(faite_le=timezone.now())
    t = Tache.objects.create(compte=a.compte, type=type_ if type_ in dict(Tache.TYPES) else "autre", titre=titre.strip()[:255],
                             echeance=echeance, assignee=a.responsable or utilisateur, origine="Affaire")
    a.prochaine_tache = t
    a.save(update_fields=["prochaine_tache", "modifie_le"])
    return t


def changer_etape(a: Affaire, etape: str, utilisateur=None, motif: str = "") -> str:
    """Change l'étape et en tire les conséquences sur la fiche. Renvoie le message à afficher."""
    if etape not in regles.LIBELLES:
        raise ValueError(etape)
    if etape == "perdue" and motif not in dict(regles.MOTIFS_PERTE):
        raise ValueError("motif")
    if etape == a.etape:
        return f"L'affaire est déjà en « {regles.LIBELLES[etape]} »."
    a.etape, a.etape_depuis, a.probabilite = etape, timezone.now(), None
    c, suite = a.compte, ""
    if etape in ("gagnee", "perdue"):
        a.close_le = timezone.localdate()
        if a.prochaine_tache_id:
            Tache.objects.filter(pk=a.prochaine_tache_id, faite_le__isnull=True).update(faite_le=timezone.now())
    else:
        a.close_le = None
    if etape == "perdue":
        a.motif_perte = motif
        c.statut, c.date_reprise = "Pas maintenant", ajouter_mois(timezone.localdate(), regles.MOIS_REPRISE_APRES_PERTE)
        c.save(update_fields=["statut", "date_reprise"])
        suite = f" La fiche revient en prospection le {c.date_reprise:%d/%m/%Y}."
    elif etape == "gagnee":
        a.motif_perte = ""
        c.statut, c.est_client = "Client", True
        c.save(update_fields=["statut", "est_client"])
        suite = " La fiche passe en « Client »."
    a.save()
    lib = regles.LIBELLES[etape] + (f" ({dict(regles.MOTIFS_PERTE)[motif].lower()})" if etape == "perdue" else "")
    _tracer(a, f"{lib}.", utilisateur)
    return f"Affaire passée en « {regles.LIBELLES[etape]} ».{suite}"


def renseigner_devis(a: Affaire, numero: str, le: date | None, montant_ht, utilisateur=None) -> str:
    a.devis_numero, a.devis_date = numero.strip()[:40], le or timezone.localdate()
    a.devis_montant = montant(montant_ht) if str(montant_ht or "").strip() else a.montant
    if a.devis_montant:
        a.montant = a.devis_montant
    a.save()
    _tracer(a, f"devis {a.devis_numero or 'sans numéro'} envoyé ({en_euros(a.devis_montant)} HT).", utilisateur, type_="email")
    if a.etape in ("qual", "prop"):
        changer_etape(a, "devis", utilisateur)
        return "Devis enregistré. L'affaire passe en « Devis envoyé »."
    return "Devis enregistré."


def nom(u) -> str:
    return (u.get_full_name() or u.first_name or u.username) if u else "?"


def trouver_compte(nom_etablissement: str) -> Compte | None:
    """Établissement déjà connu, au nom exact ou au nom normalisé (sans forme juridique ni accents)."""
    n = nom_etablissement.strip()
    if not n:
        return None
    cle = re.sub(r"[^a-z0-9]+", " ", re.sub(r"\b(sas|sarl|sa|sasu|eurl|sci|snc|et cie|cie)\b", " ", normaliser(n))).strip()
    return Compte.objects.filter(nom__iexact=n).first() or Compte.objects.filter(nom_normalise=cle).first()


def signaler(nom_etablissement: str, demande: str, utilisateur, ville: str = "", qui_contacter: str = "", origine: str = "signalement") -> Affaire:
    """Opportunité repérée par n'importe qui (administratif, formateur sur le terrain…) ou demande entrante (site, appel,
    LinkedIn, publicité…) : affaire « Qualifiée » à attribuer, avec une action visible par toute l'équipe dans Ma journée.
    Une demande entrante se rappelle le jour même : c'est là qu'elle a le plus de valeur."""
    origine = origine if origine in regles.LIBELLES_ORIGINES else "signalement"
    entrante = origine != "signalement"
    libelle = regles.LIBELLES_ORIGINES[origine]
    c = trouver_compte(nom_etablissement)
    if not c:
        c = Compte.objects.create(nom=nom_etablissement.strip()[:255], ville=ville.strip()[:120], statut="À contacter",
                                  source=f"Demande entrante : {libelle}" if entrante else f"Signalé par {nom(utilisateur)}")
        Activite.objects.create(compte=c, type="systeme", utilisateur=utilisateur,
                                texte=f"Fiche créée par {'une demande entrante (' + libelle + ')' if entrante else 'un signalement de ' + nom(utilisateur)}.")
        recalculer(c)
    a = Affaire.objects.create(compte=c, intitule=demande.strip()[:200] or "Besoin à préciser", apporteur=utilisateur, origine=origine)
    entete = f"Demande entrante ({libelle}), notée par {nom(utilisateur)}" if entrante else f"Opportunité signalée par {nom(utilisateur)}"
    Activite.objects.create(compte=c, type="note", utilisateur=utilisateur,
                            texte=f"{entete} : {demande.strip()}" + (f"\nÀ contacter : {qui_contacter.strip()}" if qui_contacter.strip() else ""))
    if entrante:
        t = Tache.objects.create(compte=c, type="appel", titre=f"Rappeler {c.nom} : demande entrante ({libelle.lower()})",
                                 echeance=timezone.localdate(), origine="Demande entrante")
    else:
        t = Tache.objects.create(compte=c, type="appel", titre=f"Qualifier l'opportunité signalée par {nom(utilisateur)}",
                                 echeance=jours_ouvres(timezone.localdate() + timedelta(days=1), 1)[0], origine="Signalement")
    a.prochaine_tache = t
    a.save(update_fields=["prochaine_tache"])
    return a


@dataclass
class EtatAction:
    code: str  # aucune, retard, aujourdhui, ok
    texte: str


def etat_action(a: Affaire, aujourd_hui: date | None = None) -> EtatAction:
    aujourd_hui = aujourd_hui or timezone.localdate()
    t = a.prochaine_tache
    if not a.en_cours:
        return EtatAction("ok", "")
    if not t or t.faite_le:
        return EtatAction("aucune", "Aucune prochaine action")
    if t.echeance < aujourd_hui:
        return EtatAction("retard", f"En retard · {t.titre}")
    if t.echeance == aujourd_hui:
        return EtatAction("aujourdhui", f"Aujourd'hui · {t.titre}")
    return EtatAction("ok", f"{t.echeance:%d/%m} · {t.titre}")


@dataclass
class Colonne:
    cle: str
    libelle: str
    probabilite: int
    affaires: list = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(float(a.montant) for a in self.affaires)


def pipeline(responsable=None, a_attribuer: bool = False) -> dict:
    qs = Affaire.objects.select_related("compte", "responsable", "apporteur", "prochaine_tache")
    if a_attribuer:
        qs = qs.filter(responsable__isnull=True)
    elif responsable is not None:
        qs = qs.filter(responsable=responsable)
    en_cours = [a for a in qs.filter(etape__in=regles.EN_COURS)]
    for a in en_cours:
        a.etat = etat_action(a)
    colonnes = [Colonne(k, lib, p, [a for a in en_cours if a.etape == k]) for k, lib, p, _ in regles.ETAPES if k in regles.EN_COURS]
    debut_mois = timezone.localdate().replace(day=1)
    closes = list(qs.filter(close_le__gte=debut_mois))
    gagnees = [a for a in closes if a.etape == "gagnee"]
    perdues = [a for a in closes if a.etape == "perdue"]
    return {
        "colonnes": colonnes,
        "total": sum(c.total for c in colonnes),
        "pondere": sum(a.pondere for a in en_cours),
        "a_relancer": sum(1 for a in en_cours if a.etat.code in ("aucune", "retard")),
        "nb": len(en_cours),
        "gagnees": gagnees, "gagnees_total": sum(float(a.montant) for a in gagnees),
        "perdues": perdues,
        "a_attribuer": Affaire.objects.filter(etape__in=regles.EN_COURS, responsable__isnull=True).count(),
    }
