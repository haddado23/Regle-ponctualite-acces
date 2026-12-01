"""Parcours complets avec un faux portail : matin, rapport, nuit, déblocage."""
import email
import email.policy
import json
import os
import tempfile
import unittest
from pathlib import Path

from ponctualite.__main__ import Application, Arret
from ponctualite.journal import Journal
from ponctualite.regle import Personne

from .outils import JOUR, LECTEURS, PERSONNEL, PERSONNES, FauxPortail, config_essai


class TestApplication(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config_essai(self.tmp.name)
        Path(self.cfg.fichier_personnel).write_text(json.dumps(PERSONNEL), encoding="utf-8")
        self.lignes = []

    def tearDown(self):
        self.tmp.cleanup()

    def app(self, portail):
        return Application(self.cfg, Journal(self.cfg.journal, sortie=self.lignes.append), portail)

    def courriels(self):
        dossier = Path(self.tmp.name, "envoyes")
        if not dossier.exists():
            return []
        return [email.message_from_bytes(f.read_bytes(), policy=email.policy.default) for f in sorted(dossier.iterdir())]

    def test_matin_puis_rapport(self):
        portail = FauxPortail(passages_veille={"0001": ["07:10:00", "17:45:12"]})
        decision = self.app(portail).matin(JOUR, essai=False)
        self.assertEqual(sorted(p.matricule for p in decision.bloquees), ["0002", "0011", "0099", "5002"])
        self.assertIn((["p02", "p11", "p99"], "R1", "N1"), portail.bascules)
        self.assertEqual(self.courriels(), [])  # rien d'anormal : pas d'alerte à la DSI

        self.app(portail).rapport(JOUR, essai=False)
        [rapport] = self.courriels()
        self.assertEqual(rapport["To"], "rh@exemple.org")
        self.assertEqual(rapport["Reply-To"], "dsi@exemple.org")
        corps = rapport.get_body(("plain",)).get_content()
        self.assertIn("Non passées avant 7h31, entrée par le lecteur fermée jusqu'à ce soir : 1", corps)  # siège : 0002 ; 0099 est « à classer »
        self.assertIn("0002  Kofi Exemple", corps)
        self.assertIn("À classer", corps)
        pieces = [p.get_filename() for p in rapport.iter_attachments()]
        self.assertEqual(pieces, ["Arrivees_2026-12-01.xlsx", "Derniers_passages_2026-11-30.xlsx"])

    def test_essai_ne_modifie_rien(self):
        portail = FauxPortail()
        self.app(portail).matin(JOUR, essai=True)
        self.assertEqual(portail.bascules, [])
        self.assertTrue(os.path.exists(os.path.join(self.cfg.repertoire_donnees, f"decision-{JOUR}-essai.json")))

    def test_alerte_quand_un_lecteur_est_hors_ligne(self):
        self.app(FauxPortail(lecteurs=dict(LECTEURS, **{"L-ATELIER": False}))).matin(JOUR, essai=False)
        [alerte] = self.courriels()
        self.assertEqual(alerte["To"], "dsi@exemple.org")
        self.assertIn("Atelier", alerte.get_body(("plain",)).get_content())

    def test_week_end(self):
        portail = FauxPortail()
        self.assertIsNone(self.app(portail).matin("2026-12-05", essai=False))
        self.assertEqual(portail.bascules, [])

    def test_rapport_sans_decision_du_matin(self):
        with self.assertRaises(Arret):
            self.app(FauxPortail()).rapport(JOUR, essai=False)

    def test_nuit_remet_tout_le_monde_et_signale_les_nouvelles_fiches(self):
        self.app(FauxPortail()).nuit(essai=False)  # première nuit : liste de référence créée, rien à signaler
        self.assertEqual(self.courriels(), [])
        portail = FauxPortail(personnes=PERSONNES + [Personne("p77", "0077", "Fiche Ajoutée")])
        self.app(portail).nuit(essai=False)
        self.assertEqual({(ajouter, retirer) for _, ajouter, retirer in portail.bascules}, {("N1", "R1"), ("N2", "R2")})
        [alerte] = self.courriels()
        self.assertIn("0077  Fiche Ajoutée", alerte.get_body(("plain",)).get_content())

    def test_deblocage(self):
        portail = FauxPortail()
        self.assertEqual(self.app(portail).autoriser("0002", "DSI"), "débloqué")
        self.assertEqual(portail.bascules, [(["p02"], "N1", "R1")])
        self.assertEqual(self.app(portail).autoriser("9999", "DSI"), "introuvable")


if __name__ == "__main__":
    unittest.main()
