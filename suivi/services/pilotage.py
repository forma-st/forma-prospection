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


def semaines(jour: date, n: int = 12) -> dict:
    """Les n dernières semaines (lundi à dimanche, la semaine en cours comprise) : appels, RDV, devis, signé.
    Mêmes règles de comptage que activite.compteurs, pour toute l'équipe."""
    from django.db.models import Q
    from prospection.models import Activite
    lundis = [activite.debut_semaine(jour) - timedelta(weeks=n - 1 - i) for i in range(n)]
    fin = lundis[-1] + timedelta(days=7)
    acts = list(Activite.objects.filter(cree_le__gte=activite._depuis(lundis[0]))
                .filter(Q(type="appel") | Q(type="statut", texte__endswith="RDV fixé")).values("type", "texte", "cree_le", "compte_id"))
    devis = list(Affaire.objects.filter(devis_date__gte=lundis[0], devis_date__lt=fin).values("devis_date", "devis_montant", "montant"))
    signes = list(Affaire.objects.filter(etape="gagnee", close_le__gte=lundis[0], close_le__lt=fin).values("close_le", "montant"))

    def rang(d) -> int:
        d = timezone.localtime(d).date() if hasattr(d, "hour") else d
        return min(max((d - lundis[0]).days // 7, 0), n - 1)

    appels, rdv, nb_devis, mt_devis, signe = [0] * n, [set() for _ in range(n)], [0] * n, [0.0] * n, [0.0] * n
    for x in acts:
        i = rang(x["cree_le"])
        if x["type"] == "appel":
            appels[i] += 1
            if x["texte"].startswith("Appel : rendez-vous fixé"):
                rdv[i].add(x["compte_id"])
        else:
            rdv[i].add(x["compte_id"])
    for x in devis:
        i = rang(x["devis_date"])
        nb_devis[i] += 1
        mt_devis[i] += float(x["devis_montant"] or x["montant"] or 0)
    for x in signes:
        signe[rang(x["close_le"])] += float(x["montant"] or 0)
    return {"lundis": lundis, "libelles": [f"{l:%d/%m}" for l in lundis], "appels": appels, "rdv": [len(r) for r in rdv],
            "devis": nb_devis, "montant_devis": mt_devis, "signe": signe}


def _graphes(jour: date, t: dict) -> dict:
    """Graphiques de l'écran : tendances sur 12 semaines, entonnoir proportionnel, encaissements, reconquête."""
    from . import chiffres as ch, graphiques, tableau_bord
    h = semaines(jour)
    g = {"h": h}
    # Deux petits graphiques plutôt qu'un : les RDV (quelques-uns) seraient écrasés par l'échelle des appels.
    g["appels"] = graphiques.serie_temporelle(h["libelles"], [{"cle": "ap", "nom": "Appels notés", "forme": "barre", "valeurs": h["appels"]}],
                                              courant=len(h["libelles"]) - 1, unite="nb")
    g["rdv"] = graphiques.serie_temporelle(h["libelles"], [{"cle": "rdv", "nom": "RDV fixés", "forme": "barre", "valeurs": h["rdv"]}],
                                           courant=len(h["libelles"]) - 1, unite="nb")
    g["activite"] = {"vide": not any(h["appels"]) and not any(h["rdv"]), "appels": sum(h["appels"]), "rdv": sum(h["rdv"]),
                     "taux": _taux(sum(h["rdv"]), sum(h["appels"]))}
    g["ventes"] = graphiques.serie_temporelle(h["libelles"], [
        {"cle": "r", "nom": "Signé", "forme": "barre", "valeurs": h["signe"]},
        {"cle": "dv", "nom": "Devis envoyés", "forme": "ligne", "valeurs": h["montant_devis"]},
    ], courant=len(h["libelles"]) - 1)
    g["ventes"]["vide"] = not any(h["signe"]) and not any(h["montant_devis"])
    g["signe_tendance"] = graphiques.tendance(h["signe"])
    g["signe_12"] = sum(h["signe"])
    haut = max([m["n"] for m in t["entonnoir"]] + [1])
    for m in t["entonnoir"]:
        m["pct"] = m["n"] / haut * 100
    tot = t["totaux"]
    a_echoir = float(tot["a_encaisser"] - tot["en_retard"])
    base = float(tot["a_encaisser"]) or 1.0
    g["encaisser"] = {"echoir": a_echoir, "retard": float(tot["en_retard"]), "p_echoir": a_echoir / base * 100,
                      "p_retard": float(tot["en_retard"]) / base * 100}
    tch = ch.tableau(jour.year, jour.month, "mois", "budget", "", jour)
    g["ch"] = tch
    g["objectif"] = {"g": tableau_bord.donnees({"id": "objectif", "options": {}}, tch, jour)}
    opt = {"forme": "barre", "n1": "oui", "budget": "oui"}
    g["mensuel"] = {"g": tableau_bord.donnees({"id": "mensuel", "options": opt}, tch, jour), "options": opt}
    g["pipeline"] = {"g": tableau_bord.donnees({"id": "pipeline", "options": {}}, tch, jour)}
    return g


def _anneau_reconquete(rq: dict) -> dict:
    from . import graphiques
    e = rq["etats"]
    parts = [{"txt": "À relancer", "v": e["a_relancer"], "slot": 1}, {"txt": "Contactés", "v": e["contacte"], "slot": 2},
             {"txt": "RDV ou devis", "v": e["rdv"] + e["devis"], "slot": 3}, {"txt": "Signés", "v": e["signe"], "slot": 4},
             {"txt": "Plus tard ou perdus", "v": e["plus_tard"] + e["perdu"], "slot": 5}]
    parts = [p for p in parts if p["v"]]
    return graphiques.anneau(parts)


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
                              "nb_prio": rq["nb_prio"], "part": _taux(rq["contactes"], rq["actifs"]) or 0, "anneau": _anneau_reconquete(rq)}
    t["g"] = _graphes(jour, t)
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
