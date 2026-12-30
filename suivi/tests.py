from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from prospection.models import Activite, Compte, Tache
from prospection.services import qualification
from prospection.services import journee

from .models import Affaire
from . import views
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


# ---- Lot 2 : chiffres, impayés, trésorerie ----

from decimal import Decimal  # noqa: E402
from io import StringIO  # noqa: E402

from django.core import mail  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.core.management import call_command  # noqa: E402

from . import regles  # noqa: E402
from .models import Budget, ChargeFixe, Facture, ImportFactures, ReglagesSuivi, Relance, Solde  # noqa: E402
from .services import chiffres, factures, impayes, pilotage, tresorerie  # noqa: E402


def _facture(numero, jour, ht, reste=None, echeance=None, client="Résidence Les Charmilles", compte=None, **kw):
    ttc = Decimal(ht) * Decimal("1.2")
    return Facture.objects.create(numero=numero, client_nom=client, compte=compte, date=jour, echeance=echeance or jour + timedelta(days=30),
                                  montant_ht=Decimal(ht), montant_ttc=ttc, reste_du=ttc if reste is None else Decimal(reste), **kw)


class ImportFacturesTests(Base):
    def _csv(self):
        j = timezone.localdate()
        d, e = (j - timedelta(days=70)).strftime("%d/%m/%Y"), (j - timedelta(days=40)).strftime("%d/%m/%Y")
        return ("Numéro de facture;Client;Date de facture;Date d'échéance;Libellé;Montant HT;Montant TTC;Reste à payer;Statut\n"
                f"F-001;Résidence Les Charmilles;{d};{e};Recyclage MAC SST;1 000,00;1 200,00;1 200,00;En retard\n"
                f"F-002;Mairie de Saint-Clément;{d};{e};Exercice d'évacuation;500,00;600,00;0,00;Payée\n"
                f"F-003;Garage Dupont;{d};;Gestes et postures;300,00;360,00;;À venir\n"
                ";Total;;;;1 800,00;2 160,00;;\n").encode("cp1252")

    def test_colonnes_reconnues(self):
        corr = factures.deviner(["Numéro de facture", "Client", "Date de facture", "Date d'échéance", "Libellé", "Montant HT", "Montant TTC", "Reste à payer", "Statut"])
        self.assertEqual(corr, ["numero", "client", "date", "echeance", "libelle", "ht", "ttc", "reste", "statut"])
        self.assertEqual(factures.manquants(corr), [])

    def test_montants_lus(self):
        self.assertEqual(affaires.montant("1.250,50"), Decimal("1250.50"))
        self.assertEqual(affaires.montant("1,250.50"), Decimal("1250.50"))
        self.assertEqual(affaires.montant("(120,00)"), Decimal("-120.00"))
        self.assertEqual(affaires.montant("1\u202f200,00 €"), Decimal("1200.00"))

    def test_import_puis_reimport_sans_doublon(self):
        r = self.client.post("/suivi/importer/", {"fichier": SimpleUploadedFile("factures.csv", self._csv())})
        imp = ImportFactures.objects.get()
        self.assertRedirects(r, f"/suivi/importer/{imp.pk}/")
        self.assertContains(self.client.get(r.url), "colonnes reconnues")
        self.client.post(r.url, {"quoi": "appliquer"})
        f1, f2, f3 = (Facture.objects.get(numero=n) for n in ("F-001", "F-002", "F-003"))
        self.assertEqual((f1.compte, f1.activite, f1.statut, f1.reste_du), (self.c, "mac", "emise", Decimal("1200.00")))
        self.assertEqual((f2.statut, f2.public, f2.activite), ("payee", True, "incendie"))
        self.assertEqual(f3.echeance, f3.date + timedelta(days=30))  # pas d'échéance : 30 jours
        self.assertEqual(f3.reste_du, Decimal("360.00"))
        self.c.refresh_from_db()
        self.assertTrue(self.c.est_client)
        imp.refresh_from_db()
        self.assertEqual((imp.creees, imp.rejets, imp.rattachees), (3, 1, 1))
        # Réimport : rien de créé, le paiement est mis à jour.
        st = factures.appliquer(ImportFactures.objects.create(nom="f.csv", contenu=self._csv().replace(b"1 200,00;En retard", b"0,00;Pay\xe9e"),
                                                              correspondance=imp.correspondance))
        self.assertEqual((st["creees"], st["mises_a_jour"]), (0, 3))
        self.assertEqual(Facture.objects.get(numero="F-001").statut, "payee")

    def test_fichier_illisible(self):
        r = self.client.post("/suivi/importer/", {"fichier": SimpleUploadedFile("vide.csv", b"")}, follow=True)
        self.assertContains(r, "Fichier illisible")


