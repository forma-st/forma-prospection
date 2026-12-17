from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from prospection.models import Activite, Compte, Tache
from prospection.services import qualification
from prospection.services import journee

from .models import Affaire
from .services import activite, affaires


class Base(TestCase):
    def setUp(self):
        self.m = User.objects.create_user("matthieu", password="x", first_name="Matthieu", is_staff=True, is_superuser=True)
        self.s = User.objects.create_user("steven", password="x", first_name="Steven", is_staff=True, is_superuser=True)
        self.c = Compte.objects.create(nom="Résidence Les Charmilles", statut="RDV fixé", ville="Troyes")
        self.client.force_login(self.m)

    def affaire(self, **kw):
        a = affaires.creer(self.c, kw.pop("intitule", "SST initial"), self.m, kw.pop("montant", "3 600"), None,
                           "Envoyer le devis", timezone.localdate() + timedelta(days=1), "email")
        for k, v in kw.items():
            setattr(a, k, v)
        a.save()
        return a


class Services(Base):
    def test_creation_et_prochaine_action_dans_ma_journee(self):
        a = self.affaire()
        self.assertEqual((a.etape, a.proba, float(a.montant)), ("qual", 10, 3600.0))
        self.assertEqual(a.prochaine_tache.origine, "Affaire")
        self.assertEqual(affaires.etat_action(a).code, "ok")
        Tache.objects.filter(pk=a.prochaine_tache_id).update(echeance=timezone.localdate())
        a.refresh_from_db()
        self.assertIn("Envoyer le devis", [x.titre for x in journee.actions(self.m)])

    def test_nouvelle_action_solde_l_ancienne(self):
        a = self.affaire()
        ancienne = a.prochaine_tache
        affaires.planifier(a, "Relancer", timezone.localdate() - timedelta(days=2), self.m)
        ancienne.refresh_from_db()
        self.assertIsNotNone(ancienne.faite_le)
        self.assertEqual(affaires.etat_action(a).code, "retard")
        Tache.objects.filter(pk=a.prochaine_tache_id).update(faite_le=timezone.now())
        a.refresh_from_db()
        self.assertEqual(affaires.etat_action(a).code, "aucune")

    def test_devis_fait_avancer_l_affaire(self):
        a = self.affaire()
        affaires.renseigner_devis(a, "D-2026-118", None, "3 900,00", self.m)
        a.refresh_from_db()
        self.assertEqual((a.etape, float(a.montant), a.devis_numero), ("devis", 3900.0, "D-2026-118"))

    def test_gagnee_et_perdue(self):
        a = self.affaire()
        affaires.changer_etape(a, "gagnee", self.m)
        self.c.refresh_from_db()
        a.prochaine_tache.refresh_from_db()
        self.assertEqual((self.c.statut, self.c.est_client, a.proba), ("Client", True, 100))
        self.assertIsNotNone(a.prochaine_tache.faite_le)
        b = self.affaire(intitule="Évacuation")
        with self.assertRaises(ValueError):
            affaires.changer_etape(b, "perdue", self.m)
        affaires.changer_etape(b, "perdue", self.m, "prix")
        self.c.refresh_from_db()
        self.assertEqual(self.c.statut, "Pas maintenant")
        self.assertGreater(self.c.date_reprise, timezone.localdate() + timedelta(days=300))

    def test_ajouter_mois(self):
        self.assertEqual(affaires.ajouter_mois(date(2026, 3, 31), 11), date(2027, 2, 28))

    def test_pipeline_et_pondere(self):
        self.affaire()
        b = self.affaire(intitule="Gestes", montant=2000, responsable=self.s)
        affaires.changer_etape(b, "nego", self.s)
        p = affaires.pipeline()
        self.assertEqual((p["nb"], p["total"], p["pondere"]), (2, 5600.0, 3600 * .10 + 2000 * .75))
        self.assertEqual(affaires.pipeline(self.s)["nb"], 1)

    def test_equipe(self):
        a = self.affaire(responsable=self.s)
        self.c.statut = "À contacter"
        self.c.save()
        qualification.noter_appel(self.c, "rdv", "", None, self.s)  # note l'appel ET le changement de statut : un seul RDV
        Tache.objects.filter(pk=a.prochaine_tache_id).update(faite_le=timezone.now())
        lignes = {x["utilisateur"].username: x for x in activite.compteurs(activite.debut_semaine())}
        self.assertEqual((lignes["steven"]["appels"], lignes["steven"]["rdv"]), (1, 1))
        self.assertEqual(activite.a_surveiller()[0][0], "sans action")
        Activite.objects.create(compte=self.c, type="note", texte="Historique importé (« x.xlsx ») : ancien échange", utilisateur=self.m)
        fil = activite.fil_equipe(activite.debut_semaine())
        self.assertTrue(fil)
        self.assertFalse([x for x in fil if x.texte.startswith("Historique importé")])


