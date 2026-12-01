"""Cœur de la règle : qui garde l'accès, qui est bloqué, et quand la règle s'abstient."""
import unittest

from ponctualite.regle import (ANOMALIE, APPLIQUEE, FERIE, HORAIRES_LIBRES, HORS_LIGNE, ILLISIBLE, INACTIVE,
                               SANS_NIVEAUX, Decision, decider, points_d_attention)

from .outils import JOUR, LECTEURS, NIVEAUX, PASSAGES, PERSONNES, affectations, config_essai


def matricules(personnes):
    return sorted(p.matricule for p in personnes)


class TestAffectation(unittest.TestCase):
    def setUp(self):
        self.cfg = config_essai()
        self.a = affectations(self.cfg)

    def test_liste_rh_prioritaire(self):
        self.assertEqual((self.a["0001"].zone, self.a["0001"].site), ("principale", "siege"))
        self.assertTrue(self.a["0003"].horaires_libres)

    def test_groupe_du_portail_puis_plage_de_matricules(self):
        self.assertEqual(self.a["5001"].site, "succursale")
        self.assertEqual(self.a["5002"].site, "succursale")
        self.assertFalse(self.a["5002"].dans_liste_rh)

    def test_fiche_inconnue_reste_dans_la_zone_par_defaut(self):
        self.assertEqual((self.a["0099"].zone, self.a["0099"].site), ("principale", None))

    def test_la_liste_rh_l_emporte_sur_le_groupe(self):
        a = affectations(self.cfg, personnel={"5001": {"site": "atelier"}})
        self.assertEqual(a["5001"].site, "atelier")


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.cfg = config_essai()
        self.a = affectations(self.cfg)

    def decider(self, cfg=None, passages=PASSAGES, lecteurs=LECTEURS, feries=None, niveaux=None):
        cfg = cfg or self.cfg
        return decider(JOUR, cfg, PERSONNES, affectations(cfg), passages, lecteurs, feries or {}, set(niveaux or NIVEAUX))

    def test_journee_normale(self):
        d = self.decider()
        self.assertEqual(set(d.zones.values()), {APPLIQUEE})
        self.assertEqual(matricules(d.a_l_heure), ["0001", "0010", "5001"])
        self.assertEqual(matricules(d.bloquees), ["0002", "0011", "0099", "5002"])
        self.assertEqual([(p.matricule, m) for p, m in d.epargnees], [("0003", HORAIRES_LIBRES)])

    def test_lecteur_du_siege_hors_ligne_suspend_toute_la_zone(self):
        d = self.decider(lecteurs=dict(LECTEURS, **{"L-SIEGE": False}))
        self.assertEqual(d.zones["principale"], HORS_LIGNE)
        self.assertEqual(matricules(d.bloquees), ["5002"])  # la succursale n'en dépend pas

    def test_lecteur_de_l_atelier_hors_ligne_epargne_seulement_l_atelier(self):
        d = self.decider(lecteurs=dict(LECTEURS, **{"L-ATELIER": False}))
        self.assertEqual(d.sites["atelier"], HORS_LIGNE)
        self.assertEqual(matricules(d.bloquees), ["0002", "0099", "5002"])
        self.assertIn(("0011", HORS_LIGNE), [(p.matricule, m) for p, m in d.epargnees])

    def test_lecteur_absent_du_portail_compte_comme_hors_ligne(self):
        d = self.decider(lecteurs={"L-SIEGE": True, "L-SUCC": True})
        self.assertEqual(d.sites["atelier"], HORS_LIGNE)

    def test_trop_peu_de_passages_aucun_blocage_dans_la_zone(self):
        d = self.decider(passages={"0001": ["07:00:00"], "5001": ["07:05:00"]})  # seuil de la zone principale : 2
        self.assertEqual(d.zones["principale"], ANOMALIE)
        self.assertEqual(matricules(d.bloquees), ["5002"])

    def test_etat_des_lecteurs_illisible_personne_n_est_bloque(self):
        d = self.decider(lecteurs=None)
        self.assertEqual(set(d.zones.values()), {ILLISIBLE})
        self.assertEqual(d.bloquees, [])

    def test_jour_ferie_dans_une_seule_zone(self):
        d = self.decider(feries={"succursale": {JOUR}})
        self.assertEqual((d.zones["principale"], d.zones["succursale"]), (APPLIQUEE, FERIE))
        self.assertNotIn("5002", matricules(d.bloquees))

    def test_site_pas_encore_en_vigueur(self):
        cfg = config_essai(modifier=lambda c: c["sites"]["atelier"].update(regle_active=False))
        d = self.decider(cfg=cfg)
        self.assertEqual(d.sites["atelier"], INACTIVE)
        self.assertNotIn("0011", matricules(d.bloquees))

    def test_niveaux_absents_la_zone_n_est_pas_touchee(self):
        niveaux = {"Journee", "Retardataires"}
        d = self.decider(niveaux=niveaux)
        self.assertEqual(d.zones["succursale"], SANS_NIVEAUX)
        niveaux_du_plan = {n for ajouter, retirer, _ in d.plan(self.a, self.cfg) for n in (ajouter, retirer)}
        self.assertEqual(niveaux_du_plan, niveaux)

    def test_plan_des_changements(self):
        plan = self.decider().plan(self.a, self.cfg)
        self.assertEqual(plan, [
            ("Journee", "Retardataires", ["p01", "p10", "p03"]),
            ("Retardataires", "Journee", ["p02", "p11", "p99"]),
            ("Journee Succursale", "Retardataires Succursale", ["p51"]),
            ("Retardataires Succursale", "Journee Succursale", ["p52"]),
        ])

    def test_aller_retour_sur_disque(self):
        d = self.decider()
        relue = Decision.depuis_dict(d.vers_dict(PASSAGES), [p for p in PERSONNES if p.matricule != "0002"])
        self.assertEqual(matricules(relue.bloquees), ["0011", "0099", "5002"])  # fiche retirée depuis : ignorée
        self.assertEqual(matricules(relue.a_l_heure), matricules(d.a_l_heure))

    def test_points_d_attention(self):
        self.assertEqual(points_d_attention(self.decider(feries={"succursale": {JOUR}}), self.cfg), [])
        points = points_d_attention(self.decider(lecteurs=dict(LECTEURS, **{"L-ATELIER": False})), self.cfg)
        self.assertEqual(len(points), 1)
        self.assertIn("Atelier", points[0])


if __name__ == "__main__":
    unittest.main()