class ImpayesTests(Base):
    def test_paliers_et_relance_faite(self):
        j = timezone.localdate()
        f = _facture("F-10", j - timedelta(days=70), "1000", echeance=j - timedelta(days=40), compte=self.c)
        self.assertEqual([impayes.niveau_du(n) for n in (3, 7, 15, 29, 30, 89, 90)], [0, 1, 2, 2, 3, 3, 4])
        x = impayes.liste(j)[0]
        self.assertEqual((x.retard, x.a_faire), (40, 3))
        r = self.client.post(f"/suivi/facture/{f.pk}/", {"niveau": "3", "note": "Lettre partie ce matin"})
        self.assertRedirects(r, "/suivi/impayes/", fetch_redirect_response=False)
        self.assertIsNone(impayes.liste(j)[0].a_faire)
        self.assertEqual(Relance.objects.get().par, self.m)
        self.assertTrue(Activite.objects.filter(compte=self.c, texte__contains="facture F-10 (1\u202f200 €) : mise en demeure").exists())
        self.assertEqual(impayes.liste(j + timedelta(days=50))[0].a_faire, 4)

    def test_a_decider_regroupe_les_relances(self):
        j = timezone.localdate()
        for n in range(3):
            _facture(f"F-6{n}", j - timedelta(days=150), "1000", echeance=j - timedelta(days=100))
        _facture("F-69", j - timedelta(days=40), "500", echeance=j - timedelta(days=20))
        titres = [d.titre for d in pilotage.a_decider(j)]
        self.assertIn("Recouvrement : 3 factures, 3\u202f600 €", titres)
        self.assertIn("Appel de relance : Résidence Les Charmilles", titres)

    def test_relances_par_pennylane(self):
        j = timezone.localdate()
        f = _facture("F-70", j - timedelta(days=40), "500", echeance=j - timedelta(days=10))
        self.assertIsNone(impayes.liste(j)[0].a_faire)  # J+7 : Pennylane s'en charge
        Facture.objects.filter(pk=f.pk).update(echeance=j - timedelta(days=16))
        self.assertEqual(impayes.liste(j)[0].libelle_a_faire, "Appel de relance")
        r = self.client.get(f"/suivi/facture/{f.pk}/")
        self.assertContains(r, "Pennylane a déjà envoyé les relances par courriel")
        self.client.post("/suivi/reglages/", {"quoi": "relances"})  # case décochée
        self.assertFalse(ReglagesSuivi.actuels().relances_pennylane)
        self.assertEqual(impayes.liste(j)[0].libelle_a_faire, "Relance ferme et appel")

    def test_textes_prive_et_public(self):
        j = timezone.localdate()
        prive = _facture("F-11", j - timedelta(days=60), "1000", echeance=j - timedelta(days=31))
        public = _facture("F-12", j - timedelta(days=60), "1000", echeance=j - timedelta(days=31), client="Centre hospitalier de Troyes", public=True)
        _, t1 = impayes.brouillon(prive, 3, self.m)
        _, t2 = impayes.brouillon(public, 3, self.m)
        self.assertIn("L441-10", t1)
        self.assertIn("40 €", t1)
        self.assertIn("L2192-13", t2)
        self.assertIn("1 200 €", t1.replace("\u202f", " "))
        self.assertIn("Matthieu", t1)
        self.assertEqual(regles.delai_paiement("Centre hospitalier de Troyes"), 50)
        self.assertEqual(regles.delai_paiement("Transports Morel"), 30)

    def test_ecrans(self):
        ReglagesSuivi.objects.create(pk=1, relances_pennylane=False)
        j = timezone.localdate()
        f = _facture("F-13", j - timedelta(days=30), "500", echeance=j - timedelta(days=10), compte=self.c)
        self.assertContains(self.client.get("/suivi/impayes/"), "Préparer : relance courtoise")
        r = self.client.get(f"/suivi/facture/{f.pk}/")
        self.assertContains(r, "rappel d&#x27;échéance")
        self.assertContains(self.client.get(f"/suivi/facture/{f.pk}/?niveau=4"), "injonction de payer")


