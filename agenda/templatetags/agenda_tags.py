from django import template

from ..services import calendrier

register = template.Library()


@register.simple_tag
def agenda_du_jour(utilisateur):
    """Occurrences du jour pour Ma journée."""
    return calendrier.du_jour(utilisateur)