class Ecrans(Base):
    def test_parcours_complet(self):
        r = self.client.get(f"/prospection/compte/{self.c.pk}/")
        self.assertContains(r, "Créer l'affaire")
        r = self.client.post("/suivi/affaire/nouvelle/", {"compte": self.c.pk, "intitule": "SST initial", "montant": "3600", "action_titre": ""})
        self.assertContains(r, "prochaine action")
        self.assertFalse(Affaire.objects.exists())
        r = self.client.post("/suivi/affaire/nouvelle/", {"compte": self.c.pk, "intitule": "SST initial", "montant": "3600",
                                                         "action_titre": "Envoyer le devis", "action_type": "email", "action_le": "2026-12-20"})
        a = Affaire.objects.get()
        self.assertRedirects(r, f"/suivi/affaire/{a.pk}/")
        self.assertContains(self.client.get("/suivi/"), "Résidence Les Charmilles")
        self.assertContains(self.client.get(f"/suivi/affaire/{a.pk}/"), "Envoyer le devis")
        self.client.post(f"/suivi/affaire/{a.pk}/action/", {"quoi": "etape", "etape": "nego"})
        a.refresh_from_db()
        self.assertEqual(a.etape, "nego")
        self.client.post(f"/suivi/affaire/{a.pk}/action/", {"quoi": "etape", "etape": "perdue"})
        a.refresh_from_db()
        self.assertEqual(a.etape, "nego")  # motif obligatoire
        self.client.post(f"/suivi/affaire/{a.pk}/action/", {"quoi": "note", "texte": "Accord de principe"})
        self.assertTrue(Activite.objects.filter(texte="Accord de principe", utilisateur=self.m).exists())
        self.assertContains(self.client.get("/suivi/equipe/"), "Ce qui se fait")
        self.assertContains(self.client.get(f"/prospection/compte/{self.c.pk}/"), "SST initial")

    def test_retour_limite_au_site(self):
        a = self.affaire()
        r = self.client.post(f"/suivi/affaire/{a.pk}/action/", {"quoi": "note", "texte": "x", "retour": "https://exemple.com/"})
        self.assertEqual(r.url, f"/suivi/affaire/{a.pk}/")

    def test_acces_reserve_aux_connectes(self):
        self.client.logout()
        self.assertEqual(self.client.get("/suivi/").status_code, 302)

    def test_vide(self):
        self.assertContains(self.client.get("/suivi/"), "Aucune affaire en cours")


class Signalements(Base):
    def test_signaler_un_nouvel_etablissement(self):
        self.client.force_login(self.s)
        r = self.client.post("/suivi/signaler/", {"etablissement": "Foyer Les Aulnes", "ville": "Sens", "demande": "Recyclage SST, 8 personnes en mars", "contact": "Mme Martin"})
        self.assertRedirects(r, "/suivi/signaler/")
        a = Affaire.objects.get()
        self.assertEqual((a.compte.nom, a.apporteur, a.responsable, a.etape), ("Foyer Les Aulnes", self.s, None, "qual"))
        self.assertEqual(a.compte.source, "Signalé par Steven")
        self.assertEqual(a.prochaine_tache.assignee, None)  # visible par toute l'équipe
        self.assertTrue(Activite.objects.filter(compte=a.compte, texte__contains="À contacter : Mme Martin").exists())
        self.client.force_login(self.m)
        self.assertEqual(affaires.pipeline(a_attribuer=True)["nb"], 1)
        self.assertContains(self.client.get("/suivi/"), "1 opportunité à attribuer")

    def test_signaler_un_etablissement_connu(self):
        a = affaires.signaler("résidence les charmilles", "Évacuation", self.s)
        self.assertEqual(a.compte, self.c)
        self.assertEqual(Compte.objects.count(), 1)

    def test_attribuer(self):
        a = affaires.signaler("Foyer Les Aulnes", "SST", self.s)
        self.client.post(f"/suivi/affaire/{a.pk}/action/", {"quoi": "modifier", "responsable": self.m.pk, "montant": "0"})
        a.refresh_from_db()
        self.assertEqual((a.responsable, a.apporteur), (self.m, self.s))
        lignes = {x["utilisateur"].username: x for x in activite.compteurs(activite.debut_semaine())}
        self.assertEqual(lignes["steven"]["apportees"], 1)

    def test_champs_obligatoires(self):
        self.assertContains(self.client.post("/suivi/signaler/", {"etablissement": "X"}), "ce qui est demandé")
        self.assertFalse(Affaire.objects.exists())
