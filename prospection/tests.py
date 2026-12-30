from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import (ActionLinkedIn, Compte, ConnexionLinkedIn, Contact, HistoriqueFormation, ImportFichier, Opposition,
                     Parametres, PublicationLinkedIn, Signal, Tache)
from .services import imports, qualite, redaction, rgpd
from .services.scoring import besoin, recalculer

EXEMPLE_CSV = """Raison sociale;SIRET;Code postal;Ville;Code APE;Effectif;Contact;Fonction;Email;Téléphone
ENTREPOTS DU PARISIS;93112233700013;95150;Taverny;5210B;180;Marion Caron;Responsable QSE;m.caron@parisis-entrepots.example;01 39 00 00 11
Logistique du Vexin SAS;91234567100015;95000;Cergy;5210B;240;Claire Vasseur;DRH;c.vasseur@logistique-vexin.example;
Clinique Saint-Roch-Val;93223344800012;78300;Poissy;8610Z;260;Paul Mercier;Directeur;p.mercier@gmail.com;
Hypermarchés Delta Nord;12345;59000;Lille;4711F;410;Anne Vidal;Responsable sécurité;a.vidal@deltanord.example;
Imprimerie Lumière;93334455800012;76000;Rouen;1812Z;35;Hugo Blanc;Gérant;h.blanc@imprimerie-lumiere.example;02 35 00 00 22
BTP Exemple Est;93445566800012;77100;Meaux;4399C;90;Marc Dupuis;Conducteur de travaux;m.dupuis@exemple-btp.example;
Résidence Les Charmilles;93556677800012;95100;Argenteuil;8710A;120;Lucie Perrot;Directrice;l.perrot@charmilles.example;01 34 00 00 33
Transports Martin & Cie;93667788900011;94150;Rungis;4941A;75;;;;01 45 00 00 44
"""


def vexin():
    """Même prospect que la maquette : palier A, score 89."""
    c = Compte.objects.create(nom="Logistique du Vexin", siren="912345671", code_postal="95000", ville="Cergy", segment="logistique",
                              naf="52.10B", effectif=240, nb_etablissements=2, icpe=True, source="Fichier CCI 2026")
    today = timezone.localdate()
    Signal.objects.create(compte=c, type="qse", texte="Offre d'emploi « Responsable HSE (CDI) »", source="France Travail", date_signal=today - timedelta(days=6))
    Signal.objects.create(compte=c, type="site", texte="Nouvel établissement immatriculé", source="BODACC", date_signal=today - timedelta(days=25))
    Contact.objects.create(compte=c, prenom="Claire", nom="Vasseur", fonction="Directrice des ressources humaines", role="decideur",
                           email="c.vasseur@logistique-vexin.example", statut_email="verifie")
    Contact.objects.create(compte=c, nom="Standard", fonction="Accueil", role="standard", email="contact@logistique-vexin.example",
                           statut_email="verifie", telephone="01 30 00 00 01")
    return recalculer(c)


class ScoreEtBesoin(TestCase):
    def test_score_identique_a_la_maquette(self):
        c = vexin()
        self.assertEqual((c.score_adequation, c.score_intention, c.score_accessibilite, c.score, c.palier), (95, 84, 85, 89, "A"))
        self.assertIn("nouvel établissement il y a 25 j", c.explication.lower())

    def test_besoin(self):
        b = besoin(vexin(), part_sst=12)
        self.assertEqual((b["sst"], b["sessions_sst"], b["manutention"], b["exercices"]), (29, 3, 144, 4))
        self.assertFalse(b["opco_finance"])

    def test_signal_ancien_perd_sa_valeur(self):
        c = vexin()
        Signal.objects.filter(compte=c).update(date_signal=timezone.localdate() - timedelta(days=400))
        self.assertLess(recalculer(c).score_intention, 5)

    def test_parametres_changent_le_palier(self):
        c = vexin()
        p = Parametres.get()
        p.seuil_palier_a = 95
        p.save()
        self.assertEqual(recalculer(c, p).palier, "B")

    def test_departements_vides_france_entiere(self):
        c = vexin()
        p = Parametres.get()
        p.departements_prioritaires = "13"
        hors_zone = recalculer(c, p).score_adequation
        p.departements_prioritaires = ""
        self.assertEqual(recalculer(c, p).score_adequation, min(100, hors_zone + 10))


class Echeances(TestCase):
    def test_mac_sst_a_24_mois_et_fin_de_mois(self):
        h = HistoriqueFormation(nom_client="X", prestation="MAC SST", date_session=date(2025, 1, 20))
        self.assertEqual(h.echeance, date(2027, 1, 20))
        h2 = HistoriqueFormation(nom_client="X", prestation="Exercice d'évacuation", date_session=date(2026, 8, 31))
        self.assertEqual(h2.echeance, date(2027, 2, 28))

    def test_etat(self):
        today = timezone.localdate()
        self.assertEqual(HistoriqueFormation(nom_client="X", prestation="MAC SST", date_session=today - timedelta(days=700)).etat, "relancer")
        self.assertEqual(HistoriqueFormation(nom_client="X", prestation="MAC SST", date_session=today - timedelta(days=800)).etat, "retard")
        self.assertEqual(HistoriqueFormation(nom_client="X", prestation="MAC SST", date_session=today - timedelta(days=100)).etat, "ok")


class Opposition_(TestCase):
    def test_domaine_et_adresse(self):
        c = vexin()
        n = rgpd.enregistrer_opposition("@Logistique-Vexin.example")
        self.assertEqual(n, 2)
        self.assertTrue(rgpd.est_oppose("c.vasseur@logistique-vexin.example"))
        self.assertTrue(rgpd.est_oppose("AUTRE@logistique-vexin.example"))
        self.assertFalse(rgpd.est_oppose("x@ailleurs.example"))
        self.assertEqual(recalculer(c).score_accessibilite, 0)


class Imports(TestCase):
    def test_luhn(self):
        self.assertTrue(imports.luhn("93112233700013"))
        self.assertTrue(imports.luhn("931 122 337"))
        self.assertFalse(imports.luhn("12345"))
        self.assertFalse(imports.luhn("93112233700014"))

    def test_lecture_et_correspondance(self):
        entetes, lignes = imports.lire_fichier("x.csv", EXEMPLE_CSV.encode("cp1252"))
        self.assertEqual(len(lignes), 8)
        self.assertEqual(imports.deviner_correspondance(entetes),
                         ["nom", "siret", "code_postal", "ville", "naf", "effectif", "contact", "fonction", "email", "telephone"])

    def test_analyse_comme_la_maquette(self):
        vexin()
        Opposition.objects.create(valeur="m.dupuis@exemple-btp.example")
        entetes, lignes = imports.lire_fichier("x.csv", EXEMPLE_CSV.encode())
        imp = ImportFichier.objects.create(nom_fichier="x.csv", entetes=entetes, lignes=lignes, correspondance=imports.deviner_correspondance(entetes))
        etats = [x["etat"] for x in imports.analyser(imp)]
        self.assertEqual(etats, ["Nouveau", "Doublon", "À vérifier", "À vérifier", "Nouveau", "Opposé", "Nouveau", "Nouveau"])
        r = imports.appliquer(imp)
        self.assertEqual((r["crees"], r["completes"]), (6, 1))
        self.assertFalse(Compte.objects.filter(nom__icontains="BTP Exemple").exists())
        parisis = Compte.objects.get(nom="Entrepots Du Parisis")
        self.assertEqual((parisis.siren, parisis.segment, parisis.naf), ("931122337", "logistique", "52.10B"))
        self.assertEqual(Compte.objects.get(nom__startswith="Clinique").contacts.get().email, "")  # e-mail personnel écarté
        self.assertEqual(imports.annuler(imp), 6)
        self.assertTrue(Compte.objects.filter(nom="Logistique du Vexin").exists())


class ImportsEtablissements(TestCase):
    """Fichiers d'établissements (EHPAD…) : adresse, standard, segment, statut et historique des échanges."""
    CSV = ("Raison sociale;Adresse;Code postal;Ville;Téléphone standard;E-mail générique;Nom du contact;Fonction;E-mail;Segment;Statut;Remarques\n"
           "EHPAD Les Glycines;6 rue Gambetta;10250;Mussy-sur-Seine;03 25 38 41 10;lesglycines.mussy@wanadoo.fr;M. Rollin;Directeur;;Santé et médico-social;À qualifier;2022 : rappeler en septembre.\n"
           "EHPAD Le Parc;24 faubourg Saint-Martin;10400;Pont-sur-Seine;03 25 21 80 10;direction@parcfleuri.example;Mme Van Rechem;;;sante;Écarté;Ne pas recontacter.\n"
           "Résidence Bloquée;1 rue X;89000;Auxerre;03 86 00 00 00;bloque@orange.fr;;;;sante;Opposé;\n")

    def _importer(self):
        entetes, lignes = imports.lire_fichier("ehpad.csv", self.CSV.encode())
        corr = imports.deviner_correspondance(entetes)
        self.assertEqual(corr, ["nom", "adresse", "code_postal", "ville", "tel_standard", "email_standard", "contact", "fonction", "email",
                                "segment", "statut", "remarques"])
        imp = ImportFichier.objects.create(nom_fichier="ehpad.csv", entetes=entetes, lignes=lignes, correspondance=corr)
        return imports.appliquer(imp)

    def test_champs_etablissement(self):
        rgpd.enregistrer_opposition("bloque@orange.fr")
        self.assertEqual(self._importer()["crees"], 3)
        g = Compte.objects.get(nom="EHPAD Les Glycines")
        self.assertEqual((g.adresse, g.segment, g.statut), ("6 rue Gambetta", "sante", "À qualifier"))
        std = g.contacts.get(role="standard")
        self.assertEqual((std.telephone, std.email), ("03 25 38 41 10", "lesglycines.mussy@wanadoo.fr"))  # boîte générique gardée
        self.assertTrue(g.contacts.filter(prenom="", nom="Rollin", fonction="Directeur").exists())
        self.assertIn("rappeler en septembre", g.activites.get(type="note").texte)
        self.assertEqual(Compte.objects.get(nom="EHPAD Le Parc").statut, "Écarté")
        self.assertTrue(Contact.objects.filter(prenom="", nom="Van Rechem").exists())
        b = Compte.objects.get(nom="Résidence Bloquée")
        self.assertEqual(b.statut, "Nouveau")  # « Opposé » ne s'importe pas : seule la liste d'opposition fait foi
        self.assertEqual(b.contacts.get(role="standard").email, "")  # adresse opposée écartée

    def test_doublon_complete_sans_ecraser(self):
        Compte.objects.create(nom="EHPAD Les Glycines", code_postal="10250", adresse="")
        self._importer()
        g = Compte.objects.get(nom="EHPAD Les Glycines")
        self.assertEqual(g.adresse, "6 rue Gambetta")
        self.assertEqual(Compte.objects.filter(nom="EHPAD Les Glycines").count(), 1)


class Redaction(TestCase):
    def test_tous_les_canaux(self):
        c = vexin()
        k = c.contact_principal()
        mail = redaction.generer(c, k, "email")
        self.assertIn("Claire Vasseur", mail["texte"])
        self.assertIn("ne plus recevoir", mail["texte"])
        q = qualite.controler(mail["texte"], "email", c)
        self.assertTrue(all(ok for ok, l in q["controles"] if "crochets" not in l and "compléter" not in l), q)
        self.assertLessEqual(len(redaction.generer(c, k, "linkedin")["texte"]), 300)
        self.assertIn("OBJECTIONS", redaction.generer(c, k, "appel")["texte"])
        self.assertIn("ne plus recevoir", redaction.generer(c, k, "relance")["texte"])
        self.assertIsNone(qualite.controler("x", "appel"))

    def test_mots_interdits(self):
        q = qualite.controler("Bonjour, offre gratuite et urgente !! ? ?", "email")
        self.assertLess(q["note"], 60)


class Ecrans(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)
        self.c = vexin()

    def test_toutes_les_pages(self):
        HistoriqueFormation.objects.create(nom_client="Client", prestation="MAC SST", date_session=timezone.localdate() - timedelta(days=700))
        for url in ["/prospection/", "/prospection/prospects/", "/prospection/prospects/?vue=A", "/prospection/prospects/?vue=sanscontact",
                    f"/prospection/compte/{self.c.pk}/", f"/prospection/compte/{self.c.pk}/?canal=linkedin", f"/prospection/compte/{self.c.pk}/?canal=appel",
                    f"/prospection/compte/{self.c.pk}/?canal=relance", "/prospection/import/", "/prospection/historique/", "/prospection/taches/",
                    "/prospection/opposition/", "/prospection/compte/nouveau/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/prospection/linkedin/").status_code, 404)  # option désactivée

    def test_import_par_l_ecran(self):
        r = self.client.post("/prospection/import/", {"type": "prospects", "fichier": SimpleUploadedFile("base.csv", EXEMPLE_CSV.encode())})
        imp = ImportFichier.objects.get()
        self.assertRedirects(r, f"/prospection/import/{imp.pk}/")
        self.assertContains(self.client.get(r.url), "Importer 7 lignes et compléter 1 fiche")
        data = {f"col{i}": v for i, v in enumerate(imp.correspondance)} | {"appliquer": "1"}
        self.client.post(r.url, data)
        self.assertEqual(Compte.objects.count(), 8)
        self.assertEqual(Compte.objects.get(nom="Logistique du Vexin").contacts.count(), 2)  # doublon : pas de second « Claire Vasseur »

    def test_import_historique_et_relances(self):
        csv = "SIREN;Raison sociale;Prestation;Date de session;Nombre de stagiaires\n912345671;Logistique du Vexin;MAC SST;" + \
              (timezone.localdate() - timedelta(days=700)).strftime("%d/%m/%Y") + ";12\n;Client B;Gestes et postures;2026-01-05;8\n;Client C;Inconnue;2026-01-05;8\n"
        self.client.post("/prospection/import/", {"type": "historique", "fichier": SimpleUploadedFile("h.csv", csv.encode())})
        imp = ImportFichier.objects.get()
        self.client.post(f"/prospection/import/{imp.pk}/", {f"col{i}": v for i, v in enumerate(imp.correspondance)} | {"appliquer": "1"})
        self.assertEqual(HistoriqueFormation.objects.count(), 2)
        h = HistoriqueFormation.objects.get(nom_client="Logistique du Vexin")
        self.assertEqual(h.compte, self.c)
        self.client.post("/prospection/historique/relancer/", {})
        self.assertTrue(Tache.objects.filter(titre__contains="MAC SST").exists())
        self.assertTrue(self.c.signaux.filter(type="mac").exists())

    def test_journee_fait_et_demain(self):
        t = Tache.objects.create(compte=self.c, titre="Appeler Claire", echeance=timezone.localdate())
        self.assertContains(self.client.get("/prospection/"), "Appeler Claire")
        self.client.post("/prospection/journee/action/", {"cle": f"t{t.pk}", "quoi": "demain"})
        self.assertNotContains(self.client.get("/prospection/"), "Appeler Claire")
        t2 = Tache.objects.create(compte=self.c, titre="Relancer Claire", echeance=timezone.localdate())
        self.client.post("/prospection/journee/action/", {"cle": f"t{t2.pk}", "quoi": "fait"})
        t2.refresh_from_db()
        self.assertIsNotNone(t2.faite_le)

    def test_envoi_note_et_bloque_si_oppose(self):
        k = self.c.contact_principal()
        self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "envoye", "canal": "email", "contact_id": k.pk, "objet": "x", "texte": "y", "relance": "5"})
        self.c.refresh_from_db()
        k.refresh_from_db()
        self.assertEqual(self.c.statut, "En contact")
        self.assertIsNotNone(k.informe_le)
        self.assertTrue(Tache.objects.filter(titre__startswith="Relancer").exists())
        self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "opposer"})
        self.c.refresh_from_db()
        self.assertEqual(self.c.statut, "Opposé")
        self.assertTrue(rgpd.est_oppose(k.email))

    def test_redirection_externe_refusee(self):
        r = self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "note", "texte": "x", "retour": "https://ailleurs.example/"})
        self.assertEqual(r.url, f"/prospection/compte/{self.c.pk}/")

    def test_ajout_contact_oppose_refuse(self):
        Opposition.objects.create(valeur="@bloque.example")
        self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "contact", "nom": "Test", "email": "a@bloque.example"})
        self.assertFalse(Contact.objects.filter(nom="Test").exists())


class FauxHttp:
    def __init__(self, reponses):
        self.reponses, self.appels = reponses, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, **kw):
        self.appels.append(("POST", url, kw))
        return self.reponses.pop(0)

    def get(self, url, **kw):
        self.appels.append(("GET", url, kw))
        return self.reponses.pop(0)


def rep(code, data=None, headers=None):
    return SimpleNamespace(status_code=code, json=lambda: data or {}, text=str(data), headers=headers or {})


@override_settings(BASE_URL="https://prospection.example")
@mock.patch.dict("os.environ", {"LINKEDIN_CLIENT_ID": "cid", "LINKEDIN_CLIENT_SECRET": "secret"})
class LinkedIn(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("julie", password="x")
        self.client.force_login(self.u)
        p = Parametres.get()
        p.linkedin_actif = True
        p.save()
        self.c = vexin()

    def test_connexion_complete(self):
        r = self.client.get("/prospection/linkedin/connecter/")
        self.assertTrue(r.url.startswith("https://www.linkedin.com/oauth/v2/authorization?"))
        self.assertIn("client_id=cid", r.url)
        self.assertIn("w_member_social", r.url)
        etat = self.client.session["linkedin_etat"]
        faux = FauxHttp([rep(200, {"access_token": "tok", "expires_in": 5184000, "scope": "openid,profile,email,w_member_social"}),
                         rep(200, {"sub": "abc123", "name": "Julie Morel", "email": "julie@formast.example"})])
        with mock.patch("prospection.services.linkedin._client", return_value=faux):
            self.client.get("/prospection/linkedin/retour/", {"code": "c0de", "state": etat})
        cx = ConnexionLinkedIn.objects.get()
        self.assertEqual((cx.sub, cx.nom, cx.peut_publier, cx.valide), ("abc123", "Julie Morel", True, True))
        self.assertEqual(faux.appels[0][2]["data"]["redirect_uri"], "https://prospection.example/prospection/linkedin/retour/")

    def test_etat_falsifie_refuse(self):
        self.client.get("/prospection/linkedin/connecter/")
        self.client.get("/prospection/linkedin/retour/", {"code": "x", "state": "faux"})
        self.assertFalse(ConnexionLinkedIn.objects.exists())

    def test_publication(self):
        ConnexionLinkedIn.objects.create(utilisateur=self.u, sub="abc123", nom="J", jeton="tok", expire_le=timezone.now() + timedelta(days=30),
                                         portees="openid profile email w_member_social")
        faux = FauxHttp([rep(201, headers={"x-restli-id": "urn:li:share:1"})])
        with mock.patch("prospection.services.linkedin._client", return_value=faux):
            self.client.post("/prospection/linkedin/publier/", {"texte": "Bonjour LinkedIn", "quoi": "publier"})
        pub = PublicationLinkedIn.objects.get()
        self.assertEqual((pub.statut, pub.urn), ("publiee", "urn:li:share:1"))
        _, url, kw = faux.appels[0]
        self.assertEqual(url, "https://api.linkedin.com/rest/posts")
        self.assertEqual(kw["json"]["author"], "urn:li:person:abc123")
        self.assertIn("LinkedIn-Version", kw["headers"])

    def test_erreur_de_publication_gardee(self):
        ConnexionLinkedIn.objects.create(utilisateur=self.u, sub="a", jeton="t", expire_le=timezone.now() + timedelta(days=1), portees="w_member_social")
        with mock.patch("prospection.services.linkedin._client", return_value=FauxHttp([rep(403, {"message": "refusé"})])):
            self.client.post("/prospection/linkedin/publier/", {"texte": "x", "quoi": "publier"})
        self.assertEqual(PublicationLinkedIn.objects.get().statut, "erreur")

    def test_panneau_et_plafonds(self):
        r = self.client.get(f"/prospection/compte/{self.c.pk}/")
        self.assertContains(r, "Invitation préparée")
        self.assertContains(r, "linkedin.com/search/results/companies")
        p = Parametres.get()
        p.linkedin_invitations_semaine = 2
        p.save()
        for _ in range(2):
            self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "linkedin", "type": "invitation"})
        self.assertEqual(ActionLinkedIn.objects.filter(type="invitation").count(), 2)
        self.assertContains(self.client.get(f"/prospection/compte/{self.c.pk}/"), "Plafond atteint")
        self.assertEqual(self.client.get("/prospection/linkedin/").status_code, 200)


