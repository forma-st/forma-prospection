#!/usr/bin/env bash
# Enregistre la clé Google Places dans le fichier .env, sans l'afficher, puis redémarre Forma Prospect.
# Usage : bash deploy/cle_google.sh   (la clé se colle dans le Terminal, elle ne s'affiche pas)
set -eu
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  echo "Fichier .env introuvable : lancez d'abord  bash deploy/installer.sh"
  exit 1
fi
printf "Collez la clé Google Places (rien ne s'affiche), puis Entrée : "
read -r -s CLE
echo
CLE="$(printf '%s' "$CLE" | tr -d '[:space:]')"
case "$CLE" in
  "") echo "Aucune clé saisie : rien n'a changé."; exit 1 ;;
  *[!A-Za-z0-9_-]*) echo "Cette clé contient des caractères inattendus : vérifiez la copie. Rien n'a changé."; exit 1 ;;
esac
TMP="$(mktemp)"
grep -v '^GOOGLE_PLACES_API_KEY=' .env > "$TMP" || true
printf 'GOOGLE_PLACES_API_KEY=%s\n' "$CLE" >> "$TMP"
cat "$TMP" > .env
rm -f "$TMP"
chmod 600 .env
echo "Clé enregistrée dans .env."
if [ "$(uname)" = "Darwin" ] && launchctl print "gui/$(id -u)/fr.formast.prospection" >/dev/null 2>&1; then
  launchctl kickstart -k "gui/$(id -u)/fr.formast.prospection"
  echo "Forma Prospect redémarré : la clé est prise en compte."
else
  echo "Redémarrez Forma Prospect pour la prendre en compte (Ctrl+C puis  bash deploy/demarrer.sh)."
fi
echo "Les recherches automatiques (toutes les 5 minutes et le matin) l'utilisent dès leur prochain passage."
