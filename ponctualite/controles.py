"""Contrôle nocturne de la qualité des fiches du portail.

Plusieurs services créent des fiches dans le portail (DSI, services généraux, sites distants) : chaque
nuit, les fiches ajoutées ou retirées depuis la veille sont signalées à la DSI, avec ce qui est à corriger
avant que la règle ne pénalise quelqu'un à tort (fiche sans photo, site non choisi, doublon probable).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import Config
from .regle import Affectation, Personne, sans_accents


@dataclass
class Signalement:
    nouvelles: list[tuple[Personne, Affectation, list[str]]] = field(default_factory=list)  # fiche, rattachement, à revoir
    retirees: list[tuple[str, str]] = field(default_factory=list)  # (matricule, nom)

    def __bool__(self) -> bool:
        return bool(self.nouvelles or self.retirees)


def a_revoir(p: Personne, a: Affectation, personnes: list[Personne], cfg: Config) -> list[str]:
    points = []
    if not re.fullmatch(cfg.format_matricule, p.matricule):
        points.append("matricule hors format")
    if a.site is None:
        points.append("site à choisir (groupe du portail)")
    else:
        plage = cfg.sites[a.site].plage_matricules
        if plage and not (p.matricule.isdigit() and plage[0] <= int(p.matricule) <= plage[1]):
            points.append(f"matricule hors de la plage du site ({plage[0]} à {plage[1]})")
    if not p.photo:
        points.append("pas de photo")
    homonymes = sorted(q.matricule for q in personnes
                       if q.matricule != p.matricule and sans_accents(q.nom) == sans_accents(p.nom))
    if homonymes:
        points.append("même nom que la fiche " + ", ".join(homonymes))
    return points


def comparer(personnes: list[Personne], connues: dict[str, str] | None,
             affectations: dict[str, Affectation], cfg: Config) -> Signalement:
    """Compare les fiches actuelles à celles de la nuit précédente (connues : matricule -> nom).

    À la première exécution (connues = None), la liste de référence est seulement créée : rien n'est signalé.
    """
    s = Signalement()
    if connues is None:
        return s
    actuelles = {p.matricule for p in personnes}
    for p in sorted(personnes, key=lambda p: p.matricule):
        if p.matricule not in connues:
            a = affectations[p.matricule]
            s.nouvelles.append((p, a, a_revoir(p, a, personnes, cfg)))
    s.retirees = sorted((m, nom) for m, nom in connues.items() if m not in actuelles)
    return s


def rediger(s: Signalement, cfg: Config, echecs: bool = False) -> str:
    lignes = []
    for p, a, points in s.nouvelles:
        site = cfg.sites[a.site].libelle if a.site else "non choisi"
        lignes.append(f"  {p.matricule}  {p.nom} – site : {site}, photo : {'oui' if p.photo else 'non'}"
                      + (f"\n        À revoir : {' ; '.join(points)}." if points else ""))
    texte = ""
    if s.nouvelles:
        texte += (f"Fiches ajoutées dans le portail depuis la nuit dernière ({len(s.nouvelles)}) :\n" + "\n".join(lignes) + "\n\n"
                  + ("Attention : le rattachement de cette nuit aux niveaux d'accès a connu des échecs (voir le journal).\n\n"
                     if echecs else "Elles ont été rattachées cette nuit au niveau d'accès normal de leur zone.\n\n"))
    if s.retirees:
        texte += f"Fiches retirées du portail ({len(s.retirees)}) : " + ", ".join(f"{m} {nom}" for m, nom in s.retirees) + ".\n"
    return texte.rstrip()
