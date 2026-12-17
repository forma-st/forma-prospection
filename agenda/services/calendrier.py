"""Calcul de l'agenda : occurrences des événements répétés, placement dans la grille, périodes affichées."""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from ..models import Evenement

HEURE_DEBUT, HEURE_FIN = 7, 20          # plage affichée par défaut
JOURS_OUVRES = range(0, 5)
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


@dataclass
class Occurrence:
    ev: Evenement
    debut: datetime
    fin: datetime
    # placement dans la colonne du jour (vues semaine et jour)
    haut: float = 0.0
    hauteur: float = 0.0
    col: int = 0
    nb_cols: int = 1
    masque: bool = False   # événement personnel d'un collègue : affiché « Occupé »

    @property
    def jour(self) -> date:
        return timezone.localtime(self.debut).date()

    @property
    def cle(self) -> str:
        """Identifiant de l'occurrence pour l'interface : « pk » ou « pk@AAAA-MM-JJ » si répétée."""
        return f"{self.ev.pk}@{self.jour.isoformat()}" if self.ev.repetition else str(self.ev.pk)


def lundi(d: date) -> date:
    return d - timedelta(days=d.weekday())


def debut_jour(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, time.min))


def evenements_de(utilisateur=None):
    """Événements visibles dans l'agenda d'une personne (ou de toute l'équipe si None)."""
    qs = Evenement.objects.select_related("compte", "affaire", "utilisateur").prefetch_related("participants")
    if utilisateur is not None:
        qs = qs.filter(Q(utilisateur=utilisateur) | Q(participants=utilisateur)).distinct()
    return qs


def occurrences(qs, debut: datetime, fin: datetime, lecteur=None) -> list[Occurrence]:
    """Toutes les occurrences qui touchent [debut, fin[, répétitions comprises, triées."""
    qs = qs.filter(debut__lt=fin).filter(Q(repetition="", fin__gt=debut) | ~Q(repetition=""))
    res = []
    for ev in qs:
        masque = ev.type == "perso" and lecteur is not None and ev.utilisateur_id != lecteur.pk \
            and not any(p.pk == lecteur.pk for p in ev.participants.all())
        if not ev.repetition:
            res.append(Occurrence(ev, ev.debut, ev.fin, masque=masque))
            continue
        duree = ev.duree
        d0 = timezone.localtime(ev.debut)
        heure = d0.timetz().replace(tzinfo=None)
        j = max(d0.date(), timezone.localtime(debut).date() - timedelta(days=max(duree.days, 0) + 1))
        dernier = timezone.localtime(fin).date()
        if ev.repetition_fin:
            dernier = min(dernier, ev.repetition_fin)
        while j <= dernier:
            ok = (j.weekday() in JOURS_OUVRES) if ev.repetition == "jours" else (j.weekday() == d0.weekday())
            if ok and not ev.exclu(j):
                od = timezone.make_aware(datetime.combine(j, heure))
                if od < fin and od + duree > debut:
                    res.append(Occurrence(ev, od, od + duree, masque=masque))
            j += timedelta(days=1)
    res.sort(key=lambda o: (o.debut, -(o.fin - o.debut).total_seconds()))
    return res


def placer(occs: list[Occurrence], jour: date, h0: int = HEURE_DEBUT, h1: int = HEURE_FIN) -> list[Occurrence]:
    """Positionne les occurrences horaires d'un jour (en % de la colonne) et répartit les chevauchements."""
    d0 = debut_jour(jour) + timedelta(hours=h0)
    total = (h1 - h0) * 60
    jour_occs = [o for o in occs if not o.ev.journee_entiere and timezone.localtime(o.debut).date() == jour]
    groupes, groupe, fin_groupe = [], [], None
    for o in jour_occs:
        debut_min = max(0, (o.debut - d0).total_seconds() / 60)
        fin_min = min(total, max(debut_min + 15, (o.fin - d0).total_seconds() / 60))
        o.haut, o.hauteur = debut_min / total * 100, max(fin_min - debut_min, 15) / total * 100
        if groupe and o.debut >= fin_groupe:
            groupes.append(groupe)
            groupe = []
        fin_groupe = max(fin_groupe, o.fin) if groupe else o.fin
        groupe.append(o)
    if groupe:
        groupes.append(groupe)
    for g in groupes:
        colonnes: list[datetime] = []
        for o in g:
            for i, f in enumerate(colonnes):
                if o.debut >= f:
                    o.col, colonnes[i] = i, o.fin
                    break
            else:
                o.col = len(colonnes)
                colonnes.append(o.fin)
        for o in g:
            o.nb_cols = len(colonnes)
    return jour_occs


