# Forma Prospect — outil interne d'aide à la prospection de FORMA'ST

Application **indépendante** de FORM'AO (suivi, veille et gestion des appels d'offres). Elle peut s'y relier de façon facultative pour le suivi commercial des acheteurs publics : voir [docs/API_FORMAO.md](docs/API_FORMAO.md).

## Ce que fait l'outil

- **Ma journée** : d'abord les urgences (réponses, e-mails à valider), puis la **feuille d'appels** du jour (numéro cliquable, échanges passés, résultat noté en un clic sans quitter la page, rappel calé sur un jour ouvré), puis les autres actions (relances de recyclage, prospects A). *Fait* / *Demain* et objectif du jour, appels notés compris.
- **Suivi commercial** (module `suivi/`, lots 1 et 2) :
  - **Pilotage** : trésorerie estimée à 8 semaines, à encaisser et en retard, facturé de l'année et % du budget, liste « À décider » classée par urgence, impayés ; résumé envoyé chaque lundi matin ;
  - **Chiffres** : tableau de bord personnalisable en widgets (graphiques en barres, courbes, aires, anneau, avec options), mois ou cumul, comparés au budget, au mois précédent ou à l'année précédente, par activité, prévision de fin d'année ;
  - **Impayés** : relances à J+7, J+15, J+30 (mise en demeure) et J+90 (recouvrement), brouillons prêts à copier, relances notées avec leur auteur ;
  - **Import des factures** : export Pennylane (CSV ou Excel), réimportable sans doublon ; **Budget et trésorerie** : budget mensuel, charges fixes, solde du compte ;
  - **Affaires** : pipeline en colonnes (Qualifiée, Proposition à faire, Devis envoyé, Négociation), montant, montant pondéré, filtre par personne, glisser-déposer pour changer d'étape ;
  - fiche affaire : probabilité, signature prévue, devis référencé (émis dans l'outil de facturation), prochaine action obligatoire qui arrive dans Ma journée, fil d'activité repris de la fiche ;
  - gagnée : la fiche passe « Client » ; perdue (avec motif) : la fiche revient en prospection dans 11 mois ;
  - **Signaler une opportunité** : n'importe qui (administratif, formateurs, direction) signale un besoin ; l'affaire arrive « à attribuer » avec le nom de qui l'a apportée ;
  - **Guide de vente** : découverte BEBEDC (aussi remplie dans chaque affaire), réponses aux objections (aussi dans Ma journée), techniques de négociation, SONCAS et CAP, journée type ;
  - **Équipe** : appels notés, RDV, devis, opportunités apportées et montant signé par personne, fil d'activité de la semaine ou du mois, affaires à surveiller ;
  - un accès par personne, avec les mêmes droits : `bash deploy/ajouter_utilisateur.sh steven Steven`.
- **Agenda** (module `agenda/`) : remplace Google ou Outlook pour le travail commercial.
  - vues jour, semaine (week-end affiché seulement s'il s'y passe quelque chose) et mois ; mon agenda, celui d'un collègue ou toute l'équipe ;
  - clic sur un créneau libre pour créer, glisser pour déplacer, bord bas pour la durée ; répétition (jours ouvrés, chaque semaine), modification d'une seule occurrence ;
  - « Planifier un RDV » depuis une fiche ou une affaire : titre, lieu et liens pré-remplis, note ajoutée au fil de la fiche ;
  - tâches du jour affichées en haut de chaque jour, agenda du jour dans Ma journée, créneaux d'appels de la journée type en un clic ;
  - abonnement personnel (.ics, avec rappels) pour l'iPhone et le Mac via Tailscale, invitation .ics à joindre à un e-mail, import d'un export Outlook ou Google (réimportable sans doublon) ;
  - les événements personnels d'un collègue apparaissent « Occupé ».
- **Prospects et fiche** :
  - score sur 100 (adéquation, intention, accessibilité) et palier A / B / C, avec l'explication en une phrase ;
  - besoin estimé : SST à former, manutention, exercices d'évacuation, potentiel ;
  - signaux sourcés, contacts, guide de découverte, historique ;
  - vues enregistrées, et touches J / K pour passer d'une fiche à l'autre.
- **Rédaction** :
  - e-mail, invitation LinkedIn, script d'appel et relance, avec ton et consigne ;
  - « Améliorer avec l'IA » si une clé Anthropic est présente, avec suivi des coûts, budget mensuel et simulateur (menu *Coûts IA*) ;
  - contrôle avant envoi noté sur 100, mention RGPD toujours ajoutée ;
  - l'envoi se fait depuis votre messagerie : « J'ai envoyé ce message » l'inscrit dans l'historique et planifie la relance.
- **Recherche automatique** (phase 3) : chaque matin, l'outil cherche les entreprises de la cible et les présente « À qualifier » :
  - annuaire officiel des entreprises : activité, départements, effectif minimum et maximum, nombre de sites ;
  - BODACC : nouveaux établissements ;
  - Géorisques : sites industriels classés (ICPE) ;
  - France Travail : offres QSE / HSE (signal « recrutement QSE ») et recrutements en nombre, identifiants gratuits à créer ;
  - dix recherches livrées (France entière, sites industriels, réseaux multi-sites, de 50 à 2 000 salariés) ;
  - priorité du mois affichée selon la saisonnalité. Analyse dans [docs/CIBLAGE.md](docs/CIBLAGE.md).
- **Import** :
  - fichiers CSV ou Excel, avec correspondance des colonnes ;
  - contrôle de chaque ligne (doublons, SIRET, opposition, e-mails personnels), annulable pendant 30 jours ;
  - fichiers d'établissements (EHPAD, foyers…) : adresse, standard (téléphone et boîte générique), segment, statut et historique des échanges, repris en note sur la fiche ;
  - après l'import, « Et maintenant ? » : appels de qualification répartis sur les jours ouvrés (ils arrivent dans Ma journée), inscription en séquence de ceux qui ont un e-mail ;
- **Suivi d'appel** sur la fiche : numéros cliquables, résultat en un clic (RDV, à rappeler, injoignable, pas maintenant…), rappel ou date de reprise créés automatiquement.
  - acheteurs publics de FORM'AO, si les deux outils sont reliés.
- **Annuaire officiel des entreprises** : SIREN, NAF, effectif, établissements et IDCC, en un clic ou chaque matin.
- **Séquences** (phase 2) : e-mails, appels et tâches LinkedIn enchaînés, avec arrêt automatique sur réponse, opposition, rebond ou RDV, et pause en cas d'absence. Sept séquences sont livrées : ouverture de site, recrutement QSE, réactivation MAC SST, acheteur public, reprise de contact (échanges passés), EHPAD et médico-social, appels seulement (contacts sans e-mail). La fiche conseille la bonne et choisit le contact qui a un e-mail.
- **Messagerie** (phase 2) :
  - boîtes d'envoi SMTP et relève IMAP ;
  - file d'envoi avec validation, plafonds par boîte, plages horaires et jours ouvrés ;
  - un message n'est jamais envoyé deux fois ;
  - **mode test activé par défaut** : tout part vers votre adresse de test.
- **Réponses** (phase 2) : tri automatique (intéressé, pas maintenant, mauvais interlocuteur, déjà équipé, absence, opposition, rebond), actions proposées, date de reprise détectée.
- **Statistiques** : entonnoir, taux de réponse, réponses par type, rendement des sources.
- **Historique des formations** : échéances (MAC SST à 24 mois, évacuation à 6 mois…) et relances.
- **Tâches**, **liste d'opposition (RGPD)**, **catalogue et profil**, **paramètres du score**.
- **Option LinkedIn**, désactivée par défaut :
  - connexion du compte et publication de posts par l'API officielle ;
  - invitations préparées, recherches, plafonds de prudence, consignes pour le copilote Claude in Chrome ;
  - l'outil n'envoie jamais d'invitation ni de message à votre place.

Hors périmètre : devis et facturation (outil existant relié à Penny Line), planning des formateurs (Planif ST), veille AO (FORM'AO).

## Installer

Voir [deploy/INSTALLATION.md](deploy/INSTALLATION.md). En résumé, depuis le dossier de l'outil :

```bash
bash deploy/installer.sh --demarrage-auto
```

L'outil est ensuite disponible sur http://localhost:8010/.

## Développer

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py migrate && DJANGO_DEBUG=1 .venv/bin/python manage.py runserver 8010
```

```bash
.venv/bin/python manage.py test prospection suivi agenda
```

| Commande | Rôle |
|---|---|
| `manage.py prospection_quotidienne --sirene` | Reprises, relances des formations à échéance, annuaire, scores (chaque matin) |
| `manage.py prospection_recherche` | Recherche automatique de prospects (chaque matin ; `--forcer` ignore les mois actifs) |
| `manage.py prospection_envois` | Séquences, file d'envoi, relève des réponses (toutes les 5 minutes) |
| `manage.py charger_demo_prospection` | Données fictives de démonstration (`--effacer` pour les retirer) |

## Documentation

| Document | Contenu |
|---|---|
| [docs/CAHIER_DES_CHARGES.md](docs/CAHIER_DES_CHARGES.md) | Cahier des charges complet, phasage |
| [docs/CIBLAGE.md](docs/CIBLAGE.md) | Analyse du marché et de la concurrence, cœur de cible, saisonnalité |
| [docs/COMPARATIF.md](docs/COMPARATIF.md) | Comparatif du marché (Koban, HubSpot, Salesforce, Attio…) |
| [docs/maquette.html](docs/maquette.html) | Maquette fonctionnelle (ouvrir dans un navigateur) |
| [docs/API_FORMAO.md](docs/API_FORMAO.md) | Lien facultatif avec FORM'AO |
| [docs/kit-integration/](docs/kit-integration/README.md) | Kit pour intégrer la Prospection dans une autre application (CRM) |

## Architecture

```
config/                 réglages, adresses (connexion, /prospection/, /admin/)
prospection/
  models.py             comptes, contacts, signaux, historique des formations, tâches, opposition,
                        profil et catalogue, paramètres, LinkedIn
  regles.py             segments, signaux, échéances, tranches d'effectif
  services/
    scoring.py          score et besoin estimé
    imports.py          lecture CSV / XLSX, correspondance, dédoublonnage, contrôles
    sirene.py           annuaire officiel des entreprises (API publique gratuite)
    redaction.py        modèles intégrés et IA (facultative)
    couts_ia.py         coûts de l'IA : suivi, budget, simulateur
    coordonnees.py      adresse, standard, e-mail générique, site et dirigeants
    qualite.py          contrôle avant envoi
    journee.py          « Ma journée »
    rgpd.py             opposition, mention d'information
    linkedin.py         option LinkedIn (OAuth, publication, plafonds)
    formao.py           lien facultatif avec FORM'AO
  management/commands/  prospection_quotidienne, charger_demo_prospection
suivi/                  suivi commercial (lot 1) : réutilise Compte, Activite, Tache de prospection
agenda/                 agenda de l'équipe : vues, glisser-déposer, abonnement .ics, import Outlook / Google
  models.py             Affaire (devis seulement référencé)
  regles.py             étapes, probabilités, motifs de perte
  services/
    affaires.py         création, étapes, devis, prochaine action, pipeline
    activite.py         fil d'activité de l'équipe, compteurs par personne, à surveiller
  management/commands/  ajouter_utilisateur (mêmes droits pour tous)
deploy/                 installation interne (Mac / Linux), démarrage, sauvegarde, mise à jour
docs/                   cahier des charges, comparatif, maquette, API FORM'AO, kit d'intégration
```
