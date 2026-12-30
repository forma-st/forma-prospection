"""Données des graphiques des écrans de prospection (Ma journée, Prospects, Tâches, Historique, Statistiques,
Réponses). Uniquement des comptages sur les données de l'outil ; aucun calcul dans les gabarits."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from suivi.services import graphiques

from .. import regles
from ..models import Activite, Message, Tache

JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]

# Couleur d'un statut : liée au statut, jamais à son rang dans la liste affichée.
TEINTE_STATUT = {"Nouveau": "gris", "À qualifier": "s4", "À contacter": "s1", "En contact": "s5", "A répondu": "s2",
                 "RDV fixé": "s3", "Transmis au CRM": "s3", "Client": "ok", "Pas maintenant": "gris"}


def _debut(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, time.min))


def _jours_ouvres(jour: date, n: int) -> list[date]:
    res, d = [], jour
    while len(res) < n:
        if d.weekday() < 5:
            res.append(d)
        d -= timedelta(days=1)
    return list(reversed(res))


def journee(utilisateur, faites: int, objectif: int, jour: date | None = None) -> dict:
    """Anneau de l'objectif du jour et appels notés sur les 10 derniers jours ouvrés (par la personne connectée)."""
    jour = jour or timezone.localdate()
    jours = _jours_ouvres(jour, 10)
    compte = Counter(timezone.localtime(c).date() for c in Activite.objects.filter(
        utilisateur=utilisateur, type="appel", cree_le__gte=_debut(jours[0])).values_list("cree_le", flat=True))
    libs = [str(d.day) for d in jours]
    g = graphiques.colonnes(libs, [compte.get(d, 0) for d in jours], nom="Appels notés", courant=len(jours) - 1)
    fait = min(faites, objectif) if objectif else faites
    anneau = graphiques.anneau([{"txt": "Faites", "v": fait, "slot": 3}, {"txt": "Reste", "v": max(objectif - fait, 0), "slot": None,
                                                                         "slot_classe": "vide"}])
    moyenne = round(g["total"] / len(jours), 1) if jours else 0
    return {"appels": g, "anneau": anneau, "moyenne": moyenne, "atteint": bool(objectif) and faites >= objectif,
            "reste": max(objectif - faites, 0), "centre": str(faites), "sous": f"sur {objectif}"}


def prospects(comptes) -> dict:
    """Répartition des prospects affichés par statut (barre segmentée) et par palier."""
    par = Counter(c.statut for c in comptes)
    paliers = Counter(c.palier for c in comptes)
    statuts = [s for s in regles.STATUTS if s in TEINTE_STATUT]
    g = graphiques.segments([{"txt": s, "v": par.get(s, 0), "teinte": TEINTE_STATUT[s]} for s in statuts if par.get(s)])
    p = graphiques.segments([{"txt": f"Palier {x}", "v": paliers.get(x, 0), "teinte": t} for x, t in (("A", "ok"), ("B", "warn"), ("C", "gris"))])
    return {"statuts": g, "paliers": p, "nb": len(comptes)}


def taches(qs, jour: date | None = None) -> dict:
    """Tâches à faire : en retard, aujourd'hui, dans les 7 jours, plus tard ; et par type."""
    jour = jour or timezone.localdate()
    ouvertes = [t for t in qs if not t.faite_le]
    seaux = Counter("retard" if t.echeance < jour else "jour" if t.echeance == jour else "semaine" if t.echeance <= jour + timedelta(days=7) else "tard"
                    for t in ouvertes)
    g = graphiques.segments([{"txt": "En retard", "v": seaux["retard"], "teinte": "bad"}, {"txt": "Aujourd'hui", "v": seaux["jour"], "teinte": "warn"},
                             {"txt": "Dans les 7 jours", "v": seaux["semaine"], "teinte": "s1"}, {"txt": "Plus tard", "v": seaux["tard"], "teinte": "gris"}])
    types = Counter(t.type for t in ouvertes)
    noms = dict(Tache.TYPES)
    b = graphiques.barlist([{"txt": noms.get(k, k), "v": n, "url": f"?type={k}"} for k, n in types.most_common()])
    return {"seaux": g, "types": b, "nb": len(ouvertes), "retard": seaux["retard"]}


