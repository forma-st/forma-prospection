import json
from datetime import date, datetime, time, timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from prospection.models import Activite, Compte
from suivi.models import Affaire

from .models import Evenement, JetonAgenda
from .services import calendrier as cal
from .services import ics

LUNDI = date(2026, 12, 14)


def at(d, h, m=0):
    return timezone.make_aware(datetime.combine(d, time(h, m)))


class Base(TestCase):
    def setUp(self):
        self.m = User.objects.create_user("matthieu", password="x", first_name="Matthieu")
        self.s = User.objects.create_user("steven", password="x", first_name="Steven")
        self.c = Compte.objects.create(nom="EHPAD Les Tilleuls", ville="Troyes", adresse="3 rue des Lilas")
        self.client.force_login(self.m)

    def ev(self, **kw):
        d = dict(utilisateur=self.m, titre="RDV", type="rdv", debut=at(LUNDI, 10), fin=at(LUNDI, 11))
        d.update(kw)
        return Evenement.objects.create(**d)


class Calendrier(Base):
    def test_repetition_jours_ouvres_et_exception(self):
        e = self.ev(titre="Bloc d'appels", type="bloc", repetition="jours", debut=at(LUNDI, 9), fin=at(LUNDI, 10, 30),
                    exceptions=[(LUNDI + timedelta(days=2)).isoformat()])
        occs = cal.occurrences(Evenement.objects.all(), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=14)))
        jours = [o.jour for o in occs]
        self.assertEqual(len(jours), 9)  # 10 jours ouvrés moins l'exception
        self.assertNotIn(LUNDI + timedelta(days=2), jours)
        self.assertTrue(all(j.weekday() < 5 for j in jours))
        self.assertEqual(occs[0].cle, f"{e.pk}@{LUNDI.isoformat()}")
        e.repetition_fin = LUNDI + timedelta(days=4)
        e.save()
        self.assertEqual(len(cal.occurrences(Evenement.objects.all(), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=14)))), 4)

    def test_repetition_hebdomadaire_commencee_avant(self):
        self.ev(repetition="semaine", debut=at(LUNDI - timedelta(days=21), 11), fin=at(LUNDI - timedelta(days=21), 11, 30))
        occs = cal.occurrences(Evenement.objects.all(), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=7)))
        self.assertEqual([(o.jour, timezone.localtime(o.debut).hour) for o in occs], [(LUNDI, 11)])

    def test_chevauchements_cote_a_cote(self):
        self.ev(titre="A", debut=at(LUNDI, 9), fin=at(LUNDI, 10, 30))
        self.ev(titre="B", debut=at(LUNDI, 10), fin=at(LUNDI, 11))
        self.ev(titre="C", debut=at(LUNDI, 14), fin=at(LUNDI, 15))
        occs = cal.occurrences(Evenement.objects.all(), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=1)))
        p = {o.ev.titre: o for o in cal.placer(occs, LUNDI)}
        self.assertEqual((p["A"].col, p["A"].nb_cols, p["B"].col, p["B"].nb_cols), (0, 2, 1, 2))
        self.assertEqual((p["C"].col, p["C"].nb_cols), (0, 1))
        self.assertAlmostEqual(p["A"].haut, 2 * 60 / (13 * 60) * 100)

    def test_week_end_masque_sauf_evenement(self):
        js = cal.jours("semaine", LUNDI, [])
        self.assertEqual(len(cal.avec_week_end(js, False)), 5)
        self.ev(debut=at(LUNDI + timedelta(days=5), 10), fin=at(LUNDI + timedelta(days=5), 11))
        occs = cal.occurrences(Evenement.objects.all(), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=7)))
        self.assertEqual(len(cal.avec_week_end(cal.jours("semaine", LUNDI, occs), False)), 7)

    def test_evenement_personnel_d_un_collegue_masque(self):
        self.ev(utilisateur=self.s, titre="Médecin", type="perso")
        o = cal.occurrences(cal.evenements_de(None), cal.debut_jour(LUNDI), cal.debut_jour(LUNDI + timedelta(days=1)), self.m)[0]
        self.assertTrue(o.masque)


