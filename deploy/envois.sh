#!/usr/bin/env bash
# Toutes les 5 minutes : avance les séquences, envoie la file d'attente, relève les réponses,
# puis recherche les coordonnées des fiches demandées (après un import ou en masse).
set -uo pipefail
cd "$(dirname "$0")/.."
# Coordonnées d'abord : une messagerie injoignable ne doit pas bloquer la recherche.
.venv/bin/python manage.py prospection_enrichir --budget 150 || echo "Coordonnées : erreur (voir ci-dessus)"
.venv/bin/python manage.py prospection_envois
