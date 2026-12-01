"""Règle de ponctualité appliquée à un système de contrôle d'accès biométrique.

Chaque jour ouvré, à l'heure limite, les personnes passées à un lecteur gardent leur accès pour la
journée ; les autres ne peuvent plus entrer par le lecteur jusqu'à la remise à zéro de la nuit, sauf
déblocage par la DSI avec l'accord des RH. Voir README.md.
"""

__version__ = "1.0.0"