class TresorerieEtChiffres(Base):
    def test_tresorerie_huit_semaines(self):
        j = date(2026, 12, 17)  # date fixe : deux échéances de salaires dans les huit semaines
        self.assertIsNone(tresorerie.semaines(j))
        Solde.objects.create(montant=Decimal("10000"), au=j)
        _facture("F-20", j - timedelta(days=20), "2500", echeance=j + timedelta(days=10))       # 3 000 TTC attendus
        _facture("F-21", j - timedelta(days=90), "1000", echeance=j - timedelta(days=60))       # en retard : pas compté
        ChargeFixe.objects.create(libelle="Salaires", montant=Decimal("9000"), jour=28)
        t = tresorerie.semaines(j)
        self.assertEqual(len(t["lignes"]), 8)
        self.assertEqual(sum(x["entrees"] for x in t["lignes"]), Decimal("3000.00"))
        self.assertEqual(t["en_retard_exclu"], Decimal("1200.00"))
        self.assertIn(sum(x["sorties"] for x in t["lignes"]), (Decimal("18000"), Decimal("9000"), Decimal("27000")))
        self.assertTrue(t["premier_negatif"])
        self.assertIn("Trésorerie négative", " ".join(d.titre for d in pilotage.a_decider(j, t)))

    def test_mois_cumul_budget_n1_activite(self):
        jour = date(2026, 12, 17)
        for n, (d, ht, lib) in enumerate([(date(2026, 3, 5), "1000", "SST"), (date(2026, 3, 20), "500", "MAC SST"),
                                          (date(2026, 2, 3), "800", "Incendie"), (date(2025, 3, 10), "1200", "SST")]):
            _facture(f"F-3{n}", d, ht, activite=regles.activite_de(lib))
        Budget.objects.create(annee=2026, mois=3, activite="", montant=Decimal("2000"))
        t = chiffres.tableau(2026, 3, "mois", "budget", "", jour)
        self.assertEqual((t["valeur"], t["ref"], t["ecart"]), (Decimal("1500"), Decimal("2000"), -25))
        self.assertEqual(chiffres.tableau(2026, 3, "mois", "n1", "", jour)["ecart"], 25)
        self.assertEqual(chiffres.tableau(2026, 3, "cumul", "m1", "", jour)["valeur"], Decimal("2300"))
        self.assertEqual(chiffres.tableau(2026, 3, "mois", "n1", "sst", jour)["valeur"], Decimal("1000"))
        # Budget détaillé par activité, sans ligne « total » : le total est la somme.
        Budget.objects.create(annee=2026, mois=4, activite="sst", montant=Decimal("700"))
        Budget.objects.create(annee=2026, mois=4, activite="mac", montant=Decimal("300"))
        self.assertEqual(chiffres.budget_par_mois(2026)[3], Decimal("1000"))

    def test_signe_a_facturer_et_prevision(self):
        a = self.affaire(montant=Decimal("5000"))
        affaires.changer_etape(a, "gagnee", self.m)
        _facture("F-40", timezone.localdate(), "2000", compte=self.c)
        self.assertEqual(chiffres.signe_a_facturer(), Decimal("3000"))
        p = chiffres.prevision(timezone.localdate().year)
        self.assertEqual(p["sur"], Decimal("5000"))

    def test_ecrans_et_reglages(self):
        j = timezone.localdate()
        for url in ("/suivi/pilotage/", "/suivi/chiffres/", "/suivi/chiffres/?periode=cumul&comparer=n1&activite=sst", "/suivi/reglages/", "/suivi/importer/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get("/suivi/pilotage/"), "Chiffres à mettre à jour")
        self.client.post("/suivi/reglages/", {"quoi": "solde", "montant": "24 500", "au": j.isoformat()})
        self.client.post("/suivi/reglages/", {"quoi": "charge", "libelle": "Loyer", "montant": "1 800", "jour": "5"})
        self.client.post("/suivi/reglages/", {"quoi": "budget", "annee": j.year, "b_total_1": "30 000", "b_sst_2": "4000"})
        self.assertEqual(Solde.objects.get().montant, Decimal("24500"))
        self.assertEqual(ChargeFixe.objects.get().montant, Decimal("1800"))
        self.assertEqual(Budget.objects.filter(annee=j.year).count(), 2)
        _facture("F-50", date(j.year - 1, 1, 10), "10000")
        self.client.post("/suivi/reglages/", {"quoi": "proposer", "annee": j.year, "taux": "10"})
        self.assertEqual(Budget.objects.get(annee=j.year, mois=1, activite="").montant, Decimal("11000"))
        self.assertContains(self.client.get("/suivi/pilotage/"), "Trésorerie, 8 semaines")

    def test_resume_du_lundi(self):
        self.m.email = "m@example.org"
        self.m.save()
        call_command("suivi_resume_lundi", "--forcer", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("À décider ou à faire", mail.outbox[0].body)


class AidesVente(Base):
    def test_guide_tous_les_onglets(self):
        from . import vente
        for k, _ in views.ONGLETS_GUIDE:
            r = self.client.get(reverse("suivi:guide") + f"?onglet={k}")
            self.assertEqual(r.status_code, 200, k)
        r = self.client.get(reverse("suivi:guide") + "?onglet=negocier")
        self.assertContains(r, "Ne coupez jamais la poire en deux")
        for titre, *_ in vente.NEGOCIATION:
            self.assertContains(r, titre.replace("'", "&#x27;"))
        self.assertContains(self.client.get(reverse("suivi:guide") + "?onglet=nimporte"), "On a déjà un organisme.")
        # La preuve d'un argument ne s'invente pas.
        self.assertContains(self.client.get(reverse("suivi:guide") + "?onglet=argumenter"), "[À COMPLÉTER")

    def test_decouverte_bebedc(self):
        a = self.affaire()
        r = self.client.get(reverse("suivi:affaire", args=[a.pk]))
        self.assertContains(r, "0 rubriques sur 6")
        self.assertContains(r, "Remplir pendant le rendez-vous")
        self.client.post(reverse("suivi:affaire_action", args=[a.pk]),
                         {"quoi": "decouverte", "besoin": "12 SST à recycler", "echeance": " avant l'audit de mars ", "inconnu": "x"})
        a.refresh_from_db()
        self.assertEqual(a.decouverte, {"besoin": "12 SST à recycler", "echeance": "avant l'audit de mars"})
        r = self.client.get(reverse("suivi:affaire", args=[a.pk]))
        self.assertContains(r, "2 rubriques sur 6")
        self.assertContains(r, "12 SST à recycler")
        self.assertContains(r, "Ouvrir le guide")

    def test_objection_entendue_et_classement(self):
        from .models import ObjectionEntendue
        url = reverse("suivi:objection")
        for cle in ["budget", "budget", "prestataire"]:
            self.client.post(url, {"cle": cle, "compte": self.c.pk, "retour": "https://ailleurs.example/"})
        r = self.client.post(url, {"cle": "inventee"})
        self.assertEqual(ObjectionEntendue.objects.count(), 3)
        self.assertEqual(r.url, reverse("suivi:guide") + "?onglet=objections")
        r = self.client.get(reverse("suivi:guide"))
        sem = r.context["semaine"]
        self.assertEqual([(o["cle"], o["n"]) for o in sem], [("budget", 2), ("prestataire", 1)])

    def test_ma_journee_montre_les_objections(self):
        r = self.client.get(reverse("prospection:journee"))
        self.assertContains(r, "Une objection ?")
        self.assertContains(r, "Noter que je l'ai entendue")

    def test_creneau_routine(self):
        from . import vente
        self.assertEqual(vente.creneau_routine("09:15"), 1)
        self.assertIsNone(vente.creneau_routine("07:00"))
        self.assertEqual(vente.aide_etape("nego"), "negocier")

    def test_pas_de_collision_de_classes(self):
        """La pastille d'initiales (.qui) et le graphique mensuel ne doivent plus déformer la feuille d'appels."""
        from pathlib import Path
        css = (Path(__file__).resolve().parent.parent / "prospection/static/prospection/app.css").read_text()
        self.assertNotIn(".histo{display:grid", css)
        # Les widgets portent seulement « widget » : un nom de widget (w-kpis) ne doit pas reprendre une classe interne.
        tdb = (Path(__file__).resolve().parent / "templates/suivi/chiffres.html").read_text()
        self.assertNotIn('class="widget w-{{', tdb)
        tpl = (Path(__file__).resolve().parent.parent / "prospection/templates/prospection/journee.html").read_text()
        self.assertNotIn('class="qui"', tpl)


# ---- Tableau de bord des chiffres (widgets personnalisables) ----
import json  # noqa: E402

from .models import TableauBord  # noqa: E402
from .services import graphiques, tableau_bord  # noqa: E402


class GraphiquesTests(TestCase):
    def test_graduations_rondes_avec_zero(self):
        g = graphiques.graduations(0, 13_400)
        self.assertEqual(g[0], 0)
        self.assertGreaterEqual(g[-1], 13_400)
        pas = {b - a for a, b in zip(g, g[1:])}
        self.assertEqual(len(pas), 1)
        self.assertIn(pas.pop(), (1000, 2000, 2500, 5000, 10000))

    def test_graduations_negatives_et_vides(self):
        g = graphiques.graduations(-3000, 8000)
        self.assertIn(0, g)
        self.assertLessEqual(g[0], -3000)
        self.assertTrue(graphiques.graduations(0, 0))

    def test_serie_temporelle(self):
        s = graphiques.serie_temporelle(["a", "b", "c"], [
            {"cle": "r", "nom": "2026", "forme": "barre", "valeurs": [Decimal(10), Decimal(20), None]},
            {"cle": "bu", "nom": "Budget", "forme": "pointille", "valeurs": [15, 15, 15]},
            {"cle": "n1", "nom": "2025", "forme": "ligne", "valeurs": [5, 8, 9]},
        ], courant=1)
        self.assertEqual(s["courant"], 1)
        self.assertEqual(len(s["barres"]), 2)  # la valeur manquante n'est pas dessinée
        self.assertTrue(s["barres"][1]["partiel"])
        # Légende dans l'ordre de lecture : an dernier, cette année, budget.
        self.assertEqual([x["cle"] for x in s["legende"]], ["n1", "r", "bu"])
        self.assertEqual(len(s["colonnes"]), 3)
        self.assertEqual(len(s["table"]["lignes"]), 3)

    def test_anneau(self):
        a = graphiques.anneau([{"cle": "x", "v": 30}, {"cle": "y", "v": 10}])
        self.assertEqual(a["total"], 40)
        self.assertAlmostEqual(float(a["arcs"][0]["part"]), 75, places=1)


class TableauBordTests(Base):
    def test_disposition_par_defaut(self):
        d = tableau_bord.disposition(self.m)
        self.assertEqual([w["id"] for w in d], tableau_bord.ORDRE_DEFAUT)
        self.assertTrue(all(w["visible"] for w in d))

    def test_enregistrer_nettoie_et_complete(self):
        d = tableau_bord.enregistrer(self.m, [
            {"id": "cumul", "taille": 2, "options": {"forme": "ligne"}},
            {"id": "inconnu"}, {"id": "cumul"},  # inconnu et doublon ignorés
            {"id": "mensuel", "visible": False, "options": {"forme": "camembert", "n1": "non"}},
        ])
        self.assertEqual([w["id"] for w in d][:2], ["cumul", "mensuel"])
        self.assertEqual(sorted(w["id"] for w in d), sorted(tableau_bord.ORDRE_DEFAUT))  # les autres sont ajoutés à la fin
        cumul, mensuel = d[0], d[1]
        self.assertEqual((cumul["taille"], cumul["options"]["forme"]), (2, "ligne"))
        self.assertFalse(mensuel["visible"])
        self.assertEqual(mensuel["options"]["forme"], "barre")  # valeur inconnue : défaut
        self.assertEqual(mensuel["options"]["n1"], "non")
        # Chacun a sa disposition.
        self.assertEqual(tableau_bord.disposition(self.s)[0]["id"], "kpis")

    def test_point_d_entree_json(self):
        url = reverse("suivi:chiffres_disposition")
        r = self.client.post(url, json.dumps({"widgets": [{"id": "tresorerie"}]}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["widgets"][0]["id"], "tresorerie")
        self.assertEqual(self.client.post(url, "pas du json", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)
        r = self.client.post(url, json.dumps({"retablir": True}), content_type="application/json")
        self.assertEqual(r.json()["widgets"][0]["id"], "kpis")
        self.assertFalse(TableauBord.objects.filter(utilisateur=self.m).exists())

    def test_ecran_vide(self):
        r = self.client.get(reverse("suivi:chiffres"))
        self.assertEqual(r.status_code, 200)
        for w in tableau_bord.ORDRE_DEFAUT:
            self.assertContains(r, f'data-id="{w}"')
        self.assertContains(r, "Saisissez le solde du compte")
        self.assertContains(r, "Personnaliser")

    def test_ecran_avec_donnees_et_toutes_les_options(self):
        an = timezone.localdate().year
        for i, (act, m) in enumerate([("sst", 1), ("mac", 2), ("incendie", 3)]):
            d = date(an, m, 10)
            Facture.objects.create(numero=f"T{i}", client_nom="C", activite=act, date=d, echeance=d, montant_ht=1000 * (i + 1), montant_ttc=1200 * (i + 1))
            Facture.objects.create(numero=f"P{i}", client_nom="C", activite=act, date=d.replace(year=an - 1), echeance=d, montant_ht=800, montant_ttc=960)
        Budget.objects.create(annee=an, mois=1, montant=2000)
        Solde.objects.create(montant=5000)
        ChargeFixe.objects.create(libelle="Loyer", montant=900, jour=5)
        combinaisons = [
            {"mensuel": {"forme": f, "n1": n, "budget": b}} for f in ("barre", "ligne", "aire") for n in ("oui", "non") for b in ("oui", "non")
        ] + [{"cumul": {"forme": f}} for f in ("aire", "ligne")] + [{"activites": {"forme": f}} for f in ("anneau", "barres", "tableau")] \
          + [{"tresorerie": {"forme": f}} for f in ("solde", "flux")]
        for c in combinaisons:
            tableau_bord.enregistrer(self.m, [{"id": k, "options": o} for k, o in c.items()])
            r = self.client.get(reverse("suivi:chiffres"))
            self.assertEqual(r.status_code, 200, c)
            self.assertNotContains(r, "Saisissez le solde du compte")
        self.assertContains(r, "Voir les chiffres")
        self.assertContains(r, "SST")

    def test_widget_masque_propose_a_l_ajout(self):
        tableau_bord.enregistrer(self.m, [{"id": "pipeline", "visible": False}])
        r = self.client.get(reverse("suivi:chiffres"))
        self.assertNotContains(r, 'data-id="pipeline"')
        self.assertContains(r, 'data-ajouter="pipeline"')


class ComposantsTremorTests(Base):
    """Tendance, jauge à repère, frise des mois et meilleurs clients."""

    def test_tendance(self):
        self.assertIsNone(graphiques.tendance([5]))
        t = graphiques.tendance([0, 10, None, 20])
        self.assertTrue(t["d"].startswith("M0.00 30.00"))
        self.assertTrue(t["aire"].endswith("Z"))

    def test_objectif_rythme_au_prorata(self):
        an = 2026
        for m in range(1, 13):
            Budget.objects.create(annee=an, mois=m, montant=1000)
        Facture.objects.create(numero="O1", client_nom="C", date=date(an, 3, 1), echeance=date(an, 3, 31), montant_ht=1200, montant_ttc=1440)
        jour = date(an, 3, 16)  # mi-mars : 2 mois pleins + la moitié de mars
        t = chiffres.tableau(an, 3, jour=jour)
        o = tableau_bord._objectif(t, jour)
        self.assertAlmostEqual(o["rythme"], 2516.13 / 12000 * 100, places=1)
        self.assertFalse(o["avance"])
        self.assertEqual(o["pct"], 10)
        frise = tableau_bord._frise(t["barres"], jour)
        self.assertEqual([m["etat"] for m in frise[:4]], ["sous", "sous", "ok", "futur"])
        self.assertIsNone(tableau_bord._objectif(chiffres.tableau(an + 1, 1, jour=jour), jour))

    def test_frise_mois_en_cours_et_proche(self):
        b = [{"court": "a", "r": Decimal(950), "bu": Decimal(1000), "futur": False, "partiel": False},
             {"court": "b", "r": Decimal(100), "bu": Decimal(1000), "futur": False, "partiel": True},
             {"court": "c", "r": Decimal(0), "bu": Decimal(0), "futur": False, "partiel": False}]
        self.assertEqual([m["etat"] for m in tableau_bord._frise(b, date(2026, 2, 3))], ["proche", "encours", "sans"])

    def test_meilleurs_clients_regroupes(self):
        c = Compte.objects.create(nom="Clinique A")
        an = timezone.localdate().year
        d = date(an, 1, 5)
        for i, (nom, compte, ht) in enumerate([("Clinique A", c, 500), ("CLINIQUE A SAS", c, 700), ("Mairie B", None, 900), ("mairie b ", None, 100), ("Garage C", None, 50)]):
            Facture.objects.create(numero=f"M{i}", client_nom=nom, compte=compte, date=d, echeance=d, montant_ht=ht, montant_ttc=ht)
        Facture.objects.create(numero="MX", client_nom="Annulé", date=d, echeance=d, montant_ht=9999, montant_ttc=9999, statut="annulee")
        g = tableau_bord._clients(an, "", 2)
        self.assertEqual(g["nb_clients"], 3)
        self.assertEqual([(x["txt"], x["v"]) for x in g["lignes"]], [("Clinique A", 1200), ("Mairie B", 1000)])
        self.assertEqual(g["lignes"][0]["pct"], 100.0)
        self.assertEqual(g["part_top"], 98)
        r = self.client.get(reverse("suivi:chiffres"))
        self.assertContains(r, "Meilleurs clients")
        self.assertContains(r, reverse("prospection:compte", args=[c.pk]))
        self.assertContains(r, "Saisir le budget")  # objectif sans budget


from .services import demandes as demandes_service  # noqa: E402


class DemandesEntrantes(Base):
    def test_demande_entrante_rappel_le_jour_meme(self):
        r = self.client.post("/suivi/signaler/", {"etablissement": "Crèche Les Petits Pas", "ville": "Pontoise", "origine": "site",
                                                  "demande": "Formation évacuation pour 12 personnes", "contact": "Mme Leroy, 01 30 00 00 00"}, follow=True)
        self.assertContains(r, "Rappeler Crèche Les Petits Pas")
        a = Affaire.objects.get()
        self.assertEqual((a.origine, a.compte.source), ("site", "Demande entrante : Formulaire du site"))
        t = a.prochaine_tache
        self.assertEqual((t.echeance, t.origine), (timezone.localdate(), "Demande entrante"))
        self.assertIn("formulaire du site", t.titre)

    def test_origine_inconnue_ramenee_au_signalement(self):
        a = affaires.signaler("Foyer Les Aulnes", "SST", self.s, origine="pirate")
        self.assertEqual(a.origine, "signalement")

    def test_delai_de_premier_contact_et_page(self):
        a = affaires.signaler("Crèche Les Petits Pas", "Évacuation", self.m, origine="linkedin")
        b = affaires.signaler("Hôtel du Parc", "Incendie", self.m, origine="appel")
        Affaire.objects.filter(pk=a.pk).update(cree_le=timezone.now() - timedelta(hours=3))
        Affaire.objects.filter(pk=b.pk).update(cree_le=timezone.now() - timedelta(minutes=50))
        b.refresh_from_db()
        Activite.objects.create(compte=b.compte, type="appel", texte="Rappelé", utilisateur=self.m)
        rec = {d.affaire.compte.nom: d for d in demandes_service.recentes()}
        self.assertEqual(rec["Crèche Les Petits Pas"].etat, "attente")
        self.assertEqual(rec["Hôtel du Parc"].etat, "ok")
        self.assertEqual(demandes_service.recentes()[0].affaire.pk, a.pk)  # pas encore rappelée : en tête
        page = self.client.get(reverse("suivi:demandes"))
        self.assertContains(page, "1 demande attend un rappel")
        self.assertContains(page, "attend depuis 3 h")
        self.assertContains(page, "LinkedIn (post ou message)")

    def test_resultats_par_origine(self):
        a = affaires.signaler("Crèche Les Petits Pas", "Évacuation", self.m, origine="site")
        affaires.signaler("Foyer Les Aulnes", "SST", self.m, origine="site")
        Affaire.objects.filter(pk=a.pk).update(etape="gagnee", montant=1800)
        ligne = next(x for x in demandes_service.par_origine() if x["cle"] == "site")
        self.assertEqual((ligne["demandes"], ligne["gagnees"], ligne["ca"], ligne["taux"]), (2, 1, 1800.0, 50))

    def test_page_vide(self):
        page = self.client.get(reverse("suivi:demandes"))
        self.assertContains(page, "Aucune demande entrante sur 30 jours")
        self.assertContains(self.client.get("/suivi/signaler/"), "D'où vient la demande ?")


# ---- Reconquête (données fictives) ----
from datetime import datetime  # noqa: E402
from unittest import mock  # noqa: E402


from prospection.models import Contact, Inscription, Opposition, Parametres  # noqa: E402
from prospection.services import redaction, sequences as seq_service  # noqa: E402

from .models import Reconquete  # noqa: E402
from .services import reconquete as R  # noqa: E402


def classeur_fictif() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Clients à relancer"
    ws.append(["Priorité", "Client", "Contact(s)", "1er achat", "Dernier achat", "CA HT 2021-2024", "CA HT 2025", "CA HT 2026",
               "Formations achetées (dernière date)", "Prochain recyclage", "Échéance", "Chargée", "Contact trouvé dans les mails",
               "E-mail", "Dernier échange", "Remarque contact"])
    ws.append(["Recyclage dépassé", "EHPAD LES TILLEULS", None, datetime(2022, 3, 1), datetime(2024, 9, 1), 4800.0, 0.0, 0,
               "Incendie / évacuation 09/2024 ; Secourisme  01/2023", "Incendie / évacuation", datetime(2025, 9, 1), "Marie",
               "Claire Martin ; Paul Durand", "c.martin@tilleuls.fr ; p.durand@tilleuls.fr", "10/2025", "Préfère être appelée le matin."])
    ws.append(["Sans achat depuis plus d’un an", "Garage Dupont", None, datetime(2023, 5, 1), datetime(2025, 3, 1), 900.0, 600.0, 0,
               "Autre 03/2025", None, None, None, None, None, None, None])
    ws.append(["Recyclage dépassé", "Vieux Client", None, datetime(2020, 1, 1), datetime(2021, 1, 1), 300.0, 0.0, 0,
               None, "Secourisme (SST)", datetime(2023, 1, 1), None, None, "contact@vieux.fr", None, None])
    ws.append(["Sans achat depuis plus d’un an", "Opposé SA", None, datetime(2024, 1, 1), datetime(2024, 6, 1), 100.0, 0.0, 0,
               None, None, None, None, "Jean Refus", "jean@refus.fr", None, None])
    d = wb.create_sheet("Devis sans suite")
    d.append(["Prospect", "Contact(s)", "Devis", "Dernier devis", "Montant HT des devis", "Formations proposées"])
    d.append(["Mairie de Villebon", "accueil@villebon.fr", 2, datetime(2024, 11, 5), 3000, "Incendie / évacuation, Secourisme (SST)"])
    v = wb.create_sheet("À retirer ou vérifier")
    v.append(["Client (nom du fichier)", "Statut dans le fichier", "Constat Pennylane au 30/12/2026", "Action proposée"])
    v.append(["Garage Dupont", "Sans achat depuis plus d’un an", "Facture 01/2026 trouvée", "Retiré de la liste le 30/12"])
    wb.create_sheet("Mode d’emploi").append(["Lisez-moi"])
    import io as _io
    b = _io.BytesIO()
    wb.save(b)
    return b.getvalue()


class Reconquetes(Base):
    def setUp(self):
        super().setUp()
        p = Parametres.get()
        p.coordonnees_auto = False
        p.save()
        Opposition.objects.create(valeur="jean@refus.fr")

    def charger(self):
        return R.importer(classeur_fictif(), self.m)

    def test_import_fiches_contacts_hors_ia(self):
        r = self.charger()
        self.assertEqual((r["clients"], r["devis"], r["opposes"], r["retires"]), (4, 1, 1, 1))
        t = Compte.objects.get(nom="Ehpad Les Tilleuls")
        self.assertTrue(t.ia_exclue and t.est_client)
        self.assertEqual(t.statut, "À contacter")
        self.assertNotIn("Fichier", t.source)  # la mention d'information parle des échanges passés, pas du fichier
        self.assertEqual(sorted(k.email for k in t.contacts.all()), ["c.martin@tilleuls.fr", "p.durand@tilleuls.fr"])
        self.assertEqual(t.contacts.get(email="c.martin@tilleuls.fr").nom_complet, "Claire Martin")
        rq = Reconquete.objects.get(compte=t)
        self.assertEqual((rq.motif, rq.echeance, rq.dernier_echange, rq.ca_par_annee["2025"]), ("recyclage", date(2025, 9, 1), date(2025, 10, 1), 0.0))
        self.assertIn("Marie", rq.remarque)
        self.assertFalse(Contact.objects.filter(email="jean@refus.fr").exists())
        self.assertEqual(Reconquete.objects.get(compte__nom="Garage Dupont").etat, "retire")
        self.assertEqual(Compte.objects.get(nom="Mairie de Villebon").contacts.get().role, "standard")
        self.assertEqual(R.typologie(rq), "Santé et médico-social")
        self.assertEqual(R.typologie(Reconquete.objects.get(motif="devis")), "Collectivités")

    def test_reimport_garde_l_avancement(self):
        self.charger()
        rq = Reconquete.objects.get(compte__nom="Ehpad Les Tilleuls")
        R.changer(rq, "contacte", self.m)
        self.charger()
        self.assertEqual(Reconquete.objects.get(pk=rq.pk).etat, "contacte")
        self.assertEqual(Compte.objects.filter(nom="Ehpad Les Tilleuls").count(), 1)

    def test_priorite_delai_rgpd_et_purge(self):
        self.charger()
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 12, 30)):
            ls = R.lignes(date(2026, 12, 30))
            s = R.synthese(ls)
        par_nom = {x["c"].nom: x for x in ls}
        self.assertTrue(par_nom["Vieux Client"]["hors_delai"])
        self.assertFalse(par_nom["Vieux Client"]["actif"])
        self.assertTrue(par_nom["Ehpad Les Tilleuls"]["prio"])
        self.assertTrue(par_nom["Ehpad Les Tilleuls"]["sans_signature"])
        self.assertIn(par_nom["Mairie de Villebon"]["r"], [x["r"] for x in s["prio"]])
        self.assertEqual(par_nom["Mairie de Villebon"]["potentiel"], 1500)
        self.assertEqual(R.purger([x["r"] for x in s["hors_delai"]], self.m), 1)
        vieux = Compte.objects.get(nom="Vieux Client")
        self.assertFalse(vieux.contacts.exclude(role="standard").exists())
        self.assertFalse(Reconquete.objects.filter(compte=vieux).exists())

    def test_jamais_envoye_a_l_ia(self):
        self.charger()
        t = Compte.objects.get(nom="Ehpad Les Tilleuls")
        client = mock.Mock()
        with self.assertRaises(redaction.FicheHorsIA):
            redaction.rediger_ia(t, t.contact_principal(), "email", "direct", "", client=client)
        client.beta.messages.parse.assert_not_called()
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "factice"}), mock.patch.object(redaction, "rediger_ia") as ia:
            rep = self.client.get(reverse("prospection:compte", args=[t.pk]) + "?ia=1")
        ia.assert_not_called()
        self.assertContains(rep, "jamais envoyée à l&#x27;IA")

    def test_planifier_et_sequence(self):
        self.charger()
        rs = list(Reconquete.objects.filter(etat="a_relancer"))
        n = R.planifier(rs, 1, [self.m, self.s], date(2027, 1, 1))
        self.assertEqual(n, len(rs))
        t = Tache.objects.filter(origine="Reconquête").order_by("echeance")
        self.assertEqual(t[0].echeance, date(2027, 1, 4))  # 1er janvier férié, puis week-end
        self.assertEqual({x.assignee for x in t}, {self.m, self.s})
        self.assertEqual(R.planifier(rs, 1, [self.m]), 0)  # pas de doublon
        rq = Reconquete.objects.get(compte__nom="Ehpad Les Tilleuls")
        n, refus = R.inscrire([rq], self.m)
        self.assertEqual(n, 1)
        rq.refresh_from_db()
        self.assertEqual(rq.etat, "contacte")
        etape = R.sequence_pour("recyclage").etapes.order_by("ordre").first()
        k = Contact.objects.get(email="c.martin@tilleuls.fr")
        objet, corps = seq_service.rediger_etape(etape, k)
        self.assertEqual(objet, "Renouvellement des formations de vos équipes")
        self.assertIn("nous vous en remercions", corps)
        self.assertIn("renouvellement et au maintien des compétences", corps)
        self.assertNotIn("Incendie", corps)  # ancien client : on reste générique
        self.assertIn("salutations distinguées", corps)
        self.assertNotIn("{", corps)
        # autre ton : autre séquence, autre formule
        direct = R.sequence_pour("recyclage", "direct")
        self.assertNotEqual(direct.pk, etape.sequence_id)
        self.assertIn("(direct et bref)", direct.nom)
        self.assertIn("Cordialement,", direct.etapes.order_by("ordre").first().corps)
        devis = R.sequence_pour("devis", "cordial").etapes.order_by("ordre").first()
        k2 = Compte.objects.get(nom="Mairie de Villebon").contacts.get()
        self.assertIn("Nous vous avions adressé un devis", seq_service.rediger_etape(devis, k2)[1])
        # une fiche ordinaire garde des textes propres
        autre = Contact.objects.create(compte=self.c, prenom="Ana", nom="Lopez", email="ana@ex.fr")
        self.assertNotIn("{", seq_service.rediger_etape(etape, autre)[1])

    def test_etats_ouvrent_et_gagnent_l_affaire(self):
        self.charger()
        rq = Reconquete.objects.get(motif="devis")
        R.changer(rq, "devis", self.m)
        self.assertEqual((rq.affaire.etape, rq.affaire.montant), ("devis", Decimal("1500")))
        R.changer(rq, "signe", self.m)
        rq.affaire.refresh_from_db()
        self.assertEqual(rq.affaire.etape, "gagnee")

    def test_ecran_vide_import_et_actions(self):
        rep = self.client.get(reverse("suivi:reconquete"))
        self.assertContains(rep, "Chargez votre fichier de reconquête")
        f = SimpleUploadedFile("relances.xlsx", classeur_fictif())
        rep = self.client.post(reverse("suivi:reconquete"), {"action": "importer", "fichier": f}, follow=True)
        self.assertContains(rep, "Le fichier n&#x27;est pas conservé")
        self.assertContains(rep, "pour janvier")
        self.assertContains(rep, "Ehpad Les Tilleuls")
        rep = self.client.get(reverse("suivi:reconquete") + "?typo=Collectivités")
        self.assertContains(rep, "Mairie de Villebon")
        self.assertNotContains(rep, "Ehpad Les Tilleuls</b>")
        rq = Reconquete.objects.get(motif="devis")
        self.client.post(reverse("suivi:reconquete"), {"un": f"{rq.pk}:typologie", f"typo_{rq.pk}": "Commerce et services"})
        rq.refresh_from_db()
        self.assertEqual(rq.typologie, "Commerce et services")
        self.client.post(reverse("suivi:reconquete"), {"un": f"{rq.pk}:contacte"})
        rq.refresh_from_db()
        self.assertEqual(rq.etat, "contacte")
        self.assertContains(rep, "Les e-mails envoyés")
        self.assertContains(rep, "Direct et bref")
        t = Reconquete.objects.get(compte__nom="Ehpad Les Tilleuls")
        self.client.post(reverse("suivi:reconquete"), {"action": "inscrire", "ids": [t.pk], "ton": "cordial"})
        self.assertTrue(Inscription.objects.filter(sequence__nom__endswith="(cordial)").exists())
        rep = self.client.post(reverse("suivi:reconquete"), {"action": "planifier", "priorite": "1", "par_jour": "5",
                                                             "personnes": [self.m.pk, self.s.pk]}, follow=True)
        self.assertContains(rep, "planifié")
        rep = self.client.post(reverse("suivi:reconquete"), {"action": "importer",
                                                             "fichier": SimpleUploadedFile("x.csv", b"a;b")}, follow=True)
        self.assertContains(rep, "Déposez le classeur Excel")


