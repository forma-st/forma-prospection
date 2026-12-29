"""Campagnes de prospection : de la cible (activités, départements) aux fiches trouvées, qualifiées et contactées.

Une campagne crée ses recherches automatiques (annuaire des entreprises, et La Bonne Boîte pour les établissements
qui vont recruter), reprend une séquence de la bibliothèque, puis suit les fiches à chaque étape.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Q
from django.utils import timezone

from ..models import Campagne, Compte, Inscription, RechercheAuto, Sequence, Tache
from . import activites, modeles_sequences
from .francetravail import configure as ft_configure
from .qualification import STATUTS_A_TRAITER
from .recherche import TYPOLOGIES_ATOUT

# Campagnes prêtes à l'emploi : la cible et le bon moment sont déjà réglés, tout reste modifiable.
MODELES = [
    {"cle": "saison", "nom": "Saison touristique", "titre": "Campings, clubs et loisirs avant la saison",
     "texte": "Former les saisonniers recrutés au printemps : évacuation, extincteurs, SST, avant l'ouverture.",
     "activites": ["camping", "villages_vacances", "parcs", "loisirs", "sport"], "effectif_min": 3, "mois": "1,2,3,4,5",
     "sequence": "saison", "recrutements": True},
    {"cle": "hotellerie", "nom": "Hôtels et restaurants", "titre": "Hôtels et restaurants",
     "texte": "Clients la nuit, cuisines, équipes qui tournent : incendie, évacuation et SST.",
     "activites": ["hotels", "restaurants"], "effectif_min": 10, "mois": "", "sequence": "hotellerie", "recrutements": True},
    {"cle": "petite_enfance", "nom": "Petite enfance", "titre": "Crèches et micro-crèches",
     "texte": "Gestes de premiers secours adaptés aux tout-petits, évacuation des enfants.",
     "activites": ["creches"], "effectif_min": 3, "mois": "", "sequence": "petite_enfance", "recrutements": False},
    {"cle": "logistique", "nom": "Pic logistique", "titre": "Entrepôts et transport avant le pic de fin d'année",
     "texte": "Renforts recrutés à l'automne : gestes et postures, SST par équipe.",
     "activites": ["entrepots", "transport"], "effectif_min": 20, "mois": "8,9,10", "sequence": "logistique", "recrutements": True},
    {"cle": "btp", "nom": "BTP", "titre": "Bâtiment et travaux publics",
     "texte": "Chantiers, chaleur l'été, SST sur chaque chantier.",
     "activites": ["btp"], "effectif_min": 20, "mois": "", "sequence": "btp", "recrutements": False},
]
PAR_CLE = {m["cle"]: m for m in MODELES}


def sequence_du_modele(cle: str) -> Sequence | None:
    """Séquence de la bibliothèque : reprise si elle existe déjà sous ce nom, créée sinon."""
    if cle not in modeles_sequences.PAR_CLE:
        return None
    nom = modeles_sequences.PAR_CLE[cle][1]
    return Sequence.objects.filter(nom=nom, actif=True).first() or modeles_sequences.creer_depuis_modele(cle)


def creer(nom: str, cles_activites: list[str], departements: str, effectif_min: int, utilisateur=None, modele: str = "",
          sequence: Sequence | None = None, recrutements: bool = True, objectif: str = "") -> Campagne:
    m = PAR_CLE.get(modele, {})
    naf = activites.naf_depuis(cles_activites)
    if not naf:
        raise ValueError("Choisissez au moins un type d'établissement.")
    deps = ",".join(d.strip() for d in departements.replace(";", ",").split(",") if d.strip())
    c = Campagne.objects.create(nom=nom.strip()[:120] or m.get("nom", "Campagne"), modele=modele, objectif=objectif or m.get("texte", ""),
                                activites=list(cles_activites), codes_naf="\n".join(naf), departements=deps,
                                effectif_min=effectif_min, sequence=sequence, cree_par=utilisateur)
    commun = {"codes_naf": "\n".join(naf), "departements": deps, "effectif_min": effectif_min, "palier_min": "C",
              "mois_actifs": m.get("mois", "")}
    if deps and set(naf) & set(TYPOLOGIES_ATOUT):
        c.recherches.add(RechercheAuto.objects.create(nom=f"{c.nom} : hébergements classés", source="atoutfrance", max_par_nuit=600, **commun))
    r = RechercheAuto.objects.create(nom=f"{c.nom} : annuaire", source="sirene", max_par_nuit=100, par_etablissement=True, **commun)
    c.recherches.add(r)
    romes = activites.rome_depuis(cles_activites)
    if recrutements and romes and ft_configure():
        r2 = RechercheAuto.objects.create(nom=f"{c.nom} : vont recruter", source="labonneboite", mots_cles=" ".join(romes),
                                          max_par_nuit=20, **commun)
        c.recherches.add(r2)
    return c


def _q_cible(c: Campagne) -> Q:
    naf = c.liste_naf()
    q_naf = Q()
    for n in naf:
        q_naf |= Q(naf=n) if len(n) > 3 else Q(naf__startswith=n)
    q = q_naf
    if c.liste_departements():
        q &= Q(departement__in=c.liste_departements())
    return q


def comptes(c: Campagne):
    """Fiches de la campagne : trouvées par ses recherches, ou déjà en base et dans la cible."""
    q = Q(trouve_par__recherche__in=c.recherches.all())
    if c.liste_naf():
        q |= _q_cible(c)
    return Compte.objects.filter(q).exclude(statut__in=["Opposé", "Écarté"]).distinct()


def bilan(c: Campagne) -> dict:
    qs = comptes(c)
    ids = list(qs.values_list("pk", flat=True))
    avec_tel = set(Compte.objects.filter(pk__in=ids, contacts__telephone__gt="").values_list("pk", flat=True))
    avec_email = set(Compte.objects.filter(pk__in=ids, contacts__email__gt="").values_list("pk", flat=True))
    appels = set(Tache.objects.filter(compte_id__in=ids, faite_le__isnull=True, type="appel").values_list("compte_id", flat=True))
    en_seq = set(Inscription.objects.filter(contact__compte_id__in=ids, statut__in=["active", "pause"]).values_list("contact__compte_id", flat=True))
    statuts = dict.fromkeys(ids, "")
    for pk, st in qs.values_list("pk", "statut"):
        statuts[pk] = st
    sans_coord = [pk for pk in ids if pk not in avec_tel and pk not in avec_email]
    etat = dict(Compte.objects.filter(pk__in=sans_coord).values_list("pk", "enrichir_demande_le"))
    deja = dict(Compte.objects.filter(pk__in=sans_coord).values_list("pk", "coordonnees_le"))
    en_attente = [pk for pk in sans_coord if etat.get(pk)]
    sans_resultat = [pk for pk in sans_coord if not etat.get(pk) and deja.get(pk)]
    a_chercher = [pk for pk in sans_coord if not etat.get(pk) and not deja.get(pk)]
    return {
        "total": len(ids), "avec_tel": len(avec_tel), "avec_email": len(avec_email), "sans_coordonnees": sans_coord,
        "a_chercher": a_chercher, "en_attente": en_attente, "sans_resultat": sans_resultat,
        "a_qualifier": [pk for pk in ids if statuts[pk] in STATUTS_A_TRAITER and pk not in appels],
        "appels": len(appels), "en_sequence": len(en_seq),
        "a_inscrire": [pk for pk in avec_email if pk not in en_seq and statuts[pk] in STATUTS_A_TRAITER + ("En contact",)],
        "contact": sum(1 for s in statuts.values() if s in ("En contact", "A répondu")),
        "rdv": sum(1 for s in statuts.values() if s in ("RDV fixé", "Transmis au CRM")),
        "clients": sum(1 for s in statuts.values() if s == "Client"),
    }


def a_jour(c: Campagne) -> date | None:
    d = [r.derniere_execution for r in c.recherches.all() if r.derniere_execution]
    return timezone.localtime(max(d)).date() if d else None