class Autonomie(TestCase):
    """L'outil fonctionne seul, et se relie à FORM'AO seulement si on le configure."""

    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)

    def test_connexion_et_racine(self):
        self.assertRedirects(self.client.get("/prospection/"), "/connexion/?next=/prospection/")
        self.assertContains(self.client.get("/connexion/"), "Se connecter")
        r = self.client.post("/connexion/", {"username": "julie", "password": "x"})
        self.assertRedirects(r, "/suivi/pilotage/")
        self.assertRedirects(self.client.get("/"), "/suivi/pilotage/", fetch_redirect_response=False)

    def test_catalogue_d_exemple_puis_reel(self):
        from .models import Prestation
        from .services.scoring import tarifs
        self.assertEqual(tarifs()["source"], "exemple")
        Prestation.objects.filter(usage_potentiel="sst").update(prix_intra_ht=1600, exemple=False)
        Prestation.objects.filter(exemple=True).update(actif=False)
        t = tarifs()
        self.assertEqual((t["sst"], t["source"]), (1600.0, "catalogue"))

    def test_formao_non_configure(self):
        self.client.force_login(self.u)
        r = self.client.post("/prospection/import/acheteurs-ao/", follow=True)
        self.assertContains(r, "n&#x27;est pas configurée")
        self.assertContains(self.client.get("/prospection/import/"), "FORMAO_URL")

    @override_settings(FORMAO_URL="http://formao.example", FORMAO_JETON="jeton")
    def test_formao_acheteurs_et_catalogue(self):
        self.client.force_login(self.u)
        reponses = {
            "acheteurs": {"resultats": [{"nom": "Ville de Pontoise (exemple)", "siren": "219500500", "departement": "95",
                                         "avis": [{"objet": "Formation SST des agents", "url": "https://formao.example/avis/1", "date_publication": "2026-11-02"}]}]},
            "profil": {"nom": "FORMA'ST", "presentation": "Organisme de formation", "references_citables": ["Enseigne nationale"]},
            "catalogue": {"resultats": [{"id": 7, "intitule": "Sauveteur secouriste du travail", "categorie": "SECOURISME", "prix_intra_ht": 1500, "actif": True}]},
        }
        def faux_get(url, **kw):
            self.assertEqual(kw["headers"]["Authorization"], "Bearer jeton")
            return SimpleNamespace(status_code=200, json=lambda: reponses[url.rsplit("/", 1)[1]])
        with mock.patch("prospection.services.formao.httpx.get", side_effect=faux_get):
            self.client.post("/prospection/import/acheteurs-ao/")
            self.client.post("/prospection/import/acheteurs-ao/")  # pas de doublon
            self.client.post("/prospection/formao/synchroniser/")
        c = Compte.objects.get(siren="219500500")
        self.assertEqual((c.segment, c.signaux.count(), Compte.objects.count()), ("collectivite", 1, 1))
        from .models import Prestation, ProfilEntreprise
        from .services.scoring import tarifs
        self.assertIn("Enseigne nationale", ProfilEntreprise.get().texte_pour_ia())
        self.assertEqual(Prestation.objects.get(reference_formao="7").usage_potentiel, "sst")
        self.assertEqual((tarifs()["sst"], tarifs()["source"]), (1500.0, "catalogue"))

    @override_settings(FORMAO_URL="http://formao.example", FORMAO_JETON="mauvais")
    def test_formao_jeton_refuse(self):
        self.client.force_login(self.u)
        with mock.patch("prospection.services.formao.httpx.get", return_value=SimpleNamespace(status_code=401, json=dict)):
            r = self.client.post("/prospection/import/acheteurs-ao/", follow=True)
        self.assertContains(r, "refuse le jeton")


# ---------------------------------------------------------------------------- Phase 2

from datetime import datetime  # noqa: E402

from .models import BoiteEnvoi, EtapeSequence, Inscription, Message, Sequence  # noqa: E402
from .services import messagerie, reponses, sequences  # noqa: E402


def paris(*a):
    return timezone.make_aware(datetime(*a))


class FauxSMTP:
    def __init__(self):
        self.envoyes = []

    def send_message(self, e):
        self.envoyes.append(e)


class Phase2(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.c = vexin()
        self.k = self.c.contacts.get(nom="Vasseur")
        self.boite = BoiteEnvoi.objects.create(nom="Julie", adresse="julie@formast.example", smtp_hote="smtp.example", utilisateur=self.u)
        p = Parametres.get()
        p.adresse_test = "test@formast.example"
        p.save()
        self.seq = Sequence.objects.get(nom="Ouverture de site")  # livrée par défaut (5 étapes, premier e-mail validé)

    def test_creneaux(self):
        self.assertEqual(messagerie.prochain_creneau(paris(2026, 11, 21, 10, 0)), paris(2026, 11, 23, 8, 30))  # samedi → lundi
        self.assertEqual(messagerie.prochain_creneau(paris(2026, 11, 18, 12, 0)), paris(2026, 11, 18, 14, 0))  # pause de midi
        self.assertEqual(messagerie.prochain_creneau(paris(2026, 11, 18, 18, 0)), paris(2026, 11, 19, 8, 30))
        self.assertTrue(messagerie.dans_les_plages(paris(2026, 11, 18, 9, 0)))
        self.assertFalse(messagerie.dans_les_plages(paris(2026, 11, 22, 9, 0)))

    def test_inscription_refusee(self):
        sequences.inscrire(self.seq, self.k, self.u)
        with self.assertRaises(sequences.InscriptionImpossible):
            sequences.inscrire(self.seq, self.k, self.u)  # déjà en cours
        sans = Contact.objects.create(compte=self.c, nom="Sans mail", role="decideur")
        with self.assertRaises(sequences.InscriptionImpossible):
            sequences.inscrire(self.seq, sans, self.u)
        Opposition.objects.create(valeur="@autre.example")
        o = Contact.objects.create(compte=self.c, nom="Opposé", email="x@autre.example")
        with self.assertRaises(sequences.InscriptionImpossible):
            sequences.inscrire(self.seq, o, self.u)

    def test_sequence_complete_en_mode_test(self):
        ins = sequences.inscrire(self.seq, self.k, self.u)
        self.c.refresh_from_db()
        self.assertEqual(self.c.statut, "En contact")
        t0 = messagerie.prochain_creneau(timezone.now() + timedelta(minutes=1))
        sequences.avancer(t0)
        m1 = Message.objects.get(inscription=ins)
        self.assertEqual(m1.statut, "a_valider")  # premier e-mail validé
        self.assertIn("ne plus recevoir", m1.corps)
        messagerie.programmer(m1, self.u, quand=t0)
        smtp = FauxSMTP()
        self.assertEqual(messagerie.traiter_file(t0, connexion=smtp)["envoyes"], 1)
        e = smtp.envoyes[0]
        self.assertEqual(e["To"], "test@formast.example")  # mode test par défaut
        self.assertTrue(e["Subject"].startswith("[TEST → c.vasseur@logistique-vexin.example]"))
        self.assertIn("mailto:julie@formast.example", e["List-Unsubscribe"])
        with self.assertRaises(messagerie.EnvoiImpossible):
            messagerie.envoyer(Message.objects.get(pk=m1.pk), connexion=smtp)  # jamais deux fois
        sequences.avancer(t0 + timedelta(days=2, minutes=1))  # J+2 : LinkedIn
        self.assertTrue(Tache.objects.filter(type="linkedin", contact=self.k).exists())
        sequences.avancer(t0 + timedelta(days=5, minutes=2))  # J+5 : appel
        self.assertTrue(Tache.objects.filter(type="appel", contact=self.k).exists())
        sequences.avancer(t0 + timedelta(days=9, minutes=3))  # J+9 : relance automatique
        m2 = Message.objects.filter(inscription=ins).exclude(pk=m1.pk).get()
        self.assertEqual(m2.statut, "programme")
        self.assertEqual(m2.en_reponse_a, Message.objects.get(pk=m1.pk).message_id)

    def test_opposition_et_plafond_au_dernier_moment(self):
        m = Message.objects.create(compte=self.c, contact=self.k, boite=self.boite, destinataire=self.k.email, objet="x", corps="y", statut="programme", prevu_le=timezone.now())
        rgpd.enregistrer_opposition(self.k.email)
        with self.assertRaises(messagerie.EnvoiImpossible):
            messagerie.envoyer(m, connexion=FauxSMTP())
        self.assertEqual(Message.objects.get(pk=m.pk).statut, "annule")
        self.boite.plafond_jour = 0
        self.boite.save()
        autre = Contact.objects.create(compte=self.c, nom="Autre", email="autre@x.example")
        m2 = Message.objects.create(compte=self.c, contact=autre, boite=self.boite, destinataire=autre.email, objet="x", corps="y", statut="programme")
        with self.assertRaisesMessage(messagerie.EnvoiImpossible, "Plafond"):
            messagerie.envoyer(m2, connexion=FauxSMTP())

    def test_envoi_reel(self):
        p = Parametres.get()
        p.mode_test = False
        p.save()
        m = Message.objects.create(compte=self.c, contact=self.k, boite=self.boite, destinataire=self.k.email, objet="Bonjour", corps="Texte", statut="programme")
        smtp = FauxSMTP()
        messagerie.envoyer(m, connexion=smtp)
        self.assertEqual(smtp.envoyes[0]["To"], self.k.email)
        self.k.refresh_from_db()
        self.assertIsNotNone(self.k.informe_le)

    def _reponse(self, texte, objet="RE: Formation", en_reponse_a="", expediteur=None, entetes=""):
        brut = (f"From: Claire Vasseur <{expediteur or self.k.email}>\r\nTo: julie@formast.example\r\nSubject: {objet}\r\n"
                f"Message-ID: <rep{Message.objects.count()}@client.example>\r\n" + (f"In-Reply-To: {en_reponse_a}\r\n" if en_reponse_a else "") + entetes +
                "Content-Type: text/plain; charset=utf-8\r\n\r\n" + texte).encode("utf-8")
        return reponses.enregistrer(self.boite, brut)

    def test_reponse_interessee_arrete_la_sequence(self):
        ins = sequences.inscrire(self.seq, self.k, self.u)
        envoye = Message.objects.create(compte=self.c, contact=self.k, boite=self.boite, inscription=ins, destinataire=self.k.email, objet="x", corps="y",
                                        statut="envoye", message_id="<orig@formast.example>")
        r = self._reponse("Bonjour, oui cela nous intéresse, appelez-moi jeudi.\n\n> message d'origine", en_reponse_a="<orig@formast.example>")
        self.assertEqual((r.classe, r.en_reponse_a), ("interesse", envoye.message_id))
        ins.refresh_from_db()
        self.c.refresh_from_db()
        self.assertEqual((ins.statut, self.c.statut), ("arretee", "A répondu"))
        self.assertTrue(Tache.objects.filter(titre__startswith="Rappeler").exists())

    def test_reponses_automatiques(self):
        ins = sequences.inscrire(self.seq, self.k, self.u)
        r = self._reponse("Je suis absent jusqu'au 25/11 inclus.", objet="Réponse automatique", entetes="Auto-Submitted: auto-replied\r\n")
        self.assertEqual(r.classe, "absence")
        ins.refresh_from_db()
        self.assertEqual(ins.statut, "pause")
        r2 = self._reponse("Merci de ne plus m'écrire.")
        self.assertEqual(r2.classe, "opposition")
        self.assertTrue(rgpd.est_oppose(self.k.email))
        self.assertIsNone(self._reponse("Bonjour", expediteur="inconnu@ailleurs.example"))  # sans rapport : ignoré

    def test_classement_et_date_de_reprise(self):
        self.assertEqual(reponses.classer("Pas pour le moment, revenez vers moi en mars.")[0], "pas_maintenant")
        self.assertEqual(reponses.date_reprise("revenez en mars", date(2026, 11, 18)), date(2027, 3, 1))
        self.assertEqual(reponses.classer("Voyez avec M. Perrin, notre responsable sécurité.")[0], "mauvais_interlocuteur")
        self.assertEqual(reponses.classer("Nous travaillons déjà avec un organisme.")[0], "deja_equipe")
        self.assertEqual(reponses.classer("STOP")[0], "opposition")
        self.assertEqual(reponses.classer("Merci pour votre message.")[0], "autre")

    def test_ecrans(self):
        self.client.force_login(self.u)
        for url in ["/prospection/sequences/", f"/prospection/sequences/{self.seq.pk}/", "/prospection/messagerie/", "/prospection/reponses/",
                    "/prospection/statistiques/", "/prospection/prospects/?affichage=colonnes", f"/prospection/compte/{self.c.pk}/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get("/prospection/"), "Forma Prospect")
        r = self.client.post("/prospection/sequences/inscrire/", {"sequence": self.seq.pk, "compte": [self.c.pk], "retour": "/prospection/prospects/"})
        self.assertRedirects(r, "/prospection/prospects/", fetch_redirect_response=False)
        self.assertTrue(Inscription.objects.filter(contact=self.k, statut="active").exists())
        self.client.post(f"/prospection/compte/{self.c.pk}/envoyer/", {"contact_id": self.k.pk, "objet": "Bonjour", "texte": "Texte\n[Prénom Nom]", "relance": "5"})
        m = Message.objects.get(objet="Bonjour")
        self.assertEqual(m.statut, "programme")
        self.client.post("/prospection/messagerie/", {"action": "annuler", "message_id": m.pk})
        self.assertEqual(Message.objects.get(pk=m.pk).statut, "annule")
        with mock.patch("prospection.services.messagerie._smtp") as s:
            s.return_value.__enter__.return_value = FauxSMTP()
            m3 = Message.objects.create(compte=self.c, contact=self.k, boite=self.boite, destinataire=self.k.email, objet="À valider", corps="z")
            self.client.post("/prospection/messagerie/", {"action": "envoyer", "message_id": m3.pk, "objet": "À valider", "corps": "z"})
        self.assertEqual(Message.objects.get(pk=m3.pk).statut, "envoye")


# ---------------------------------------------------------------------------- Phase 3 : recherche automatique

from .models import ExecutionRecherche, RechercheAuto  # noqa: E402
from .services import recherche  # noqa: E402


def entreprise(siren, nom, naf="52.10B", tranche="22", sites=2, cp="95000", dep="95", etat="A"):
    return {"siren": siren, "nom_complet": nom, "activite_principale": naf, "tranche_effectif_salarie": tranche, "nombre_etablissements_ouverts": sites,
            "etat_administratif": etat, "siege": {"siret": siren + "00011", "code_postal": cp, "departement": dep, "libelle_commune": "CERGY",
                                                  "activite_principale": naf, "latitude": "49.03", "longitude": "2.06"}, "complements": {"liste_idcc": ["16"]}}


@mock.patch("prospection.services.recherche.time.sleep", lambda s: None)
class RechercheAutomatique(TestCase):
    def setUp(self):
        self.r = RechercheAuto.objects.get(nom__startswith="Logistique et entreposage")  # livrée par défaut

    def test_outils(self):
        self.assertEqual(recherche.tranches_depuis(50)[0], "21")
        self.assertEqual(recherche.tranches_depuis(50, 2000), ["21", "22", "31", "32", "41", "42"])
        self.assertTrue(recherche.correspond_naf("10.13A", ["10"]))
        self.assertFalse(recherche.correspond_naf("20.16Z", ["10", "52.10B"]))
        self.assertEqual(recherche.section_de("22"), "C")
        self.assertEqual(RechercheAuto.objects.count(), 15)  # 13 de départ + FINESS et jumeaux des clients

    def test_sirene_filtre_et_dedoublonne(self):
        page = {"results": [entreprise("111111118", "ENTREPOTS DU NORD"), entreprise("222222226", "FERMEE SA", etat="C"),
                            entreprise("333333334", "PETITE LOGISTIQUE", tranche="12")], "total_pages": 1}
        with mock.patch("prospection.services.recherche.get_json", return_value=page) as g:
            ex = recherche.executer(self.r)
            params = g.call_args.kwargs["params"]
        self.assertIn("52.10B", params["activite_principale"])
        self.assertNotIn("departement", params)  # France entière
        self.assertEqual((ex.examines, ex.crees, ex.erreur), (3, 1, ""))
        c = Compte.objects.get(siren="111111118")
        self.assertEqual((c.statut, c.segment, c.ville), ("À qualifier", "logistique", "Cergy"))
        self.assertTrue(c.source.startswith("Recherche auto"))
        with mock.patch("prospection.services.recherche.get_json", return_value=page):
            self.assertEqual(recherche.executer(self.r).crees, 0)  # déjà connu

    def test_palier_minimum(self):
        self.r.palier_min = "A"
        self.r.save()
        page = {"results": [entreprise("111111118", "ENTREPOTS DU SUD", cp="13000", dep="13", sites=1)], "total_pages": 1}
        with mock.patch("prospection.services.recherche.get_json", return_value=page):
            ex = recherche.executer(self.r)
        self.assertEqual((ex.crees, ex.ignores), (0, 1))
        self.assertFalse(Compte.objects.exists())

    def test_bodacc_signal_et_creation(self):
        connu = Compte.objects.create(nom="Déjà connu", siren="444444442", segment="logistique", effectif=200)
        r = RechercheAuto.objects.get(source="bodacc")
        annonces = {"results": [{"registre": ["444 444 442", "444444442"], "dateparution": "2026-11-20", "ville": "Roissy"},
                                {"registre": ["111 111 118"], "dateparution": "2026-11-19", "numerodepartement": "95"}]}
        def faux(url, params=None):
            if "bodacc" in url:
                return annonces if params.get("offset", 0) == 0 else {"results": []}
            return {"results": [entreprise("111111118", "NOUVEL ENTREPOT")]}
        with mock.patch("prospection.services.recherche.get_json", side_effect=faux):
            ex = recherche.executer(r)
        self.assertEqual((ex.signaux, ex.crees), (1, 1))
        self.assertTrue(connu.signaux.filter(type="site", source="BODACC").exists())
        self.assertTrue(Compte.objects.get(siren="111111118").signaux.filter(type="site").exists())

    def test_georisques_marque_icpe(self):
        connu = Compte.objects.create(nom="Usine connue", siren="555555556", segment="industrie", effectif=150)
        r = RechercheAuto.objects.get(source="georisques")
        r.departements = "60"
        r.save()
        with mock.patch("prospection.services.recherche.get_json", return_value={"data": [{"siret": "55555555600012", "raisonSociale": "USINE", "regime": "Autorisation"}]}):
            ex = recherche.executer(r)
        connu.refresh_from_db()
        self.assertTrue(connu.icpe)
        self.assertEqual(ex.signaux, 1)

    def test_source_en_panne_et_saison(self):
        with mock.patch("prospection.services.recherche.get_json", side_effect=RuntimeError("503")):
            ex = recherche.executer(self.r)
        self.assertIn("503", ex.erreur)
        h = RechercheAuto.objects.get(nom__startswith="Hôtellerie")
        self.assertTrue(h.active_ce_mois(3))
        self.assertFalse(h.active_ce_mois(11))

    def test_ecrans(self):
        u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(u)
        self.assertContains(self.client.get("/prospection/recherche-automatique/"), "Logistique et entreposage")
        self.assertContains(self.client.get(f"/prospection/recherche-automatique/?id={self.r.pk}"), "Modifier")
        with mock.patch("prospection.views_recherche._lancer_en_arriere_plan") as lancer:
            self.client.post("/prospection/recherche-automatique/", {"action": "lancer", "id": self.r.pk})
            lancer.assert_called_once()
        self.client.post("/prospection/recherche-automatique/", {"action": "enregistrer", "nom": "Test 95", "source": "sirene", "codes_naf": "52.10B",
                                                                 "departements": "95", "effectif_min": "20", "etablissements_min": "1", "palier_min": "B", "max_par_nuit": "5"})
        self.assertTrue(RechercheAuto.objects.filter(nom="Test 95", effectif_min=20).exists())
        ExecutionRecherche.objects.create(recherche=self.r, examines=40, crees=3)
        self.assertContains(self.client.get("/prospection/"), "Voir les prospects trouvés")
        self.assertEqual(self.client.get("/prospection/prospects/?vue=auto").status_code, 200)


# ---------------------------------------------------------------------------- France Travail

from .services import francetravail as ft  # noqa: E402


class FauxHttpFT:
    def __init__(self, reponses):
        self.reponses, self.appels = list(reponses), []

    def post(self, url, **kw):
        self.appels.append(("POST", url, kw))
        return SimpleNamespace(status_code=200, json=lambda: {"access_token": "jeton-ft", "expires_in": 1499})

    def get(self, url, **kw):
        self.appels.append(("GET", url, kw))
        code, data = self.reponses.pop(0)
        return SimpleNamespace(status_code=code, json=lambda: data, text=str(data))


def offre(id_, nom, intitule="Responsable QSE", cp="95100", naf=""):
    return {"id": id_, "intitule": intitule, "dateCreation": "2026-11-20T10:00:00.000Z", "codeNAF": naf,
            "entreprise": {"nom": nom}, "lieuTravail": {"libelle": "95 - Argenteuil", "codePostal": cp}}


@mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "id", "FRANCETRAVAIL_CLIENT_SECRET": "secret"})
@mock.patch("prospection.services.recherche.time.sleep", lambda s: None)
class FranceTravail(TestCase):
    def setUp(self):
        ft._cache.clear()
        self.qse = RechercheAuto.objects.get(nom__startswith="Recrutements QSE")
        self.volume = RechercheAuto.objects.get(nom__startswith="Recrutements en nombre")

    def test_client_pages_et_jeton(self):
        h = FauxHttpFT([(206, {"resultats": [offre(str(i), "A") for i in range(150)]}), (206, {"resultats": [offre("x", "B")]})])
        res = ft.offres({"motsCles": "QSE"}, client=h)
        self.assertEqual(len(res), 151)
        self.assertEqual(h.appels[0][2]["data"]["scope"], "api_offresdemploiv2 o2dsoffre")
        self.assertEqual([a[2]["params"]["range"] for a in h.appels if a[0] == "GET"], ["0-149", "150-299"])
        self.assertEqual(ft.offres({}, client=FauxHttpFT([(204, {})])), [])
        with self.assertRaises(ft.FranceTravailIndisponible):
            ft.offres({}, client=FauxHttpFT([(401, {})]))

    def test_qse_cree_prospect_et_signal(self):
        connu = Compte.objects.create(nom="Usine Connue", segment="industrie", effectif=200)
        offres = [offre("1", "Entrepots du Nord"), offre("2", "Usine Connue", intitule="Animateur HSE"), offre("3", "ADECCO Argenteuil"), offre("4", "")]
        with mock.patch("prospection.services.francetravail.offres", return_value=offres), \
             mock.patch("prospection.services.recherche._sirene_par_nom", return_value=entreprise("111111118", "ENTREPOTS DU NORD")):
            ex = recherche.executer(self.qse)
        self.assertEqual((ex.crees, ex.signaux, ex.erreur), (1, 1, ""))
        c = Compte.objects.get(siren="111111118")
        s = c.signaux.get()
        self.assertEqual((s.type, s.source), ("qse", "France Travail"))
        self.assertIn("Responsable QSE", s.texte)
        self.assertTrue(connu.signaux.filter(type="qse").exists())
        self.assertFalse(Compte.objects.filter(nom__icontains="adecco").exists())

    def test_recrutement_en_nombre(self):
        offres = [offre(str(i), "Logistique Volume", intitule="Préparateur de commandes") for i in range(12)] + [offre("x", "Petite Boite")]
        with mock.patch("prospection.services.francetravail.offres", return_value=offres) as f, \
             mock.patch("prospection.services.recherche._sirene_par_nom", return_value=entreprise("111111118", "LOGISTIQUE VOLUME")):
            ex = recherche.executer(self.volume)
        self.assertIn("secteurActivite", f.call_args_list[0].args[0])
        self.assertEqual(ex.crees, 1)
        self.assertIn("12 offres", Compte.objects.get(siren="111111118").signaux.get(type="recrut").texte)

    def test_ignore_sans_identifiants(self):
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "", "FRANCETRAVAIL_CLIENT_SECRET": ""}):
            self.assertFalse(recherche.disponible(self.qse))
            with mock.patch("prospection.services.recherche.SOURCES", {k: (lambda r, ex: None) for k in recherche.SOURCES}):
                sources = {e.recherche.source for e in recherche.executer_tout(forcer=True)}
            self.assertNotIn("francetravail", sources)
            u = User.objects.create_user("julie", password="x", is_staff=True)
            self.client.force_login(u)
            self.assertContains(self.client.get("/prospection/recherche-automatique/"), "identifiants à renseigner")


