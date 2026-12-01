"""Configuration, calendrier, contrôle des fiches, déblocage, classeur Excel."""
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from ponctualite import controles, deblocage
from ponctualite.calendrier import date_fr, est_week_end, lire_feries, veille_ouvree
from ponctualite.classeur import Feuille, classeur
from ponctualite.config import ErreurConfiguration, charger, depuis_dict
from ponctualite.regle import Personne

from .outils import PERSONNES, affectations, config_dict, config_essai

RACINE = Path(__file__).resolve().parent.parent


class TestConfiguration(unittest.TestCase):
    def test_exemple_fourni_valide(self):
        cfg = charger(str(RACINE / "config.exemple.json"))
        self.assertIn(cfg.zone_par_defaut, cfg.zones)

    def test_incoherences_refusees(self):
        for modifier in (lambda c: c.update(heure_limite="7h30"),
                         lambda c: c["sites"]["atelier"].update(zone="inconnue"),
                         lambda c: c["sites"]["atelier"].update(lecteur_hors_ligne="ignorer"),
                         lambda c: c["zones"]["principale"].update(niveau_retard="Journee"),
                         lambda c: c["sites"]["succursale"].update(plage_matricules=[5999, 5001]),
                         lambda c: c.pop("zone_par_defaut")):
            d = config_dict()
            modifier(d)
            with self.assertRaises(ErreurConfiguration):
                depuis_dict(d)


class TestCalendrier(unittest.TestCase):
    def test_veille_ouvree(self):
        self.assertEqual(veille_ouvree("2026-12-07", set()), "2026-12-05")  # lundi -> samedi
        self.assertEqual(veille_ouvree("2026-12-07", {"2026-12-05"}), "2026-12-04")  # samedi férié -> vendredi

    def test_dates(self):
        self.assertEqual(date_fr("2026-12-01"), "mardi 1 décembre 2026")
        self.assertTrue(est_week_end("2026-12-06"))
        self.assertFalse(est_week_end("2026-12-07"))

    def test_fichier_des_jours_feries(self):
        with tempfile.TemporaryDirectory() as tmp:
            chemin = os.path.join(tmp, "feries.txt")
            Path(chemin).write_text("# 2026\n2026-12-25  # Noël\n\n2027-01-01\n", encoding="utf-8")
            self.assertEqual(lire_feries(chemin), {"2026-12-25", "2027-01-01"})
            self.assertEqual(lire_feries(os.path.join(tmp, "absent.txt")), set())


class TestControles(unittest.TestCase):
    def setUp(self):
        self.cfg = config_essai()

    def test_premiere_execution_rien_a_signaler(self):
        self.assertFalse(controles.comparer(PERSONNES, None, affectations(self.cfg), self.cfg))

    def test_fiches_ajoutees_et_retirees(self):
        personnes = PERSONNES + [Personne("px", "12345", "ama exemple")]  # hors format, sans photo, homonyme
        connues = {p.matricule: p.nom for p in PERSONNES if p.matricule != "0099"}
        connues["0042"] = "Ancienne Fiche"
        s = controles.comparer(personnes, connues, affectations(self.cfg, personnes), self.cfg)
        self.assertEqual([p.matricule for p, _, _ in s.nouvelles], ["0099", "12345"])
        points = dict((p.matricule, pts) for p, _, pts in s.nouvelles)["12345"]
        self.assertIn("matricule hors format", points)
        self.assertIn("pas de photo", points)
        self.assertIn("même nom que la fiche 0001", points)
        self.assertEqual(s.retirees, [("0042", "Ancienne Fiche")])
        self.assertIn("Fiches retirées du portail (1)", controles.rediger(s, self.cfg))


class TestDeblocage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rep = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def deposer(self, nom, contenu):
        chemin = os.path.join(self.rep, nom)
        Path(chemin).write_text(contenu, encoding="utf-8")
        return chemin

    def test_demande_valide(self):
        chemin = self.deposer("a.json", json.dumps({"matricule": "0002", "par": "rh <script>"}))
        self.assertEqual(deblocage.lire_demande(chemin), ("0002", "rhscript"))

    def test_demandes_refusees(self):
        self.assertIsNone(deblocage.lire_demande(self.deposer("b.json", '{"matricule": "00a2"}')))
        self.assertIsNone(deblocage.lire_demande(self.deposer("c.txt", '{"matricule": "0002"}')))
        self.assertIsNone(deblocage.lire_demande(self.deposer("d.json", '{"matricule": "0002"' + " " * 3000 + "}")))
        cible = self.deposer("cible.json", '{"matricule": "0002"}')
        os.symlink(cible, os.path.join(self.rep, "lien.json"))
        self.assertIsNone(deblocage.lire_demande(os.path.join(self.rep, "lien.json")))

    def test_traitement_et_archivage(self):
        demandes, traitees = os.path.join(self.rep, "demandes"), os.path.join(self.rep, "traitees")
        os.makedirs(demandes)
        Path(demandes, "1.json").write_text('{"matricule": "0002", "par": "rh"}', encoding="utf-8")
        Path(demandes, "2.json").write_text("pas du json", encoding="utf-8")
        executees = []
        deblocage.traiter(demandes, traitees, lambda m, par: executees.append((m, par)) or "débloqué", lambda msg: None)
        self.assertEqual(executees, [("0002", "rh (page web)")])
        self.assertEqual(os.listdir(demandes), [])
        archives = sorted(os.listdir(traitees))
        self.assertTrue(archives[0].endswith("-debloque-1.json"))
        self.assertTrue(archives[1].endswith("-demande_invalide-2.json"))


class TestClasseur(unittest.TestCase):
    def test_classeur_bien_forme(self):
        f = Feuille("Siège / annexe", "Titre <essai> & co", "Note", ["Matricule", "Nom"], [["0001", "A & B"], ["0002", 3]], [10, 20])
        z = zipfile.ZipFile(io.BytesIO(classeur([f, f])))
        self.assertIn("xl/worksheets/sheet2.xml", z.namelist())
        for nom in z.namelist():
            ElementTree.fromstring(z.read(nom))  # chaque partie est un XML valide
        noms = [s.get("name") for s in ElementTree.fromstring(z.read("xl/workbook.xml")).iter()
                if s.tag.endswith("sheet")]
        self.assertEqual(noms, ["Siège - annexe"] * 2)
        self.assertIn("A &amp; B", z.read("xl/worksheets/sheet1.xml").decode())


if __name__ == "__main__":
    unittest.main()
