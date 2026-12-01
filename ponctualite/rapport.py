"""Rapport du matin envoyé aux RH : un texte court par site, et deux classeurs Excel en pièce jointe."""
from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Sequence

from .calendrier import date_fr
from .classeur import CELLULE, JAUNE, ROUGE, VERT, Feuille, classeur
from .config import Config, Site
from .regle import (ANOMALIE, APPLIQUEE, FERIE, HORAIRES_LIBRES, HORS_LIGNE, ILLISIBLE, INACTIVE, SANS_NIVEAUX,
                    Affectation, Decision, Personne)

MOTIFS = {
    FERIE: "Jour férié : la règle n'a pas été appliquée.",
    INACTIVE: "La règle n'y est pas encore en vigueur.",
    HORS_LIGNE: "Le lecteur était hors ligne à l'heure limite : les chiffres peuvent être incomplets.",
    ILLISIBLE: "L'état des lecteurs n'a pas pu être lu dans le portail.",
    ANOMALIE: "Trop peu de passages sont arrivés du portail (anomalie probable).",
    SANS_NIVEAUX: "Les niveaux d'accès de ce site sont introuvables dans le portail.",
}
A_CLASSER = "À classer"


def heure_courte(limite: str) -> str:
    """« 07:30:59 » -> « 7h30 »."""
    t = datetime.time.fromisoformat(limite)
    return f"{t.hour}h{t.minute:02d}"


def heure_retard(limite: str) -> str:
    """« 07:30:59 » -> « 7h31 » : l'heure à partir de laquelle on est en retard."""
    instant = datetime.datetime.combine(datetime.date(2000, 1, 1), datetime.time.fromisoformat(limite))
    t = (instant + datetime.timedelta(seconds=1)).time()
    return f"{t.hour}h{t.minute:02d}"


def _du_site(personnes: list[Personne], affectations: dict[str, Affectation], site: str | None) -> list[Personne]:
    return [p for p in personnes if affectations[p.matricule].site == site]


def section_site(site: Site, decision: Decision, affectations: dict[str, Affectation], avant: str) -> str:
    a_l_heure = _du_site(decision.a_l_heure, affectations, site.nom)
    bloquees = _du_site(decision.bloquees, affectations, site.nom)
    epargnees = [(p, m) for p, m in decision.epargnees if affectations[p.matricule].site == site.nom]
    total = len(a_l_heure) + len(bloquees) + len(epargnees)
    if not total:
        return ""
    titre, statut = site.libelle.upper(), decision.sites[site.nom]
    if statut != APPLIQUEE:
        return (f"{titre}\n- Passées {avant} : {len(a_l_heure)} sur {total}\n"
                f"- {MOTIFS.get(statut, statut)} Personne n'y a été bloqué aujourd'hui.\n")
    par_departement = defaultdict(list)
    for p in sorted(bloquees, key=lambda p: p.matricule):
        a = affectations[p.matricule]
        par_departement[a.departement or "Département non renseigné"].append(
            f"  {p.matricule}  {p.nom}" + (f" – {a.remarque}" if a.remarque else ""))
    liste = "\n\n".join(f"{dep}\n" + "\n".join(lignes) for dep, lignes in sorted(par_departement.items()))
    libres = sum(1 for _, motif in epargnees if motif == HORAIRES_LIBRES)
    return (f"{titre}\n- Passées {avant}, accès ouvert toute la journée : {len(a_l_heure)}\n"
            + (f"- Horaires libres, non concernées : {libres}\n" if libres else "")
            + f"- Non passées {avant}, entrée par le lecteur fermée jusqu'à ce soir : {len(bloquees)}\n"
              "  (y compris les personnes absentes, en congé ou en mission)\n"
            + (f"\n{liste}\n" if liste else ""))


def rediger(decision: Decision, affectations: dict[str, Affectation], cfg: Config,
            echecs: Sequence[str] = (), veille: str | None = None) -> tuple[str, str]:
    """(sujet, corps) du rapport du matin."""
    avant = f"avant {heure_retard(cfg.heure_limite)}"
    sections = [section_site(s, decision, affectations, avant) for s in cfg.sites.values() if s.dans_rapport]
    toutes = decision.a_l_heure + decision.bloquees + [p for p, _ in decision.epargnees]
    a_classer = sorted(f"{p.matricule} {p.nom}" for p in toutes if affectations[p.matricule].site is None)
    sujet = f"Contrôle d'accès – situation de {heure_courte(cfg.heure_limite)} du {date_fr(decision.jour)}"
    corps = (f"Bonjour,\n\nVoici la situation de {heure_courte(cfg.heure_limite)} aux lecteurs, "
             f"ce {date_fr(decision.jour)}.\n\n"
             + "\n".join(s for s in sections if s) + "\n"
             + ("Fichiers joints : le détail des arrivées de ce matin et les derniers passages de la veille "
                f"({date_fr(veille)}), avec un onglet par site. Le lecteur ne distingue pas l'entrée de la sortie : "
                "le dernier passage n'est l'heure de départ que si la personne s'est présentée au lecteur en partant.\n\n"
                if veille else "Fichier joint : le détail des arrivées de ce matin, avec un onglet par site.\n\n")
             + "Pour rétablir aujourd'hui l'accès d'une personne, il suffit de répondre à ce message en indiquant "
               "son nom : la DSI s'en charge.\n"
             + (f"\nÀ classer : ces fiches ne figurent pas dans la liste du personnel. Merci d'indiquer à la DSI "
                f"leur site : {', '.join(a_classer)}.\n" if a_classer else "")
             + (f"\nAttention : des envois au portail ont échoué ({len(echecs)}) ; la DSI vérifie.\n" if echecs else "")
             + "\nMessage automatique du contrôle d'accès.\n")
    return sujet, corps