class FranceTravailErreurs(TestCase):
    def setUp(self):
        ft._cache.clear()

    def _refus(self, corps):
        class H:
            def post(self, url, **kw):
                H.data = kw["data"]
                return SimpleNamespace(status_code=400, json=lambda: corps, text=str(corps))
        return H

    def test_cause_exacte_et_identifiants_nettoyes(self):
        H = self._refus({"error": "invalid_scope", "error_description": "Invalid scope"})
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": ' "PAR_forma_123" ', "FRANCETRAVAIL_CLIENT_SECRET": "secret\n"}):
            with self.assertRaises(ft.FranceTravailIndisponible) as e:
                ft.jeton(H())
        self.assertIn("invalid_scope", str(e.exception))
        self.assertIn("Offres d'emploi v2", str(e.exception))
        self.assertEqual((H.data["client_id"], H.data["client_secret"]), ("PAR_forma_123", "secret"))
        H = self._refus({"error": "invalid_client"})
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "a", "FRANCETRAVAIL_CLIENT_SECRET": "b"}):
            with self.assertRaises(ft.FranceTravailIndisponible) as e:
                ft.jeton(H())
        self.assertIn("régénérez", str(e.exception))


class DiagnosticFT(TestCase):
    def test_portees_et_chemins(self):
        class H:
            gets = []

            def post(self, url, **kw):
                ok = kw["data"]["scope"] in ("api_labonneboitev2", "api_labonneboitev2 search office")
                return SimpleNamespace(status_code=200 if ok else 400, text="",
                                       json=(lambda: {"access_token": "j", "scope": "api_labonneboitev2"}) if ok else (lambda: {"error": "invalid_scope"}))

            def get(self, url, **kw):
                H.gets.append(url)
                return SimpleNamespace(status_code=200 if url.endswith("/recherche") else 404, text='{"hits": 1,\n "items": []}')
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "PAR_forma_123456", "FRANCETRAVAIL_CLIENT_SECRET": "tres-secret"}):
            lignes = ft.diagnostic(H())
        texte = "\n".join(lignes)
        self.assertIn("PORTÉE ACCEPTÉE  « api_labonneboitev2 »", texte)
        self.assertIn("invalid_scope", texte)
        self.assertIn("Essais avec la portée « api_labonneboitev2 search office »", texte)
        self.assertIn('GET /recherche : 200 · {"hits": 1, "items": []}', texte)
        self.assertNotIn("tres-secret", texte)
        self.assertEqual(len(H.gets), len(ft.CHEMINS_LBB))


# ------------------------------------------------------------------ Coûts IA

from decimal import Decimal  # noqa: E402

from .models import AppelIA  # noqa: E402
from .services import couts_ia  # noqa: E402


class FauxClaude:
    """Client Claude factice : renvoie une réponse structurée avec son usage."""

    def __init__(self, modele="claude-opus-5-5"):
        self.appels = 0
        rep = SimpleNamespace(
            model=modele, stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500, cache_creation_input_tokens=0, cache_read_input_tokens=2000),
            parsed_output=redaction.MessageIA(objet="Formation sécurité", texte="Bonjour Madame Vasseur, [À COMPLÉTER : date].", champs_a_completer=[]))
        faux = self

        class Messages:
            def parse(self, **kw):
                faux.appels += 1
                return rep
        self.beta = SimpleNamespace(messages=Messages())


class CoutsIA(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)

    def test_calcul_du_cout(self):
        # 1 000 jetons d'entrée à 4 $ + 500 de sortie à 20 $ + 2 000 lus en cache à 0,20 $ = 0,0144 $
        self.assertAlmostEqual(couts_ia.cout_usd("claude-opus-5-5", 1000, 500, 0, 2000), 0.0144)
        self.assertAlmostEqual(couts_ia.cout_usd("claude-sonnet-5-5", 0, 0, 1000, 0), 0.0025)  # écriture cache 1,25 ×
        self.assertTrue(couts_ia.tarif("claude-haiku-5-5")[4])
        self.assertFalse(couts_ia.tarif("modele-inconnu")[4])  # compté au tarif par défaut

    def test_redaction_ia_enregistre_la_consommation(self):
        c = vexin()
        faux = FauxClaude()
        m = redaction.rediger_ia(c, c.contact_principal(), "email", "direct", "", client=faux, utilisateur=self.u)
        self.assertIn("ne plus recevoir", m["texte"])
        a = AppelIA.objects.get()
        self.assertEqual((a.usage, a.compte, a.utilisateur, a.tokens_cache_lus), ("redaction", c, self.u, 2000))
        self.assertEqual(a.cout_usd, Decimal("0.014400"))
        mois = couts_ia.mois_en_cours()
        self.assertEqual(mois["nb"], 1)
        self.assertAlmostEqual(mois["eur"], 0.0144 * 0.86, places=5)

    def test_budget_atteint_suspend_l_ia(self):
        c = vexin()
        p = Parametres.get()
        p.budget_ia_mensuel = 1
        p.save()
        AppelIA.objects.create(usage="redaction", modele="claude-opus-5-5", cout_usd=Decimal("2"))
        self.assertTrue(couts_ia.budget_atteint())
        faux = FauxClaude()
        with self.assertRaises(redaction.BudgetIAAtteint):
            redaction.rediger_ia(c, None, "email", "direct", "", client=faux)
        self.assertEqual(faux.appels, 0)
        p.bloquer_ia_au_budget = False
        p.save()
        self.assertFalse(couts_ia.budget_atteint())
        self.assertEqual(couts_ia.mois_en_cours()["etat"], "depasse")

    def test_mois_precedent_non_compte(self):
        a = AppelIA.objects.create(usage="redaction", modele="claude-opus-5-5", cout_usd=Decimal("5"))
        AppelIA.objects.filter(pk=a.pk).update(cree_le=timezone.now() - timedelta(days=40))
        self.assertEqual(couts_ia.mois_en_cours()["nb"], 0)

    def test_simulateur(self):
        lignes = [{"cle": "redaction", "libelle": "x", "volume": 100, "entree": 2500, "sortie": 800}]
        s = couts_ia.simuler(lignes, "claude-opus-5-5", 1.0, prospects=50, budget=10)
        self.assertAlmostEqual(s["mensuel_eur"], 100 * (2500 * 4 + 800 * 20) / 1e6)  # 2,60 €
        self.assertAlmostEqual(s["par_prospect"], s["mensuel_eur"] / 50)
        self.assertEqual(s["pct_budget"], 26)
        haiku = next(x for x in s["comparaison"] if x["modele"] == "claude-haiku-5-5")
        self.assertLess(haiku["mensuel_eur"], s["mensuel_eur"])

    def test_moyennes_observees(self):
        for _ in range(3):
            AppelIA.objects.create(usage="redaction", modele="claude-opus-5-5", tokens_entree=100, tokens_cache_lus=1900, tokens_sortie=600)
        self.assertEqual(couts_ia.moyennes()["redaction"], {"nb": 3, "entree": 2000, "sortie": 600})

    def test_pages(self):
        AppelIA.objects.create(usage="redaction", modele="claude-opus-5-5", cout_usd=Decimal("0.02"), compte=vexin())
        r = self.client.get("/prospection/couts-ia/?modele=claude-sonnet-5-5&v_redaction=300&prospects=0")
        self.assertContains(r, "Simulateur")
        self.assertContains(r, "Sonnet 5.5")
        self.assertContains(r, 'value="300"')
        self.assertEqual(r.context["sim"]["par_prospect"], None)
        with mock.patch.object(redaction, "ia_disponible", return_value=True):
            self.assertContains(self.client.get("/prospection/"), "Coûts IA du mois")
        r = self.client.post("/prospection/couts-ia/", {"budget": "50", "taux": "0,9"})
        self.assertRedirects(r, "/prospection/couts-ia/")
        p = Parametres.get()
        self.assertEqual((p.budget_ia_mensuel, p.taux_usd_eur, p.bloquer_ia_au_budget), (50, Decimal("0.900"), False))

    def test_budget_reserve_aux_administrateurs(self):
        self.client.force_login(User.objects.create_user("paul", password="x"))
        self.assertEqual(self.client.get("/prospection/couts-ia/").status_code, 200)
        self.assertEqual(self.client.post("/prospection/couts-ia/", {"budget": "999"}).status_code, 404)


# ------------------------------------------------------------------ La Bonne Boîte


def lbb(siret, nom, naf="5210B", hp=80.0, mini=50, maxi=99, ville="Cergy"):
    return {"rome": "N1103", "siret": siret, "company_name": nom, "naf": naf, "headcount_min": mini, "headcount_max": maxi,
            "city": ville, "postcode": "95000", "department_number": "95", "hiring_potential": hp, "is_high_potential": hp > 90}


class LaBonneBoite(TestCase):
    def setUp(self):
        ft._cache.clear()
        recherche._centres.clear()
        self.r = RechercheAuto.objects.get(nom__startswith="Embauches à venir : logistique")
        self.r.departements = "95"
        self.r.save()

    def _executer(self, items, sirene=None):
        geo = [{"code": "95018", "nom": "Argenteuil", "population": 110000, "centre": {"coordinates": [2.25, 48.95]}},
               {"code": "95127", "nom": "Cergy", "population": 66000, "centre": {"coordinates": [2.06, 49.04]}}]
        sirene = sirene or {"results": [entreprise("111111118", "ENTREPOTS DU NORD")]}

        def get_json(url, params=None, **kw):
            return geo if "geo.api" in url else sirene
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "a", "FRANCETRAVAIL_CLIENT_SECRET": "b"}), \
                mock.patch("prospection.services.recherche.get_json", side_effect=get_json), \
                mock.patch("prospection.services.recherche.time.sleep"), \
                mock.patch.object(ft, "labonneboite", return_value=items) as appel:
            ex = recherche.executer(self.r)
        return ex, appel

    def test_cree_prospect_avec_signal(self):
        ex, appel = self._executer([lbb("11111111800012", "ENTREPOTS DU NORD", hp=95), lbb("22222222600015", "PETIT", maxi=9),
                                    lbb("33333333400011", "AGENCE INTERIM", naf="7820Z")])
        p = appel.call_args_list[0].args[0]
        self.assertEqual((p["rome"], p["citycode"], p["distance"]), ("N1101", "95018", 50))  # commune la plus peuplée
        self.assertEqual(appel.call_count, 3)  # un appel par métier ROME
        self.assertEqual((ex.crees, ex.ignores, ex.erreur), (1, 2, ""))
        c = Compte.objects.get(siren="111111118")
        s = c.signaux.get()
        self.assertEqual((s.type, s.source), ("recrut", "La Bonne Boîte"))
        self.assertIn("Très fort potentiel", s.texte)

    def test_compte_existant_recoit_un_signal_une_fois(self):
        c = vexin()
        ex, _ = self._executer([lbb("91234567100015", "Logistique du Vexin")])
        self.assertEqual((ex.crees, ex.signaux), (0, 1))
        self.assertTrue(c.signaux.filter(source="La Bonne Boîte").exists())
        ex, _ = self._executer([lbb("91234567100015", "Logistique du Vexin")])
        self.assertEqual(ex.signaux, 0)

    def test_rotation_des_departements(self):
        self.r.departements = ""
        self.r.save()
        self._executer([])
        self.r.refresh_from_db()
        self.assertEqual(self.r.page_suivante, 9)  # huit départements par nuit

    def test_sans_code_rome(self):
        self.r.mots_cles = "magasinier"
        ex, _ = self._executer([])
        self.assertIn("ROME", ex.erreur)

    def test_offres_inaccessibles_desactive_la_recherche(self):
        r = RechercheAuto.objects.get(nom__startswith="Recrutements QSE")
        with mock.patch.object(recherche, "chercher_francetravail", side_effect=ft.FranceTravailIndisponible("(400, invalid_scope)")), \
                mock.patch.dict(recherche.SOURCES, {"francetravail": recherche.chercher_francetravail}):
            ex = recherche.executer(r)
        r.refresh_from_db()
        self.assertFalse(r.actif)
        self.assertIn("désactivée", ex.erreur)

    def test_client_lbb(self):
        class H:
            def post(self, url, **kw):
                H.portee = kw["data"]["scope"]
                return SimpleNamespace(status_code=200, json=lambda: {"access_token": "j", "expires_in": 1499})

            def get(self, url, **kw):
                H.url = url
                return SimpleNamespace(status_code=200, json=lambda: {"hits": 1, "items": [lbb("11111111800012", "X")]}, text="")
        with mock.patch.dict("os.environ", {"FRANCETRAVAIL_CLIENT_ID": "a", "FRANCETRAVAIL_CLIENT_SECRET": "b"}):
            items = ft.labonneboite({"rome": "N1103"}, client=H())
        self.assertEqual(len(items), 1)
        self.assertEqual(H.portee, "api_labonneboitev2 search office")
        self.assertTrue(H.url.endswith("/labonneboite/v2/recherche"))


