"""Recherche des coordonnées en masse : après un import ou sur une sélection de prospects.

Les fiches demandées entrent dans une file (Compte.enrichir_demande_le). La file est traitée en arrière-plan,
fiche par fiche, sans bloquer l'écran :
1. rapprochement avec l'annuaire officiel si la fiche n'a pas de SIREN (nom et commune, confiance 80 % au moins) ;
2. recherche des coordonnées (services/coordonnees.py) : adresse, dirigeants publics, site, standard, e-mail générique.
Aucun e-mail nominatif n'est deviné. Un seul traitement tourne à la fois (verrou), pour ménager les services publics.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from pathlib import Path

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .. import regles
from ..models import Compte
from . import coordonnees, sirene

log = logging.getLogger("prospection.enrichissement")

VERROU = Path(settings.BASE_DIR) / "enrichissement.lock"
ETAT = Path(settings.BASE_DIR) / "cache" / "enrichissement.json"
JOURNAL = Path(settings.BASE_DIR) / "logs" / "enrichissement.log"


def _noter_etat(bilan: dict, erreur: str = "") -> None:
    import json
    try:
        ETAT.parent.mkdir(exist_ok=True)
        ETAT.write_text(json.dumps({**bilan, "fin": timezone.now().isoformat(), "derniere_erreur": erreur[:300]}))
    except OSError as e:
        log.warning("État de la recherche non enregistré : %s", e)


def etat() -> dict:
    """Dernier passage du traitement : quand, combien, et la dernière erreur. {} si aucun passage enregistré."""
    import json
    from datetime import datetime
    try:
        d = json.loads(ETAT.read_text())
        d["fin"] = datetime.fromisoformat(d["fin"])
        d["il_y_a_min"] = int((timezone.now() - d["fin"]).total_seconds() // 60)
        return d
    except (OSError, ValueError, KeyError):
        return {}


def en_attente():
    return Compte.objects.filter(enrichir_demande_le__isnull=False)


def demander(comptes) -> int:
    """Place les fiches dans la file. Ignore les clients, écartés et opposés, et celles déjà en attente."""
    ids = [c.pk if isinstance(c, Compte) else int(c) for c in comptes]
    return (Compte.objects.filter(pk__in=ids, enrichir_demande_le__isnull=True)
            .exclude(statut__in=regles.STATUTS_INACTIFS).update(enrichir_demande_le=timezone.now()))


def demander_nouvelles() -> int:
    """Recherche automatique : toute fiche active jamais recherchée entre dans la file (import, saisie, recherche automatique)."""
    from ..models import Parametres
    if not Parametres.get().coordonnees_auto:
        return 0
    ids = list(Compte.objects.filter(coordonnees_le__isnull=True, enrichir_demande_le__isnull=True)
               .exclude(statut__in=regles.STATUTS_INACTIFS).values_list("pk", flat=True)[:2000])
    return demander(ids)


def traiter_une(c: Compte, client=None) -> list[str]:
    trouve = []
    if not c.siren:
        ok, _ = sirene.rapprocher(c)
        if ok:
            c.refresh_from_db()
            trouve.append(f"SIREN {c.siren}")
    return trouve + coordonnees.enrichir(c, client=client)


def traiter(maximum: int = 40, budget_s: float = 200) -> dict:
    """Traite la file, les plus anciennes demandes puis les meilleurs scores d'abord, dans la limite du temps donné."""
    bilan = {"examines": 0, "completes": 0, "erreurs": 0, "restants": 0}
    derniere = ""
    debut = time.monotonic()
    client = coordonnees._client()
    while bilan["examines"] < maximum and time.monotonic() - debut < budget_s:
        c = en_attente().order_by("enrichir_demande_le", "-score").first()
        if not c:
            break
        # réservation : la fiche sort de la file avant la recherche, même en cas d'erreur
        if not Compte.objects.filter(pk=c.pk, enrichir_demande_le__isnull=False).update(enrichir_demande_le=None):
            continue
        c.enrichir_demande_le = None  # sinon la sauvegarde de la fiche en fin de recherche la remet dans la file
        bilan["examines"] += 1
        try:
            if traiter_une(c, client):
                bilan["completes"] += 1
        except Exception as e:  # site injoignable, annuaire saturé : on passe à la suivante
            bilan["erreurs"] += 1
            derniere = f"{c.nom} : {e.__class__.__name__} : {e}"
            log.warning("Coordonnées de %s : %s", c, e)
            Compte.objects.filter(pk=c.pk).update(coordonnees_le=timezone.now())
    bilan["restants"] = en_attente().count()
    _noter_etat(bilan, derniere)
    return bilan


def traiter_avec_verrou(**kw) -> dict | None:
    """Comme traiter(), sauf si un autre traitement tourne déjà (renvoie alors None)."""
    import fcntl
    with open(VERROU, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None
        return traiter(**kw)


def lancer() -> bool:
    """Démarre tout de suite un traitement en arrière-plan (sinon, la tâche des 5 minutes s'en charge)."""
    if not getattr(settings, "ENRICHIR_EN_ARRIERE_PLAN", True):
        return False
    try:
        JOURNAL.parent.mkdir(exist_ok=True)
        sortie = open(JOURNAL, "a")  # trace lisible en cas de panne : logs/enrichissement.log
        subprocess.Popen([sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "prospection_enrichir"],
                         cwd=settings.BASE_DIR, stdout=sortie, stderr=sortie, stdin=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError as e:
        log.warning("Lancement de la recherche impossible : %s", e)
        return False


def bilan_comptes(qs) -> dict:
    """Ce que l'on sait joindre parmi ces fiches : téléphone, e-mail, personne nommée."""
    actifs = Q(contacts__oppose=False)
    return {
        "total": qs.count(),
        "en_attente": qs.filter(enrichir_demande_le__isnull=False).count(),
        "recherches": qs.filter(coordonnees_le__isnull=False).count(),
        "avec_tel": qs.filter(actifs, contacts__telephone__gt="").distinct().count(),
        "avec_email": qs.filter(actifs, contacts__email__gt="").distinct().count(),
        "avec_personne": qs.filter(actifs, ~Q(contacts__role="standard") & ~Q(contacts__nom="À identifier")).distinct().count(),
    }
