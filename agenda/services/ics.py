"""Format iCalendar (.ics) : abonnement, invitation à télécharger, import depuis Outlook ou Google.

Écrit à la main pour rester sans dépendance : seules les propriétés utiles sont lues et écrites.
"""
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

from ..models import Evenement

PRODID = "-//FORMA'ST//Forma Prospect//FR"
PARIS = ZoneInfo("Europe/Paris")
# Noms de fuseaux employés par Outlook (Windows) pour la France et ses voisins.
FUSEAUX_WINDOWS = {
    "Romance Standard Time": "Europe/Paris",
    "W. Europe Standard Time": "Europe/Berlin",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "GMT Standard Time": "Europe/London",
    "UTC": "UTC",
}
JOURS_ICS = "MO,TU,WE,TH,FR"


# ---- Écriture ----

def _echapper(t: str) -> str:
    return (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _plier(ligne: str) -> str:
    """Lignes de 75 octets au plus, la suite commençant par une espace (RFC 5545)."""
    b = ligne.encode("utf-8")
    if len(b) <= 75:
        return ligne
    morceaux, courant = [], b""
    for ch in ligne:
        c = ch.encode("utf-8")
        if len(courant) + len(c) > (75 if not morceaux else 74):
            morceaux.append(courant.decode("utf-8"))
            courant = b""
        courant += c
    morceaux.append(courant.decode("utf-8"))
    return "\r\n ".join(morceaux)


def _utc(d: datetime) -> str:
    return d.astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def vevent(ev: Evenement, masque: bool = False) -> list[str]:
    l = ["BEGIN:VEVENT", f"UID:{ev.uid}", f"DTSTAMP:{_utc(ev.modifie_le or timezone.now())}"]
    if ev.journee_entiere:
        a = timezone.localtime(ev.debut).date()
        b = max(timezone.localtime(ev.fin).date(), a + timedelta(days=1))
        l += [f"DTSTART;VALUE=DATE:{a:%Y%m%d}", f"DTEND;VALUE=DATE:{b:%Y%m%d}"]
    else:
        l += [f"DTSTART:{_utc(ev.debut)}", f"DTEND:{_utc(ev.fin)}"]
    l.append(f"SUMMARY:{_echapper('Occupé' if masque else ev.titre)}")
    if not masque:
        if ev.lieu:
            l.append(f"LOCATION:{_echapper(ev.lieu)}")
        desc = ev.notes
        if ev.compte_id:
            desc = (f"Établissement : {ev.compte.nom}\n" + desc).strip()
        if desc:
            l.append(f"DESCRIPTION:{_echapper(desc)}")
        l.append(f"CATEGORIES:{_echapper(ev.get_type_display())}")
    if ev.repetition:
        r = "FREQ=WEEKLY" + (f";BYDAY={JOURS_ICS}" if ev.repetition == "jours" else "")
        if ev.repetition_fin:
            fin = timezone.make_aware(datetime.combine(ev.repetition_fin, time(23, 59, 59)))
            r += f";UNTIL={_utc(fin)}"
        l.append(f"RRULE:{r}")
        heure = timezone.localtime(ev.debut).timetz().replace(tzinfo=None)
        for x in ev.exceptions or []:
            try:
                l.append(f"EXDATE:{_utc(timezone.make_aware(datetime.combine(date.fromisoformat(x), heure)))}")
            except ValueError:
                continue
    if ev.rappel is not None and not masque:
        l += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_echapper(ev.titre)}", f"TRIGGER:-PT{ev.rappel}M", "END:VALARM"]
    l.append("END:VEVENT")
    return l


def calendrier(evenements, nom: str = "Forma Prospect", lecteur=None) -> str:
    l = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         f"X-WR-CALNAME:{_echapper(nom)}", "X-WR-TIMEZONE:Europe/Paris", "REFRESH-INTERVAL;VALUE=DURATION:PT15M"]
    for ev in evenements:
        masque = lecteur is not None and ev.type == "perso" and ev.utilisateur_id != lecteur.pk
        l += vevent(ev, masque)
    l.append("END:VCALENDAR")
    return "\r\n".join(_plier(x) for x in l) + "\r\n"


# ---- Lecture ----

@dataclass
class Lu:
    uid: str = ""
    titre: str = ""
    debut: datetime | None = None
    fin: datetime | None = None
    journee: bool = False
    lieu: str = ""
    notes: str = ""
    repetition: str = ""
    repetition_fin: date | None = None
    exceptions: list = field(default_factory=list)
    regle_ignoree: bool = False
    annule: bool = False


def _deplier(texte: str) -> list[str]:
    lignes = []
    for brute in texte.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if brute[:1] in (" ", "\t") and lignes:
            lignes[-1] += brute[1:]
        elif brute.strip():
            lignes.append(brute)
    return lignes


def _propriete(ligne: str) -> tuple[str, dict, str]:
    m = re.match(r'^([A-Za-z0-9-]+)((?:;[^:;]+=(?:"[^"]*"|[^:;]*))*):(.*)$', ligne)
    if not m:
        return "", {}, ""
    params = {}
    for p in re.findall(r';([^=;]+)=("[^"]*"|[^:;]*)', m.group(2)):
        params[p[0].upper()] = p[1].strip('"')
    return m.group(1).upper(), params, m.group(3)


