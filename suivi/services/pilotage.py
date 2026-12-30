"""Écran Pilotage : chiffres clés, liste « À décider » classée par enjeu, résumé du lundi."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from .. import regles
from ..models import Affaire
from . import activite, chiffres, factures, impayes, tresorerie
from .affaires import en_euros

GRAVITE = {"bad": 0, "warn": 1, "info": 2}


@dataclass
class Decision:
    gravite: str  # bad, warn, info
    titre: str
    detail: str
    lien: str
    action: str
    enjeu: float = 0


def a_decider(jour: date | None = None, treso: dict | None = None) -> list[Decision]:
    jour = jour or timezone.localdate()
    d: list[Decision] = []
    pl = impayes.pennylane()
    par_niveau: dict[int, list] = {}
    for x in impayes.liste(jour):
        if x.a_faire:
            par_niveau.setdefault(x.a_faire, []).append(x)
    for niveau, xs in par_niveau.items():
        lib, grav = regles.libelle_palier(niveau, pl), "bad" if niveau >= 3 else "warn"
        total = sum(float(x.facture.reste_du) for x in xs)
        if len(xs) == 1:
            f = xs[0].facture
            d.append(Decision(grav, f"{lib} : {f.client_nom}", f"Facture {f.numero}, {en_euros(f.reste_du)}, {xs[0].retard} jours de retard.",
                              reverse("suivi:facture", args=[f.pk]), f"Préparer : {lib.lower()}", total))
        else:
            gros = max(xs, key=lambda x: x.facture.reste_du).facture
            d.append(Decision(grav, f"{lib} : {len(xs)} factures, {en_euros(total)}",
                              f"Plus de {regles.JOURS_PALIER[niveau]} jours de retard. La plus importante : {gros.client_nom}, {en_euros(gros.reste_du)}.",
                              reverse("suivi:impayes"), "Voir les factures", total))
    if treso and treso["premier_negatif"]:
        s = treso["premier_negatif"]
        d.append(Decision("bad", f"Trésorerie négative la semaine du {s['debut']:%d/%m}",
                          f"Solde estimé {en_euros(s['solde'])}. Avancer des encaissements ou décaler une dépense.",
                          reverse("suivi:pilotage") + "#treso", "Voir la trésorerie", 1e9))
    for motif, a, texte in activite.a_surveiller(jour):
        d.append(Decision("warn" if motif != "date dépassée" else "info", f"Affaire {motif} : {a.compte.nom}", texte,
                          reverse("suivi:affaire", args=[a.pk]), "Ouvrir l'affaire", a.pondere))
    for a in Affaire.objects.filter(etape="devis", devis_date__lte=jour - timedelta(days=15)).select_related("compte"):
        d.append(Decision("warn", f"Devis sans réponse : {a.compte.nom}",
                          f"Envoyé le {a.devis_date:%d/%m}, {en_euros(a.devis_montant or a.montant)}. Relancer, ou classer l'affaire.",
                          reverse("suivi:affaire", args=[a.pk]), "Ouvrir l'affaire", float(a.montant)))
    n = Affaire.objects.filter(etape__in=regles.EN_COURS, responsable__isnull=True).count()
    if n:
        d.append(Decision("warn", f"{n} opportunité{'s' if n > 1 else ''} à attribuer", "Signalée(s) par l'équipe, personne ne les suit encore.",
                          reverse("suivi:pipeline") + "?qui=aucun", "Attribuer", 5e8))
    m = jour.replace(day=1) - timedelta(days=1)  # mois précédent
    if chiffres.a_un_budget(m.year):
        r, b = chiffres.facture_par_mois(m.year)[m.month - 1], chiffres.budget_par_mois(m.year)[m.month - 1]
        e = chiffres.ecart(r, b)
        if e is not None and e <= -10:
            d.append(Decision("warn", f"{chiffres.MOIS[m.month - 1].capitalize()} sous le budget ({e} %)",
                              f"{en_euros(r)} facturés pour {en_euros(b)} prévus.",
                              reverse("suivi:chiffres") + f"?annee={m.year}&mois={m.month}", "Voir les chiffres", float(b - r)))
    dernier = factures.derniere_mise_a_jour()
    if not dernier or (timezone.now() - dernier.applique_le).days > 35:
        d.append(Decision("info", "Chiffres à mettre à jour",
                          "Aucun export de factures importé." if not dernier else f"Dernier export importé le {dernier.applique_le:%d/%m/%Y}.",
                          reverse("suivi:importer"), "Importer l'export Pennylane"))
    return sorted(d, key=lambda x: (GRAVITE[x.gravite], -x.enjeu))


def _taux(a: float, b: float) -> int | None:
    return round(100 * a / b) if b else None


def entonnoir(debut: date, sem: dict) -> list[dict]:
    """Les quatre marches de la semaine, avec le taux de passage depuis la marche précédente."""
    signees = Affaire.objects.filter(etape="gagnee", close_le__gte=debut).count()
    marches = [("Appels notés", sem["appels"], ""), ("RDV fixés", sem["rdv"], ""), ("Devis envoyés", sem["devis"], ""),
               ("Affaires signées", signees, en_euros(sem["signe"]) if sem["signe"] else "")]
    out = []
    for i, (lib, n, montant) in enumerate(marches):
        out.append({"libelle": lib, "n": n, "montant": montant, "taux": _taux(n, marches[i - 1][1]) if i else None})
    return out


def affaires_a_pousser(jour: date, n: int = 5) -> list[dict]:
    """Les affaires en cours au plus gros montant pondéré, avec leur prochaine action."""
    from .affaires import etat_action
    qs = sorted(Affaire.objects.filter(etape__in=regles.EN_COURS).select_related("compte", "prochaine_tache", "responsable"),
                key=lambda a: -a.pondere)[:n]
    return [{"a": a, "etape": regles.LIBELLES[a.etape], "action": etat_action(a, jour)} for a in qs]


def accroche(t: dict) -> dict:
    """Phrase d'ouverture : ce qui est en jeu et ce qui presse. Faits du tableau uniquement."""
    urgentes = [d for d in t["decisions"] if d.gravite == "bad"]
    if t["nb_affaires"]:
        titre = f"{en_euros(t['pondere'])} en jeu sur {t['nb_affaires']} affaire{'s' if t['nb_affaires'] > 1 else ''}."
    else:
        titre = "Aucune affaire en cours."
    if urgentes:
        suite = f"{len(urgentes)} point{'s' if len(urgentes) > 1 else ''} urgent{'s' if len(urgentes) > 1 else ''} à traiter."
    elif t["decisions"]:
        suite = f"{len(t['decisions'])} point{'s' if len(t['decisions']) > 1 else ''} à décider, rien d'urgent."
    else:
        suite = "Rien d'urgent : toutes les affaires ont une action à jour."
    premiere = t["decisions"][0] if t["decisions"] else None
    return {"titre": titre, "suite": suite, "premiere": premiere}