# ------------------------------------------------------------------ Coordonnées

from .services import coordonnees  # noqa: E402

PAGE_ACCUEIL = """<html><head><title>Entrepôts du Nord – logistique</title></head><body>
<a href="/contact">Contact</a> <a href="/mentions-legales">Mentions légales</a> <a href="https://autre-site.fr/contact">x</a></body></html>"""
PAGE_CONTACT = """<html><body><p>Standard : 01.30.12.34.56 – Portable 06 11 22 33 44</p>
<a href="mailto:contact@entrepotsdunord.fr">Écrire</a> jean.dupont@entrepotsdunord.fr <img src="logo@2x.png"></body></html>"""
PAGE_MENTIONS = "<html><body>SAS au capital de 10 000 €, RCS Pontoise 111 111 118</body></html>"


class FauxWeb:
    def __init__(self, pages, places=None):
        self.pages, self.places, self.urls = pages, places, []

    def get(self, url, **kw):
        self.urls.append(url)
        for cle, html in self.pages.items():
            if url.rstrip("/") == cle.rstrip("/"):
                return SimpleNamespace(status_code=200, text=html, url=url, headers={"content-type": "text/html"})
        raise coordonnees.httpx.ConnectError("injoignable")

    def post(self, url, **kw):
        self.post_kw = kw
        return SimpleNamespace(status_code=200, json=lambda: {"places": [self.places]} if self.places else {}, text="")


SIRENE_NORD = {"results": [{**entreprise("111111118", "ENTREPOTS DU NORD"), "dirigeants": [
    {"nom": "MARTIN", "prenoms": "SOPHIE ANNE", "qualite": "Président", "type_dirigeant": "personne physique", "date_de_naissance": "1970-01"},
    {"nom": "DURAND", "prenoms": "LUC", "qualite": "Administrateur", "type_dirigeant": "personne physique"},
    {"nom": "HOLDING X", "qualite": "Président", "type_dirigeant": "personne morale"}]}]}
SIRENE_NORD["results"][0]["siege"]["adresse"] = "12 RUE DES ENTREPOTS 95000 CERGY"


class Coordonnees(TestCase):
    def setUp(self):
        self.c = Compte.objects.create(nom="Entrepôts du Nord SAS", siren="111111118", code_postal="95000", ville="Cergy", effectif=180)
        self.web = FauxWeb({"https://www.entrepotsdunord.fr/": PAGE_ACCUEIL, "https://www.entrepotsdunord.fr/contact": PAGE_CONTACT,
                            "https://www.entrepotsdunord.fr/mentions-legales": PAGE_MENTIONS})

    def _enrichir(self, web=None):
        with mock.patch.object(coordonnees, "get_json", return_value=SIRENE_NORD), mock.patch.object(coordonnees.time, "sleep"):
            return coordonnees.enrichir(self.c, client=web or self.web)

    def test_extraction(self):
        tels, mails = coordonnees.extraire(PAGE_CONTACT, "entrepotsdunord.fr")
        self.assertEqual(tels, ["01 30 12 34 56", "06 11 22 33 44"])  # fixe d'abord
        self.assertEqual(mails, ["contact@entrepotsdunord.fr"])  # jamais l'e-mail nominatif
        self.assertEqual(coordonnees.format_tel("+33 (0)1 30 12 34 56"), "01 30 12 34 56")

    def test_domaines_candidats(self):
        Contact.objects.create(compte=self.c, nom="X", email="x@nord-logistique.com")
        Contact.objects.create(compte=self.c, nom="Y", email="y@gmail.com")
        self.assertEqual(coordonnees.domaines_candidats(self.c)[:3], ["nord-logistique.com", "entrepotsdunord.fr", "entrepotsdunord.com"])

    def test_enrichissement_complet(self):
        trouve = self._enrichir()
        self.c.refresh_from_db()
        self.assertEqual(self.c.adresse, "12 Rue Des Entrepots 95000 Cergy")
        self.assertEqual(self.c.site_web, "https://www.entrepotsdunord.fr/")
        std = self.c.contacts.get(role="standard")
        self.assertEqual((std.telephone, std.email, std.statut_email), ("01 30 12 34 56", "contact@entrepotsdunord.fr", "probable"))
        dirigeants = self.c.contacts.exclude(role="standard")
        self.assertEqual([(k.prenom, k.nom, k.fonction) for k in dirigeants], [("Sophie", "Martin", "Président")])  # ni administrateur ni holding
        self.assertTrue(self.c.coordonnees_le)
        self.assertEqual(len(trouve), 5)
        self.assertEqual(self._enrichir(), [])  # rien en double, rien d'écrasé

    def test_site_non_verifie_ignore(self):
        web = FauxWeb({"https://www.entrepotsdunord.fr/": "<html><head><title>Autre société</title></head><body>01 23 45 67 89</body></html>"})
        self._enrichir(web)
        self.assertEqual(self.c.site_web, "")
        self.assertFalse(self.c.contacts.filter(role="standard").exists())

    def test_email_oppose_non_repris(self):
        rgpd.enregistrer_opposition("contact@entrepotsdunord.fr", source="test")
        self._enrichir()
        self.assertEqual(self.c.contacts.get(role="standard").email, "")

    def test_google_places_facultatif(self):
        web = FauxWeb({}, places={"displayName": {"text": "Entrepôts du Nord"}, "nationalPhoneNumber": "01 39 00 00 00",
                                  "formattedAddress": "12 Rue des Entrepôts, 95000 Cergy", "websiteUri": ""})
        self._enrichir(web)
        self.assertFalse(self.c.contacts.filter(role="standard").exists())  # sans clé : pas d'appel
        with mock.patch.dict("os.environ", {"GOOGLE_PLACES_API_KEY": "cle"}):
            self._enrichir(web)
        self.assertEqual(self.c.contacts.get(role="standard").telephone, "01 39 00 00 00")
        self.assertEqual(web.post_kw["headers"]["X-Goog-Api-Key"], "cle")

    def test_lot_et_bouton(self):
        with mock.patch.object(coordonnees, "_client", return_value=self.web), mock.patch.object(coordonnees, "get_json", return_value=SIRENE_NORD), \
                mock.patch.object(coordonnees.time, "sleep"):
            self.assertEqual(coordonnees.enrichir_lot(5)["completes"], 1)
            self.assertEqual(coordonnees.enrichir_lot(5)["examines"], 0)  # déjà fait
            u = User.objects.create_user("julie", password="x", is_staff=True)
            self.client.force_login(u)
            Compte.objects.filter(pk=self.c.pk).update(coordonnees_le=None)
            r = self.client.post(f"/prospection/compte/{self.c.pk}/action/", {"action": "coordonnees"}, follow=True)
        self.assertContains(r, "Rien de nouveau")
        self.assertContains(r, "12 Rue Des Entrepots")


class QualificationEtablissements(TestCase):
    """Après l'import d'EHPAD : séquences adaptées, appels planifiés, suite d'appel, textes sans effectif inventé."""

    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)
        CSV = ImportsEtablissements.CSV
        entetes, lignes = imports.lire_fichier("ehpad.csv", CSV.encode())
        self.imp = ImportFichier.objects.create(nom_fichier="ehpad.csv", entetes=entetes, lignes=lignes, correspondance=imports.deviner_correspondance(entetes))
        imports.appliquer(self.imp, self.u)
        self.g = Compte.objects.get(nom="EHPAD Les Glycines")

    def test_sequences_livrees(self):
        from .models import Sequence
        noms = set(Sequence.objects.values_list("nom", flat=True))
        self.assertTrue({"Reprise de contact", "EHPAD et médico-social", "Appels seulement"} <= noms)
        self.assertEqual(Sequence.objects.get(nom="Appels seulement").etapes.first().type, "appel")

    def test_effectif_inconnu_non_cite(self):
        self.assertFalse(self.g.effectif_connu)
        m = redaction.generer(self.g, self.g.contacts.get(role="standard"), "email")
        self.assertNotIn("effectif d'environ", m["texte"])
        self.assertTrue(m["texte"].startswith("Bonjour,"))
        self.assertIn("effectif à confirmer", redaction.brief(self.g))
        self.assertIn("effectif inconnu", self.g.explication)

    def test_conseil_et_destinataire(self):
        from .models import Sequence
        from .services import sequences as svc
        seqs = list(Sequence.objects.filter(actif=True))
        s, raison = svc.suggerer(self.g, seqs)
        self.assertEqual(s.nom, "Reprise de contact")  # historique importé
        k = svc.contact_pour(s, self.g)
        self.assertEqual(k.email, "lesglycines.mussy@wanadoo.fr")  # le directeur n'a pas d'e-mail : boîte de l'établissement
        objet, corps = svc.rediger_etape(s.etapes.first(), k)
        self.assertTrue(corps.startswith("Bonjour,"))
        self.assertIn("EHPAD Les Glycines", corps)
        self.assertIn("ne plus recevoir", corps)
        r = self.client.post("/prospection/sequences/inscrire/", {"sequence": s.pk, "compte": self.g.pk})
        self.assertEqual(self.g.contacts.get(role="standard").inscriptions.count(), 1)

    def test_planifier_appels_par_lots(self):
        from .services import qualification
        r = qualification.planifier_appels(Compte.objects.all(), 1, self.u, debut=date(2026, 12, 18))  # vendredi
        self.assertEqual(r["crees"], 2)  # « Écarté » sauté ; « Nouveau » et « À qualifier » planifiés
        jours = sorted(Tache.objects.values_list("echeance", flat=True))
        self.assertEqual(jours, [date(2026, 12, 18), date(2026, 12, 21)])  # le week-end est sauté
        self.assertEqual(qualification.planifier_appels(Compte.objects.all(), 10, self.u)["crees"], 0)  # pas de doublon

    def test_noter_appel(self):
        from .services import qualification
        Tache.objects.create(compte=self.g, type="appel", titre="Qualifier", echeance=timezone.localdate())
        msg = qualification.noter_appel(self.g, "injoignable", "messagerie pleine", utilisateur=self.u)
        self.g.refresh_from_db()
        self.assertEqual(self.g.statut, "À contacter")
        self.assertIn("Rappel prévu", msg)
        self.assertEqual(Tache.objects.filter(compte=self.g, faite_le__isnull=True).get().echeance, qualification.jours_ouvres(timezone.localdate() + timedelta(days=2), 1)[0])
        qualification.noter_appel(self.g, "pas_maintenant", utilisateur=self.u)
        self.g.refresh_from_db()
        self.assertEqual((self.g.statut, self.g.date_reprise), ("Pas maintenant", timezone.localdate() + timedelta(days=180)))
        r = self.client.post(f"/prospection/compte/{self.g.pk}/action/", {"action": "appel_resultat", "resultat": "rdv", "texte": "jeudi 10 h"})
        self.g.refresh_from_db()
        self.assertEqual(self.g.statut, "RDV fixé")
        self.assertTrue(self.g.activites.filter(type="appel", texte__contains="jeudi 10 h").exists())

    def test_ecrans(self):
        r = self.client.get(f"/prospection/import/{self.imp.pk}/")
        self.assertContains(r, "Et maintenant ?")
        self.assertNotContains(r, "Contrôle des lignes")  # plus de faux « doublons » après l'import
        r = self.client.post("/prospection/planifier-appels/", {"import": self.imp.pk, "par_jour": 5, "retour": f"/prospection/import/{self.imp.pk}/"})
        self.assertRedirects(r, f"/prospection/import/{self.imp.pk}/", fetch_redirect_response=False)
        self.assertEqual(Tache.objects.count(), 2)
        self.assertContains(self.client.get(f"/prospection/import/{self.imp.pk}/"), "chaque fiche à qualifier a un appel prévu")
        r = self.client.get(f"/prospection/prospects/?import={self.imp.pk}&vue=aqualifier")
        self.assertContains(r, "Import : ehpad.csv")
        self.assertNotContains(r, "EHPAD Le Parc")  # écarté
        r = self.client.get(f"/prospection/compte/{self.g.pk}/")
        self.assertContains(r, "Résultat de l'appel")
        self.assertContains(r, 'href="tel:0325384110"')
        self.assertContains(r, "Reprise de contact (conseillée)")
        Tache.objects.all().delete()
        self.assertContains(self.client.get("/prospection/"), "attendent un premier appel")


class FeuilleAppels(TestCase):
    """Ma journée : les appels échus forment une feuille d'appels, notée sans quitter la page."""

    def setUp(self):
        from .services import qualification
        self.u = User.objects.create_user("leo", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)
        CSV = ImportsEtablissements.CSV
        entetes, lignes = imports.lire_fichier("ehpad.csv", CSV.encode())
        imp = ImportFichier.objects.create(nom_fichier="ehpad.csv", entetes=entetes, lignes=lignes, correspondance=imports.deviner_correspondance(entetes))
        imports.appliquer(imp, self.u)
        qualification.planifier_appels(Compte.objects.all(), 50, self.u, timezone.localdate())

    def test_appels_separes_des_autres_actions(self):
        from .services import journee
        appels = journee.appels(self.u)
        from .models import Tache
        self.assertEqual(len(appels), Tache.objects.filter(type="appel", faite_le__isnull=True).count())
        self.assertTrue(appels)
        self.assertFalse([a for a in journee.actions(self.u) if a.icone == "appel"])
        x = next(a for a in appels if a.tel)
        self.assertRegex(x.tel, r"^0\d( \d\d){4}$")
        self.assertTrue(x.tel_lien.startswith("tel:0"))

    def test_noter_depuis_la_journee(self):
        from .services import journee
        r = self.client.get("/prospection/")
        self.assertContains(r, "Appels du jour")
        self.assertContains(r, 'href="tel:')
        c = journee.appels(self.u)[0].compte
        r = self.client.post(f"/prospection/compte/{c.pk}/action/", {"action": "appel_resultat", "resultat": "injoignable", "retour": "/prospection/"})
        self.assertRedirects(r, "/prospection/", fetch_redirect_response=False)
        self.assertNotIn(c, [a.compte for a in journee.appels(self.u)])
        self.assertEqual(journee.faites_aujourd_hui(self.u), 1)
        self.assertContains(self.client.get("/prospection/"), "1 noté aujourd")

    def test_reporter_a_demain(self):
        from .services import journee
        a = journee.appels(self.u)[0]
        self.client.post("/prospection/journee/action/", {"cle": f"t{a.tache.pk}", "quoi": "demain"})
        self.assertNotIn(a.tache.pk, [x.tache.pk for x in journee.appels(self.u)])

    def test_rappel_jamais_le_week_end(self):
        from unittest import mock
        from .models import Tache
        from .services import qualification
        c = Compte.objects.first()
        with mock.patch("prospection.services.qualification.timezone.localdate", return_value=date(2026, 12, 17)):  # jeudi
            qualification.noter_appel(c, "injoignable", utilisateur=self.u)
        self.assertEqual(Tache.objects.filter(compte=c, origine="Suite d'appel").get().echeance, date(2026, 12, 21))  # lundi


class StatistiquesEmails(TestCase):
    """Statistiques par séquence et par étape, sans traceur."""

    def setUp(self):
        from .models import EtapeSequence, Sequence
        self.u = User.objects.create_user("m", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)
        self.seq = Sequence.objects.create(nom="EHPAD et médico-social")
        self.e1 = EtapeSequence.objects.create(sequence=self.seq, ordre=1, type="email", objet="Évacuation de nuit")
        self.e2 = EtapeSequence.objects.create(sequence=self.seq, ordre=2, type="email", delai_jours=3)

    def _envoi(self, n, etape, il_y_a, classe=None, rep_apres=1, statut_compte="En contact"):
        from .models import Message
        c = Compte.objects.create(nom=f"EHPAD {n}", statut=statut_compte)
        k = Contact.objects.create(compte=c, nom=f"Directeur {n}", email=f"d{n}@ehpad.example")
        quand = timezone.now() - timedelta(days=il_y_a)
        Message.objects.create(compte=c, contact=k, etape=etape, sens="sortant", statut="envoye", objet="x", corps="x", envoye_le=quand, destinataire=k.email)
        if classe:
            r = Message.objects.create(compte=c, contact=k, sens="entrant", statut="recu", objet="RE: x", corps="ok", classe=classe)
            Message.objects.filter(pk=r.pk).update(cree_le=quand + timedelta(days=rep_apres))

    def test_taux_par_sequence_et_etape(self):
        from .services import statistiques as st
        self._envoi(1, self.e1, 10, "interesse", 2, "RDV fixé")
        self._envoi(2, self.e1, 10, "rebond")
        self._envoi(3, self.e1, 10, "absence")
        self._envoi(4, self.e2, 5, "opposition")
        self._envoi(5, self.e2, 5)
        t = st.tableau("mois")["t"]
        self.assertEqual((t.envoyes, t.revenus, t.delivres, t.reponses, t.positives, t.oppositions, t.rdv), (5, 1, 4, 2, 1, 1, 1))
        self.assertEqual(t.taux_reponse, 50)
        self.assertLessEqual(t.taux_reponse, 100)
        res = st.par_etape(self.seq)
        self.assertEqual((res[self.e1.pk].envoyes, res[self.e1.pk].reponses, res[self.e1.pk].taux_reponse), (3, 1, 50))
        self.assertEqual(res[self.e2.pk].oppositions, 1)
        self.assertEqual(st.tableau("semaine")["t"].envoyes, 2)

    def test_ecrans(self):
        self._envoi(1, self.e1, 3, "interesse")
        r = self.client.get("/prospection/statistiques/?periode=semaine")
        self.assertContains(r, "Par séquence et par étape")
        self.assertContains(r, "EHPAD et médico-social")
        self.assertContains(self.client.get(f"/prospection/sequences/{self.seq.pk}/"), "réponses (100 %)")
        self.assertContains(self.client.get("/prospection/messagerie/"), "Ajouter une boîte d'envoi")

    def test_liens_etiquetes_sans_donnee_personnelle(self):
        from .models import Message, ProfilEntreprise
        from .services.messagerie import etiqueter_liens
        ProfilEntreprise.objects.update_or_create(pk=1, defaults={"site_web": "https://www.formast.example"})
        m = Message(etape=self.e2, objet="x", corps="x")
        t = etiqueter_liens("Voir https://formast.example/sst. Et https://autre.example/page", m)
        self.assertIn("https://formast.example/sst?utm_source=forma-prospect&utm_medium=email&utm_campaign=ehpad-et-medico-social&utm_content=etape-2.", t)
        self.assertIn("https://autre.example/page", t)
        self.assertNotIn("d1@", t)


