"""Déblocage d'une personne pour la journée, décidé par la DSI avec l'accord des RH.

Les demandes arrivent en ligne de commande, ou sont déposées par une page web interne sous forme de
petits fichiers JSON dans un répertoire. Séparation des droits : la page web ne peut que déposer une
demande ; seul le service (root), qui détient les clés du portail, la vérifie puis l'exécute.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import time
from typing import Callable

from .config import Config
from .portail import Portail
from .regle import Affectation, Personne, sans_accents

TAILLE_MAX = 2000  # octets lus au plus dans une demande


def lire_demande(chemin: str) -> tuple[str, str] | None:
    """(matricule, demandeur) d'une demande valide, None sinon.

    Refuse les liens symboliques (O_NOFOLLOW), ne se bloque pas sur un fichier spécial (O_NONBLOCK),
    lit au plus TAILLE_MAX octets et n'accepte qu'un matricule numérique.
    """
    if not chemin.endswith(".json"):
        return None
    try:
        fd = os.open(chemin, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as f:
            demande = json.loads(f.read(TAILLE_MAX))
        matricule = str(demande.get("matricule", ""))
        demandeur = re.sub(r"[^\w.@-]", "", str(demande.get("par", "")))[:80]
    except (OSError, ValueError, AttributeError):
        return None
    return (matricule, demandeur) if re.fullmatch(r"\d{1,10}", matricule) else None


def debloquer(portail: Portail, cfg: Config, personnes: list[Personne], affectations: dict[str, Affectation],
              niveaux: dict[str, str], matricule: str, par: str, journal: Callable[[str], None]) -> str:
    """Remet une personne sur le niveau normal de sa zone jusqu'à la remise à zéro de la nuit."""
    p = next((p for p in personnes if p.matricule == matricule), None)
    if p is None:
        journal(f"déblocage de {matricule} demandé par {par} : matricule introuvable dans le portail")
        return "introuvable"
    zone = cfg.zones[affectations[matricule].zone]
    if not {zone.niveau_normal, zone.niveau_retard} <= set(niveaux):
        journal(f"déblocage de {matricule} demandé par {par} : niveaux de la zone « {zone.nom} » introuvables")
        return "échec"
    echecs = portail.basculer([p.id], niveaux[zone.niveau_normal], niveaux[zone.niveau_retard])
    journal(f"déblocage de {matricule} ({p.nom}) demandé par {par} : "
            + (f"ÉCHEC {echecs}" if echecs else f"remis sur « {zone.niveau_normal} » jusqu'à la nuit"))
    if echecs:
        return "échec"
    enregistrer(cfg, {"matricule": matricule, "nom": p.nom, "par": par,
                      "a": datetime.datetime.now(cfg.fuseau()).strftime("%H:%M:%S")})
    return "débloqué"


def enregistrer(cfg: Config, entree: dict) -> None:
    """Trace des déblocages du jour, affichée par la page d'état et utile aux RH."""
    os.makedirs(cfg.repertoire_donnees, exist_ok=True)
    chemin = os.path.join(cfg.repertoire_donnees, f"deblocages-{cfg.aujourdhui()}.json")
    try:
        with open(chemin, encoding="utf-8") as f:
            liste = json.load(f)
    except (OSError, ValueError):
        liste = []
    liste.append(entree)
    temporaire = chemin + ".tmp"
    with open(temporaire, "w", encoding="utf-8") as f:
        json.dump(liste, f, ensure_ascii=False, indent=1)
    os.replace(temporaire, chemin)


def en_attente(repertoire: str) -> list[str]:
    if not os.path.isdir(repertoire):
        return []
    return sorted(n for n in os.listdir(repertoire) if not n.startswith("."))


def traiter(repertoire: str, traitees: str, executer: Callable[[str, str], str], journal: Callable[[str], None]) -> None:
    """Traite chaque demande déposée, puis l'archive avec son résultat dans le nom du fichier."""
    os.makedirs(traitees, mode=0o700, exist_ok=True)
    for nom in en_attente(repertoire):
        chemin = os.path.join(repertoire, nom)
        demande = lire_demande(chemin)
        if demande:
            resultat = executer(demande[0], f"{demande[1]} (page web)")
        else:
            resultat = "demande invalide"
            journal(f"demande « {nom[:40]} » rejetée : invalide")
        etiquette = re.sub(r"[^a-z0-9]+", "_", sans_accents(resultat))  # nom de fichier en ASCII
        nom_sur = re.sub(r"[^\w.-]", "_", nom)[:60]
        archive = f"{time.strftime('%Y%m%d-%H%M%S')}-{etiquette}-{nom_sur}"
        os.replace(chemin, os.path.join(traitees, archive))
