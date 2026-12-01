"""Données d'essai communes : une configuration à deux zones et trois sites, des fiches fictives, un faux portail."""
from __future__ import annotations

import copy
import sys

from ponctualite.config import depuis_dict
from ponctualite.regle import Personne, affecter

JOUR = "2026-12-01"  # un mardi

NIVEAUX = {"Journee": "N1", "Retardataires": "R1", "Journee Succursale": "N2", "Retardataires Succursale": "R2"}

PERSONNES = [
    Personne("p01", "0001", "Ama Exemple", photo=True),
    Personne("p02", "0002", "Kofi Exemple", photo=True),
    Personne("p03", "0003", "Esi Exemple", photo=True),
    Personne("p10", "0010", "Yao Exemple", photo=True),
    Personne("p11", "0011", "Afi Exemple", photo=True),
    Personne("p51", "5001", "Issa Exemple", groupe="Succursale", photo=True),  # absente de la liste RH : rattachée par son groupe
    Personne("p52", "5002", "Awa Exemple", photo=True),  # absente de la liste RH : rattachée par sa plage de matricules
    Personne("p99", "0099", "Nouvelle Fiche"),  # absente de la liste RH, sans groupe : à classer
]

PERSONNEL = {
    "0001": {"site": "siege", "departement": "Comptabilité"},
    "0002": {"site": "siege", "departement": "Logistique"},
    "0003": {"site": "siege", "departement": "Direction", "horaires_libres": True},
    "0010": {"site": "atelier", "departement": "Atelier"},
    "0011": {"site": "atelier", "departement": "Atelier", "remarque": "En formation cette semaine"},
}

PASSAGES = {"0001": ["07:12:40"], "0010": ["07:25:03", "07:26:10"], "5001": ["07:05:00"]}
LECTEURS = {"L-SIEGE": True, "L-ATELIER": True, "L-SUCC": True}


def config_dict(tmp: str = "/tmp/ponctualite-essai") -> dict:
    return {
        "portail": {"hote": "portail.exemple", "fichier_cles": f"{tmp}/cles.json"},
        "heure_limite": "07:30:59",
        "zone_par_defaut": "principale",
        "zones": {
            "principale": {"niveau_normal": "Journee", "niveau_retard": "Retardataires",
                           "jours_feries": f"{tmp}/feries_principale.txt", "seuil_min_passages": 2},
            "succursale": {"niveau_normal": "Journee Succursale", "niveau_retard": "Retardataires Succursale",
                           "jours_feries": f"{tmp}/feries_succursale.txt", "seuil_min_passages": 1},
        },
        "sites": {
            "siege": {"libelle": "Siège", "zone": "principale", "lecteurs": ["L-SIEGE"], "lecteur_hors_ligne": "suspendre_zone"},
            "atelier": {"libelle": "Atelier", "zone": "principale", "lecteurs": ["L-ATELIER"]},
            "succursale": {"libelle": "Succursale", "zone": "succursale", "lecteurs": ["L-SUCC"],
                           "groupes_portail": ["Succursale"], "plage_matricules": [5001, 5999]},
        },
        "fichier_personnel": f"{tmp}/personnel.json",
        "repertoires": {"donnees": f"{tmp}/donnees", "journal": f"{tmp}/journal.log",
                        "demandes": f"{tmp}/demandes", "traitees": f"{tmp}/traitees"},
        "messagerie": {
            "expediteur": "Contrôle d'accès <noreply@exemple.org>",
            "dsi": "dsi@exemple.org",
            "rapport_a": ["rh@exemple.org"],
            "rapport_cache": ["direction@exemple.org"],
            # faux relais : chaque message est déposé dans le répertoire « envoyes »
            "commande_envoi": [sys.executable, "-c",
                               "import os, sys, time; os.makedirs(sys.argv[1], exist_ok=True); "
                               "open(os.path.join(sys.argv[1], f'{time.time_ns()}.eml'), 'wb').write(sys.stdin.buffer.read())",
                               f"{tmp}/envoyes"],
        },
    }


def config_essai(tmp: str = "/tmp/ponctualite-essai", modifier=None):
    d = copy.deepcopy(config_dict(tmp))
    if modifier:
        modifier(d)
    return depuis_dict(d)


def affectations(cfg, personnes=PERSONNES, personnel=PERSONNEL):
    return {p.matricule: affecter(p, personnel, cfg) for p in personnes}


class FauxPortail:
    """Remplace le portail : mêmes méthodes, données fixées, changements de niveaux enregistrés."""

    def __init__(self, personnes=PERSONNES, passages=PASSAGES, lecteurs=LECTEURS, niveaux=NIVEAUX, passages_veille=None):
        self._personnes, self._passages, self._lecteurs = list(personnes), passages, lecteurs
        self._niveaux, self._veille = dict(niveaux), passages_veille or {}
        self.avertissements: list[str] = []
        self.bascules: list[tuple[list[str], str, str]] = []

    def niveaux(self):
        return dict(self._niveaux)

    def personnes(self, exclus=frozenset()):
        return [p for p in self._personnes if p.matricule not in exclus]

    def passages(self, jour, fin, decalage="+00:00"):
        return self._veille if fin == "23:59:59" else self._passages

    def lecteurs(self):
        return self._lecteurs

    def basculer(self, ids, ajouter, retirer, essai=False):
        if not essai:
            self.bascules.append((list(ids), ajouter, retirer))
        return []