class ThemeEtDonneesManquantes(TestCase):
    """Le thème « verre » s'applique partout, et aucune valeur technique (« None ») ne s'affiche."""

    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True)
        self.client.force_login(self.u)
        self.c = vexin()

    def test_reponse_sans_confiance(self):
        from .models import Message
        m = Message.objects.create(compte=self.c, sens="entrant", statut="recu", objet="RE : formation", corps="Oui", classe="interesse")
        for url in ["/prospection/", f"/prospection/reponses/?id={m.pk}"]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertNotContains(r, "None", msg_prefix=url)
        m.confiance = 92
        m.save()
        self.assertContains(self.client.get(f"/prospection/reponses/?id={m.pk}"), "confiance 92 %")

    def test_marque_et_connexion(self):
        self.assertContains(self.client.get("/prospection/"), 'class="marque"')
        self.client.logout()
        r = self.client.get("/connexion/")
        self.assertContains(r, 'class="marque"')
        self.assertNotContains(r, 'style="padding:6px 9px')

    def test_theme_apres_les_modules(self):
        """La couche de thème est à la fin du CSS, et les liserés d'accent sont redéclarés après elle."""
        from pathlib import Path
        css = (Path(__file__).resolve().parent / "static/prospection/app.css").read_text()
        theme = css.index("Thème « verre » appliqué à toute l'interface")
        self.assertGreater(theme, css.index("Tableau de bord (Chiffres)"))
        self.assertGreater(css.index(".card.suivi{border-top:3px"), theme)
        self.assertIn("--anneau", css[theme:])


class BoiteEnvoiFormulaire(TestCase):
    """Ajouter ou modifier une boîte d'envoi ne doit jamais produire d'erreur serveur."""

    BASE = {"action": "boite", "nom": "Matthieu", "adresse": "m@formast.example", "smtp_hote": "smtp.formast.example", "smtp_port": "587",
            "smtp_securite": "starttls", "imap_port": "993", "plafond_jour": "40", "smtp_mot_de_passe": "secret"}

    def setUp(self):
        self.client.force_login(User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True))

    def poster(self, **kw):
        return self.client.post("/prospection/messagerie/", {**self.BASE, **kw}, follow=True)

    def test_ajout_puis_doublon_ouvre_la_boite_existante(self):
        from .models import BoiteEnvoi
        r = self.poster()
        self.assertContains(r, "enregistrée")
        b = BoiteEnvoi.objects.get()
        self.assertEqual((b.smtp_port, b.plafond_jour, b.smtp_mot_de_passe), (587, 40, "secret"))
        r = self.poster(adresse="M@Formast.example")  # même adresse, autre casse
        self.assertEqual(r.status_code, 200)
        self.assertEqual(BoiteEnvoi.objects.count(), 1)
        self.assertContains(r, "existe déjà")
        self.assertEqual(r.redirect_chain[-1][0], f"/prospection/messagerie/?boite={b.pk}#boite")
        self.assertContains(r, f"Modifier {b.adresse}")

    def test_nombres_vides_gardent_les_valeurs(self):
        from .models import BoiteEnvoi
        r = self.poster(smtp_port="", imap_port="", plafond_jour="")
        self.assertContains(r, "enregistrée")
        b = BoiteEnvoi.objects.get()
        self.assertEqual((b.smtp_port, b.imap_port, b.plafond_jour), (587, 993, 40))

    def test_valeurs_refusees_sans_erreur_serveur(self):
        from .models import BoiteEnvoi
        for kw, attendu in [({"smtp_port": "abc"}, "Port SMTP"), ({"plafond_jour": "70000"}, "Envois max. par jour"),
                            ({"adresse": "pas une adresse"}, "pas une adresse e-mail valide"), ({"smtp_hote": ""}, "obligatoires"),
                            ({"smtp_securite": "tls"}, "Sécurité SMTP"), ({"nom": "x" * 200}, "Nom")]:
            r = self.poster(**kw)
            self.assertEqual(r.status_code, 200, kw)
            self.assertContains(r, attendu, msg_prefix=str(kw))
        self.assertFalse(BoiteEnvoi.objects.exists())

    def test_modification_sans_changer_le_mot_de_passe(self):
        from .models import BoiteEnvoi
        self.poster()
        b = BoiteEnvoi.objects.get()
        r = self.poster(boite_id=str(b.pk), nom="Nouveau nom", smtp_mot_de_passe="")
        self.assertContains(r, "enregistrée")
        b.refresh_from_db()
        self.assertEqual((b.nom, b.smtp_mot_de_passe), ("Nouveau nom", "secret"))


class BoiteEnvoiConnexion(TestCase):
    """Erreurs de connexion expliquées, port accordé à la sécurité, relève en pause après un refus."""

    def setUp(self):
        from .models import BoiteEnvoi
        self.b = BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", smtp_hote="smtp.formast.example", smtp_port=587,
                                           smtp_securite="ssl", imap_hote="imap.formast.example", imap_mot_de_passe="x")

    def test_accorder_port(self):
        from .services import messagerie
        self.assertIn("587 à 465", messagerie.accorder_port(self.b))
        self.assertEqual(self.b.smtp_port, 465)
        self.assertEqual(messagerie.accorder_port(self.b), "")
        self.b.smtp_securite, self.b.smtp_port = "starttls", 2525  # port inhabituel : on n'y touche pas
        self.assertEqual(messagerie.accorder_port(self.b), "")

    def test_enregistrement_accorde_le_port(self):
        self.client.force_login(User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True))
        r = self.client.post("/prospection/messagerie/", {"action": "boite", "boite_id": str(self.b.pk), "adresse": self.b.adresse,
                                                          "smtp_hote": self.b.smtp_hote, "smtp_port": "587", "smtp_securite": "ssl"}, follow=True)
        self.assertContains(r, "passé de 587 à 465")
        self.b.refresh_from_db()
        self.assertEqual(self.b.smtp_port, 465)

    def test_explications(self):
        import ssl
        from .services import messagerie
        e = ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1011)")
        self.assertIn("465 avec SSL, ou 587 avec STARTTLS", messagerie.expliquer(e, "smtp", self.b))
        bloque = Exception("unexpected response: b' NO Intrusion prevention active for 192.0.2.1'")
        self.assertIn("Attendez au moins 30 minutes", messagerie.expliquer(bloque, "imap", self.b))
        self.assertTrue(messagerie.est_refus(bloque))
        self.assertIn("mot de passe refusé", messagerie.expliquer(Exception("b'[AUTHENTICATIONFAILED] Invalid credentials'"), "imap", self.b))
        self.assertFalse(messagerie.est_refus(Exception("timed out")))

    def test_releve_en_pause_apres_refus(self):
        from unittest import mock
        from .services import reponses
        bloque = Exception("unexpected response: b' NO Intrusion prevention active for 192.0.2.1'")
        with mock.patch.object(reponses, "relever", side_effect=bloque) as rel:
            r = reponses.relever_tout()
            self.assertEqual(len(r["erreurs"]), 1)
            self.b.refresh_from_db()
            self.assertIsNotNone(self.b.imap_pause_jusqua)
            self.assertIn("Attendez au moins 30 minutes", self.b.derniere_erreur)
            reponses.relever_tout()  # pendant la pause : aucune nouvelle tentative
            self.assertEqual(rel.call_count, 1)
            self.b.imap_pause_jusqua = timezone.now() - timedelta(minutes=1)
            self.b.save()
            reponses.relever_tout()  # pause finie : on réessaie
            self.assertEqual(rel.call_count, 2)

    def test_erreur_reseau_sans_pause(self):
        from unittest import mock
        from .services import reponses
        with mock.patch.object(reponses, "relever", side_effect=TimeoutError("timed out")):
            reponses.relever_tout()
        self.b.refresh_from_db()
        self.assertIsNone(self.b.imap_pause_jusqua)

    def test_test_reussi_leve_la_pause(self):
        from unittest import mock
        from .services import messagerie
        self.b.imap_pause_jusqua = timezone.now() + timedelta(hours=1)
        self.b.save()
        with mock.patch.object(messagerie, "_smtp", side_effect=ssl_erreur()), mock.patch("imaplib.IMAP4_SSL") as imap:
            imap.return_value.__enter__.return_value.login.return_value = ("OK", [])
            res = messagerie.tester_boite(self.b)
        self.assertIn("587 avec STARTTLS", res)
        self.assertIn("Réponses (IMAP) : connexion réussie", res)
        self.b.refresh_from_db()
        self.assertIsNone(self.b.imap_pause_jusqua)


def ssl_erreur():
    import ssl
    return ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number")


class EnvoisEnPause(TestCase):
    """Après un refus du serveur SMTP : un seul essai par passage, boîte en pause, messages gardés en file."""

    def setUp(self):
        from .models import BoiteEnvoi, Message, Parametres
        p = Parametres.get()
        p.mode_test = False
        p.save()
        self.b = BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", smtp_hote="smtp.formast.example", smtp_port=465, smtp_securite="ssl")
        self.c = vexin()
        avant = timezone.now() - timedelta(minutes=5)
        self.msgs = [Message.objects.create(compte=self.c, boite=self.b, destinataire=f"p{i}@client.example", objet="x", corps="y",
                                            statut="programme", prevu_le=avant) for i in range(5)]

    def test_un_seul_essai_puis_pause(self):
        from unittest import mock
        from .services import messagerie
        refus = Exception("(421, b'4.7.1 Intrusion prevention active for [192.0.2.1][L]')")
        with mock.patch.object(messagerie, "_smtp", side_effect=refus) as smtp, mock.patch.object(messagerie, "dans_les_plages", return_value=True):
            messagerie.traiter_file()
            self.assertEqual(smtp.call_count, 1)  # pas de rafale de connexions refusées
            messagerie.traiter_file()  # pendant la pause : aucune tentative
            self.assertEqual(smtp.call_count, 1)
        self.b.refresh_from_db()
        self.assertIsNotNone(self.b.smtp_pause_jusqua)
        self.assertIn("envois automatiques sont en pause", self.b.derniere_erreur)
        self.assertNotIn("relève", self.b.derniere_erreur)
        self.assertEqual({m.statut for m in type(self.msgs[0]).objects.filter(pk__in=[m.pk for m in self.msgs])}, {"programme"})

    def test_erreur_ordinaire_sans_pause(self):
        from unittest import mock
        from .services import messagerie
        with mock.patch.object(messagerie, "_smtp", side_effect=TimeoutError("timed out")), mock.patch.object(messagerie, "dans_les_plages", return_value=True):
            messagerie.traiter_file()
        self.b.refresh_from_db()
        self.assertIsNone(self.b.smtp_pause_jusqua)

    def test_ecran_affiche_la_pause(self):
        self.b.smtp_pause_jusqua = timezone.now() + timedelta(hours=1)
        self.b.save()
        self.client.force_login(User.objects.create_user("julie", password="x", is_staff=True, is_superuser=True))
        self.assertContains(self.client.get("/prospection/messagerie/"), "Envois en pause jusqu")


from .services import enrichissement  # noqa: E402


class CoordonneesEnMasse(TestCase):
    """Recherche des coordonnées après un import, sur une sélection, ou automatiquement."""

    def setUp(self):
        self.client.force_login(User.objects.create_user("julie", password="x"))
        self.a = Compte.objects.create(nom="Alpha Logistique", code_postal="95000")
        self.b = Compte.objects.create(nom="Beta BTP", siren="931122337")
        self.ecarte = Compte.objects.create(nom="Gamma", statut="Écarté")

    def test_demander_ignore_inactifs_et_deja_en_attente(self):
        self.assertEqual(enrichissement.demander([self.a, self.b.pk, self.ecarte]), 2)
        self.assertEqual(enrichissement.demander([self.a]), 0)
        self.assertEqual(set(enrichissement.en_attente().values_list("nom", flat=True)), {"Alpha Logistique", "Beta BTP"})

    def test_traiter_rapproche_puis_cherche_et_vide_la_file(self):
        enrichissement.demander([self.a, self.b])
        with mock.patch.object(enrichissement.sirene, "rapprocher", return_value=(False, "")) as rap, \
                mock.patch.object(enrichissement.coordonnees, "enrichir", side_effect=[["standard : 01 02 03 04 05"], RuntimeError("site muet")]) as enr:
            b = enrichissement.traiter()
        self.assertEqual(rap.call_count, 1)  # seule la fiche sans SIREN passe par l'annuaire
        self.assertEqual(enr.call_count, 2)
        self.assertEqual((b["examines"], b["completes"], b["erreurs"], b["restants"]), (2, 1, 1, 0))
        self.assertIsNotNone(Compte.objects.filter(coordonnees_le__isnull=False).first())  # l'erreur ne reste pas en file

    def test_recherche_automatique_des_nouvelles_fiches(self):
        self.assertEqual(enrichissement.demander_nouvelles(), 2)
        Compte.objects.update(enrichir_demande_le=None)
        p = Parametres.get()
        p.coordonnees_auto = False
        p.save()
        self.assertEqual(enrichissement.demander_nouvelles(), 0)

    def test_selection_en_masse_depuis_la_liste(self):
        self.assertContains(self.client.get("/prospection/prospects/"), "Rechercher les coordonnées")
        with mock.patch.object(enrichissement, "lancer") as lancer:
            r = self.client.post("/prospection/coordonnees/", {"compte": [self.a.pk, self.b.pk], "retour": "https://ailleurs.example/"})
        self.assertRedirects(r, "/prospection/prospects/", fetch_redirect_response=False)
        lancer.assert_called_once()
        self.assertEqual(enrichissement.en_attente().count(), 2)
        self.assertContains(self.client.get("/prospection/prospects/"), "2 fiches en attente")

    def test_import_lance_la_recherche_et_affiche_le_suivi(self):
        entetes, lignes = imports.lire_fichier("x.csv", EXEMPLE_CSV.encode())
        imp = ImportFichier.objects.create(nom_fichier="x.csv", entetes=entetes, lignes=lignes, correspondance=imports.deviner_correspondance(entetes))
        with mock.patch.object(enrichissement, "lancer") as lancer:
            r = self.client.post(f"/prospection/import/{imp.pk}/", {**{f"col{i}": c for i, c in enumerate(imp.correspondance)}, "appliquer": "1"}, follow=True)
        lancer.assert_called_once()
        self.assertContains(r, "Recherche des coordonnées lancée")
        self.assertContains(r, "Compléter les coordonnées")
        self.assertContains(r, "encore à traiter")
        self.assertEqual(enrichissement.en_attente().count(), imp.comptes.count())

    def test_reglage_recherche_automatique(self):
        self.assertContains(self.client.get("/prospection/import/"), "Arrêter la recherche automatique")
        self.client.post("/prospection/coordonnees/", {"auto": "0"})
        self.assertFalse(Parametres.get().coordonnees_auto)
        self.assertContains(self.client.get("/prospection/import/"), "Activer la recherche automatique")

    def test_commande_verrou(self):
        from io import StringIO

        from django.core.management import call_command
        with mock.patch.object(enrichissement, "traiter_avec_verrou", return_value=None):
            out = StringIO()
            call_command("prospection_enrichir", stdout=out)
        self.assertIn("déjà en cours", out.getvalue())
        self.assertEqual(enrichissement.en_attente().count(), 2)  # la recherche automatique a rempli la file


from .services import mail_mac  # noqa: E402


class EnvoiParMailMac(TestCase):
    """Envoi par l'app Mail du Mac, rattachement à la boîte par défaut, envoi à la main tracé dans l'historique."""

    def setUp(self):
        p = Parametres.get()
        p.mode_test = False
        p.save()
        self.u = User.objects.create_user("julie", password="x", is_staff=True)
        self.client.force_login(self.u)
        self.c = vexin()
        avant = timezone.now() - timedelta(minutes=5)
        # message préparé avant la création de toute boîte (cas signalé : « Aucune boîte d'envoi active »)
        self.m = Message.objects.create(compte=self.c, destinataire="claire@vexin.example", objet="Formations SST", corps="Bonjour.",
                                        statut="programme", prevu_le=avant)

    def test_formulaire_boite_mail_sans_serveur(self):
        r = self.client.post("/prospection/messagerie/", {"action": "boite", "mode": "mail_mac", "nom": "Matthieu", "adresse": "m@formast.example"}, follow=True)
        self.assertContains(r, "Boîte m@formast.example enregistrée")
        self.assertEqual(BoiteEnvoi.objects.get().mode, "mail_mac")
        r = self.client.post("/prospection/messagerie/", {"action": "boite", "mode": "serveur", "nom": "X", "adresse": "x@formast.example"}, follow=True)
        self.assertContains(r, "serveur SMTP obligatoires")

    def test_message_sans_boite_part_par_mail(self):
        b = BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", nom_affiche="Matthieu", mode="mail_mac")
        with mock.patch.object(mail_mac, "_osascript", return_value="") as osa, mock.patch.object(messagerie, "dans_les_plages", return_value=True):
            r = messagerie.traiter_file()
        self.assertEqual(r["envoyes"], 1)
        args = osa.call_args.args
        self.assertEqual(args[1:2] + args[4:], ("Formations SST", "claire@vexin.example"))
        self.assertIn("m@formast.example", args[3])
        self.m.refresh_from_db()
        self.assertEqual((self.m.statut, self.m.boite_id), ("envoye", b.pk))
        self.assertTrue(self.c.activites.filter(type="email", texte__contains="Formations SST").exists())

    def test_mail_non_autorise_garde_le_message_en_file(self):
        BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", mode="mail_mac")
        Message.objects.create(compte=self.c, destinataire="b@vexin.example", objet="2", corps="x", statut="programme", prevu_le=self.m.prevu_le)
        refus = subprocess_result(1, "execution error: Not authorized to send Apple events to Mail. (-1743)")
        with mock.patch.object(mail_mac, "disponible", return_value=True), mock.patch.object(mail_mac.subprocess, "run", return_value=refus) as run, \
                mock.patch.object(messagerie, "dans_les_plages", return_value=True):
            messagerie.traiter_file()
        self.assertEqual(run.call_count, 1)  # un seul essai par passage
        self.assertEqual(set(Message.objects.values_list("statut", flat=True)), {"programme"})
        self.assertIn("Automatisation", BoiteEnvoi.objects.get().derniere_erreur)

    def test_tester_boite_mail(self):
        b = BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", mode="mail_mac")
        with mock.patch.object(mail_mac, "_osascript", return_value="autre@formast.example, M@formast.example"):
            self.assertIn("prêt", messagerie.tester_boite(b))
        with mock.patch.object(mail_mac, "_osascript", return_value="autre@formast.example"):
            self.assertIn("aucun de ses comptes", messagerie.tester_boite(b))

    def test_envoi_a_la_main_trace_dans_le_crm(self):
        r = self.client.get("/prospection/messagerie/?onglet=programmes")
        self.assertContains(r, "mailto:claire@vexin.example?subject=Formations%20SST&amp;body=Bonjour.")
        self.client.post("/prospection/messagerie/", {"action": "envoye_main", "message_id": self.m.pk})
        self.m.refresh_from_db()
        self.assertEqual(self.m.statut, "envoye")
        self.assertTrue(self.c.activites.filter(type="email", texte__startswith="E-mail envoyé depuis ma messagerie").exists())

    def test_pas_de_lien_si_opposition(self):
        Opposition.objects.create(valeur="@vexin.example")
        self.assertEqual(messagerie.lien_mailto(self.m), "")

    def test_envoi_groupe_et_reprise_des_erreurs(self):
        Message.objects.create(compte=self.c, destinataire="a@vexin.example", objet="a", corps="x", statut="a_valider")
        Message.objects.create(compte=self.c, destinataire="b@vexin.example", objet="b", corps="x", statut="a_valider")
        Message.objects.create(compte=self.c, destinataire="e@vexin.example", objet="e", corps="x", statut="erreur", erreur="refus")
        self.client.post("/prospection/messagerie/", {"action": "valider_tout"})
        self.assertFalse(Message.objects.filter(statut="a_valider").exists())
        self.assertContains(self.client.get("/prospection/messagerie/?onglet=erreurs"), "Remettre les 1 messages")
        self.client.post("/prospection/messagerie/", {"action": "reprendre"})
        self.assertEqual(Message.objects.filter(statut="programme").count(), 4)


