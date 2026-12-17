"""Qualification d'une base importée : appels planifiés par lots et suite donnée à chaque appel."""

from __future__ import annotations

from datetime import date, timedelta

from django.utils import timezone

from ..models import Activite, Compte, Tache

# résultat → (libellé, statut du compte ou None, jours avant le rappel ou None, report « Pas maintenant » en jours)
RESULTATS = {
    "rdv": ("Rendez-vous fixé", "RDV fixé", None, None),
    "interesse": ("Intéressé, à suivre", "En contact", 7, None),
    "rappeler": ("À rappeler", None, 7, None),
    "injoignable": ("Injoignable ou messagerie", None, 2, None),
    "pas_maintenant": ("Pas maintenant", "Pas maintenant", None, 180),
    "pas_interesse": ("Pas intéressé", "Écarté", None, None),
}
STATUTS_A_TRAITER = ("Nouveau", "À qualifier", "À contacter")
# Libellés courts de la feuille d'appels, dans l'ordre de fréquence en prospection téléphonique.
BOUTONS_RESULTAT = [("injoignable", "Injoignable"), ("rappeler", "À rappeler"), ("interesse", "Intéressé"),
                    ("rdv", "RDV fixé"), ("pas_maintenant", "Pas maintenant"), ("pas_interesse", "Pas intéressé")]


def jours_ouvres(debut: date, n: int):
    """Les n prochains jours du lundi au vendredi, à partir de debut inclus."""
    d, sortie = debut, []
    while len(sortie) < n:
        if d.weekday() < 5:
            sortie.append(d)
        d += timedelta(days=1)
    return sortie


def sans_tache(comptes):
    """Comptes à traiter qui n'ont aucune tâche ouverte."""
    ouverts = set(Tache.objects.filter(faite_le__isnull=True, compte__in=comptes).values_list("compte_id", flat=True))
    return [c for c in comptes if c.pk not in ouverts and c.statut in STATUTS_A_TRAITER]


def planifier_appels(comptes, par_jour: int, utilisateur=None, debut: date | None = None) -> dict:
    """Crée une tâche d'appel par compte, par lots de `par_jour` jours ouvrés. Les comptes qui ont déjà une tâche ouverte sont sautés."""
    par_jour = max(1, min(int(par_jour or 10), 50))
    a_planifier = sorted(sans_tache(list(comptes)), key=lambda c: (-c.score, c.nom))
    if not a_planifier:
        return {"crees": 0, "jours": 0, "fin": None}
    jours = jours_ouvres(debut or timezone.localdate(), -(-len(a_planifier) // par_jour))
    for i, c in enumerate(a_planifier):
        k = c.contact_principal()
        Tache.objects.create(compte=c, contact=k, type="appel", echeance=jours[i // par_jour], assignee=utilisateur, origine="Qualification",
                             titre=f"Qualifier {c.nom} : appeler {k.nom_complet if k and k.role != 'standard' else 'le standard'}")
    return {"crees": len(a_planifier), "jours": len(jours), "fin": jours[-1]}


def noter_appel(c: Compte, resultat: str, texte: str = "", rappel: date | None = None, utilisateur=None) -> str:
    """Enregistre la suite d'un appel : note, statut, tâche ouverte soldée, rappel ou date de reprise. Renvoie le message à afficher."""
    if resultat not in RESULTATS:
        raise ValueError(resultat)
    libelle, statut, jours_rappel, report = RESULTATS[resultat]
    aujourd_hui = timezone.localdate()
    Activite.objects.create(compte=c, type="appel", utilisateur=utilisateur, texte=f"Appel : {libelle.lower()}." + (f" {texte.strip()}" if texte.strip() else ""))
    Tache.objects.filter(compte=c, type__in=["appel", "qualifier"], faite_le__isnull=True, echeance__lte=aujourd_hui).update(faite_le=timezone.now())
    champs = []
    if statut and statut != c.statut:
        c.statut = statut
        champs.append("statut")
    elif c.statut in ("Nouveau", "À qualifier"):
        c.statut = "À contacter"
        champs.append("statut")
    suite = ""
    if report:
        c.date_reprise = rappel or aujourd_hui + timedelta(days=report)
        champs.append("date_reprise")
        suite = f" Reprise le {c.date_reprise:%d/%m/%Y}."
    if champs:
        c.save(update_fields=champs)
        if "statut" in champs:
            Activite.objects.create(compte=c, type="statut", texte=f"Statut → {c.statut}", utilisateur=utilisateur)
    if jours_rappel is not None or (rappel and not report):
        quand = rappel or jours_ouvres(aujourd_hui + timedelta(days=jours_rappel), 1)[0]  # jamais un week-end
        k = c.contact_principal()
        Tache.objects.create(compte=c, contact=k, type="appel", echeance=quand, assignee=utilisateur, origine="Suite d'appel",
                             titre=f"Rappeler {k.nom_complet if k and k.role != 'standard' else c.nom}")
        suite = f" Rappel prévu le {quand:%d/%m/%Y}."
    return f"Appel noté : {libelle.lower()}.{suite}"
