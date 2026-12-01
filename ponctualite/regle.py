"""Cœur de la règle : décider, pour un jour donné, qui garde l'accès et qui passe en « retardataire ».

Ce module ne fait ni appel réseau ni écriture : il se teste hors ligne (tests/test_regle.py).
Principe directeur : en cas de doute (panne, données incomplètes, jour férié), personne n'est bloqué.
"""
from __future__ import annotations

import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from .config import SUSPENDRE_ZONE, Config

# Statut d'une zone ou d'un site pour la journée ; seul APPLIQUEE conduit à bloquer quelqu'un.
APPLIQUEE = "appliquée"
FERIE = "jour férié"
INACTIVE = "pas encore en vigueur"
HORS_LIGNE = "lecteur hors ligne"
ILLISIBLE = "état des lecteurs illisible"
ANOMALIE = "trop peu de passages"
SANS_NIVEAUX = "niveaux d'accès absents du portail"
HORAIRES_LIBRES = "horaires libres"  # motif individuel, décidé par les RH


@dataclass(frozen=True)
class Personne:
    """Fiche d'une personne dans le portail de contrôle d'accès."""

    id: str  # identifiant interne du portail
    matricule: str
    nom: str
    groupe: str = ""  # groupe choisi dans le portail
    photo: bool = False  # visage enregistré (indispensable au lecteur)


@dataclass(frozen=True)
class Affectation:
    """Rattachement d'une fiche à une zone et, quand on le connaît, à un site."""

    zone: str
    site: str | None = None
    departement: str = ""
    remarque: str = ""
    horaires_libres: bool = False
    dans_liste_rh: bool = True


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn").lower().strip()


def affecter(personne: Personne, personnel: dict, cfg: Config) -> Affectation:
    """Zone et site d'une fiche du portail.

    Ordre de priorité : la liste du personnel exportée par les RH, puis le groupe choisi dans le
    portail, puis la plage de matricules du site. Une fiche qu'aucune source ne rattache reste dans
    la zone par défaut avec un site inconnu : elle est soumise à la règle et signalée « à classer ».
    """
    info = personnel.get(personne.matricule)
    if info and info.get("site") in cfg.sites:
        site = cfg.sites[info["site"]]
        return Affectation(site.zone, site.nom, info.get("departement", ""), info.get("remarque", ""),
                           bool(info.get("horaires_libres")))
    hors_rh = "Fiche absente de la liste RH"
    groupe = sans_accents(personne.groupe)
    for site in cfg.sites.values():
        if groupe and groupe in {sans_accents(g) for g in site.groupes_portail}:
            return Affectation(site.zone, site.nom, remarque=hors_rh, dans_liste_rh=False)
    if personne.matricule.isdigit():
        n = int(personne.matricule)
        for site in cfg.sites.values():
            if site.plage_matricules and site.plage_matricules[0] <= n <= site.plage_matricules[1]:
                return Affectation(site.zone, site.nom, remarque=hors_rh, dans_liste_rh=False)
    return Affectation(cfg.zone_par_defaut, None, remarque="Site à préciser", dans_liste_rh=False)


@dataclass
class Decision:
    """Résultat de la règle pour une journée."""

    jour: str
    zones: dict[str, str]  # zone -> statut
    sites: dict[str, str]  # site -> statut
    a_l_heure: list[Personne] = field(default_factory=list)
    epargnees: list[tuple[Personne, str]] = field(default_factory=list)  # non passées, non bloquées (motif)
    bloquees: list[Personne] = field(default_factory=list)

    def plan(self, affectations: dict[str, Affectation], cfg: Config) -> list[tuple[str, str, list[str]]]:
        """Changements à faire dans le portail : (niveau à ajouter, niveau à retirer, identifiants).

        Les personnes passées à l'heure ou épargnées sont remises sur le niveau normal, au cas où la
        remise à zéro de la nuit aurait échoué ; les autres passent sur le niveau « retardataires ».
        Les zones dont les niveaux manquent dans le portail ne sont pas touchées.
        """
        ouvrir, fermer = defaultdict(list), defaultdict(list)
        for p in self.a_l_heure + [p for p, _ in self.epargnees]:
            ouvrir[affectations[p.matricule].zone].append(p.id)
        for p in self.bloquees:
            fermer[affectations[p.matricule].zone].append(p.id)
        plan = []
        for z in cfg.zones.values():
            if self.zones.get(z.nom) == SANS_NIVEAUX:
                continue
            if ouvrir[z.nom]:
                plan.append((z.niveau_normal, z.niveau_retard, ouvrir[z.nom]))
            if fermer[z.nom]:
                plan.append((z.niveau_retard, z.niveau_normal, fermer[z.nom]))
        return plan

    def vers_dict(self, heures: dict[str, list[str]]) -> dict:
        """Forme enregistrée sur disque, relue par le rapport et par la page d'état."""
        return {
            "jour": self.jour,
            "zones": self.zones,
            "sites": self.sites,
            "a_l_heure": sorted(p.matricule for p in self.a_l_heure),
            "epargnees": {p.matricule: motif for p, motif in self.epargnees},
            "bloquees": sorted(p.matricule for p in self.bloquees),
            "heures": heures,
        }

    @classmethod
    def depuis_dict(cls, d: dict, personnes: list[Personne]) -> "Decision":
        """Reconstitue la décision du matin avec les fiches actuelles (les fiches retirées depuis sont ignorées)."""
        fiches = {p.matricule: p for p in personnes}
        return cls(
            d["jour"], d["zones"], d["sites"],
            [fiches[m] for m in d["a_l_heure"] if m in fiches],
            [(fiches[m], motif) for m, motif in d["epargnees"].items() if m in fiches],
            [fiches[m] for m in d["bloquees"] if m in fiches],
        )


