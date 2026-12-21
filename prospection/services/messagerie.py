"""Envoi des e-mails (cahier des charges §3.16).

- File d'attente : un message « programmé » part à son heure, dans les plages d'envoi (jours ouvrés), sous le plafond de sa boîte.
- Envoi jamais doublé : le message passe en « envoi en cours » par une mise à jour atomique avant la connexion SMTP.
- Mode test (Paramètres, activé par défaut) : tout part vers l'adresse de test, l'objet indique le vrai destinataire.
- Opposition vérifiée au dernier moment ; mention RGPD et en-têtes de désinscription toujours présents.
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
from datetime import datetime, time, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.db import transaction
from django.utils.text import slugify
from django.utils import timezone

from ..models import Activite, BoiteEnvoi, Message, Parametres, ProfilEntreprise
from . import mail_mac
from .rgpd import est_oppose

log = logging.getLogger("prospection.messagerie")


class EnvoiImpossible(Exception):
    pass


class BoiteEnPause(EnvoiImpossible):
    """Le serveur a refusé la connexion : la boîte est mise en pause et le message reste programmé."""


def plages(p: Parametres | None = None) -> list[tuple[time, time]]:
    p = p or Parametres.get()
    res = []
    for bloc in (p.plages_envoi or "").split(","):
        try:
            a, b = bloc.strip().split("-")
            res.append((time.fromisoformat(a.strip()), time.fromisoformat(b.strip())))
        except ValueError:
            continue
    return res or [(time(8, 30), time(11, 30)), (time(14, 0), time(17, 0))]


def dans_les_plages(moment: datetime, p: Parametres | None = None) -> bool:
    m = timezone.localtime(moment)
    return m.weekday() < 5 and any(a <= m.time() <= b for a, b in plages(p))


def prochain_creneau(moment: datetime, p: Parametres | None = None) -> datetime:
    """Premier instant autorisé à partir de « moment »."""
    m = timezone.localtime(moment)
    pl = sorted(plages(p))
    for _ in range(10):
        if m.weekday() < 5:
            for a, b in pl:
                if m.time() <= b:
                    debut = m if m.time() >= a else m.replace(hour=a.hour, minute=a.minute, second=0, microsecond=0)
                    return debut
        m = (m + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return m


def appliquer_signature(texte: str, boite: BoiteEnvoi | None) -> str:
    texte = texte.replace("\r\n", "\n")  # texte venu d'un formulaire
    if boite and boite.signature:
        signature = boite.signature.replace("\r\n", "\n").strip()
        bloc = "[Prénom Nom]\nFORMA'ST – Formation santé et sécurité au travail\n[Téléphone]"
        if bloc in texte:
            return texte.replace(bloc, signature)
        return texte.replace("[Prénom Nom]", signature).replace("\n[Téléphone]", "")
    return texte


ESPACES_RESERVES = re.compile(r"^[ \t]*\[(?:Prénom Nom|Téléphone)\][ \t]*\n?", re.M)


def finaliser_signature(texte: str, boite: BoiteEnvoi | None, utilisateur=None) -> str:
    """Juste avant l'envoi : plus aucun [Prénom Nom] ni [Téléphone] ne doit partir.
    Signature de la boîte si elle existe ; sinon nom de l'utilisateur (ou nom affiché de la boîte), et ligne du téléphone retirée."""
    texte = appliquer_signature(texte, boite)
    if "[Prénom Nom]" in texte:
        u = (boite.utilisateur if boite and boite.utilisateur_id else None) or utilisateur
        nom = (u.get_full_name().strip() if u else "") or (boite.nom_affiche.split(" – ")[0].strip() if boite and boite.nom_affiche else "")
        if nom:
            texte = texte.replace("[Prénom Nom]", nom)
    return ESPACES_RESERVES.sub("", texte).replace("[Téléphone]", "").rstrip() + "\n"


def boite_par_defaut(utilisateur=None) -> BoiteEnvoi | None:
    qs = BoiteEnvoi.objects.filter(actif=True)
    return (qs.filter(utilisateur=utilisateur).first() if utilisateur else None) or qs.first()


_URL = re.compile(r"https?://[^\s<>\"')\]]+")