class ImportReconquetePartout(Reconquetes):
    def test_import_generique_redirige_vers_reconquete(self):
        rep = self.client.post(reverse("prospection:import"), {"type": "prospects", "fichier": SimpleUploadedFile("relances.xlsx", classeur_fictif())})
        self.assertRedirects(rep, reverse("suivi:reconquete"))
        self.assertEqual(Reconquete.objects.count(), 5)
        self.assertTrue(Compte.objects.get(nom="Ehpad Les Tilleuls").ia_exclue)

    def test_toutes_les_adresses_sont_gardees(self):
        from openpyxl import load_workbook
        import io as _io
        wb = load_workbook(_io.BytesIO(classeur_fictif()))
        ws = wb["Clients à relancer"]
        ws.append(["Sans achat depuis plus d’un an", "Boulangerie Petit", None, datetime(2024, 1, 1), datetime(2025, 2, 1), 500.0, 200.0, 0,
                   None, None, None, None, None, "boulangerie.petit@gmail.com ; compta@petit.fr ; contact@petit.fr", None, None])
        b = _io.BytesIO()
        wb.save(b)
        R.importer(b.getvalue(), self.m)
        emails = set(Compte.objects.get(nom="Boulangerie Petit").contacts.values_list("email", flat=True))
        self.assertEqual(emails, {"boulangerie.petit@gmail.com", "compta@petit.fr", "contact@petit.fr"})


