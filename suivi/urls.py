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
]