def _texte(v: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def _fuseau(tzid: str | None):
    if not tzid:
        return PARIS
    tzid = FUSEAUX_WINDOWS.get(tzid, tzid)
    try:
        return ZoneInfo(tzid)
    except (ZoneInfoNotFoundError, ValueError):
        return PARIS


def _date_ics(v: str, params: dict) -> tuple[datetime | None, bool]:
    v = v.strip()
    try:
        if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
            d = datetime.strptime(v[:8], "%Y%m%d")
            return d.replace(tzinfo=PARIS), True
        d = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
        if v.endswith("Z"):
            return d.replace(tzinfo=dt_timezone.utc), False
        return d.replace(tzinfo=_fuseau(params.get("TZID"))), False
    except ValueError:
        return None, False


def _duree(v: str) -> timedelta | None:
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return None
    sg, w, d, h, mi, s = m.groups()
    t = timedelta(weeks=int(w or 0), days=int(d or 0), hours=int(h or 0), minutes=int(mi or 0), seconds=int(s or 0))
    return -t if sg == "-" else t


def _regle(v: str, lu: Lu):
    r = dict(p.split("=", 1) for p in v.split(";") if "=" in p)
    freq, byday = r.get("FREQ", "").upper(), r.get("BYDAY", "").upper()
    ouvres = set(byday.split(",")) == set(JOURS_ICS.split(","))
    if r.get("INTERVAL", "1") != "1" or r.get("COUNT"):
        lu.regle_ignoree = True
        return
    if freq in ("DAILY", "WEEKLY") and ouvres:
        lu.repetition = "jours"
    elif freq == "WEEKLY" and len([x for x in byday.split(",") if x]) <= 1:
        lu.repetition = "semaine"
    else:
        lu.regle_ignoree = True
        return
    if r.get("UNTIL"):
        d, _ = _date_ics(r["UNTIL"], {})
        lu.repetition_fin = timezone.localtime(d).date() if d else None


def lire(texte: str) -> list[Lu]:
    """Événements d'un fichier .ics. Les alarmes et fuseaux décrits dans le fichier sont ignorés."""
    res, lu, profondeur = [], None, 0
    for ligne in _deplier(texte):
        nom, params, val = _propriete(ligne)
        if nom == "BEGIN" and val.upper() == "VEVENT":
            lu, profondeur = Lu(), 0
            continue
        if lu is None:
            continue
        if nom == "BEGIN":
            profondeur += 1
            continue
        if nom == "END":
            if val.upper() == "VEVENT":
                res.append(lu)
                lu = None
            else:
                profondeur -= 1
            continue
        if profondeur:
            continue
        if nom == "UID":
            lu.uid = val.strip()[:255]
        elif nom == "SUMMARY":
            lu.titre = _texte(val).strip()[:200]
        elif nom == "LOCATION":
            lu.lieu = _texte(val).strip()[:255]
        elif nom == "DESCRIPTION":
            lu.notes = _texte(val).strip()[:5000]
        elif nom == "DTSTART":
            lu.debut, lu.journee = _date_ics(val, params)
        elif nom == "DTEND":
            lu.fin, _ = _date_ics(val, params)
        elif nom == "DURATION" and lu.debut and not lu.fin:
            d = _duree(val)
            lu.fin = lu.debut + d if d else None
        elif nom == "RRULE":
            _regle(val, lu)
        elif nom == "EXDATE":
            for x in val.split(","):
                d, _ = _date_ics(x, params)
                if d:
                    lu.exceptions.append(timezone.localtime(d).date().isoformat())
        elif nom == "STATUS" and val.strip().upper() == "CANCELLED":
            lu.annule = True
    return res


@dataclass
class BilanImport:
    crees: int = 0
    mis_a_jour: int = 0
    ignores: int = 0
    regles_ignorees: int = 0


def importer(texte: str, utilisateur, depuis_jours: int = 90) -> BilanImport:
    """Reprend un export Outlook ou Google. Réimportable : un même événement (UID) est mis à jour, pas dupliqué."""
    b = BilanImport()
    limite = timezone.now() - timedelta(days=depuis_jours)
    for lu in lire(texte):
        if lu.annule or not lu.debut:
            b.ignores += 1
            continue
        if lu.fin is None or lu.fin <= lu.debut:
            lu.fin = lu.debut + (timedelta(days=1) if lu.journee else timedelta(hours=1))
        if not lu.repetition and lu.fin < limite:
            b.ignores += 1
            continue
        if lu.regle_ignoree:
            b.regles_ignorees += 1
        uid = lu.uid or "import-" + hashlib.sha1(f"{lu.debut.isoformat()}|{lu.titre}".encode()).hexdigest()[:20]
        champs = dict(titre=lu.titre or "Sans titre", debut=lu.debut, fin=lu.fin, journee_entiere=lu.journee, lieu=lu.lieu,
                      notes=lu.notes, repetition=lu.repetition, repetition_fin=lu.repetition_fin, exceptions=lu.exceptions)
        ev = Evenement.objects.filter(uid=uid).first()
        if ev and ev.utilisateur_id != utilisateur.pk:
            uid = f"{utilisateur.pk}-{uid}"[:255]
            ev = Evenement.objects.filter(uid=uid).first()
        if ev:
            for k, v in champs.items():
                setattr(ev, k, v)
            ev.save()
            b.mis_a_jour += 1
        else:
            Evenement.objects.create(uid=uid, utilisateur=utilisateur, type="autre", importe=True, **champs)
            b.crees += 1
    return b
