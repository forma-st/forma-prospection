#!/usr/bin/env bash
# Crée un accès à Forma Prospect (tous les accès ont les mêmes droits).
# Usage :  bash deploy/ajouter_utilisateur.sh steven Steven
set -eu
cd "$(dirname "$0")/.."
if [ $# -lt 1 ]; then
  echo "Usage : bash deploy/ajouter_utilisateur.sh identifiant [Prénom]"
  exit 1
fi
PRENOM="${2:-}"
.venv/bin/python manage.py ajouter_utilisateur "$1" --prenom "$PRENOM"
