"""Jours ouvrés, jours fériés et dates en toutes lettres."""
from __future__ import annotations

import datetime

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def lire_feries(fichier: str) -> set[str]:
    """Dates AAAA-MM-JJ du fichier (une par ligne, « # » pour les commentaires).

    Un fichier absent donne un calendrier vide : la règle s'applique, et le rapport du jour
    permet aux RH de signaler l'oubli.
    """
    try:
        with open(fichier, encoding="utf-8") as f:
            return {ligne.split("#")[0].strip() for ligne in f if ligne.split("#")[0].strip()}
    except OSError:
        return set()


def est_week_end(jour: str) -> bool:
    return datetime.date.fromisoformat(jour).weekday() >= 5


def veille_ouvree(jour: str, feries: set[str]) -> str:
    """Dernier jour travaillé avant `jour`.

    Le samedi compte (des équipes y assurent une permanence), pas le dimanche ni les jours fériés.
    """
    d = datetime.date.fromisoformat(jour)
    for _ in range(10):
        d -= datetime.timedelta(days=1)
        if d.weekday() != 6 and d.isoformat() not in feries:
            break
    return d.isoformat()


def date_fr(jour: str) -> str:
    """« 2026-12-01 » -> « mardi 1 décembre 2026 »."""
    d = datetime.date.fromisoformat(jour)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year}"
