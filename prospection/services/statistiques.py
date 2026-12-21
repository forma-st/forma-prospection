"""Statistiques des e-mails de prospection : par période, par séquence et par étape.

Mesures sans traceur : envoyés, revenus (adresse invalide), réponses, réponses positives, oppositions, RDV, délai de réponse.
Une réponse est rattachée au dernier e-mail envoyé au même contact avant elle."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from django.utils import timezone

from ..models import Compte, Message

PERIODES = {"semaine": (7, "7 derniers jours"), "mois": (30, "30 derniers jours"), "trimestre": (91, "3 derniers mois")}
STATUTS_RDV = ("RDV fixé", "Transmis au CRM", "Client")
NON_REPONSES = ("absence", "rebond")


@dataclass
class Mesures:
    envoyes: int = 0
    revenus: int = 0
    reponses: int = 0
    positives: int = 0
    oppositions: int = 0
    rdv: int = 0
    delais: list = field(default_factory=list)
    comptes_rdv: set = field(default_factory=set)

    @property
    def delivres(self) -> int:
        return max(0, self.envoyes - self.revenus)

    @property
    def taux_reponse(self) -> int | None:
        return round(self.reponses / self.delivres * 100) if self.delivres else None

    @property
    def taux_positif(self) -> int | None:
        return round(self.positives / self.delivres * 100) if self.delivres else None

    @property
    def rdv_pour_100(self) -> float | None:
        return round(self.rdv / self.envoyes * 100, 1) if self.envoyes else None

    @property
    def delai_moyen(self) -> float | None:
        """Délai moyen de réponse, en jours."""
        return round(sum(self.delais) / len(self.delais), 1) if self.delais else None


def bornes(periode: str, maintenant: datetime | None = None) -> tuple[datetime, datetime, datetime]:
    """(début, fin, début de la période précédente de même durée)."""
    maintenant = maintenant or timezone.now()
    jours = PERIODES.get(periode, PERIODES["mois"])[0]
    debut = maintenant - timedelta(days=jours)
    return debut, maintenant, debut - timedelta(days=jours)


def _cle(m: Message):
    return ("k", m.contact_id) if m.contact_id else ("c", m.compte_id)


def mesurer(debut: datetime, fin: datetime) -> dict:
    """Mesures globales, par séquence et par étape, pour les e-mails envoyés entre début et fin."""
    envoyes = list(Message.objects.filter(sens="sortant", statut="envoye", redirige_test=False, envoye_le__gte=debut, envoye_le__lt=fin)
                   .select_related("etape__sequence", "compte").order_by("envoye_le"))
    cles = {_cle(m) for m in envoyes}
    recus = [r for r in Message.objects.filter(sens="entrant", cree_le__gte=debut).select_related("compte").order_by("cree_le") if _cle(r) in cles]
    par_cle: dict = {}
    for m in envoyes:
        par_cle.setdefault(_cle(m), []).append(m)
    total, sequences, etapes = Mesures(), {}, {}
    groupes = {}
    for m in envoyes:
        seq = m.etape.sequence if m.etape_id else None
        g = [total, sequences.setdefault(seq.pk if seq else None, Mesures())]
        if m.etape_id:
            g.append(etapes.setdefault(m.etape_id, Mesures()))
        groupes[m.pk] = g
        for x in g:
            x.envoyes += 1
    deja = set()
    for r in recus:
        avant = [m for m in par_cle.get(_cle(r), []) if m.envoye_le <= r.cree_le]
        if not avant:
            continue
        m = avant[-1]
        g = groupes[m.pk]
        if r.classe == "rebond":
            for x in g:
                x.revenus += 1
            continue
        if r.classe == "absence" or (m.pk, "rep") in deja:
            continue
        deja.add((m.pk, "rep"))
        for x in g:
            x.reponses += 1
            x.delais.append((r.cree_le - m.envoye_le).total_seconds() / 86400)
            if r.classe == "interesse":
                x.positives += 1
            if r.classe == "opposition":
                x.oppositions += 1
            if r.compte and r.compte.statut in STATUTS_RDV and r.compte_id not in x.comptes_rdv:
                x.comptes_rdv.add(r.compte_id)
                x.rdv += 1
    return {"total": total, "sequences": sequences, "etapes": etapes}


def ecart(v, ref) -> int | None:
    if v is None or ref in (None, 0):
        return None
    return round((v - ref) / ref * 100)


def tableau(periode: str = "mois", maintenant: datetime | None = None) -> dict:
    from ..models import Sequence
    debut, fin, avant = bornes(periode, maintenant)
    cur, prec = mesurer(debut, fin), mesurer(avant, debut)
    t, p = cur["total"], prec["total"]
    lignes = []
    for s in Sequence.objects.prefetch_related("etapes").order_by("nom"):
        ms = cur["sequences"].get(s.pk)
        if not ms:
            continue
        etapes = [(e, cur["etapes"].get(e.pk, Mesures())) for e in s.etapes.order_by("ordre") if e.type == "email"]
        lignes.append({"sequence": s, "m": ms, "etapes": etapes})
    if None in cur["sequences"]:
        lignes.append({"sequence": None, "m": cur["sequences"][None], "etapes": []})
    lignes.sort(key=lambda x: -(x["m"].taux_reponse or 0))
    return {
        "periode": periode, "libelle": PERIODES.get(periode, PERIODES["mois"])[1], "debut": debut, "t": t, "p": p,
        "evol_envoyes": ecart(t.envoyes, p.envoyes), "evol_reponse": (t.taux_reponse - p.taux_reponse) if t.taux_reponse is not None and p.taux_reponse is not None else None,
        "lignes": lignes,
    }


def par_etape(sequence, maintenant: datetime | None = None, jours: int = 91) -> dict:
    """Résultats de chaque étape e-mail d'une séquence sur les 3 derniers mois."""
    fin = maintenant or timezone.now()
    r = mesurer(fin - timedelta(days=jours), fin)
    return {e.pk: r["etapes"].get(e.pk, Mesures()) for e in sequence.etapes.all()}
