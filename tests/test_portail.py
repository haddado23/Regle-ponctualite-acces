"""Client du portail : ordre ajout puis retrait, reprises réseau, pagination."""
import unittest
import urllib.error

from ponctualite.portail import ErreurPortail, Portail


class FauxTransport:
    """Répond selon le chemin appelé et garde la trace des appels."""

    def __init__(self, reponses=None, refuser=()):
        self.reponses, self.refuser, self.appels = reponses or {}, set(refuser), []

    def __call__(self, chemin, corps, jeton):
        self.appels.append((chemin, corps))
        operation = chemin.rsplit("/", 1)[-1]
        if operation in self.refuser:
            return {"errorCode": "VMS001", "message": "refusé"}
        reponse = self.reponses.get(chemin, {"errorCode": "0", "data": {}})
        return reponse(corps) if callable(reponse) else reponse


def portail(transport):
    return Portail(transport, pause=0, attente=0)


class TestBasculer(unittest.TestCase):
    def test_ajout_avant_retrait(self):
        t = FauxTransport()
        self.assertEqual(portail(t).basculer(["a", "b"], "N1", "R1"), [])
        self.assertEqual([c.rsplit("/", 1)[-1] for c, _ in t.appels], ["add", "delete"])
        self.assertEqual(t.appels[0][1]["personList"][0]["accessLevelIdList"], ["N1"])
        self.assertIs(t.appels[1][1]["personList"][0]["deleteAll"], False)  # les autres niveaux sont conservés

    def test_pas_de_retrait_si_l_ajout_echoue(self):
        t = FauxTransport(refuser={"add"})
        echecs = portail(t).basculer(["a"], "N1", "R1")
        self.assertEqual(len(echecs), 1)
        self.assertEqual([c.rsplit("/", 1)[-1] for c, _ in t.appels], ["add"])

    def test_lots_de_dix_personnes(self):
        t = FauxTransport()
        portail(t).basculer([str(i) for i in range(25)], "N1", "R1")
        self.assertEqual([len(corps["personList"]) for _, corps in t.appels], [10, 10, 10, 10, 5, 5])

    def test_mode_essai_n_appelle_rien(self):
        t = FauxTransport()
        portail(t).basculer(["a"], "N1", "R1", essai=True)
        self.assertEqual(t.appels, [])


class TestLectures(unittest.TestCase):
    def test_reprises_puis_erreur_reseau(self):
        appels = []

        def en_panne(chemin, corps, jeton):
            appels.append(chemin)
            raise urllib.error.URLError("hors d'atteinte")

        reponse = portail(en_panne).appel("/x", {})
        self.assertEqual(reponse["errorCode"], "réseau")
        self.assertEqual(len(appels), 3)

    def test_lecture_indispensable_refusee(self):
        t = FauxTransport({"/api/hccgw/acspm/v1/accesslevel/list": {"errorCode": "OPEN001"}})
        with self.assertRaises(ErreurPortail):
            portail(t).niveaux()

    def test_personnes_paginees_avec_groupes_et_exclusions(self):
        fiches = [{"personInfo": {"personId": f"id{i}", "personCode": f"000{i}", "firstName": "Prénom", "lastName": str(i),
                                  "groupId": "g1" if i == 1 else "", "headPicUrl": "x" if i < 3 else ""}} for i in range(1, 4)]
        pages = lambda corps: {"errorCode": "0", "data": {"personList": fiches[(corps["pageIndex"] - 1) * 2:corps["pageIndex"] * 2]}}
        t = FauxTransport({"/api/hccgw/person/v1/persons/list": pages,
                           "/api/hccgw/person/v1/groups/search": {"errorCode": "0", "data": {"personGroupList": [
                               {"groupId": "g1", "groupName": "Succursale"}]}}})
        p = portail(t)
        p.TAILLE_PAGE = 2
        personnes = p.personnes(exclus=frozenset({"0002"}))
        self.assertEqual([x.matricule for x in personnes], ["0001", "0003"])
        self.assertEqual((personnes[0].groupe, personnes[0].photo, personnes[1].photo), ("Succursale", True, False))

    def test_groupes_illisibles_la_regle_continue(self):
        t = FauxTransport({"/api/hccgw/person/v1/persons/list": {"errorCode": "0", "data": {"personList": []}},
                           "/api/hccgw/person/v1/groups/search": {"errorCode": "VMS500"}})
        p = portail(t)
        self.assertEqual(p.personnes(), [])
        self.assertEqual(len(p.avertissements), 1)

    def test_etat_des_lecteurs(self):
        appareils = [{"id": "L1", "category": "accessControllerDevice", "onlineStatus": 1},
                     {"id": "L2", "category": "accessControllerDevice", "onlineStatus": 0},
                     {"id": "C1", "category": "camera", "onlineStatus": 1}]
        t = FauxTransport({"/api/hccgw/resource/v1/devices/get": {"errorCode": "0", "data": {"device": appareils}}})
        self.assertEqual(portail(t).lecteurs(), {"L1": True, "L2": False})
        self.assertIsNone(portail(FauxTransport({"/api/hccgw/resource/v1/devices/get": {"errorCode": "X"}})).lecteurs())


if __name__ == "__main__":
    unittest.main()