OUTLOOK = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Microsoft Corporation//Outlook 16.0//EN\r\n"
    "BEGIN:VTIMEZONE\r\nTZID:Romance Standard Time\r\nBEGIN:STANDARD\r\nDTSTART:16011028T030000\r\nTZOFFSETFROM:+0200\r\nTZOFFSETTO:+0100\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-1\r\nSUMMARY:Réunion CSE\\, salle 2\r\nDTSTART;TZID=Romance Standard Time:20261216T140000\r\n"
    "DTEND;TZID=Romance Standard Time:20261216T153000\r\nLOCATION:Siège\r\nDESCRIPTION:Ordre du jour :\\npoint sécurité très long qui \r\n continue ici\r\n"
    "BEGIN:VALARM\r\nTRIGGER:-PT15M\r\nACTION:DISPLAY\r\nDESCRIPTION:Rappel\r\nEND:VALARM\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-2\r\nSUMMARY:Point hebdo\r\nDTSTART;TZID=Romance Standard Time:20261116T090000\r\nDURATION:PT30M\r\n"
    "RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20270301T000000Z\r\nEXDATE;TZID=Romance Standard Time:20261221T090000\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-3\r\nSUMMARY:Annulé\r\nSTATUS:CANCELLED\r\nDTSTART:20261218T100000Z\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-4\r\nSUMMARY:Congés\r\nDTSTART;VALUE=DATE:20261224\r\nDTEND;VALUE=DATE:20261226\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-5\r\nSUMMARY:Vieux\r\nDTSTART:20250101T100000Z\r\nDTEND:20250101T110000Z\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:outlook-6\r\nSUMMARY:Un lundi sur deux\r\nDTSTART:20261214T080000Z\r\nDTEND:20261214T090000Z\r\nRRULE:FREQ=WEEKLY;INTERVAL=2\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


class Ics(Base):
    def test_import_outlook(self):
        b = ics.importer(OUTLOOK, self.m)
        self.assertEqual((b.crees, b.mis_a_jour, b.ignores, b.regles_ignorees), (4, 0, 2, 1))
        r = Evenement.objects.get(uid="outlook-1")
        self.assertEqual(r.titre, "Réunion CSE, salle 2")
        self.assertEqual(timezone.localtime(r.debut).strftime("%d/%m %H:%M"), "16/12 14:00")
        self.assertIn("point sécurité très long qui continue ici", r.notes)
        hebdo = Evenement.objects.get(uid="outlook-2")
        self.assertEqual((hebdo.repetition, hebdo.repetition_fin, hebdo.exceptions), ("semaine", date(2027, 3, 1), ["2026-12-21"]))
        self.assertEqual(hebdo.duree, timedelta(minutes=30))
        conges = Evenement.objects.get(uid="outlook-4")
        self.assertTrue(conges.journee_entiere)
        self.assertEqual(Evenement.objects.get(uid="outlook-6").repetition, "")
        # Réimporter met à jour, sans doublon.
        b2 = ics.importer(OUTLOOK, self.m)
        self.assertEqual((b2.crees, b2.mis_a_jour), (0, 4))
        self.assertEqual(Evenement.objects.count(), 4)

    def test_export_puis_relecture(self):
        e = self.ev(titre="RDV, avec ; virgule", lieu="Troyes", notes="Ligne 1\nLigne 2", compte=self.c, rappel=30,
                    repetition="jours", repetition_fin=LUNDI + timedelta(days=30), exceptions=[(LUNDI + timedelta(days=1)).isoformat()])
        texte = ics.calendrier([e])
        self.assertIn("BEGIN:VALARM", texte)
        self.assertIn("TRIGGER:-PT30M", texte)
        self.assertIn("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=", texte)
        self.assertTrue(all(len(l.encode()) <= 75 for l in texte.split("\r\n")))
        lu = ics.lire(texte)[0]
        self.assertEqual((lu.titre, lu.lieu, lu.repetition), ("RDV, avec ; virgule", "Troyes", "jours"))
        self.assertIn("EHPAD Les Tilleuls", lu.notes)
        self.assertEqual(lu.exceptions, [(LUNDI + timedelta(days=1)).isoformat()])
        self.assertEqual(lu.debut, e.debut)

    def test_flux_par_jeton_sans_connexion(self):
        self.ev(titre="RDV Tilleuls")
        self.ev(utilisateur=self.s, titre="Dentiste", type="perso").participants.add(self.m)
        j = JetonAgenda.pour(self.m)
        self.client.logout()
        r = self.client.get(reverse("agenda:flux", args=[j.jeton]))
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        texte = r.content.decode()
        self.assertIn("SUMMARY:RDV Tilleuls", texte)
        self.assertIn("SUMMARY:Occupé", texte)
        self.assertNotIn("Dentiste", texte)
        self.assertEqual(self.client.get(reverse("agenda:flux", args=["mauvais"])).status_code, 404)
        ancien = j.jeton
        self.client.force_login(self.m)
        self.client.post(reverse("agenda:jeton"))
        self.assertEqual(self.client.get(reverse("agenda:flux", args=[ancien])).status_code, 404)