class ImportSansRetrait(Reconquetes):
    def test_lignes_a_verifier_sans_retrait(self):
        """Régression : un fichier avec des lignes « à vérifier » mais aucune « retirée » provoquait une erreur 500."""
        from openpyxl import load_workbook
        import io as _io
        wb = load_workbook(_io.BytesIO(classeur_fictif()))
        wb["À retirer ou vérifier"]["D2"] = "À vérifier avec la comptabilité"
        b = _io.BytesIO()
        wb.save(b)
        rep = self.client.post(reverse("suivi:reconquete"), {"action": "importer", "fichier": SimpleUploadedFile("r.xlsx", b.getvalue())}, follow=True)
        self.assertEqual(rep.status_code, 200)
        self.assertContains(rep, "0 retirés et 1 à vérifier")


class TableauDeBordPilotage(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("matthieu", password="x", first_name="Matthieu")
        self.client.force_login(self.u)

    def test_etat_vide(self):
        rep = self.client.get(reverse("suivi:pilotage"))
        self.assertEqual(rep.status_code, 200)
        self.assertContains(rep, "Aucune affaire en cours.")
        self.assertContains(rep, "De l'appel à la signature, cette semaine")
        self.assertContains(rep, "Ouvrir Ma journée")
        self.assertContains(rep, "Le point du lundi")

    def test_accroche_entonnoir_et_affaires(self):
        from .services import pilotage
        c = Compte.objects.create(nom="Ehpad Les Tilleuls", ville="Lyon")
        Affaire.objects.create(compte=c, intitule="SST initial", montant=10000, etape="nego", responsable=self.u)
        for _ in range(4):
            Activite.objects.create(compte=c, type="appel", texte="Appel : pas de réponse", utilisateur=self.u)
        t = pilotage.tableau_complet()
        self.assertIn("en jeu sur 1 affaire.", t["accroche"]["titre"])
        self.assertEqual([m["n"] for m in t["entonnoir"]][:1], [4])
        self.assertEqual(t["entonnoir"][1]["taux"], 0)
        self.assertEqual(t["a_pousser"][0]["a"].compte.nom, "Ehpad Les Tilleuls")
        rep = self.client.get(reverse("suivi:pilotage"))
        self.assertContains(rep, "Affaires à faire avancer")
        self.assertContains(rep, "Ehpad Les Tilleuls")
        self.assertContains(rep, "Aucune prochaine action")

    def test_menu_groupes_et_page_active(self):
        rep = self.client.get(reverse("suivi:pilotage"))
        self.assertContains(rep, 'aria-current="page"', count=1)
        self.assertContains(rep, 'id="nav-replier"')
        self.assertContains(rep, 'aria-controls="ng-quotidien"')
        self.assertNotContains(rep, "Utilisateurs")  # réservé aux administrateurs
        from prospection.menu import MENU
        noms = [p[0] for _, _, _, _, pages in MENU for p in pages]
        self.assertEqual(len(noms), len(set(noms)))
        self.assertIn('aria-expanded="true" aria-controls="ng-quotidien"', rep.content.decode())


class GraphiquesPilotage(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("steven", password="x", first_name="Steven")
        self.client.force_login(self.u)

    def test_semaines_et_graphiques(self):
        from decimal import Decimal
        from .services import pilotage
        j = timezone.localdate()
        c = Compte.objects.create(nom="Mairie de Cergy", ville="Cergy")
        Affaire.objects.create(compte=c, intitule="SST", montant=Decimal(5000), devis_montant=Decimal(5000), etape="devis", devis_date=j)
        Affaire.objects.create(compte=c, intitule="MAC SST", montant=Decimal(3000), etape="gagnee", close_le=j, responsable=self.u)
        for _ in range(3):
            Activite.objects.create(compte=c, type="appel", texte="Appel : pas de réponse", utilisateur=self.u)
        h = pilotage.semaines(j)
        self.assertEqual(len(h["libelles"]), 12)
        self.assertEqual((h["appels"][-1], h["devis"][-1], h["signe"][-1], h["montant_devis"][-1]), (3, 1, 3000.0, 5000.0))
        t = pilotage.tableau_complet(j)
        self.assertEqual(t["g"]["appels"]["unite"], "nb")
        self.assertEqual(t["entonnoir"][0]["pct"], 100)
        rep = self.client.get(reverse("suivi:pilotage"))
        for texte in ("Appels et RDV, 12 semaines", "Devis envoyés et signé, 12 semaines", "Facturé par mois", "Chaque mois face au budget",
                      "Affaires en cours par étape", "Signé sur 12 semaines", "Appels notés"):
            self.assertContains(rep, texte)

    def test_ecran_vide_sans_erreur(self):
        rep = self.client.get(reverse("suivi:pilotage"))
        self.assertContains(rep, "Aucun appel noté sur 12 semaines")
        self.assertContains(rep, "Aucun devis ni signature sur 12 semaines")


class VisuelsSuivi(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("fabrice", password="x", first_name="Fabrice")
        self.client.force_login(self.u)

    def test_pipeline_equipe_reconquete(self):
        from collections import Counter
        from decimal import Decimal
        from .services import visuels
        c = Compte.objects.create(nom="Ehpad Les Charmilles")
        Affaire.objects.create(compte=c, intitule="SST", montant=Decimal(3000), etape="devis", responsable=self.u)
        Affaire.objects.create(compte=c, intitule="MAC", montant=Decimal(1000), etape="qual", responsable=self.u)
        rep = self.client.get(reverse("suivi:pipeline"))
        parts = {p["txt"]: p["v"] for p in rep.context["viz"]["etapes"]["parts"]}
        self.assertEqual((parts["Devis envoyé"], parts["Qualifiée"]), (3000.0, 1000.0))
        Activite.objects.create(compte=c, type="appel", texte="Appel : pas de réponse", utilisateur=self.u)
        rep = self.client.get(reverse("suivi:equipe"))
        self.assertEqual(rep.context["viz"]["appels"]["lignes"][0]["txt"], "Fabrice")
        r = visuels.reconquete(Counter({"a_relancer": 3, "signe": 1}))
        self.assertEqual([p["v"] for p in r["etats"]["parts"]][0], 3)
        self.assertContains(self.client.get(reverse("suivi:demandes")), "Demandes par semaine, 12 semaines")

    def test_impayes_par_anciennete(self):
        from decimal import Decimal
        from .models import Facture
        j = timezone.localdate()
        Facture.objects.create(numero="F1", client_nom="Client", date=j - timedelta(days=80), echeance=j - timedelta(days=50),
                               montant_ht=Decimal(1000), montant_ttc=Decimal(1200), reste_du=Decimal(1200), statut="emise")
        rep = self.client.get(reverse("suivi:impayes"))
        self.assertContains(rep, "Retard par ancienneté")
        self.assertEqual(rep.context["viz"]["table"]["lignes"][2][1][0], 1200.0)