def _onglets(decision: Decision, affectations: dict[str, Affectation], cfg: Config):
    """(nom de l'onglet, site ou None, personnes) pour chaque site du rapport qui a du personnel."""
    toutes = decision.a_l_heure + decision.bloquees + [p for p, _ in decision.epargnees]
    onglets = [(s.libelle, s.nom, _du_site(toutes, affectations, s.nom)) for s in cfg.sites.values() if s.dans_rapport]
    onglets.append((A_CLASSER, None, _du_site(toutes, affectations, None)))
    return [(nom, site, personnes) for nom, site, personnes in onglets if personnes]


def classeur_arrivees(decision: Decision, affectations: dict[str, Affectation],
                      heures: dict[str, list[str]], cfg: Config) -> bytes:
    bloquees = {p.matricule for p in decision.bloquees}
    motifs = {p.matricule: m for p, m in decision.epargnees}
    note = (f"Identifications réussies aux lecteurs avant {heure_retard(cfg.heure_limite)} "
            f"(UTC{cfg.decalage_utc}), lues dans le portail de contrôle d'accès.")

    def statut(matricule: str, h: list[str]) -> str:
        if h:
            return "À l'heure"
        if matricule in bloquees:
            return "Non passé – accès fermé"
        return f"Non passé – non bloqué ({motifs.get(matricule, '')})"

    def couleur(ligne) -> int:
        return VERT if ligne[5] == "À l'heure" else ROUGE if ligne[5].endswith("accès fermé") else JAUNE

    feuilles, tous_passages = [], []
    for onglet, _, personnes in _onglets(decision, affectations, cfg):
        lignes = []
        for p in personnes:
            h, a = sorted(heures.get(p.matricule, [])), affectations[p.matricule]
            lignes.append([p.matricule, p.nom, a.departement, h[0][:5] if h else "", len(h), statut(p.matricule, h), a.remarque])
            tous_passages += [[x, p.matricule, p.nom, onglet, a.departement] for x in h]
        lignes.sort(key=lambda l: (l[3] == "", l[3], l[2], l[0]))  # par heure d'arrivée, les absents à la fin
        feuilles.append(Feuille(onglet, f"Arrivées – {onglet} – {date_fr(decision.jour)}", note,
                                ["Matricule", "Nom", "Département", "Arrivée", "Passages", "Statut", "Remarque"],
                                lignes, [11, 30, 30, 9, 10, 32, 34], couleur))
    feuilles.append(Feuille("Passages", f"Passages avant {heure_retard(cfg.heure_limite)} – {date_fr(decision.jour)}", note,
                            ["Heure", "Matricule", "Nom", "Site", "Département"], sorted(tous_passages), [10, 11, 30, 18, 30]))
    return classeur(feuilles)


def classeur_derniers_passages(veille: str, decision: Decision, affectations: dict[str, Affectation],
                               passages: dict[str, list[str]], cfg: Config) -> bytes:
    note = (f"Passages de la journée (UTC{cfg.decalage_utc}). Le lecteur ne distingue pas l'entrée de la sortie : "
            "le dernier passage n'est l'heure de départ que si la personne s'est présentée au lecteur en partant.")
    feuilles, tous_passages = [], []
    for onglet, _, personnes in _onglets(decision, affectations, cfg):
        lignes = []
        for p in personnes:
            h, a = sorted(passages.get(p.matricule, [])), affectations[p.matricule]
            lignes.append([p.matricule, p.nom, a.departement, h[0][:5] if h else "", h[-1][:5] if h else "", len(h),
                           a.remarque or ("" if h else "Aucun passage au lecteur")])
            tous_passages += [[x, p.matricule, p.nom, onglet, a.departement] for x in h]
        lignes.sort(key=lambda l: (l[4] == "", l[4], l[2], l[0]))  # par dernier passage, sans passage à la fin
        feuilles.append(Feuille(onglet, f"Derniers passages – {onglet} – {date_fr(veille)}", note,
                                ["Matricule", "Nom", "Département", "Premier passage", "Dernier passage", "Passages", "Observation"],
                                lignes, [11, 30, 30, 14, 14, 10, 30], lambda l: CELLULE if l[5] else JAUNE))
    feuilles.append(Feuille("Passages", f"Tous les passages – {date_fr(veille)}", note,
                            ["Heure", "Matricule", "Nom", "Site", "Département"], sorted(tous_passages), [10, 11, 30, 18, 30]))
    return classeur(feuilles)