class Ecrans(Base):
    def test_vues(self):
        self.ev(titre="RDV Tilleuls", compte=self.c)
        for vue in ("jour", "semaine", "mois"):
            r = self.client.get(reverse("agenda:agenda") + f"?vue={vue}&date={LUNDI.isoformat()}")
            self.assertEqual(r.status_code, 200, vue)
            self.assertContains(r, "RDV Tilleuls")
        r = self.client.get(reverse("agenda:agenda") + f"?qui=equipe&date={LUNDI.isoformat()}")
        self.assertContains(r, "Du 14 au 20 décembre 2026")

    def test_creer_un_rdv_depuis_la_fiche(self):
        r = self.client.get(reverse("agenda:agenda") + f"?compte={self.c.pk}")
        self.assertEqual(r.context["prerempli"]["titre"], "RDV EHPAD Les Tilleuls")
        self.assertEqual(r.context["prerempli"]["lieu"], "3 rue des Lilas, Troyes")
        self.assertContains(self.client.get(reverse("prospection:compte", args=[self.c.pk])), "Planifier un RDV")
        r = self.client.post(reverse("agenda:enregistrer"), {
            "titre": "RDV EHPAD Les Tilleuls", "type": "rdv", "jour": "2026-12-18", "heure_debut": "10:00", "heure_fin": "11:00",
            "compte": self.c.pk, "participants": [self.s.pk], "rappel": "30", "retour": "https://ailleurs.example/"})
        self.assertEqual(r.url, reverse("agenda:agenda"))
        e = Evenement.objects.get()
        self.assertEqual((e.compte, e.rappel, list(e.participants.all())), (self.c, 30, [self.s]))
        self.assertTrue(Activite.objects.filter(compte=self.c, texte__startswith="Rendez-vous client planifié le 18/12/2026 à 10:00").exists())
        # Visible aussi dans l'agenda de Steven.
        self.assertIn(e, cal.evenements_de(self.s))

    def test_planifier_depuis_l_affaire(self):
        a = Affaire.objects.create(compte=self.c, intitule="SST initial")
        self.assertContains(self.client.get(reverse("suivi:affaire", args=[a.pk])), f"?affaire={a.pk}")
        r = self.client.get(reverse("agenda:agenda") + f"?affaire={a.pk}")
        self.assertEqual((r.context["prerempli"]["affaire"], r.context["prerempli"]["compte"]), (a.pk, self.c.pk))

    def test_saisie_invalide(self):
        self.client.post(reverse("agenda:enregistrer"), {"titre": "X", "jour": "2026-12-18", "heure_debut": "11:00", "heure_fin": "10:00"})
        self.client.post(reverse("agenda:enregistrer"), {"titre": "", "jour": "2026-12-18", "heure_debut": "10:00", "heure_fin": "11:00"})
        self.assertFalse(Evenement.objects.exists())

    def test_journee_entiere(self):
        self.client.post(reverse("agenda:enregistrer"), {"titre": "Salon", "type": "autre", "jour": "2026-12-18", "jour_fin": "2026-12-19", "journee": "1"})
        e = Evenement.objects.get()
        self.assertEqual((timezone.localtime(e.debut).date(), timezone.localtime(e.fin).date(), e.journee_entiere), (date(2026, 12, 18), date(2026, 12, 20), True))

    def test_deplacer(self):
        e = self.ev()
        url = reverse("agenda:deplacer", args=[e.pk])
        r = self.client.post(url, json.dumps({"debut": "2026-12-16T14:00:00", "fin": "2026-12-16T15:30:00"}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        e.refresh_from_db()
        self.assertEqual(timezone.localtime(e.debut).strftime("%d %H:%M"), "16 14:00")
        self.assertEqual(e.duree, timedelta(minutes=90))
        r = self.client.post(url, json.dumps({"debut": "2026-12-16T14:00:00", "fin": "2026-12-16T13:00:00"}), content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_deplacer_une_serie_la_decale_en_entier(self):
        e = self.ev(repetition="semaine", debut=at(LUNDI - timedelta(days=7), 11), fin=at(LUNDI - timedelta(days=7), 12))
        self.client.post(reverse("agenda:deplacer", args=[e.pk]),
                         json.dumps({"origine": f"{LUNDI}T11:00:00", "debut": f"{LUNDI}T15:00:00", "fin": f"{LUNDI}T16:00:00"}),
                         content_type="application/json")
        e.refresh_from_db()
        self.assertEqual(timezone.localtime(e.debut), timezone.localtime(at(LUNDI - timedelta(days=7), 15)))

    def test_perso_d_un_collegue_non_modifiable(self):
        e = self.ev(utilisateur=self.s, type="perso", titre="Médecin")
        r = self.client.post(reverse("agenda:deplacer", args=[e.pk]), json.dumps({"debut": "2026-12-16T14:00:00", "fin": "2026-12-16T15:00:00"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 403)
        self.client.post(reverse("agenda:supprimer", args=[e.pk]))
        self.assertTrue(Evenement.objects.filter(pk=e.pk).exists())
        self.assertEqual(self.client.get(reverse("agenda:invitation", args=[e.pk])).status_code, 404)
        r = self.client.get(reverse("agenda:agenda") + f"?qui=equipe&date={LUNDI}")
        self.assertNotContains(r, "Médecin")
        self.assertContains(r, "Occupé")

    def test_supprimer_une_occurrence_ou_la_serie(self):
        e = self.ev(repetition="jours")
        self.client.post(reverse("agenda:supprimer", args=[e.pk]), {"portee": "occurrence", "occurrence": "2026-12-15"})
        e.refresh_from_db()
        self.assertEqual(e.exceptions, ["2026-12-15"])
        self.client.post(reverse("agenda:supprimer", args=[e.pk]), {"portee": "serie"})
        self.assertFalse(Evenement.objects.exists())

    def test_modifier_une_seule_occurrence(self):
        e = self.ev(repetition="jours", titre="Bloc d'appels", type="bloc")
        self.client.post(reverse("agenda:enregistrer"), {"pk": e.pk, "portee": "occurrence", "occurrence": "2026-12-16", "titre": "Bloc décalé",
                                                         "type": "bloc", "jour": "2026-12-16", "heure_debut": "14:00", "heure_fin": "15:00"})
        e.refresh_from_db()
        self.assertEqual(e.exceptions, ["2026-12-16"])
        a_part = Evenement.objects.exclude(pk=e.pk).get()
        self.assertEqual((a_part.titre, a_part.repetition), ("Bloc décalé", ""))

    def test_invitation_ics(self):
        e = self.ev(titre="RDV Tilleuls")
        r = self.client.get(reverse("agenda:invitation", args=[e.pk]))
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertIn("SUMMARY:RDV Tilleuls", r.content.decode())

    def test_import_par_l_ecran(self):
        f = SimpleUploadedFile("cal.ics", OUTLOOK.encode(), content_type="text/calendar")
        r = self.client.post(reverse("agenda:importer"), {"fichier": f}, follow=True)
        self.assertContains(r, "4 événement(s) ajouté(s)")
        self.assertContains(r, "1 répétition(s) trop complexe(s)")
        r = self.client.post(reverse("agenda:importer"), {"fichier": SimpleUploadedFile("x.ics", b"pas un agenda")}, follow=True)
        self.assertContains(r, "pas un agenda .ics")

    def test_creneaux_d_appels(self):
        self.client.post(reverse("agenda:poser_routine"))
        self.client.post(reverse("agenda:poser_routine"))
        blocs = Evenement.objects.filter(utilisateur=self.m, type="bloc", repetition="jours")
        self.assertEqual(sorted(timezone.localtime(b.debut).strftime("%H:%M") for b in blocs), ["09:00", "16:00"])

    def test_ma_journee_affiche_l_agenda_du_jour(self):
        auj = timezone.localdate()
        self.ev(titre="RDV du jour", debut=at(auj, 10), fin=at(auj, 11))
        r = self.client.get(reverse("prospection:journee"))
        self.assertContains(r, "Agenda du jour")
        self.assertContains(r, "RDV du jour")