def tableau(jour: date | None = None) -> dict:
    jour = jour or timezone.localdate()
    treso = tresorerie.semaines(jour)
    tot = impayes.totaux(jour)
    fact = sum(chiffres.facture_par_mois(jour.year), Decimal("0"))
    bud = sum(chiffres.budget_par_mois(jour.year), Decimal("0"))
    debut = activite.debut_semaine(jour)
    sem = activite.compteurs(debut)
    return {
        "treso": treso, "totaux": tot, "facture_annee": fact, "budget_annee": bud,
        "taux_budget": round(float(fact / bud * 100)) if bud else None,
        "pondere": chiffres.pondere(regles.EN_COURS), "nb_affaires": Affaire.objects.filter(etape__in=regles.EN_COURS).count(),
        "decisions": a_decider(jour, treso), "impayes": impayes.liste(jour)[:8],
        "semaine": {k: sum(x[k] for x in sem) for k in ("appels", "rdv", "devis", "apportees", "signe")},
        "debut_semaine": debut, "maj": factures.derniere_mise_a_jour(),
    }


def tableau_complet(jour: date | None = None) -> dict:
    """Tableau de l'écran Pilotage : tableau() plus l'accroche, l'entonnoir, les affaires à pousser, l'équipe et les objections."""
    from . import objections, reconquete
    jour = jour or timezone.localdate()
    t = tableau(jour)
    t["accroche"] = accroche(t)
    t["entonnoir"] = entonnoir(t["debut_semaine"], t["semaine"])
    t["a_pousser"] = affaires_a_pousser(jour)
    t["equipe"] = sorted(activite.compteurs(t["debut_semaine"]), key=lambda x: (-x["signe"], -x["devis"], -x["rdv"], -x["appels"]))
    t["objections"] = objections.recentes(7)[:3]
    from ..models import Reconquete
    rq = reconquete.synthese(reconquete.lignes(jour)) if Reconquete.objects.exists() else None
    t["reconquete"] = rq and {"total": rq["actifs"], "contactes": rq["contactes"], "rdv": rq["rdv"], "signes": rq["signes"],
                              "nb_prio": rq["nb_prio"], "part": _taux(rq["contactes"], rq["actifs"]) or 0}
    t["budget_part"] = min(t["taux_budget"], 100) if t["taux_budget"] is not None else None
    t["resume"] = resume_texte(jour, t)
    return t


def resume_texte(jour: date | None = None, t: dict | None = None) -> str:
    """Résumé du lundi, en texte brut, pour le courriel."""
    jour = jour or timezone.localdate()
    t = t or tableau(jour)
    lignes = [f"Pilotage FORMA'ST, semaine du {t['debut_semaine']:%d/%m/%Y}", ""]
    lignes.append(f"Facturé {jour.year} : {en_euros(t['facture_annee'])}" + (f" ({t['taux_budget']} % du budget)" if t["taux_budget"] is not None else ""))
    lignes.append(f"À encaisser : {en_euros(t['totaux']['a_encaisser'])}, dont {en_euros(t['totaux']['en_retard'])} en retard")
    lignes.append(f"Affaires en cours : {t['nb_affaires']}, pondéré {en_euros(t['pondere'])}")
    if t["treso"]:
        pb = t["treso"]["plus_bas"]
        lignes.append(f"Trésorerie estimée : point bas {en_euros(pb['solde'])} la semaine du {pb['debut']:%d/%m}")
    lignes += ["", "À décider ou à faire :"]
    lignes += [f"- {d.titre}. {d.detail}" for d in t["decisions"][:10]] or ["- Rien d'urgent."]
    return "\n".join(lignes)
