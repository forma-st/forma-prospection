from django import template
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def initiales(u):
    """Pastille aux initiales du responsable, avec son nom en infobulle."""
    if not u:
        return ""
    nom = u.get_full_name() or u.first_name or u.username
    ini = "".join(m[0] for m in nom.split()[:2]).upper() or nom[:1].upper()
    return format_html('<span class="qui" data-n="{}" title="{}">{}</span>', sum(map(ord, u.username)) % 4, nom, ini)


@register.filter
def keur(v):
    """Montant compact pour les chiffres clés : 12,4 k€ ; 850 € sous 1 000 €."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if abs(v) < 1000:
        return f"{v:,.0f} €".replace(",", "\u202f")
    return f"{v / 1000:,.1f} k€".replace(",", "\u202f").replace(".", ",").replace(",0 k€", " k€")


@register.filter
def signe(v):
    """Écart en pourcentage avec son signe : +4 %, −12 %."""
    if v is None:
        return "—"
    return f"+{v} %" if v >= 0 else f"\u2212{-v} %"


@register.simple_tag(takes_context=True)
def avec(context, **kw):
    """Paramètres de l'URL courante, en remplaçant ceux donnés : liens des filtres."""
    q = context["request"].GET.copy()
    for k, v in kw.items():
        q[k] = v
    return "?" + q.urlencode()


@register.simple_tag
def aides_vente():
    """Objections courtes et créneau de la journée type, pour Ma journée."""
    from django.utils import timezone

    from .. import vente
    i = vente.creneau_routine(timezone.localtime().strftime("%H:%M"))
    return {"objections": vente.OBJECTIONS, "routine": vente.ROUTINE, "creneau": i,
            "maintenant": vente.ROUTINE[i] if i is not None else None}


@register.filter
def pc(v):
    """Nombre pour le CSS (12.50), jamais localisé : « 12,5 % » casserait le style."""
    try:
        return f"{float(v):.2f}"
    except (TypeError, ValueError):
        return "0"


@register.filter
def opt(d, cle):
    """Valeur d'une option de widget : {{ w.options|opt:'forme' }}."""
    return (d or {}).get(cle, "")