@dataclass
class Jour:
    date: date
    horaires: list = field(default_factory=list)
    journee: list = field(default_factory=list)
    taches: list = field(default_factory=list)
    aujourdhui: bool = False


def periode(vue: str, ref: date, week_end: bool | None = None) -> tuple[date, date]:
    """Premier et dernier jour affichés (inclus)."""
    if vue == "jour":
        return ref, ref
    if vue == "mois":
        premier = ref.replace(day=1)
        suivant = (premier + timedelta(days=32)).replace(day=1)
        return lundi(premier), lundi(suivant - timedelta(days=1)) + timedelta(days=6)
    return lundi(ref), lundi(ref) + timedelta(days=6)


def jours(vue: str, ref: date, occs: list[Occurrence], taches=(), h0=HEURE_DEBUT, h1=HEURE_FIN) -> list[Jour]:
    premier, dernier = periode(vue, ref)
    auj = timezone.localdate()
    res, j = [], premier
    while j <= dernier:
        jr = Jour(j, aujourdhui=j == auj)
        jr.horaires = placer(occs, j, h0, h1)
        jr.journee = [o for o in occs if o.ev.journee_entiere and _couvre(o, j)]
        jr.taches = [t for t in taches if t.echeance == j]
        res.append(jr)
        j += timedelta(days=1)
    return res


def _couvre(o: Occurrence, j: date) -> bool:
    """Un événement « toute la journée » couvre ses jours, du premier à la veille de sa fin."""
    a, b = timezone.localtime(o.debut).date(), timezone.localtime(o.fin).date()
    return a <= j < max(b, a + timedelta(days=1))


def avec_week_end(js: list[Jour], force: bool) -> list[Jour]:
    """Les samedis et dimanches ne s'affichent que s'il s'y passe quelque chose, ou sur demande."""
    if force or any((j.horaires or j.journee) for j in js if j.date.weekday() >= 5):
        return js
    return [j for j in js if j.date.weekday() < 5]


def plage_horaire(occs: list[Occurrence]) -> tuple[int, int]:
    """Élargit 7 h – 20 h si un événement déborde."""
    h0, h1 = HEURE_DEBUT, HEURE_FIN
    for o in occs:
        if o.ev.journee_entiere:
            continue
        a, b = timezone.localtime(o.debut), timezone.localtime(o.fin)
        h0 = min(h0, a.hour)
        if b.date() == a.date():
            h1 = max(h1, b.hour + (1 if b.minute else 0))
    return h0, min(h1, 24)


def titre_periode(vue: str, ref: date) -> str:
    if vue == "jour":
        return f"{JOURS[ref.weekday()].capitalize()} {ref.day} {MOIS[ref.month - 1]} {ref.year}"
    if vue == "mois":
        return f"{MOIS[ref.month - 1].capitalize()} {ref.year}"
    a, b = lundi(ref), lundi(ref) + timedelta(days=6)
    if a.month == b.month:
        return f"Du {a.day} au {b.day} {MOIS[b.month - 1]} {b.year}"
    return f"Du {a.day} {MOIS[a.month - 1]} au {b.day} {MOIS[b.month - 1]} {b.year}"


def deplacer_periode(vue: str, ref: date, sens: int) -> date:
    if vue == "jour":
        return ref + timedelta(days=sens)
    if vue == "mois":
        m = ref.month - 1 + sens
        return date(ref.year + m // 12, m % 12 + 1, 1)
    return ref + timedelta(days=7 * sens)


def du_jour(utilisateur, jour: date | None = None) -> list[Occurrence]:
    """Agenda d'une journée pour une personne (Ma journée)."""
    jour = jour or timezone.localdate()
    return occurrences(evenements_de(utilisateur), debut_jour(jour), debut_jour(jour + timedelta(days=1)), utilisateur)
