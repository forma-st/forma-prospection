from django.urls import path

from . import views

app_name = "agenda"
urlpatterns = [
    path("", views.agenda, name="agenda"),
    path("enregistrer/", views.enregistrer, name="enregistrer"),
    path("evenement/<int:pk>/deplacer/", views.deplacer, name="deplacer"),
    path("evenement/<int:pk>/supprimer/", views.supprimer, name="supprimer"),
    path("evenement/<int:pk>/invitation.ics", views.invitation, name="invitation"),
    path("flux/<str:jeton>.ics", views.flux, name="flux"),
    path("abonnement/renouveler/", views.jeton, name="jeton"),
    path("importer/", views.importer, name="importer"),
    path("creneaux-appels/", views.poser_routine, name="poser_routine"),
]
