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