def historique(lignes, jour: date | None = None) -> dict:
    """Échéances de recyclage par mois sur les 12 prochains mois (sessions et stagiaires), et état des lignes."""
    jour = jour or timezone.localdate()
    mois = [(jour.year + (jour.month - 1 + i) // 12, (jour.month - 1 + i) % 12 + 1) for i in range(12)]
    sessions, stagiaires = Counter(), Counter()
    retard = 0
    for h in lignes:
        e = jour + timedelta(days=h.jours_restants)
        if h.jours_restants < 0:
            retard += 1
            continue
        if (e.year, e.month) in mois:
            sessions[(e.year, e.month)] += 1
            stagiaires[(e.year, e.month)] += h.nb_stagiaires
    libs = [MOIS[m - 1] + (f" {a % 100}" if m == 1 else "") for a, m in mois]
    g = graphiques.colonnes(libs, [stagiaires[k] for k in mois], nom="Stagiaires à recycler")
    return {"mois": g, "sessions": sum(sessions.values()), "stagiaires": int(g["total"]), "retard": retard}


def statistiques(jour: date | None = None, semaines: int = 12) -> dict:
    """E-mails envoyés et réponses reçues par semaine (petits multiples : deux échelles, jamais un double axe)."""
    jour = jour or timezone.localdate()
    lundi = jour - timedelta(days=jour.weekday())
    lundis = [lundi - timedelta(weeks=semaines - 1 - i) for i in range(semaines)]

    def rang(d) -> int:
        return min(max((timezone.localtime(d).date() - lundis[0]).days // 7, 0), semaines - 1)
    env, rep = [0] * semaines, [0] * semaines
    for d in Message.objects.filter(sens="sortant", statut="envoye", envoye_le__gte=_debut(lundis[0])).values_list("envoye_le", flat=True):
        env[rang(d)] += 1
    for d in Message.objects.filter(sens="entrant", cree_le__gte=_debut(lundis[0])).exclude(classe__in=["absence", "rebond"]).values_list("cree_le", flat=True):
        rep[rang(d)] += 1
    libs = [f"{x:%d/%m}" for x in lundis]
    return {"envoyes": graphiques.colonnes(libs, env, cle="ap", nom="E-mails envoyés", courant=semaines - 1),
            "reponses": graphiques.colonnes(libs, rep, cle="rdv", nom="Réponses reçues", courant=semaines - 1),
            "vide": not any(env) and not any(rep)}


def classes_reponses(classes: list[tuple[str, int]]) -> dict:
    """Réponses par type, en liste à barres (les libellés viennent de Message.CLASSES)."""
    return graphiques.barlist([{"txt": lib, "v": n} for lib, n in classes])



def sequences(liste, stats: dict) -> dict:
    """Liste des séquences : contacts en cours par séquence, et taux de réponse des séquences qui ont envoyé."""
    en_cours = graphiques.barlist(sorted(({"txt": s.nom, "v": s.nb_actives, "note": f"{s.nb_total} inscrits"} for s in liste if s.nb_total),
                                         key=lambda x: -x["v"]))
    avec = [s for s in liste if stats[s.pk]["envoyes"]]
    taux = graphiques.barlist(sorted(({"txt": s.nom, "v": stats[s.pk]["taux"], "teinte": "s3", "note": f"{stats[s.pk]['reponses']} réponse"
                                       + ("s" if stats[s.pk]["reponses"] > 1 else "")} for s in avec), key=lambda x: -x["v"]))
    return {"en_cours": en_cours, "taux": taux, "vide": not any(s.nb_total for s in liste)}


def sequence(s) -> dict:
    """Une séquence : état des inscriptions, et e-mails envoyés et réponses par étape."""
    from ..models import Inscription
    par = Counter(Inscription.objects.filter(sequence=s).values_list("statut", flat=True))
    etats = graphiques.segments([{"txt": "En cours", "v": par["active"], "teinte": "s1"}, {"txt": "En pause", "v": par["pause"], "teinte": "s4"},
                                 {"txt": "Terminées", "v": par["terminee"], "teinte": "ok"}, {"txt": "Arrêtées", "v": par["arretee"], "teinte": "gris"}])
    lignes = []
    for e in s.etapes.all().order_by("ordre"):
        if e.type != "email":
            continue
        n = Message.objects.filter(etape=e, sens="sortant", statut="envoye").count()
        lignes.append({"txt": f"Étape {e.ordre}", "v": n, "note": (e.objet or "")[:50]})
    return {"etats": etats, "etapes": graphiques.barlist(lignes)}


def campagne(b: dict) -> dict:
    """Une campagne : entonnoir des fiches (de l'établissement trouvé au RDV), et coordonnées disponibles."""
    etapes = [("Établissements trouvés", b["total"], "gris"), ("Avec un téléphone ou un e-mail", b["total"] - len(b["sans_coordonnees"]), "s1"),
              ("Appels prévus ou en séquence", b["appels"] + b["en_sequence"], "s1"), ("En contact", b["contact"], "s2"),
              ("Rendez-vous", b["rdv"], "s3"), ("Clients", b["clients"], "ok")]
    entonnoir = graphiques.barlist([{"txt": t, "v": v, "teinte": te} for t, v, te in etapes])
    return {"entonnoir": entonnoir}


def campagnes(liste) -> list:
    """Pour chaque campagne de la liste : barre segmentée de l'avancement des fiches."""
    res = []
    for c, b in liste:
        reste = max(b["total"] - b["contact"] - b["rdv"] - b["clients"], 0)
        res.append((c, b, graphiques.segments([{"txt": "À contacter", "v": reste, "teinte": "gris"}, {"txt": "En contact", "v": b["contact"], "teinte": "s2"},
                                               {"txt": "RDV", "v": b["rdv"], "teinte": "s3"}, {"txt": "Clients", "v": b["clients"], "teinte": "ok"}])))
    return res
