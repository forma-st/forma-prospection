"""Envoi par l'app Mail du Mac (AppleScript), quand le serveur d'envoi n'est pas utilisable directement.

Forma Prospect tourne sur le Mac du bureau : il demande à Mail de créer puis d'envoyer le message, avec le compte
déjà configuré dans Mail. Le message part donc comme un e-mail écrit à la main, et une copie reste dans « Envoyés ».
Les valeurs passent en arguments (jamais collées dans le script), pour éviter toute injection.
La première fois, macOS demande l'autorisation de piloter Mail (Réglages Système > Confidentialité et sécurité > Automatisation).
"""

from __future__ import annotations

import shutil
import subprocess

SCRIPT_ENVOI = """on run argv
  set {objet, corps, expediteur, destinataire} to {item 1 of argv, item 2 of argv, item 3 of argv, item 4 of argv}
  tell application "Mail"
    set m to make new outgoing message with properties {subject:objet, content:corps, visible:false}
    if expediteur is not "" then set sender of m to expediteur
    tell m to make new to recipient at end of to recipients with properties {address:destinataire}
    send m
  end tell
end run
"""

SCRIPT_COMPTES = """tell application "Mail"
  set res to {}
  repeat with a in accounts
    set res to res & (email addresses of a)
  end repeat
  return res
end tell
"""


SEPARATEUR = "\n=====FORMA-PROSPECT-SEPARATEUR=====\n"

# Messages reçus depuis N minutes dont l'expéditeur est un contact connu : on renvoie leur source complète (en-têtes compris).
SCRIPT_RELEVE = """on run argv
  set n to (item 1 of argv) as integer
  set adresses to item 2 of argv
  set sep to item 3 of argv
  set limite to (current date) - (n * minutes)
  set res to {}
  tell application "Mail"
    set lot to (messages of inbox whose date received > limite)
    repeat with m in lot
      set a to extract address from (sender of m)
      if adresses contains ("," & a & ",") then set end of res to (source of m)
    end repeat
  end tell
  set AppleScript's text item delimiters to sep
  return res as text
end run
"""


class MailIndisponible(Exception):
    pass


def disponible() -> bool:
    return bool(shutil.which("osascript"))


def _expliquer(sortie: str) -> str:
    s = sortie.lower()
    if "-1743" in s or "not authorized" in s or "pas autoris" in s:
        return ("macOS n'autorise pas encore Forma Prospect à piloter Mail. Ouvrez Réglages Système > Confidentialité et sécurité > "
                "Automatisation, et cochez « Mail » sous Python (ou Terminal). Puis cliquez à nouveau sur Tester.")
    if "-600" in s or "isn't running" in s or "-10810" in s:
        return "Mail ne répond pas. Ouvrez l'app Mail sur ce Mac, puis réessayez."
    return f"Mail a refusé l'envoi ({sortie.strip()[:300]})."


def _osascript(script: str, *args: str, delai: int = 60) -> str:
    if not disponible():
        raise MailIndisponible("L'envoi par Mail ne fonctionne que sur le Mac où tourne Forma Prospect.")
    try:
        r = subprocess.run(["osascript", "-", *args], input=script, capture_output=True, text=True, timeout=delai)
    except subprocess.TimeoutExpired as e:
        raise MailIndisponible("Mail n'a pas répondu à temps (une fenêtre d'autorisation attend peut-être sur le Mac).") from e
    if r.returncode != 0:
        raise MailIndisponible(_expliquer(r.stderr or r.stdout))
    return r.stdout.strip()


def envoyer(objet: str, corps: str, expediteur: str, destinataire: str) -> None:
    _osascript(SCRIPT_ENVOI, objet, corps, expediteur, destinataire)


def sources_recues(minutes: int, adresses: list[str]) -> list[bytes]:
    """Source des e-mails reçus dans Mail depuis `minutes` minutes, venant de l'une des adresses données."""
    if not adresses:
        return []
    liste = "," + ",".join(a.lower() for a in adresses) + ","
    sortie = _osascript(SCRIPT_RELEVE, str(max(1, minutes)), liste, SEPARATEUR, delai=180)
    return [x.encode("utf-8", "replace") for x in sortie.split(SEPARATEUR.strip("\n")) if x.strip()]


def adresses_configurees() -> list[str]:
    return [a.strip().lower() for a in _osascript(SCRIPT_COMPTES, delai=30).split(",") if a.strip()]


def tester(adresse: str) -> str:
    """Vérifie que Mail répond et qu'un de ses comptes porte l'adresse de la boîte. N'envoie rien."""
    try:
        adresses = adresses_configurees()
    except MailIndisponible as e:
        return f"Envoi par Mail : {e}"
    if adresse.lower() in adresses:
        return f"Envoi par Mail : prêt. Le compte {adresse} est configuré dans Mail."
    liste = ", ".join(adresses) or "aucun compte"
    return (f"Envoi par Mail : Mail répond, mais aucun de ses comptes n'utilise {adresse} ({liste}). "
            "Ajoutez ce compte dans Mail, ou corrigez l'adresse de la boîte.")