def _hote(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def etiqueter_liens(texte: str, m: Message) -> str:
    """Ajoute utm_source / utm_medium / utm_campaign / utm_content aux liens vers le site de FORMA'ST.

    L'étiquette désigne la séquence et l'étape, jamais la personne : les visites se comptent au total,
    dans l'outil de statistiques du site, sans suivi individuel."""
    profil = ProfilEntreprise.objects.first()
    site = _hote(profil.site_web) if profil and profil.site_web else ""
    if not site:
        return texte
    campagne = slugify(m.etape.sequence.nom) if m.etape_id else "message-direct"
    contenu = f"etape-{m.etape.ordre}" if m.etape_id else "unique"

    def remplacer(x):
        url = x.group(0).rstrip(".,;:!?")
        reste = x.group(0)[len(url):]
        if _hote(url) != site or "utm_" in url:
            return x.group(0)
        u = urlsplit(url)
        q = parse_qsl(u.query) + [("utm_source", "forma-prospect"), ("utm_medium", "email"), ("utm_campaign", campagne), ("utm_content", contenu)]
        return urlunsplit((u.scheme, u.netloc, u.path or "/", urlencode(q), u.fragment)) + reste

    return _URL.sub(remplacer, texte)


def _construire(m: Message, p: Parametres) -> tuple[EmailMessage, str]:
    b = m.boite
    vers = m.destinataire
    objet = m.objet
    if p.mode_test:
        if not p.adresse_test:
            raise EnvoiImpossible("Mode test activé sans adresse de test : renseignez-la dans Paramètres.")
        vers, objet = p.adresse_test, f"[TEST → {m.destinataire}] {m.objet}"
    e = EmailMessage()
    e["From"] = formataddr((b.nom_affiche or b.nom, b.adresse))
    e["To"] = vers
    e["Subject"] = objet
    e["Message-ID"] = m.message_id or make_msgid(domain=b.adresse.split("@")[-1])
    e["List-Unsubscribe"] = f"<mailto:{b.adresse}?subject=STOP>"
    if m.en_reponse_a:
        e["In-Reply-To"] = m.en_reponse_a
        e["References"] = m.en_reponse_a
    m.corps = finaliser_signature(m.corps, b, m.valide_par)
    e.set_content(etiqueter_liens(m.corps, m))
    return e, vers


def _smtp(b: BoiteEnvoi):
    contexte = ssl.create_default_context()
    if b.smtp_securite == "ssl":
        s = smtplib.SMTP_SSL(b.smtp_hote, b.smtp_port, timeout=30, context=contexte)
    else:
        s = smtplib.SMTP(b.smtp_hote, b.smtp_port, timeout=30)
        if b.smtp_securite == "starttls":
            s.starttls(context=contexte)
    if b.smtp_identifiant:
        s.login(b.smtp_identifiant, b.smtp_mot_de_passe)
    return s


# Ports usuels : 465 = SSL dès la connexion, 587 = connexion simple puis STARTTLS.
PORT_PAR_SECURITE = {"ssl": 465, "starttls": 587}
PAUSE_APRES_REFUS = timedelta(hours=1)
PAUSE_MAIL = timedelta(minutes=10)


def accorder_port(b: BoiteEnvoi) -> str:
    """Corrige un port SMTP qui contredit la sécurité choisie (465 avec STARTTLS, 587 avec SSL). Renvoie ce qui a été changé."""
    attendu = PORT_PAR_SECURITE.get(b.smtp_securite)
    if attendu and b.smtp_port in PORT_PAR_SECURITE.values() and b.smtp_port != attendu:
        ancien, b.smtp_port = b.smtp_port, attendu
        return f"Port SMTP passé de {ancien} à {attendu} pour aller avec la sécurité « {b.get_smtp_securite_display()} »."
    return ""


def est_refus(e: Exception) -> bool:
    """Le serveur a refusé l'identification ou bloque l'adresse : réessayer en boucle prolongerait le blocage."""
    t = str(e).lower()
    return any(m in t for m in ("intrusion", "authenticationfailed", "authentication failed", "invalid credentials", "login failed",
                                "too many", "temporarily blocked", "blocked", "535", "534", "[auth]"))


def expliquer(e: Exception, cote: str, b: BoiteEnvoi) -> str:
    """Erreur technique traduite en conseil (cote : « smtp » ou « imap »). Le message d'origine reste entre parenthèses."""
    t = str(e)
    bas = t.lower()
    brut = f" (détail : {t[:160]})" if t else ""
    if "wrong_version_number" in bas or "wrong version number" in bas:
        if cote == "smtp":
            return (f"le port {b.smtp_port} ne va pas avec la sécurité « {b.get_smtp_securite_display()} ». "
                    "Utilisez 465 avec SSL, ou 587 avec STARTTLS.")
        return f"le port IMAP {b.imap_port} n'accepte pas une connexion chiffrée d'emblée. Utilisez 993."
    if "intrusion" in bas or "too many" in bas or "temporarily blocked" in bas:
        quoi = "les envois automatiques sont" if cote == "smtp" else "la relève automatique des réponses est"
        return ("le serveur bloque temporairement votre connexion internet après plusieurs connexions refusées. "
                f"Attendez au moins 30 minutes sans retester ; {quoi} en pause pendant ce temps. "
                "Vérifiez aussi les autres appareils du bureau qui utilisent cette adresse (Mail, Outlook, téléphone) : "
                f"un ancien mot de passe enregistré sur l'un d'eux suffit à entretenir le blocage{brut}.")
    if est_refus(e):
        return ("identifiant ou mot de passe refusé. L'identifiant est souvent l'adresse complète ; "
                "avec la double authentification, il faut un mot de passe d'application" + brut + ".")
    if "certificate" in bas:
        return f"le certificat du serveur n'est pas reconnu : vérifiez le nom exact du serveur{brut}."
    if "name or service not known" in bas or "nodename nor servname" in bas or "getaddrinfo" in bas:
        return "serveur introuvable : vérifiez son nom (ex. ssl0.ovh.net, smtp.office365.com)."
    if "timed out" in bas or "timeout" in bas or "connection refused" in bas:
        return f"le serveur ne répond pas sur ce port : vérifiez le port et que votre réseau ne le bloque pas{brut}."
    return f"échec{brut}."


def tester_boite(b: BoiteEnvoi) -> str:
    """Connexion SMTP (ou app Mail) et IMAP si renseigné, sans rien envoyer. Renvoie un compte rendu lisible.
    Un test IMAP réussi lève la pause de la relève ; un refus la (re)pose."""
    if b.mode == "mail_mac":
        res = mail_mac.tester(b.adresse)
        if "prêt" in res:
            BoiteEnvoi.objects.filter(pk=b.pk).update(smtp_pause_jusqua=None, derniere_erreur="")
    else:
        try:
            with _smtp(b):
                pass
            res = "Envoi (SMTP) : connexion réussie."
            BoiteEnvoi.objects.filter(pk=b.pk).update(smtp_pause_jusqua=None)
        except Exception as e:
            res = f"Envoi (SMTP) : {expliquer(e, 'smtp', b)}"
            if est_refus(e):
                BoiteEnvoi.objects.filter(pk=b.pk).update(smtp_pause_jusqua=timezone.now() + PAUSE_APRES_REFUS)
    if b.imap_hote:
        import imaplib
        try:
            with imaplib.IMAP4_SSL(b.imap_hote, b.imap_port, timeout=30) as i:
                i.login(b.imap_identifiant or b.adresse, b.imap_mot_de_passe)
            res += " Réponses (IMAP) : connexion réussie."
            BoiteEnvoi.objects.filter(pk=b.pk).update(imap_pause_jusqua=None, derniere_erreur="")
        except Exception as e:
            res += f" Réponses (IMAP) : {expliquer(e, 'imap', b)}"
            if est_refus(e):
                BoiteEnvoi.objects.filter(pk=b.pk).update(imap_pause_jusqua=timezone.now() + PAUSE_APRES_REFUS)
    return res


def envoyer(m: Message, p: Parametres | None = None, connexion=None) -> Message:
    """Envoie un message (déjà validé). Lève EnvoiImpossible avec une explication."""
    p = p or Parametres.get()
    if not m.boite or not m.boite.actif:
        # message préparé avant la création de la boîte, ou boîte désactivée : on prend la boîte active par défaut
        b = boite_par_defaut(m.valide_par)
        if not b:
            raise EnvoiImpossible("Aucune boîte d'envoi active : ajoutez-en une dans Messagerie.")
        m.boite = b
        Message.objects.filter(pk=m.pk).update(boite=b)
    if est_oppose(m.destinataire) or (m.contact and m.contact.oppose):
        Message.objects.filter(pk=m.pk).update(statut="annule", erreur="Destinataire sur la liste d'opposition.")
        raise EnvoiImpossible("Destinataire sur la liste d'opposition : envoi annulé.")
    if m.boite.envoyes_aujourd_hui() >= m.boite.plafond_jour:
        raise EnvoiImpossible(f"Plafond du jour atteint pour {m.boite.adresse} ({m.boite.plafond_jour}).")
    # verrou : un seul envoi possible, même si deux traitements tournent en même temps
    with transaction.atomic():
        pris = Message.objects.filter(pk=m.pk, statut__in=["programme", "erreur"]).update(statut="envoi")
    if not pris:
        raise EnvoiImpossible("Ce message est déjà en cours d'envoi ou envoyé.")
    m.refresh_from_db()
    try:
        e, vers = _construire(m, p)
        if connexion is not None:
            connexion.send_message(e)
        elif m.boite.mode == "mail_mac":
            mail_mac.envoyer(str(e["Subject"]), e.get_content(), str(e["From"]), vers)
        else:
            with _smtp(m.boite) as s:
                s.send_message(e)
    except Exception as ex:
        if isinstance(ex, mail_mac.MailIndisponible):  # Mail fermé ou non autorisé : on réessaie au passage suivant
            explication = f"Envoi par Mail : {ex}"
            Message.objects.filter(pk=m.pk).update(statut="programme", erreur=str(ex)[:1000])
            BoiteEnvoi.objects.filter(pk=m.boite_id).update(derniere_erreur=explication[:500], smtp_pause_jusqua=timezone.now() + PAUSE_MAIL)
            raise BoiteEnPause(explication) from ex
        explication = f"Envoi (SMTP) : {expliquer(ex, 'smtp', m.boite)}"
        if est_refus(ex):  # identification refusée ou blocage : le message repartira après la pause
            Message.objects.filter(pk=m.pk).update(statut="programme", erreur=str(ex)[:1000])
            BoiteEnvoi.objects.filter(pk=m.boite_id).update(derniere_erreur=explication[:500], smtp_pause_jusqua=timezone.now() + PAUSE_APRES_REFUS)
            raise BoiteEnPause(explication) from ex
        Message.objects.filter(pk=m.pk).update(statut="erreur", erreur=str(ex)[:1000])
        BoiteEnvoi.objects.filter(pk=m.boite_id).update(derniere_erreur=explication[:500])
        raise EnvoiImpossible(f"Envoi refusé par le serveur : {ex}") from ex
    m.statut, m.envoye_le, m.message_id, m.redirige_test, m.erreur = "envoye", timezone.now(), e["Message-ID"], p.mode_test, ""
    m.save(update_fields=["statut", "envoye_le", "message_id", "redirige_test", "erreur", "corps"])
    if m.compte_id:
        Activite.objects.create(compte_id=m.compte_id, contact=m.contact, type="email",
                                texte=f"E-mail envoyé{' (mode test)' if p.mode_test else ''} : {m.objet}")
    if m.contact and not m.contact.informe_le and not p.mode_test:
        m.contact.informe_le = timezone.now()
        m.contact.save(update_fields=["informe_le"])
    return m


def traiter_file(maintenant: datetime | None = None, connexion=None) -> dict:
    """Envoie les messages programmés dont l'heure est passée, si l'on est dans une plage d'envoi."""
    p = Parametres.get()
    maintenant = maintenant or timezone.now()
    res = {"envoyes": 0, "erreurs": 0, "hors_plage": not dans_les_plages(maintenant, p)}
    if res["hors_plage"]:
        return res
    en_pause = set(BoiteEnvoi.objects.filter(smtp_pause_jusqua__gt=maintenant).values_list("pk", flat=True))
    defaut = boite_par_defaut()
    for m in Message.objects.filter(sens="sortant", statut="programme", prevu_le__lte=maintenant).select_related("boite", "contact")[:200]:
        if (m.boite_id if m.boite and m.boite.actif else getattr(defaut, "pk", None)) in en_pause:
            continue  # serveur qui a refusé : on attend la fin de la pause
        try:
            envoyer(m, p, connexion)
            res["envoyes"] += 1
        except BoiteEnPause as e:
            log.info("Boîte %s en pause : %s", m.boite_id, e)
            en_pause.add(m.boite_id)
            res["erreurs"] += 1
        except EnvoiImpossible as e:
            log.info("Message %s non envoyé : %s", m.pk, e)
            res["erreurs"] += 1
    return res


def lien_mailto(m: Message) -> str:
    """Lien qui ouvre le message tout prêt dans la messagerie de l'ordinateur (Mail, Outlook…). Vide si le destinataire s'est opposé."""
    from urllib.parse import quote
    if not m.destinataire or est_oppose(m.destinataire) or (m.contact and m.contact.oppose):
        return ""
    corps = finaliser_signature(m.corps, m.boite or boite_par_defaut(m.valide_par), m.valide_par)
    return f"mailto:{quote(m.destinataire, safe='@')}?subject={quote(m.objet)}&body={quote(etiqueter_liens(corps, m))}"


def noter_envoi_manuel(m: Message, utilisateur=None) -> Message:
    """Message envoyé à la main depuis la messagerie : il sort de la file et l'envoi est gardé dans l'historique de la fiche."""
    m.statut, m.envoye_le, m.erreur, m.redirige_test = "envoye", timezone.now(), "", False
    m.valide_par = m.valide_par or utilisateur
    m.save(update_fields=["statut", "envoye_le", "erreur", "redirige_test", "valide_par"])
    if m.compte_id:
        Activite.objects.create(compte_id=m.compte_id, contact=m.contact, type="email", utilisateur=utilisateur,
                                texte=f"E-mail envoyé depuis ma messagerie : {m.objet}")
    if m.contact and not m.contact.informe_le:
        m.contact.informe_le = timezone.now()
        m.contact.save(update_fields=["informe_le"])
    return m


def renvoyer(m: Message, utilisateur=None) -> Message:
    """Programme une copie d'un message déjà envoyé (typiquement après un envoi en mode test). L'original reste dans l'historique."""
    copie = Message.objects.create(compte=m.compte, contact=m.contact, boite=m.boite, inscription=m.inscription, etape=m.etape,
                                   destinataire=m.destinataire, objet=m.objet, corps=m.corps, note_qualite=m.note_qualite,
                                   en_reponse_a=m.en_reponse_a)
    return programmer(copie, utilisateur)


def renvoyer_tests(utilisateur=None) -> int:
    """Renvoie pour de vrai les messages partis en mode test et jamais renvoyés depuis."""
    n = 0
    for m in Message.objects.filter(sens="sortant", statut="envoye", redirige_test=True).select_related("compte", "contact"):
        deja = Message.objects.filter(sens="sortant", destinataire=m.destinataire, objet=m.objet, cree_le__gt=m.cree_le,
                                      redirige_test=False).exclude(statut="annule").exists()
        if not deja and not est_oppose(m.destinataire) and not (m.contact and m.contact.oppose):
            renvoyer(m, utilisateur)
            n += 1
    return n


def reprendre_erreurs() -> int:
    """Remet dans la file les messages refusés (pas ceux annulés), au prochain créneau."""
    return Message.objects.filter(sens="sortant", statut="erreur").update(statut="programme", erreur="", prevu_le=prochain_creneau(timezone.now()))


def programmer(m: Message, valide_par=None, quand: datetime | None = None) -> Message:
    """Valide un message et le place dans la file, au prochain créneau autorisé."""
    m.statut = "programme"
    m.valide_par = valide_par or m.valide_par
    m.prevu_le = prochain_creneau(quand or timezone.now())
    m.save(update_fields=["statut", "valide_par", "prevu_le", "objet", "corps"])
    return m