def subprocess_result(code, err):
    return SimpleNamespace(returncode=code, stdout="", stderr=err)


class SignatureFinale(TestCase):
    """Aucun [Prénom Nom] ni [Téléphone] ne part chez un prospect."""
    BLOC = "Bonjour,\n\nBien cordialement,\n\n[Prénom Nom]\nFORMA'ST – Formation santé et sécurité au travail\n[Téléphone]\n\nMention RGPD."

    def test_signature_de_la_boite(self):
        b = BoiteEnvoi(adresse="m@formast.example", signature="Matthieu Landon\nResponsable pédagogique\n01 02 03 04 05")
        t = messagerie.finaliser_signature(self.BLOC, b)
        self.assertIn("Matthieu Landon\nResponsable pédagogique\n01 02 03 04 05\n\nMention RGPD.", t)
        self.assertNotIn("[", t)

    def test_sans_signature_nom_de_l_utilisateur_et_telephone_retire(self):
        u = User.objects.create_user("matthieu", first_name="Matthieu", last_name="Landon")
        b = BoiteEnvoi(adresse="m@formast.example", utilisateur=u)
        t = messagerie.finaliser_signature(self.BLOC, b)
        self.assertIn("Matthieu Landon\nFORMA'ST – Formation santé et sécurité au travail\n\nMention RGPD.", t)
        self.assertNotIn("[", t)

    def test_sans_nom_les_lignes_sont_retirees(self):
        t = messagerie.finaliser_signature(self.BLOC, None)
        self.assertNotIn("[", t)
        self.assertIn("Bien cordialement,\n\nFORMA'ST", t)

    def test_envoi_par_mail_sans_crochets(self):
        p = Parametres.get()
        p.mode_test = False
        p.save()
        u = User.objects.create_user("matthieu", first_name="Matthieu", last_name="Landon")
        BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", mode="mail_mac", utilisateur=u)
        m = Message.objects.create(compte=vexin(), destinataire="c@vexin.example", objet="o", corps=self.BLOC, statut="programme",
                                   prevu_le=timezone.now() - timedelta(minutes=1))
        with mock.patch.object(mail_mac, "_osascript", return_value="") as osa:
            messagerie.envoyer(m)
        corps = osa.call_args.args[2]
        self.assertIn("Matthieu Landon", corps)
        self.assertNotIn("[", corps)
        m.refresh_from_db()
        self.assertNotIn("[Prénom Nom]", m.corps)  # l'historique garde le texte réellement envoyé
        self.assertNotIn("[Téléphone]", messagerie.lien_mailto(m))


from .services import statistiques  # noqa: E402


class ReponsesParMailEtRenvoi(TestCase):
    """Réponses lues dans l'app Mail ; renvoi d'un message envoyé en test ; statistiques sans les tests."""

    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", is_staff=True)
        self.client.force_login(self.u)
        self.c = vexin()
        self.k = Contact.objects.create(compte=self.c, prenom="Claire", nom="Vasseur", email="claire@vexin.example")
        self.b = BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", mode="mail_mac")
        self.m = Message.objects.create(compte=self.c, contact=self.k, boite=self.b, destinataire="claire@vexin.example", objet="Formations SST",
                                        corps="Bonjour.", statut="envoye", envoye_le=timezone.now() - timedelta(days=1), redirige_test=True)

    def test_reponse_lue_dans_mail(self):
        Message.objects.filter(pk=self.m.pk).update(redirige_test=False)
        brut = ("From: Claire Vasseur <Claire@vexin.example>\r\nTo: m@formast.example\r\nSubject: Re: Formations SST\r\n"
                "Message-ID: <rep1@vexin.example>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
                "Bonjour, oui je suis intéressée, appelez-moi la semaine prochaine.\r\n")
        sortie = brut + mail_mac.SEPARATEUR + brut  # deux fois le même : une seule réponse enregistrée
        with mock.patch.object(mail_mac, "_osascript", return_value=sortie) as osa:
            r = reponses.relever_tout()
        self.assertEqual(r["reponses"], 1)
        self.assertIn(",claire@vexin.example,", osa.call_args.args[2])  # seuls les contacts écrits sont lus
        self.assertEqual(osa.call_args.args[1], str(reponses.FENETRE_MAIL_MAX))
        self.c.refresh_from_db()
        self.assertEqual(self.c.statut, "A répondu")
        self.b.refresh_from_db()
        self.assertIsNotNone(self.b.mail_releve_le)
        with mock.patch.object(mail_mac, "_osascript", return_value="") as osa:
            reponses.relever_tout()
        self.assertLess(int(osa.call_args.args[1]), 70)  # ensuite, seulement depuis la dernière lecture (plus une heure)
        t = statistiques.mesurer(timezone.now() - timedelta(days=7), timezone.now())["total"]
        self.assertEqual((t.envoyes, t.reponses), (1, 1))

    def test_mail_non_autorise_pour_la_releve(self):
        refus = SimpleNamespace(returncode=1, stdout="", stderr="Not authorized to send Apple events to Mail. (-1743)")
        with mock.patch.object(mail_mac, "disponible", return_value=True), mock.patch.object(mail_mac.subprocess, "run", return_value=refus):
            r = reponses.relever_tout()
        self.assertEqual(r["reponses"], 0)
        self.assertIn("Automatisation", BoiteEnvoi.objects.get().derniere_erreur)

    def test_les_envois_de_test_ne_comptent_pas(self):
        t = statistiques.mesurer(timezone.now() - timedelta(days=7), timezone.now())["total"]
        self.assertEqual(t.envoyes, 0)

    def test_renvoyer_un_message(self):
        self.client.post("/prospection/messagerie/", {"action": "renvoyer", "message_id": self.m.pk})
        copie = Message.objects.exclude(pk=self.m.pk).get()
        self.assertEqual((copie.statut, copie.destinataire, copie.corps), ("programme", "claire@vexin.example", "Bonjour."))
        self.m.refresh_from_db()
        self.assertEqual(self.m.statut, "envoye")  # l'envoi de test reste dans l'historique

    def test_renvoyer_tous_les_tests(self):
        p = Parametres.get()
        p.mode_test = True
        p.save()
        self.assertContains(self.client.get("/prospection/messagerie/?onglet=envoyes"), "Désactivez d'abord le mode test")
        self.client.post("/prospection/messagerie/", {"action": "renvoyer_tests"})
        self.assertEqual(Message.objects.count(), 1)
        p.mode_test = False
        p.save()
        Opposition.objects.create(valeur="refus@vexin.example")
        Message.objects.create(compte=self.c, destinataire="refus@vexin.example", objet="x", corps="x", statut="envoye",
                               envoye_le=timezone.now(), redirige_test=True)
        self.client.post("/prospection/messagerie/", {"action": "renvoyer_tests"})
        self.assertEqual(Message.objects.filter(statut="programme").count(), 1)  # l'opposé n'est pas renvoyé
        self.client.post("/prospection/messagerie/", {"action": "renvoyer_tests"})
        self.assertEqual(Message.objects.filter(statut="programme").count(), 1)  # pas de doublon

    def test_bouton_relever(self):
        with mock.patch.object(reponses, "relever_tout", return_value={"reponses": 2, "erreurs": []}):
            r = self.client.post("/prospection/messagerie/", {"action": "releve"}, follow=True)
        self.assertContains(r, "2 réponses relevées")


class SignatureFormulaire(TestCase):
    """Texte et signature saisis dans un formulaire (retours à la ligne \\r\\n) : pas de ligne en double, pas de crochets."""

    def test_crlf(self):
        b = BoiteEnvoi(adresse="m@formast.example", signature="Matthieu Landon\r\nFORMA'ST\r\n06 00 00 00 00")
        bloc = "[Prénom Nom]\r\nFORMA'ST – Formation santé et sécurité au travail\r\n[Téléphone]"
        t = messagerie.finaliser_signature(f"Bien cordialement,\r\n{bloc}\r\n\r\nMention.", b)
        self.assertEqual(t, "Bien cordialement,\nMatthieu Landon\nFORMA'ST\n06 00 00 00 00\n\nMention.\n")

    def test_messagerie_affiche_la_signature_reelle(self):
        u = User.objects.create_user("julie", password="x", is_staff=True)
        self.client.force_login(u)
        BoiteEnvoi.objects.create(nom="M", adresse="m@formast.example", signature="Matthieu Landon")
        Message.objects.create(compte=vexin(), destinataire="c@vexin.example", objet="o", statut="a_valider",
                               corps="Bonjour.\n\n[Prénom Nom]\nFORMA'ST – Formation santé et sécurité au travail\n[Téléphone]")
        r = self.client.get("/prospection/messagerie/")
        self.assertContains(r, "Matthieu Landon")
        self.assertNotContains(r, "[Prénom Nom]</textarea")
        self.assertNotContains(r, "[Téléphone]</textarea")


from .services import recommandations  # noqa: E402

ENTETE_FINESS = ("finess_et;nom_court;nom_long;siret;categorie;categorie_libelle;etat;date_ouverture;code_postal;commune_acheminement;"
                 "departement;adresse_ligne_4;latitude;longitude;telephone;courriel;ej_denomination;ej_code_ape")


class SourceFiness(TestCase):
    def setUp(self):
        import tempfile
        recent = (timezone.localdate() - timedelta(days=60)).isoformat()
        lignes = [ENTETE_FINESS,
                  f"950000001;EHPAD LES TILLEULS;EHPAD LES TILLEULS;77220148900022;500;Etablissement d'hébergement pour personnes âgées dépendantes;A;{recent};95000;CERGY;95;2 RUE DES TILLEULS;49.03;2.06;0130303030;;ASSOCIATION LES TILLEULS;87.10A",
                  "950000002;PHARMACIE;PHARMACIE CENTRALE;;620;Pharmacie d'Officine;A;2001-01-01;95000;CERGY;95;;;;0130000000;;X;47.73Z",
                  "750000003;EHPAD PARIS;EHPAD PARIS;;500;EHPAD;A;2001-01-01;75001;PARIS;75;;;;0140000000;;X;87.10A",
                  "950000004;MAS FERMEE;MAS FERMEE;;255;MAS;F;2001-01-01;95100;ARGENTEUIL;95;;;;0130000001;;X;87.20A",
                  "950000005;FOYER DE VIE LES PINS;FOYER DE VIE LES PINS;;382;Foyer de Vie;A;2001-01-01;95100;ARGENTEUIL;95;;;;;accueil@pins.example;X;87.20A"]
        self.f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8-sig")
        self.f.write("\n".join(lignes))
        self.f.close()
        self.r = RechercheAuto.objects.create(nom="FINESS 95", source="finess", departements="95", palier_min="B")

    def test_cree_les_etablissements_avec_standard_et_signal(self):
        ex = ExecutionRecherche.objects.create(recherche=self.r)
        recherche.chercher_finess(self.r, ex, chemin=self.f.name)
        self.assertEqual((ex.examines, ex.crees, ex.signaux), (2, 2, 1))
        e = Compte.objects.get(nom="Ehpad les Tilleuls")
        self.assertEqual((e.siren, e.segment, e.erp, e.departement, e.statut), ("772201489", "sante", True, "95", "À qualifier"))
        self.assertEqual(e.contacts.get(role="standard").telephone, "01 30 30 30 30")
        self.assertTrue(e.signaux.filter(type="site").exists())
        self.assertTrue(e.activites.filter(texte__contains="géré par Association les Tilleuls").exists())
        self.assertEqual(Compte.objects.get(nom__startswith="Foyer").contacts.get().email, "accueil@pins.example")
        ex2 = ExecutionRecherche.objects.create(recherche=self.r)
        recherche.chercher_finess(self.r, ex2, chemin=self.f.name)  # pas de doublon au passage suivant
        self.assertEqual(ex2.crees, 0)

    def test_categories_choisies_et_opposition(self):
        Opposition.objects.create(valeur="@pins.example")
        self.r.mots_cles = "382"
        ex = ExecutionRecherche.objects.create(recherche=self.r)
        recherche.chercher_finess(self.r, ex, chemin=self.f.name)
        self.assertEqual(ex.crees, 1)
        self.assertEqual(Compte.objects.get().contacts.count(), 0)  # e-mail opposé : pas de contact

    def test_departements_obligatoires(self):
        self.r.departements = ""
        ex = recherche.executer(self.r)
        self.assertIn("départements", ex.erreur)

    def test_fichier_en_cache(self):
        from django.conf import settings
        from pathlib import Path
        chemin = Path(settings.BASE_DIR) / "cache" / "finess-etablissements.csv"
        existait = chemin.exists()
        if not existait:
            chemin.parent.mkdir(exist_ok=True)
            chemin.write_text(ENTETE_FINESS)
        try:
            client = mock.Mock()
            self.assertEqual(recherche.fichier_finess(client), chemin)
            client.stream.assert_not_called()  # moins d'un mois : pas de nouveau téléchargement
        finally:
            if not existait:
                chemin.unlink()


class SourceJumeaux(TestCase):
    def test_cherche_les_activites_et_departements_des_clients(self):
        Compte.objects.create(nom="Ehpad Client", naf="87.10A", departement="95", est_client=True)
        r = RechercheAuto.objects.create(nom="Jumeaux", source="jumeaux", effectif_min=20, palier_min="C")
        res = {"siren": "123456789", "nom_complet": "EHPAD JUMEAU", "activite_principale": "87.10A", "tranche_effectif_salarie": "21",
               "etat_administratif": "A", "nombre_etablissements_ouverts": 1,
               "siege": {"code_postal": "95300", "departement": "95", "libelle_commune": "PONTOISE", "siret": "12345678900011"}}
        with mock.patch.object(recherche, "get_json", return_value={"results": [res], "total_pages": 1}) as gj, mock.patch.object(recherche.time, "sleep"):
            ex = recherche.executer(r)
        params = gj.call_args.kwargs["params"]
        self.assertEqual((params["activite_principale"], params["departement"]), ("87.10A", "95"))
        self.assertEqual(ex.crees, 1)
        self.assertTrue(Compte.objects.get(siren="123456789").activites.filter(texte__contains="Ehpad Client").exists())
        r.refresh_from_db()
        self.assertEqual(r.codes_naf, "")  # la cible suit les clients, rien n'est figé

    def test_sans_client(self):
        r = RechercheAuto.objects.create(nom="Jumeaux", source="jumeaux")
        self.assertIn("Aucun client", recherche.executer(r).erreur)


class DemandesRecommandation(TestCase):
    def test_apres_la_formation_une_seule_fois(self):
        c = vexin()
        aujourd_hui = timezone.localdate()
        HistoriqueFormation.objects.create(compte=c, nom_client=c.nom, prestation="SST", date_session=aujourd_hui - timedelta(days=5))
        HistoriqueFormation.objects.create(compte=c, nom_client=c.nom, prestation="incendie", date_session=aujourd_hui - timedelta(days=4))
        self.assertEqual(recommandations.creer_demandes(aujourd_hui), 1)
        self.assertEqual(recommandations.creer_demandes(aujourd_hui), 0)
        t = Tache.objects.get(origine="Recommandation")
        self.assertIn("avis Google", t.titre)

    def test_trop_tot_ou_trop_tard(self):
        c = vexin()
        aujourd_hui = timezone.localdate()
        HistoriqueFormation.objects.create(compte=c, nom_client=c.nom, prestation="sst", date_session=aujourd_hui - timedelta(days=1))
        HistoriqueFormation.objects.create(compte=c, nom_client=c.nom, prestation="sst", date_session=aujourd_hui - timedelta(days=60))
        self.assertEqual(recommandations.creer_demandes(aujourd_hui), 0)


from django.urls import reverse  # noqa: E402

from .services import modeles_sequences  # noqa: E402


class BibliothequeSequences(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.u = User.objects.create_user("chef", password="x", is_staff=True)
        self.client.force_login(self.u)

    def test_modeles_valides(self):
        for cle, nom, _, mode, etapes in modeles_sequences.MODELES:
            for type_, _, _, objet, corps, intitule in etapes:
                self.assertEqual(modeles_sequences.variables_inconnues(objet, corps), [], f"{cle} : variable inconnue")
                if type_ == "email":
                    self.assertTrue(corps.startswith("{salutation}") and corps.endswith("{signature}"), cle)
                else:
                    self.assertTrue(intitule, cle)

    def test_creer_depuis_un_modele_puis_copie(self):
        r = self.client.post(reverse("prospection:sequences"), {"modele": "petite_enfance"})
        s = Sequence.objects.get(nom="Crèches et petite enfance")
        self.assertRedirects(r, reverse("prospection:sequence", args=[s.pk]))
        self.assertEqual(s.etapes.count(), 4)
        self.client.post(reverse("prospection:sequences"), {"modele": "petite_enfance"})
        self.assertTrue(Sequence.objects.filter(nom="Crèches et petite enfance (2)").exists())
        page = self.client.get(reverse("prospection:sequences"))
        self.assertContains(page, "Partir d'un modèle")
        self.assertContains(page, "déjà créée")

    def test_dupliquer(self):
        s = modeles_sequences.creer_depuis_modele("btp")
        self.client.post(reverse("prospection:sequence", args=[s.pk]), {"action": "dupliquer"})
        copie = Sequence.objects.get(nom="BTP (copie)")
        self.assertEqual([e.corps for e in copie.etapes.all()], [e.corps for e in s.etapes.all()])

    def test_modifier_le_message_et_refuser_une_variable_inconnue(self):
        s = modeles_sequences.creer_depuis_modele("btp")
        e = s.etapes.first()
        url = reverse("prospection:sequence", args=[s.pk])
        self.client.post(url, {"action": "etape", "etape_id": e.pk, "type": "email", "delai_jours": "0", "canal_redaction": "email",
                               "objet": "Bonjour {entreprise}", "corps": "{salutation}\r\n\r\nTexte {societe}\r\n{signature}", "intitule": ""})
        e.refresh_from_db()
        self.assertNotIn("{societe}", e.corps)  # refusé
        self.client.post(url, {"action": "etape", "etape_id": e.pk, "type": "email", "delai_jours": "0", "canal_redaction": "email",
                               "objet": "Sécurité de {entreprise}", "corps": "{salutation}\r\n\r\nNouveau texte.\r\n{signature}", "intitule": ""})
        e.refresh_from_db()
        self.assertEqual(e.corps, "{salutation}\n\nNouveau texte.\n{signature}")
        page = self.client.get(url)
        self.assertContains(page, 'data-var="entreprise"')
        self.assertContains(page, "Nouveau texte.")

    def test_apercu_avec_un_vrai_prospect(self):
        c = vexin()
        k = c.contacts.first() or Contact.objects.create(compte=c, nom="Martin", prenom="Julie", email="julie@vexin.example", role="decideur")
        if not k.email:
            k.email = "julie@vexin.example"
            k.save()
        s = modeles_sequences.creer_depuis_modele("logistique")
        page = self.client.get(reverse("prospection:sequence", args=[s.pk]), {"apercu": c.pk})
        self.assertContains(page, "Aperçu des e-mails")
        self.assertContains(page, c.nom)
        texte = page.content.decode()
        self.assertNotIn("{salutation}", texte.split('id="apercu"')[1])
        self.assertNotIn("[Prénom Nom]", texte.split('id="apercu"')[1])
        self.assertIn("ne plus recevoir", texte.split('id="apercu"')[1])

    def test_generer_avec_ia(self):
        faux = mock.Mock()
        sortie = modeles_sequences.SequenceIA(nom="Écoles privées", description="Écoles sous contrat", etapes=[
            modeles_sequences.EtapeIA(type="email", delai_jours=0, objet="Sécurité de {entreprise}",
                                      corps="{salutation}\n\nTexte avec {directeur}.\n\nBien cordialement,\n{signature}", intitule=""),
            modeles_sequences.EtapeIA(type="appel", delai_jours=3, objet="", corps="", intitule="Appeler la direction"),
            modeles_sequences.EtapeIA(type="email", delai_jours=4, objet="RE: Sécurité", corps="Relance courte.", intitule=""),
        ])
        faux.beta.messages.parse.return_value = mock.Mock(parsed_output=sortie, stop_reason="end_turn", model="m",
                                                          usage=mock.Mock(input_tokens=10, output_tokens=10, cache_creation_input_tokens=0, cache_read_input_tokens=0))
        s = modeles_sequences.generer_ia("écoles privées", client=faux, utilisateur=self.u)
        etapes = list(s.etapes.all())
        self.assertEqual((s.mode_validation, len(etapes)), ("brouillon", 3))
        self.assertIn("[À COMPLÉTER : directeur]", etapes[0].corps)
        self.assertEqual(etapes[2].canal_redaction, "relance")
        self.assertTrue(etapes[2].corps.startswith("{salutation}") and etapes[2].corps.endswith("{signature}"))
        self.assertEqual(modeles_sequences.variables_inconnues(*[e.corps for e in etapes]), [])

    def test_ia_absente(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""}):
            r = self.client.post(reverse("prospection:sequences"), {"action": "ia", "cible": "campings"}, follow=True)
        self.assertContains(r, "pas configurée")


