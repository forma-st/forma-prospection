from django import template

from .. import regles

register = template.Library()


@register.filter
def eur(v):
    try:
        return f"{round(float(v)):,} €".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


@register.filter
def signal_libelle(t):
    return regles.SIGNAUX.get(t, {}).get("libelle", t)


@register.filter
def segment_libelle(s):
    return regles.SEGMENTS.get(s, {}).get("libelle", s)


@register.filter
def classe_statut(st):
    return {"À qualifier": "warn", "À contacter": "info", "En contact": "info", "A répondu": "ok", "RDV fixé": "ok",
            "Transmis au CRM": "ok", "Client": "ok", "Pas maintenant": "warn", "Opposé": "bad"}.get(st, "")


@register.filter
def pct(v, maxi):
    try:
        return min(100, round(float(v) / max(1, float(maxi)) * 100))
    except (TypeError, ValueError):
        return 0


@register.inclusion_tag("prospection/_jauge.html")
def jauge(score, palier):
    import math
    r = 23
    c = 2 * math.pi * r
    return {"score": score, "palier": palier, "dash": f"{c * score / 100:.1f} {c:.1f}"}


ICONES = {
    "pilotage": '<path d="M4 16a8 8 0 1 1 16 0"/><path d="M12 16l4-5"/><path d="M3 20h18"/>',
    "chiffres": '<path d="M3 20h18"/><path d="M4 15l5-5 4 3 7-7"/><path d="M15 6h5v5"/>',
    "impayes": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    "affaires": '<rect x="3" y="4" width="5" height="16" rx="1.5"/><rect x="10" y="4" width="5" height="11" rx="1.5"/><rect x="17" y="4" width="4" height="7" rx="1.5"/>',
    "equipe": '<circle cx="8" cy="9" r="3"/><circle cx="16.5" cy="10" r="2.5"/><path d="M2.5 19c.7-3 2.8-4.8 5.5-4.8s4.8 1.8 5.5 4.8M14 15.2c2.6-.6 5 .8 6 3.8"/>',
    "journee": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "prospects": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14.8c1.9.7 3.1 2.5 3.5 5.2"/>',
    "taches": '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
    "reponses": '<path d="M3.5 13.5l2.4-8h12.2l2.4 8v5a1.5 1.5 0 0 1-1.5 1.5h-14A1.5 1.5 0 0 1 3.5 18.5z"/><path d="M3.5 13.5h5l1.5 2.5h4l1.5-2.5h5"/>',
    "stats": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "import": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
    "historique": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "sequences": '<path d="M5 6h14M5 12h10M5 18h6"/><circle cx="19" cy="18" r="2"/>',
    "messagerie": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3.5 7l8.5 6 8.5-6"/>',
    "linkedin": '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="M8 10.5v6M8 7.5v.01M12 16.5v-3.5a2.5 2.5 0 0 1 5 0v3.5M12 10.5v6"/>',
    "opposition": '<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6z"/><path d="M9 12l2 2 4-4"/>',
    "couts": '<circle cx="12" cy="12" r="8.5"/><path d="M15.5 8.6a4.2 4.2 0 1 0 0 6.8M7 10.8h6.5M7 13.2h6.5"/>',
    "parametres": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "catalogue": '<path d="M5 4h11l3 3v13H5z"/><path d="M9 10h6M9 14h6"/>',
    "utilisateurs": '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c.8-3.5 3.6-5.5 7-5.5s6.2 2 7 5.5"/>',
    "lien": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "recherche": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
    "theme": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "appel": '<path d="M5 3.5h3.5l1.5 4.5-2.2 1.5a11 11 0 0 0 6.7 6.7L16 14l4.5 1.5V19a1.5 1.5 0 0 1-1.6 1.5A16.5 16.5 0 0 1 3.5 5.1 1.5 1.5 0 0 1 5 3.5z"/>',
    "email": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3.5 7l8.5 6 8.5-6"/>',
    "guide": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 21V5"/><path d="M9 7h6"/>',
    "agenda": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18"/><path d="M8 3v4"/><path d="M16 3v4"/>',
    "spark": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "reconquete": '<path d="M20 12a8 8 0 0 1-13.7 5.7M4 12a8 8 0 0 1 13.7-5.7"/><path d="M18 3v4h-4M6 21v-4h4"/>',
    "demandes": '<path d="M4 13.5l2.2-8h11.6l2.2 8v5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5z"/><path d="M12 7v6M9.5 10.5L12 13l2.5-2.5"/>',
    "ajouter": '<circle cx="12" cy="12" r="8.5"/><path d="M12 8v8M8 12h8"/>',
    "campagnes": '<path d="M4 10v4a1 1 0 0 0 1 1h2l6 4V5L7 9H5a1 1 0 0 0-1 1z"/><path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a7.5 7.5 0 0 1 0 11"/>',
    "factures": '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/><path d="M12.5 11v6M10 14.5l2.5 2.5 2.5-2.5"/>',
    "tresorerie": '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 10h18"/><path d="M16 14.5h2"/>',
    "chevron": '<path d="M9 6l6 6-6 6"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "replier": '<rect x="3.5" y="4" width="17" height="16" rx="2.5"/><path d="M9.5 4v16"/><path d="M15.5 10l-2 2 2 2"/>',
    "fermer": '<path d="M6 6l12 12M18 6L6 18"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
}


@register.simple_tag
def icone(nom, classe=""):
    from django.utils.safestring import mark_safe
    return mark_safe(f'<svg class="ic {classe}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
                     f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONES.get(nom, ICONES["spark"])}</svg>')


@register.simple_tag(takes_context=True)
def menu_lateral(context):
    from ..menu import groupes
    return groupes(context)


@register.filter
def get_item(d, k):
    try:
        return d.get(k)
    except AttributeError:
        return None


@register.filter
def split_pairs(s):
    return [tuple(x.split(":", 1)) for x in s.split(",")]


@register.filter
def active_ce_mois(r):
    return r.active_ce_mois()


@register.filter
def euros(v, decimales=2):
    """Montant en euros avec virgule décimale : 12,34 €."""
    try:
        return f"{float(v):,.{int(decimales)}f} €".replace(",", " ").replace(".", ",")
    except (TypeError, ValueError):
        return "—"


@register.filter
def milliers(v):
    try:
        return f"{int(v):,}".replace(",", " ")
    except (TypeError, ValueError):
        return v


@register.filter
def activites_naf(codes):
    """Codes NAF traduits en types d'établissements (« Campings, Hôtels »)."""
    from ..services.activites import decrire
    return decrire(list(codes or []))