def decider(jour: str, cfg: Config, personnes: list[Personne], affectations: dict[str, Affectation],
            passages: dict[str, list[str]], lecteurs: dict[str, bool] | None,
            feries: dict[str, set[str]], niveaux: set[str]) -> Decision:
    """Applique la règle du jour.

    passages : matricule -> heures des identifications réussies avant l'heure limite
    lecteurs : identifiant du lecteur -> en ligne, ou None si l'état n'a pas pu être lu
    feries   : zone -> dates des jours fériés
    niveaux  : noms des niveaux d'accès présents dans le portail
    """

    def en_ligne(lecteur: str) -> bool:
        return bool(lecteurs and lecteurs.get(lecteur, False))  # lecteur inconnu du portail = hors ligne

    def zone_de(matricule: str) -> str:
        a = affectations.get(matricule)
        return a.zone if a else cfg.zone_par_defaut

    # 1. Garde-fous par zone : la règle n'est appliquée que si l'on peut se fier aux données du matin.
    zones = {}
    for z in cfg.zones.values():
        sites_actifs = [s for s in cfg.sites.values() if s.zone == z.nom and s.regle_active]
        if not {z.niveau_normal, z.niveau_retard} <= niveaux:
            zones[z.nom] = SANS_NIVEAUX
        elif jour in feries.get(z.nom, set()):
            zones[z.nom] = FERIE
        elif lecteurs is None:
            zones[z.nom] = ILLISIBLE
        elif any(not en_ligne(l) for s in sites_actifs if s.lecteur_hors_ligne == SUSPENDRE_ZONE for l in s.lecteurs):
            zones[z.nom] = HORS_LIGNE
        elif sum(1 for m in passages if zone_de(m) == z.nom) < z.seuil_min_passages:
            zones[z.nom] = ANOMALIE
        else:
            zones[z.nom] = APPLIQUEE

    # 2. Statut de chaque site : celui de sa zone, sauf mise en route progressive ou lecteur du site en panne.
    sites = {}
    for s in cfg.sites.values():
        if zones[s.zone] != APPLIQUEE:
            sites[s.nom] = zones[s.zone]
        elif not s.regle_active:
            sites[s.nom] = INACTIVE
        elif any(not en_ligne(l) for l in s.lecteurs):
            sites[s.nom] = HORS_LIGNE
        else:
            sites[s.nom] = APPLIQUEE

    # 3. Sort de chaque personne.
    decision = Decision(jour, zones, sites)
    for p in personnes:
        a = affectations[p.matricule]
        statut = sites[a.site] if a.site else zones[a.zone]
        if p.matricule in passages:
            decision.a_l_heure.append(p)
        elif a.horaires_libres:
            decision.epargnees.append((p, HORAIRES_LIBRES))
        elif statut != APPLIQUEE:
            decision.epargnees.append((p, statut))
        else:
            decision.bloquees.append(p)
    return decision


def points_d_attention(decision: Decision, cfg: Config) -> list[str]:
    """Situations à vérifier par la DSI : la règle n'a pas été appliquée là où elle aurait dû l'être."""
    points = []
    for nom, statut in decision.zones.items():
        if statut not in (APPLIQUEE, FERIE):
            points.append(f"Zone « {nom} » : {statut}. Règle non appliquée, personne n'y est bloqué.")
    for s in cfg.sites.values():
        if decision.zones[s.zone] == APPLIQUEE and decision.sites[s.nom] == HORS_LIGNE:
            points.append(f"Site « {s.libelle} » : lecteur hors ligne, personnel du site non bloqué. "
                          "À vérifier : alimentation et connexion du lecteur.")
    return points