from .services import posts_ia  # noqa: E402


def _reponse_post(texte):
    return mock.Mock(parsed_output=posts_ia.PostIA(texte=texte, a_completer=[]), stop_reason="end_turn", model="m",
                     usage=mock.Mock(input_tokens=10, output_tokens=10, cache_creation_input_tokens=0, cache_read_input_tokens=0))


class PostsIA(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("julie", password="x", first_name="Julie", last_name="Morel")
        self.client.force_login(self.u)
        p = Parametres.get()
        p.linkedin_actif = True
        p.save()

    def test_rediger_cree_un_brouillon_et_trace_le_cout(self):
        from .models import AppelIA
        faux = mock.Mock()
        faux.beta.messages.parse.return_value = _reponse_post("Évacuer une crèche ne s'improvise pas.\n\n[À COMPLÉTER : votre exemple]")
        pub = posts_ia.rediger("Évacuer une crèche", "terrain", client=faux, utilisateur=self.u)
        self.assertEqual((pub.statut, pub.utilisateur), ("brouillon", self.u))
        self.assertTrue(posts_ia.a_completer(pub.texte))
        self.assertEqual(AppelIA.objects.get().usage, "post")
        envoi = faux.beta.messages.parse.call_args.kwargs
        self.assertIn("Retour de terrain", envoi["messages"][0]["content"])
        self.assertIn("N'invente rien", envoi["system"][0]["text"])

    def test_vue_rediger_puis_brouillon_prerempli(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "cle"}), \
             mock.patch.object(posts_ia, "rediger", side_effect=lambda *a, **k: PublicationLinkedIn.objects.create(utilisateur=self.u, texte="Texte IA")):
            r = self.client.post(reverse("prospection:linkedin_rediger"), {"sujet": posts_ia.SUJETS[0], "format": "conseil"})
        pub = PublicationLinkedIn.objects.get()
        self.assertEqual(r.url, reverse("prospection:linkedin") + f"?brouillon={pub.pk}#post")
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "cle"}):
            page = self.client.get(reverse("prospection:linkedin"), {"brouillon": pub.pk})
        self.assertContains(page, "Rédiger un post avec l'IA")
        self.assertContains(page, ">Texte IA</textarea>")

    def test_publication_bloquee_tant_qu_il_reste_a_completer(self):
        pub = PublicationLinkedIn.objects.create(utilisateur=self.u, texte="Début [À COMPLÉTER : exemple]")
        with mock.patch("prospection.services.linkedin.publier") as publier:
            self.client.post(reverse("prospection:linkedin_publier"), {"texte": pub.texte, "pub": pub.pk, "quoi": "publier"})
            self.client.post(reverse("prospection:linkedin_republier", args=[pub.pk]))
            publier.assert_not_called()
            self.client.post(reverse("prospection:linkedin_publier"), {"texte": "Début, avec mon exemple.", "pub": pub.pk, "quoi": "publier"})
            publier.assert_called_once()
        pub.refresh_from_db()
        self.assertEqual(pub.texte, "Début, avec mon exemple.")
        self.assertEqual(PublicationLinkedIn.objects.count(), 1)  # le brouillon est mis à jour, pas dupliqué

    def test_sans_ia(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""}):
            r = self.client.post(reverse("prospection:linkedin_rediger"), {"sujet": "x"}, follow=True)
        self.assertContains(r, "pas configurée")


from .models import Campagne  # noqa: E402
from .services import activites, campagnes  # noqa: E402


