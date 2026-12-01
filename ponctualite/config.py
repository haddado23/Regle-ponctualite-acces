"""Chargement et validation de la configuration.

Tout ce qui relève d'une décision de gestion (heure limite, sites concernés, seuils des garde-fous,
destinataires du rapport) est dans le fichier de configuration : le code ne contient aucune valeur
propre à une entreprise. Voir config.exemple.json.
"""
from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass

# Politique d'un site quand l'un de ses lecteurs est hors ligne à l'heure limite
SUSPENDRE_ZONE = "suspendre_zone"  # la règle n'est appliquée nulle part dans la zone (site principal)
EPARGNER_SITE = "epargner_site"  # seul le personnel du site est épargné (site secondaire)


class ErreurConfiguration(ValueError):
    """Configuration incomplète ou incohérente : le programme refuse de démarrer."""


@dataclass(frozen=True)
class Zone:
    """Portes régies par une même paire de niveaux d'accès et un même calendrier (par exemple, un pays)."""

    nom: str
    niveau_normal: str  # accès toute la journée
    niveau_retard: str  # entrée possible seulement avant l'heure limite
    jours_feries: str  # fichier texte : une date AAAA-MM-JJ par ligne, « # » pour les commentaires
    seuil_min_passages: int = 1  # en dessous, anomalie probable : la règle n'est pas appliquée


@dataclass(frozen=True)
class Site:
    """Lieu de travail rattaché à une zone, avec ses lecteurs et sa politique en cas de panne."""

    nom: str
    libelle: str
    zone: str
    lecteurs: tuple[str, ...] = ()
    regle_active: bool = True  # permet une mise en route progressive, site par site
    lecteur_hors_ligne: str = EPARGNER_SITE
    dans_rapport: bool = True
    groupes_portail: tuple[str, ...] = ()  # groupes du portail qui désignent ce site
    plage_matricules: tuple[int, int] | None = None  # matricules réservés au site


@dataclass(frozen=True)
class Config:
    hote_portail: str
    fichier_cles: str
    heure_limite: str  # « 07:30:59 » : un passage à 7 h 30 pile compte comme à l'heure
    decalage_utc: str  # « +00:00 » : fuseau des sites, utilisé pour interroger le portail
    zones: dict[str, Zone]
    sites: dict[str, Site]
    zone_par_defaut: str  # zone des fiches qu'aucune source ne rattache à un site
    fichier_personnel: str
    repertoire_donnees: str
    journal: str
    repertoire_demandes: str
    repertoire_traitees: str
    expediteur: str
    dsi: str
    rapport_a: tuple[str, ...]
    rapport_cache: tuple[str, ...] = ()
    commande_envoi: tuple[str, ...] = ("/usr/bin/msmtp", "-t")
    matricules_exclus: frozenset[str] = frozenset()  # fiches techniques du portail, pas des salariés
    format_matricule: str = r"\d{4}"

    def fuseau(self) -> datetime.timezone:
        signe = -1 if self.decalage_utc.startswith("-") else 1
        heures, minutes = self.decalage_utc.lstrip("+-").split(":")
        return datetime.timezone(signe * datetime.timedelta(hours=int(heures), minutes=int(minutes)))

    def aujourdhui(self) -> str:
        return datetime.datetime.now(self.fuseau()).date().isoformat()


def depuis_dict(d: dict) -> Config:
    """Construit et vérifie la configuration à partir du contenu du fichier JSON."""
    try:
        zones = {nom: Zone(nom=nom, **z) for nom, z in d["zones"].items()}
        sites = {}
        for nom, s in d["sites"].items():
            s = dict(s)
            s["lecteurs"] = tuple(s.get("lecteurs", ()))
            s["groupes_portail"] = tuple(s.get("groupes_portail", ()))
            if s.get("plage_matricules") is not None:
                s["plage_matricules"] = tuple(s["plage_matricules"])
            sites[nom] = Site(nom=nom, **s)
        portail, rep, mail = d["portail"], d["repertoires"], d["messagerie"]
        cfg = Config(
            hote_portail=portail["hote"],
            fichier_cles=portail["fichier_cles"],
            heure_limite=d["heure_limite"],
            decalage_utc=d.get("decalage_utc", "+00:00"),
            zones=zones,
            sites=sites,
            zone_par_defaut=d["zone_par_defaut"],
            fichier_personnel=d["fichier_personnel"],
            repertoire_donnees=rep["donnees"],
            journal=rep["journal"],
            repertoire_demandes=rep["demandes"],
            repertoire_traitees=rep["traitees"],
            expediteur=mail["expediteur"],
            dsi=mail["dsi"],
            rapport_a=tuple(mail["rapport_a"]),
            rapport_cache=tuple(mail.get("rapport_cache", ())),
            commande_envoi=tuple(mail.get("commande_envoi", ("/usr/bin/msmtp", "-t"))),
            matricules_exclus=frozenset(d.get("matricules_exclus", ())),
            format_matricule=d.get("format_matricule", r"\d{4}"),
        )
    except (KeyError, TypeError, AttributeError) as e:
        raise ErreurConfiguration(f"clé manquante ou mal formée : {e}") from None
    verifier(cfg)
    return cfg


def verifier(cfg: Config) -> None:
    """Refuse une configuration incohérente plutôt que d'appliquer une règle fausse."""
    erreurs = []
    try:
        datetime.time.fromisoformat(cfg.heure_limite)
    except ValueError:
        erreurs.append(f"heure limite invalide : {cfg.heure_limite!r} (HH:MM:SS attendu)")
    if not re.fullmatch(r"[+-]\d{2}:\d{2}", cfg.decalage_utc):
        erreurs.append(f"décalage UTC invalide : {cfg.decalage_utc!r} (+HH:MM attendu)")
    if cfg.zone_par_defaut not in cfg.zones:
        erreurs.append(f"zone par défaut inconnue : {cfg.zone_par_defaut!r}")
    for z in cfg.zones.values():
        if z.niveau_normal == z.niveau_retard:
            erreurs.append(f"zone {z.nom!r} : les deux niveaux d'accès doivent être distincts")
        if z.seuil_min_passages < 0:
            erreurs.append(f"zone {z.nom!r} : seuil négatif")
    for s in cfg.sites.values():
        if s.zone not in cfg.zones:
            erreurs.append(f"site {s.nom!r} : zone inconnue {s.zone!r}")
        if s.lecteur_hors_ligne not in (SUSPENDRE_ZONE, EPARGNER_SITE):
            erreurs.append(f"site {s.nom!r} : politique hors ligne inconnue {s.lecteur_hors_ligne!r}")
        if s.plage_matricules is not None and (len(s.plage_matricules) != 2 or s.plage_matricules[0] > s.plage_matricules[1]):
            erreurs.append(f"site {s.nom!r} : plage de matricules invalide {s.plage_matricules!r}")
    if erreurs:
        raise ErreurConfiguration(" ; ".join(erreurs))


def charger(chemin: str) -> Config:
    with open(chemin, encoding="utf-8") as f:
        return depuis_dict(json.load(f))


def lire_personnel(chemin: str) -> dict | None:
    """Liste du personnel exportée par les RH : matricule -> {site, departement, remarque, horaires_libres}.

    Renvoie None si le fichier est absent ou illisible : la règle s'applique quand même, les sites
    étant alors déduits du portail seul.
    """
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
