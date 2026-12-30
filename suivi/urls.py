from django.urls import path

from . import views

app_name = "suivi"
urlpatterns = [
    path("", views.pipeline, name="pipeline"),
    path("affaire/nouvelle/", views.nouvelle, name="nouvelle"),
    path("affaire/<int:pk>/", views.affaire, name="affaire"),
    path("affaire/<int:pk>/action/", views.affaire_action, name="affaire_action"),
    path("equipe/", views.equipe, name="equipe"),
    path("signaler/", views.signaler, name="signaler"),
    path("demandes/", views.demandes, name="demandes"),
    path("reconquete/", views.reconquete, name="reconquete"),
    path("pilotage/", views.pilotage, name="pilotage"),
    path("chiffres/", views.chiffres, name="chiffres"),
    path("chiffres/disposition/", views.chiffres_disposition, name="chiffres_disposition"),
    path("impayes/", views.impayes_liste, name="impayes"),
    path("facture/<int:pk>/", views.facture, name="facture"),
    path("importer/", views.importer, name="importer"),
    path("importer/<int:pk>/", views.import_apercu, name="import_apercu"),
    path("reglages/", views.reglages, name="reglages"),
    path("guide/", views.guide, name="guide"),
    path("objection/", views.objection_entendue, name="objection"),
]
