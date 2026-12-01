"""Journal d'audit : chaque action (règle appliquée, déblocage, courriel, arrêt) y laisse une ligne horodatée."""
from __future__ import annotations

import datetime
import os
from typing import Callable


class Journal:
    def __init__(self, chemin: str | None = None, sortie: Callable[[str], None] = print):
        self.chemin, self.sortie = chemin, sortie

    def __call__(self, message: str) -> None:
        ligne = f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M:%S}Z {message}"
        self.sortie(ligne)
        if not self.chemin:
            return
        try:
            os.makedirs(os.path.dirname(self.chemin) or ".", exist_ok=True)
            with open(self.chemin, "a", encoding="utf-8") as f:
                f.write(ligne + "\n")
        except OSError:
            pass  # le journal ne doit jamais empêcher la règle de s'exécuter