class Campagnes(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("chef", password="x", is_staff=True)
        self.client.force_login(self.u)

    def test_activites_en_clair(self):
        self.assertEqual(activites.naf_depuis(["camping", "hotels"]), ["55.30Z", "55.10Z"])
        self.assertIn("G1203", activites.rome_depuis(["camping"]))
        self.assertEqual(activites.reconnaitre(["55.30Z", "46.90Z"]), (["camping"], ["46.90Z"]))
        self.assertEqual(activites.decrire(["55.30Z", "10"]), "Campings, Industrie agroalimentaire")

    @mock.patch("prospection.views_campagnes._lancer_campagne")
    def test_creation_guidee_saison(self, lancer):
        page = self.client.get("/prospection/campagnes/?modele=saison")
        self.assertContains(page, 'value="camping" checked')
        self.assertContains(page, "Repérer aussi" if campagnes.ft_configure() else "clé France Travail")
        r = self.client.post("/prospection/campagnes/", {"modele": "saison", "nom": "Saison 2027", "activite": ["camping", "villages_vacances"],
                                                         "departements": "17, 85", "effectif_min": "3", "sequence": "modele", "recrutements": "1"})
        c = Campagne.objects.get()
        self.assertRedirects(r, f"/prospection/campagnes/{c.pk}/")
        rech = c.recherches.get(source="sirene")
        self.assertEqual((rech.liste_naf(), rech.departements, rech.palier_min, rech.mois_actifs), (["55.30Z", "55.20Z"], "17,85", "C", "1,2,3,4,5"))
        self.assertEqual(c.sequence.nom, "Saison touristique : campings, clubs, loisirs")
        self.assertTrue(lancer.called)
        # Une seconde campagne reprend la même séquence au lieu d'en créer une copie.
        self.client.post("/prospection/campagnes/", {"modele": "saison", "nom": "Saison bis", "activite": ["camping"], "effectif_min": "3", "sequence": "modele"})
        self.assertEqual(Sequence.objects.filter(nom__startswith="Saison touristique").count(), 1)

    def test_sans_activite(self):
        self.client.post("/prospection/campagnes/", {"nom": "Vide", "effectif_min": "3"})
        self.assertFalse(Campagne.objects.exists())

    def test_suivi_et_actions(self):
        c = campagnes.creer("Saison", ["camping"], "17", 3, self.u)
        a = Compte.objects.create(nom="Camping des Pins", naf="55.30Z", code_postal="17200", statut="À qualifier")
        b = Compte.objects.create(nom="Camping de la Plage", naf="55.30Z", code_postal="17100", statut="À qualifier")
        Contact.objects.create(compte=b, nom="Durand", email="accueil@campingplage.fr", telephone="05 46 00 00 00")
        Compte.objects.create(nom="Hôtel du Port", naf="55.10Z", code_postal="17000")  # hors cible
        Compte.objects.create(nom="Camping du Lac", naf="55.30Z", code_postal="40000")  # hors départements
        bl = campagnes.bilan(c)
        self.assertEqual((bl["total"], bl["avec_email"], bl["sans_coordonnees"]), (2, 1, [a.pk]))
        page = self.client.get(f"/prospection/campagnes/{c.pk}/")
        self.assertContains(page, "Camping des Pins")
        self.assertNotContains(page, "Hôtel du Port")
        self.assertContains(page, "Compléter les coordonnées")
        self.client.post("/prospection/planifier-appels/", {"compte": bl["a_qualifier"], "par_jour": 10, "retour": f"/prospection/campagnes/{c.pk}/"})
        self.assertEqual(campagnes.bilan(c)["appels"], 2)

    def test_recherche_par_activites(self):
        self.client.post("/prospection/recherche-automatique/", {"action": "enregistrer", "nom": "Campings", "source": "sirene",
                                                                 "activite": ["camping"], "codes_naf": "46.90Z"})
        r = RechercheAuto.objects.get(nom="Campings")
        self.assertEqual(r.liste_naf(), ["55.30Z", "46.90Z"])
        page = self.client.get(f"/prospection/recherche-automatique/?id={r.pk}")
        self.assertContains(page, 'value="camping" checked')
        self.assertContains(page, "Campings, 46.90Z")


class RechercheParEtablissement(TestCase):
    def test_une_fiche_par_camping_local(self):
        r = RechercheAuto.objects.create(nom="Campings", source="sirene", codes_naf="55.30Z", departements="85", effectif_min=3,
                                         palier_min="C", par_etablissement=True)
        res = {"siren": "123456789", "nom_complet": "GRANDS CAMPINGS (GC)", "activite_principale": "55.30Z", "etat_administratif": "A",
               "tranche_effectif_salarie": "21", "nombre_etablissements_ouverts": 12,
               "siege": {"code_postal": "75008", "libelle_commune": "PARIS"},
               "matching_etablissements": [
                   {"siret": "12345678900011", "code_postal": "85160", "libelle_commune": "SAINT-JEAN-DE-MONTS", "etat_administratif": "A",
                    "activite_principale": "55.30Z", "liste_enseignes": ["CAMPING LES DUNES"], "tranche_effectif_salarie": "03"},
                   {"siret": "12345678900029", "code_postal": "85520", "libelle_commune": "JARD-SUR-MER", "etat_administratif": "A",
                    "activite_principale": "55.30Z", "tranche_effectif_salarie": "NN"},
                   {"siret": "12345678900037", "code_postal": "17200", "libelle_commune": "ROYAN", "etat_administratif": "A", "activite_principale": "55.30Z"},
                   {"siret": "12345678900045", "code_postal": "85100", "libelle_commune": "LES SABLES", "etat_administratif": "F", "activite_principale": "55.30Z"},
               ]}
        with mock.patch.object(recherche, "get_json", return_value={"results": [res], "total_pages": 1}), mock.patch.object(recherche, "PAUSE", 0):
            ex = recherche.executer(r)
        noms = sorted(Compte.objects.values_list("nom", "departement"))
        self.assertEqual(noms, [("Camping les Dunes", "85"), ("Grands Campings – Jard-sur-Mer", "85")])
        self.assertEqual(ex.crees, 2)
        self.assertFalse(Compte.objects.get(siret="12345678900029").effectif_connu)


ENTETE_ATOUT = ("DATE DE CLASSEMENT;TYPOLOGIE ÉTABLISSEMENT;CLASSEMENT;CATÉGORIE;MENTION (villages de vacances);NOM COMMERCIAL;ADRESSE;"
                "CODE POSTAL;COMMUNE;SITE INTERNET;TYPE DE SÉJOUR;CAPACITÉ D'ACCUEIL (PERSONNES);NOMBRE DE CHAMBRES;NOMBRE D'EMPLACEMENTS;"
                "NOMBRE D'UNITES D'HABITATION (résidences de tourisme);NOMBRE DE LOGEMENTS (villages de vacances);classement prorogé\n")


@override_settings(ENRICHIR_EN_ARRIERE_PLAN=False)
class SourceAtoutFrance(TestCase):
    def fichier(self, lignes):
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        f.write(ENTETE_ATOUT + "\n".join(lignes))
        f.close()
        return f.name

    def test_campings_avec_site_et_fusion(self):
        existant = Compte.objects.create(nom="Aunis Club Vendee", code_postal="85360", naf="55.30Z")
        chemin = self.fichier([
            "01/01/2025;CAMPING;4 étoiles;Tourisme;-;CAMPING LES DUNES;Route de la mer;85160;SAINT-JEAN-DE-MONTS;www.camping-lesdunes.fr;-;900;-;250;-;-;non",
            "01/01/2025;CAMPING;3 étoiles;Tourisme;-;CAMPING AUNIS CLUB VENDÉE;Rue du Bois;85360;LA TRANCHE-SUR-MER;https://aunis.fr/;-;400;-;120;-;-;non",
            "01/01/2025;CAMPING;Aire naturelle;-;-;AIRE NATURELLE DU PRE;Lieu-dit;85300;CHALLANS;-;-;30;-;6;-;-;non",
            "01/01/2025;HÔTEL DE TOURISME;3 étoiles;-;-;HÔTEL DE LA PLAGE;Quai;85100;LES SABLES;-;-;60;30;-;-;-;non",
            "01/01/2025;CAMPING;2 étoiles;Tourisme;-;CAMPING DU LAC;Lac;40000;MONT-DE-MARSAN;-;-;200;-;80;-;-;non",
        ])
        r = RechercheAuto.objects.create(nom="Campings", source="atoutfrance", codes_naf="55.30Z", departements="85", palier_min="C", max_par_nuit=50)
        ex = recherche.executer(r) if False else ExecutionRecherche.objects.create(recherche=r)
        recherche.chercher_atout_france(r, ex, chemin=chemin)
        dunes = Compte.objects.get(nom="Camping les Dunes")
        self.assertEqual((dunes.site_web, dunes.ville, dunes.departement, dunes.naf), ("https://www.camping-lesdunes.fr", "Saint-Jean-de-Monts", "85", "55.30Z"))
        self.assertIsNotNone(dunes.enrichir_demande_le)  # coordonnées lues sur le site ensuite
        self.assertTrue(dunes.activites.filter(texte__contains="900 personnes").exists())
        existant.refresh_from_db()
        self.assertEqual(existant.site_web, "https://aunis.fr/")  # complété, pas de doublon
        self.assertFalse(Compte.objects.filter(nom__icontains="aire naturelle").exists())
        self.assertFalse(Compte.objects.filter(nom__icontains="plage").exists())  # hôtel : non demandé
        self.assertEqual((ex.crees, ex.signaux), (1, 1))

    def test_departements_obligatoires(self):
        r = RechercheAuto.objects.create(nom="Campings", source="atoutfrance", codes_naf="55.30Z")
        self.assertIn("départements", recherche.executer(r).erreur)

    def test_campagne_tourisme_ajoute_la_source(self):
        u = User.objects.create_user("chef2", is_staff=True)
        c = campagnes.creer("Saison", ["camping"], "85", 3, u)
        self.assertEqual(sorted(c.recherches.values_list("source", flat=True)), ["atoutfrance", "sirene"])
        c2 = campagnes.creer("Crèches", ["creches"], "95", 3, u)
        self.assertEqual(list(c2.recherches.values_list("source", flat=True)), ["sirene"])

    def test_etat_des_coordonnees(self):
        u = User.objects.create_user("chef3", is_staff=True)
        c = campagnes.creer("Saison", ["camping"], "85", 3, u)
        a = Compte.objects.create(nom="Camping A", naf="55.30Z", code_postal="85000", enrichir_demande_le=timezone.now())
        b = Compte.objects.create(nom="Camping B", naf="55.30Z", code_postal="85000", coordonnees_le=timezone.now())
        d = Compte.objects.create(nom="Camping D", naf="55.30Z", code_postal="85000")
        bl = campagnes.bilan(c)
        self.assertEqual((bl["en_attente"], bl["sans_resultat"], bl["a_chercher"]), ([a.pk], [b.pk], [d.pk]))
        self.client.force_login(u)
        r = self.client.post("/prospection/coordonnees/", {"compte": [a.pk]}, follow=True)
        self.assertContains(r, "déjà en cours de recherche")


class EmailsDeService(TestCase):
    def test_adresses_retenues(self):
        html = """<a href="mailto:reservation@camping-lesdunes.fr">Réserver</a> camping.lesdunes@orange.fr
                  jean.dupont@camping-lesdunes.fr marie.martin@gmail.com lesdunes85@gmail.com contact@agence-web.fr"""
        _, mails = coordonnees.extraire(html, "camping-lesdunes.fr", "Camping les Dunes")
        self.assertEqual(mails, ["reservation@camping-lesdunes.fr", "camping.lesdunes@orange.fr", "lesdunes85@gmail.com"])

    def test_generiques_toujours_gardes(self):
        _, mails = coordonnees.extraire("contact@usine.fr info@usine.fr paul.durand@usine.fr", "usine.fr", "Usine Martin")
        self.assertEqual(mails, ["contact@usine.fr", "info@usine.fr"])


@override_settings(ENRICHIR_EN_ARRIERE_PLAN=False)
class EtatRechercheCoordonnees(TestCase):
    def setUp(self):
        from .services import enrichissement
        self.enr = enrichissement
        self.u = User.objects.create_user("chef", password="x", is_staff=True)
        self.client.force_login(self.u)
        import tempfile
        from pathlib import Path
        p = mock.patch.object(enrichissement, "ETAT", Path(tempfile.mkdtemp()) / "etat.json")  # n'écrit pas dans le vrai cache
        p.start()
        self.addCleanup(p.stop)

    def test_traiter_maintenant_et_etat(self):
        c = Compte.objects.create(nom="Camping des Pins", enrichir_demande_le=timezone.now())
        with mock.patch.object(self.enr, "traiter_une", side_effect=RuntimeError("site injoignable")):
            r = self.client.post("/prospection/coordonnees/", {"maintenant": "1", "retour": "/prospection/"}, follow=True)
        self.assertContains(r, "1 fiche examinée")
        self.assertContains(r, "site injoignable")
        e = self.enr.etat()
        self.assertEqual((e["examines"], e["erreurs"], e["il_y_a_min"]), (1, 1, 0))
        c.refresh_from_db()
        self.assertIsNone(c.enrichir_demande_le)

    def test_aucun_passage_signale(self):
        camp = campagnes.creer("Saison", ["camping"], "85", 3, self.u)
        Compte.objects.create(nom="Camping A", naf="55.30Z", code_postal="85000", enrichir_demande_le=timezone.now())
        page = self.client.get(f"/prospection/campagnes/{camp.pk}/")
        self.assertContains(page, "le traitement automatique ne semble pas tourner")
        self.assertContains(page, "Traiter 5 fiches maintenant")


@override_settings(ENRICHIR_EN_ARRIERE_PLAN=False)
class FileCoordonnees(TestCase):
    def test_une_fiche_traitee_sort_de_la_file(self):
        """Régression : la sauvegarde de la fiche en fin de recherche la remettait dans la file, en tête."""
        from .services import coordonnees, enrichissement
        a = Compte.objects.create(nom="Camping A", siren="111111111", enrichir_demande_le=timezone.now() - timedelta(hours=2))
        b = Compte.objects.create(nom="Camping B", siren="222222222", enrichir_demande_le=timezone.now() - timedelta(hours=1))

        def enrichir(c, utilisateur=None, client=None):
            c.coordonnees_le = timezone.now()
            c.save()
            return []
        with mock.patch.object(coordonnees, "enrichir", side_effect=enrichir):
            b1 = enrichissement.traiter(maximum=1)
            b2 = enrichissement.traiter(maximum=1)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertIsNone(a.enrichir_demande_le)
        self.assertIsNone(b.enrichir_demande_le)  # la deuxième fiche a bien été traitée à son tour
        self.assertEqual((b1["restants"], b2["restants"]), (1, 0))


class ImportExportCRM(TestCase):
    """Export d'un autre logiciel : ligne de titre, colonnes « Contact … », adresse complète, e-mails sans nom."""

    def test_fichier_avec_titre_et_emails_sans_nom(self):
        import csv as _csv, io as _io
        f = _io.StringIO()
        w = _csv.writer(f, delimiter=";")
        w.writerow(["template_import_contacts"] + [""] * 9)
        w.writerow(["Id de la société", "Société", "Rue", "Ville", "Code postal", "Siret", "Contact Civilité", "Contact Prénom", "Contact Nom", "Contact Email"])
        w.writerow(["", "EHPAD LES GENETS", "6 RUE CLEMENCEAU, 28120 ILLIERS-COMBRAY, FRANCE", "", "", "", "", "", "", "accueil@ehpad-genets.fr"])
        w.writerow(["", "RESIDENCE DU PARC", "1 rue X, 91000 EVRY", "", "", "", "", "", "", "f.martin@residence-parc.fr"])
        w.writerow(["", "FOYER DES LILAS", "2 rue Y, 91000 EVRY", "", "", "", "Mme", "Claire", "Durand", "c.durand@lilas.fr"])
        e, lignes = imports.lire_fichier("export.csv", f.getvalue().encode("utf-8"))
        corr = imports.deviner_correspondance(e)
        self.assertEqual(dict((h, c) for h, c in zip(e, corr) if c), {"Société": "nom", "Rue": "adresse", "Ville": "ville", "Code postal": "code_postal",
                                                                       "Siret": "siret", "Contact Prénom": "prenom", "Contact Nom": "contact", "Contact Email": "email"})
        imp = ImportFichier.objects.create(nom_fichier="export.csv", type="prospects", entetes=e, lignes=lignes, correspondance=corr)
        imports.appliquer(imp)
        g = Compte.objects.get(nom="Ehpad Les Genets")
        self.assertEqual((g.adresse, g.code_postal, g.ville), ("6 RUE CLEMENCEAU", "28120", "Illiers-Combray"))
        self.assertEqual(g.contacts.get().role, "standard")
        p = Compte.objects.get(nom="Residence Du Parc").contacts.get()
        self.assertEqual((p.nom, p.email), ("À identifier", "f.martin@residence-parc.fr"))  # le nom n'est pas deviné
        self.assertEqual(Compte.objects.get(nom="Foyer Des Lilas").contacts.get().nom_complet, "Claire Durand")


class CorrespondanceManuelle(TestCase):
    def test_plusieurs_colonnes_et_doublon_complete(self):
        existant = Compte.objects.create(nom="Ehpad Les Tilleuls", code_postal="")
        e = ["Établissement", "Tél fixe", "Tél portable", "Note 1", "Note 2", "Adresse", "Site", "Nom contact", "Mail"]
        lignes = [["EHPAD LES TILLEULS", "", "06 11 22 33 44", "Rappeler en mars", "Budget voté", "3 rue A, 95000 CERGY", "https://tilleuls.fr", "Paul Martin", "p.martin@tilleuls.fr"]]
        corr = ["nom", "telephone", "telephone", "remarques", "remarques", "adresse", "site_web", "contact", "email"]
        imp = ImportFichier.objects.create(nom_fichier="m.csv", type="prospects", entetes=e, lignes=lignes, correspondance=corr)
        self.assertEqual(imports._ligne(imp, lignes[0])["telephone"], "06 11 22 33 44")  # la cellule vide n'efface rien
        imports.appliquer(imp)
        existant.refresh_from_db()
        self.assertEqual((existant.code_postal, existant.ville, existant.site_web, existant.departement), ("95000", "Cergy", "https://tilleuls.fr", "95"))
        k = existant.contacts.get()
        self.assertEqual((k.nom_complet, k.telephone, k.email), ("Paul Martin", "06 11 22 33 44", "p.martin@tilleuls.fr"))
        self.assertTrue(existant.activites.filter(texte__contains="Note 2 : Budget voté").exists())
        self.assertEqual(imports.apercu_colonnes(imp)[1], ("", 0))

    def test_statut_client_oui_non_non_mappe(self):
        self.assertEqual(imports.deviner_correspondance(["Statut Client", "Statut"]), ["", "statut"])


class PlusieursAdressesParCellule(TestCase):
    def test_noms_et_emails_apparies(self):
        o = {"contact": "Claire Martin ; Paul Durand", "email": "c.martin@x.fr ; p.durand@x.fr"}
        self.assertEqual(imports._personnes_de(o), ([("Martin", "Claire", "c.martin@x.fr"), ("Durand", "Paul", "p.durand@x.fr")], []))
        p, reste = imports._personnes_de({"contact": "", "email": "accueil@x.fr / direction@x.fr"})
        self.assertEqual((p, reste), ([], ["accueil@x.fr", "direction@x.fr"]))
        self.assertEqual(imports.deviner_correspondance(["Client", "Contact trouvé dans les mails", "E-mail"]), ["nom", "contact", "email"])

    def test_import_garde_chaque_adresse(self):
        e = ["Client", "Contact(s)", "E-mail"]
        lignes = [["EHPAD LES ROSES", "Claire Martin ; Paul Durand", "c.martin@roses.fr ; p.durand@roses.fr"],
                  ["MAIRIE DE X", "", "accueil@mairie-x.fr ; direction@mairie-x.fr"]]
        imp = ImportFichier.objects.create(nom_fichier="m.csv", type="prospects", entetes=e, lignes=lignes, correspondance=imports.deviner_correspondance(e))
        imports.appliquer(imp)
        self.assertEqual(set(Compte.objects.get(nom="Ehpad Les Roses").contacts.values_list("email", flat=True)), {"c.martin@roses.fr", "p.durand@roses.fr"})
        self.assertEqual(set(Compte.objects.get(nom="Mairie De X").contacts.values_list("email", flat=True)), {"accueil@mairie-x.fr", "direction@mairie-x.fr"})


class FormulationFormateurs(TestCase):
    def test_jamais_tous_sapeurs_pompiers(self):
        """Tous les formateurs ne sont pas sapeurs-pompiers : aucun texte ne doit le laisser entendre."""
        import re as _re
        from .models import ProfilEntreprise
        from .services import modeles_sequences, redaction, posts_ia
        from suivi.services import reconquete
        textes = [redaction.PREUVE, redaction.REGLES_IA, ProfilEntreprise().points_forts, str(posts_ia.__dict__)]
        textes += [c for _, _, _, _, etapes in modeles_sequences.MODELES for _, _, _, _, c, _ in etapes]
        textes += [t for m in reconquete.TEXTES.values() for v in m.values() for t in v]
        for t in textes:
            for m in _re.finditer(r"sapeurs-pompiers", t):
                avant = t[max(0, m.start() - 40):m.start()]
                self.assertTrue("dont des" in avant or "(dont des" in avant or "jamais que tous" in avant, avant)

    def test_correction_des_textes_enregistres(self):
        from .formulations import corriger
        self.assertEqual(corriger("Nos formateurs sont sapeurs-pompiers."),
                         "Nos formateurs sont des professionnels expérimentés de la sécurité et du secourisme, dont des sapeurs-pompiers.")
        self.assertEqual(corriger("Texte retouché à la main."), "Texte retouché à la main.")


class RappelReglementaire(TestCase):
    def test_modeles_et_reconquete(self):
        from .services import modeles_sequences
        from suivi.services import reconquete
        for _, _, _, _, etapes in modeles_sequences.MODELES:
            premier = next(e for e in etapes if e[0] == "email")
            self.assertIn("Code du travail", premier[4])
        for motif in reconquete.TEXTES:
            for ton, _ in reconquete.TONS:
                corps = reconquete.etapes_sequence(motif, ton)[0][3]
                self.assertIn("L4141-2", corps)
                self.assertLess(corps.index("Code du travail"), corps.index("{signature}"))

    def test_place_avant_la_question_et_pas_en_double(self):
        from .formulations import ajouter_rappel
        t = ajouter_rappel("{salutation}\n\nA.\n\nB ?\n\nBien cordialement,\n{signature}")
        self.assertEqual(t.split("\n\n")[2][:12], "Pour mémoire")
        self.assertTrue(t.split("\n\n")[3].startswith("B ?"))
        self.assertEqual(ajouter_rappel(t), t)

    def test_redaction_integree_et_ia(self):
        from .services import redaction
        c = Compte.objects.create(nom="Ehpad Test", ville="Lyon")
        self.assertIn("L4141-2", redaction.generer(c, None, "email", "chaleureux")["texte"])
        self.assertIn("R4227-39", redaction.REGLES_IA)
        self.assertNotIn("{REPERES}", redaction.REGLES_IA)


class RappelEmailCourt(TestCase):
    def test_ne_commence_pas_par_le_rappel(self):
        from suivi.services import reconquete
        for ton, _ in reconquete.TONS:
            corps = reconquete.etapes_sequence("devis", ton)[0][3]
            self.assertFalse(corps.split(chr(10) * 2)[1].startswith(("Pour", "Petit")), ton)


class RappelSequencesExistantes(TestCase):
    def test_sequences_modeles_completees_sans_toucher_aux_autres(self):
        import importlib
        from django.apps import apps as _apps
        from .models import EtapeSequence, Sequence
        mig = importlib.import_module("prospection.migrations.0039_rappel_sequences_modeles")
        a = Sequence.objects.create(nom="Reconquête : ancien client (direct et bref)")
        EtapeSequence.objects.create(sequence=a, ordre=1, type="email", corps="{salutation}\n\nA.\n\nB ?\n\nCordialement,\n{signature}")
        b = Sequence.objects.create(nom="Ma séquence à moi")
        EtapeSequence.objects.create(sequence=b, ordre=1, type="email", corps="{salutation}\n\nA.\n\nB ?")
        mig.appliquer(_apps, None)
        self.assertIn("Pour rappel :", a.etapes.first().corps)
        self.assertNotIn("Code du travail", b.etapes.first().corps)


class AnnulationArreteLaSequence(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from .models import EtapeSequence, Inscription, Message, Sequence
        self.u = User.objects.create_user("m", password="x")
        self.client.force_login(self.u)
        c = Compte.objects.create(nom="Ehpad Annulé", ville="Lyon", statut="À contacter")
        self.k = Contact.objects.create(compte=c, nom="Martin", prenom="Claire", email="c.martin@annule.fr")
        self.s = Sequence.objects.create(nom="Test")
        EtapeSequence.objects.create(sequence=self.s, ordre=1, type="email", objet="A", corps="{salutation}\n\nA ?")
        EtapeSequence.objects.create(sequence=self.s, ordre=2, type="email", delai_jours=3, objet="B", corps="{salutation}\n\nB ?")
        self.ins = Inscription.objects.create(sequence=self.s, contact=self.k, etape_suivante=2)
        self.m = Message.objects.create(compte=c, contact=self.k, inscription=self.ins, destinataire=self.k.email, objet="A", corps="A", statut="a_valider")

    def test_annuler_dans_messagerie(self):
        from .services import sequences
        rep = self.client.post(reverse("prospection:messagerie"), {"action": "annuler", "message_id": self.m.pk}, follow=True)
        self.assertContains(rep, "La séquence est arrêtée pour ce contact")
        self.ins.refresh_from_db()
        self.assertEqual(self.ins.statut, "arretee")
        self.assertTrue(sequences.inscrire(self.s, self.k))  # réinscription possible

    def test_migration_nettoie_les_anciennes(self):
        import importlib
        from django.apps import apps as _apps
        self.m.statut = "annule"
        self.m.save()
        importlib.import_module("prospection.migrations.0040_inscriptions_annulees").appliquer(_apps, None)
        self.ins.refresh_from_db()
        self.assertEqual(self.ins.statut, "arretee")


class AccueilPilotage(TestCase):
    def test_accueil_et_premier_lien_du_menu(self):
        from django.contrib.auth.models import User
        u = User.objects.create_user("steven", password="x")
        r = self.client.post("/connexion/", {"username": "steven", "password": "x"})
        self.assertRedirects(r, reverse("suivi:pilotage"))
        from .menu import MENU
        self.assertEqual(MENU[0][4][0][0], "suivi:pilotage")
        self.client.force_login(u)
        self.assertContains(self.client.get(reverse("suivi:pilotage")), "Pilotage, page d'accueil")


from django.urls import reverse  # noqa: E402

from .models import Activite, Tache  # noqa: E402
from .services import visuels  # noqa: E402


class VisuelsDesEcrans(TestCase):
    """Graphiques des onglets : données justes, états vides sans graphique, pages qui se chargent."""

    def setUp(self):
        self.u = User.objects.create_user("manon", password="x", first_name="Manon")
        self.client.force_login(self.u)
        self.c = Compte.objects.create(nom="Crèche Les Lutins", statut="À contacter")
        Compte.objects.create(nom="Hôtel du Port", statut="Nouveau", palier="A")

    def test_segments_et_barlist(self):
        from suivi.services import graphiques
        g = graphiques.segments([{"txt": "a", "v": 3, "teinte": "s1"}, {"txt": "b", "v": 1, "teinte": "s2"}, {"txt": "c", "v": 0, "teinte": "s3"}])
        self.assertEqual([round(p["pct"]) for p in g["parts"]], [75, 25, 0])
        self.assertTrue(graphiques.segments([{"txt": "a", "v": 0, "teinte": "s1"}])["vide"])
        b = graphiques.barlist([{"txt": "x", "v": 4}, {"txt": "y", "v": 2}])
        self.assertEqual([l["pct"] for l in b["lignes"]], [100.0, 50.0])

    def test_journee_et_prospects(self):
        Activite.objects.create(compte=self.c, type="appel", texte="Appel : pas de réponse", utilisateur=self.u)
        v = visuels.journee(self.u, 3, 8)
        self.assertEqual(v["appels"]["total"], 1)
        self.assertEqual((v["reste"], v["centre"], v["atteint"]), (5, "3", False))
        p = visuels.prospects(list(Compte.objects.all()))
        self.assertEqual({x["txt"]: x["v"] for x in p["statuts"]["parts"]}, {"Nouveau": 1, "À contacter": 1})
        rep = self.client.get(reverse("prospection:journee"))
        self.assertContains(rep, "Vos appels notés, 10 derniers jours ouvrés")
        self.assertContains(self.client.get(reverse("prospection:prospects")), "Où en sont ces 2 prospects")

    def test_taches_par_echeance(self):
        j = timezone.localdate()
        for e in (j - timedelta(days=2), j, j + timedelta(days=3), j + timedelta(days=30)):
            Tache.objects.create(compte=self.c, titre="Rappeler", echeance=e)
        v = visuels.taches(Tache.objects.all(), j)
        self.assertEqual([p["v"] for p in v["seaux"]["parts"]], [1, 1, 1, 1])
        self.assertContains(self.client.get(reverse("prospection:taches")), "4 tâches à faire")

    def test_historique_et_statistiques(self):
        j = timezone.localdate()
        HistoriqueFormation.objects.create(compte=self.c, nom_client="Crèche Les Lutins", prestation="MAC SST", date_session=j - timedelta(days=600), nb_stagiaires=7)
        v = visuels.historique(list(HistoriqueFormation.objects.all()), j)
        self.assertEqual(v["stagiaires"], 7)
        self.assertContains(self.client.get(reverse("prospection:historique")), "Stagiaires à recycler, 12 prochains mois")
        Message.objects.create(compte=self.c, sens="sortant", objet="SST", statut="envoye", envoye_le=timezone.now())
        s = visuels.statistiques(j)
        self.assertEqual(s["envoyes"]["total"], 1)
        self.assertContains(self.client.get(reverse("prospection:statistiques")), "E-mails et réponses, 12 semaines")

    def test_ecrans_vides(self):
        Compte.objects.all().delete()
        self.assertNotContains(self.client.get(reverse("prospection:prospects")), "Où en sont ces")
        self.assertNotContains(self.client.get(reverse("prospection:taches")), "à faire</h2>")
        self.assertContains(self.client.get(reverse("prospection:statistiques")), "Aucun e-mail envoyé ni reçu sur 12 semaines")


class VisuelsSequencesCampagnes(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("steeven", password="x", first_name="Steeven", is_staff=True)
        self.client.force_login(self.u)

    def test_sequences(self):
        s = Sequence.objects.create(nom="Crèches", mode_validation="premier")
        e = EtapeSequence.objects.create(sequence=s, ordre=1, type="email", objet="Évacuation")
        c = Compte.objects.create(nom="Crèche Les Lutins")
        ct = Contact.objects.create(compte=c, email="contact@creche-lutins.example")
        i = Inscription.objects.create(sequence=s, contact=ct)
        Message.objects.create(compte=c, contact=ct, inscription=i, etape=e, sens="sortant", objet="Évacuation", statut="envoye", envoye_le=timezone.now())
        rep = self.client.get(reverse("prospection:sequences"))
        self.assertContains(rep, "Contacts en cours par séquence")
        self.assertEqual(rep.context["viz"]["en_cours"]["lignes"][0]["v"], 1)
        rep = self.client.get(reverse("prospection:sequence", args=[s.pk]))
        self.assertContains(rep, "Où en sont les inscrits")
        self.assertEqual(rep.context["viz"]["etapes"]["lignes"][0]["v"], 1)

    def test_sequences_vides(self):
        self.assertNotContains(self.client.get(reverse("prospection:sequences")), "Contacts en cours par séquence")

    def test_campagne(self):
        b = {"total": 10, "sans_coordonnees": [1, 2], "appels": 3, "en_sequence": 2, "contact": 2, "rdv": 1, "clients": 0}
        v = visuels.campagne(b)
        self.assertEqual([l["v"] for l in v["entonnoir"]["lignes"]], [10, 8, 5, 2, 1, 0])
        self.assertEqual(self.client.get(reverse("prospection:campagnes")).status_code, 200)
