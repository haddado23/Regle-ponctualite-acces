"""Point d'entrée : python3 -m ponctualite ACTION [options].

Actions, planifiées par cron (voir README) :
  matin       juste après l'heure limite, du lundi au vendredi : applique la règle
  rapport     une demi-heure plus tard : envoie le rapport aux RH
  nuit        chaque nuit : remet tout le monde sur le niveau normal et contrôle les fiches
  autoriser   MATRICULE : rétablit l'accès d'une personne pour la journée
  demandes    traite les demandes de déblocage déposées par la page web interne
  etat        affiche la décision du jour
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

from . import controles, deblocage
from .calendrier import est_week_end, lire_feries, veille_ouvree
from .config import Config, ErreurConfiguration, charger, lire_personnel
from .journal import Journal
from .messagerie import composer, envoyer
from .portail import ErreurPortail, Portail, transport_https
from .rapport import classeur_arrivees, classeur_derniers_passages, rediger
from .regle import Affectation, Decision, Personne, affecter, decider, points_d_attention


class Arret(Exception):
    """Arrêt volontaire : la DSI est prévenue, la remise à zéro de la nuit rouvre l'accès à tous."""


def lire_json(chemin: str):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def ecrire_json(chemin: str, donnees) -> None:
    """Écriture atomique : un lecteur (la page d'état) ne voit jamais un fichier à moitié écrit."""
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin + ".tmp", "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=1)
    os.replace(chemin + ".tmp", chemin)


class Application:
    def __init__(self, cfg: Config, journal, portail: Portail | None = None):
        self.cfg, self.journal, self._portail = cfg, journal, portail

    # --- données ----------------------------------------------------------------------------
    def portail(self) -> Portail:
        if self._portail is None:
            cles = lire_json(self.cfg.fichier_cles)
            if not cles:
                raise Arret(f"clés du portail illisibles ({self.cfg.fichier_cles})")
            portail = Portail(transport_https(self.cfg.hote_portail))
            portail.connecter(cles["appKey"], cles["secretKey"])
            self._portail = portail
        return self._portail

    def feries(self) -> dict[str, set[str]]:
        return {z.nom: lire_feries(z.jours_feries) for z in self.cfg.zones.values()}

    def chome_partout(self, jour: str, feries: dict[str, set[str]]) -> bool:
        return est_week_end(jour) or all(jour in f for f in feries.values())

    def fiches(self) -> tuple[list[Personne], dict[str, Affectation]]:
        portail = self.portail()
        personnes = portail.personnes(self.cfg.matricules_exclus)
        for avertissement in portail.avertissements:
            self.journal(avertissement)
        personnel = lire_personnel(self.cfg.fichier_personnel)
        if personnel is None:
            self.journal("liste du personnel introuvable : sites déduits du portail seulement")
            personnel = {}
        return personnes, {p.matricule: affecter(p, personnel, self.cfg) for p in personnes}

    def fichier_decision(self, jour: str, essai: bool) -> str:
        return os.path.join(self.cfg.repertoire_donnees, f"decision-{jour}{'-essai' if essai else ''}.json")

    # --- courriels --------------------------------------------------------------------------
    def envoyer(self, message) -> None:
        ok, erreur = envoyer(message, self.cfg.commande_envoi)
        self.journal(f"courriel « {message['Subject']} » à {message['To']} : " + ("envoyé" if ok else f"ÉCHEC {erreur}"))

    def alerter(self, sujet: str, texte: str) -> None:
        self.envoyer(composer(self.cfg.expediteur, [self.cfg.dsi], f"[Contrôle d'accès] {sujet}",
                              f"Bonjour,\n\n{texte}\n\nMessage automatique du contrôle d'accès.\n"))

    # --- actions ----------------------------------------------------------------------------
    def matin(self, jour: str, essai: bool) -> Decision | None:
        feries = self.feries()
        if self.chome_partout(jour, feries):
            self.journal(f"matin {jour} : week-end ou jour férié, règle non appliquée")
            return None
        portail = self.portail()
        niveaux = portail.niveaux()
        personnes, affectations = self.fiches()
        passages = portail.passages(jour, self.cfg.heure_limite, self.cfg.decalage_utc)
        decision = decider(jour, self.cfg, personnes, affectations, passages, portail.lecteurs(), feries, set(niveaux))
        echecs = []
        for ajouter, retirer, ids in decision.plan(affectations, self.cfg):
            echecs += portail.basculer(ids, niveaux[ajouter], niveaux[retirer], essai)
        marque = " [ESSAI, rien n'est modifié]" if essai else ""
        self.journal(f"matin {jour}{marque} : {len(decision.a_l_heure)} à l'heure, {len(decision.bloquees)} bloquées, "
                     f"{len(decision.epargnees)} non bloquées ; zones : {decision.zones}"
                     + (f" ; ÉCHECS : {echecs}" if echecs else ""))
        attention = points_d_attention(decision, self.cfg)
        if echecs:
            attention.append(f"{len(echecs)} envoi(s) au portail en échec (voir le journal).")
        for point in attention:
            self.journal(f"à vérifier : {point}")
        if attention and not essai:
            self.alerter("Règle de ponctualité : points à vérifier", "\n".join(f"- {p}" for p in attention))
        ecrire_json(self.fichier_decision(jour, essai), dict(decision.vers_dict(passages), echecs=echecs, essai=essai))
        return decision

    def rapport(self, jour: str, essai: bool) -> None:
        feries = self.feries()
        if self.chome_partout(jour, feries):
            self.journal(f"rapport {jour} : week-end ou jour férié, pas de rapport")
            return
        chemin = self.fichier_decision(jour, essai)
        if essai and not os.path.exists(chemin):
            chemin = self.fichier_decision(jour, False)
        donnees = lire_json(chemin)
        if donnees is None:
            raise Arret(f"rapport : la règle n'a pas été appliquée ce matin ({os.path.basename(chemin)} absent)")
        personnes, affectations = self.fiches()
        decision = Decision.depuis_dict(donnees, personnes)
        veille = veille_ouvree(jour, feries[self.cfg.zone_par_defaut])
        derniers = self.portail().passages(veille, "23:59:59", self.cfg.decalage_utc)
        sujet, corps = rediger(decision, affectations, self.cfg, donnees.get("echecs", []), veille)
        pieces = [(f"Arrivees_{jour}.xlsx", classeur_arrivees(decision, affectations, donnees.get("heures", {}), self.cfg)),
                  (f"Derniers_passages_{veille}.xlsx",
                   classeur_derniers_passages(veille, decision, affectations, derniers, self.cfg))]
        if essai:  # en essai, le rapport ne part qu'à la DSI
            message = composer(self.cfg.expediteur, [self.cfg.dsi], "[ESSAI] " + sujet, corps, pieces=pieces)
        else:
            message = composer(self.cfg.expediteur, list(self.cfg.rapport_a), sujet, corps, repondre_a=self.cfg.dsi,
                               cache=self.cfg.rapport_cache, pieces=pieces)
        self.envoyer(message)

    def nuit(self, essai: bool) -> None:
        portail = self.portail()
        niveaux = portail.niveaux()
        personnes, affectations = self.fiches()
        echecs, remises = [], 0
        for z in self.cfg.zones.values():
            if not {z.niveau_normal, z.niveau_retard} <= set(niveaux):
                self.journal(f"nuit : niveaux de la zone « {z.nom} » introuvables, zone non traitée")
                continue
            ids = [p.id for p in personnes if affectations[p.matricule].zone == z.nom]
            echecs += portail.basculer(ids, niveaux[z.niveau_normal], niveaux[z.niveau_retard], essai)
            remises += len(ids)
        self.journal(f"nuit{' [ESSAI]' if essai else ''} : {remises} personnes remises sur le niveau normal"
                     + (f" ; ÉCHECS : {echecs}" if echecs else ""))
        reference = os.path.join(self.cfg.repertoire_donnees, "fiches_connues.json")
        signalement = controles.comparer(personnes, lire_json(reference), affectations, self.cfg)
        if signalement:
            texte = controles.rediger(signalement, self.cfg, bool(echecs))
            if essai:
                print(texte)
            else:
                self.alerter("Fiches ajoutées ou retirées dans le portail", texte)
        if not essai:
            ecrire_json(reference, {p.matricule: p.nom for p in personnes})

    def autoriser(self, matricule: str, par: str) -> str:
        portail = self.portail()
        niveaux = portail.niveaux()
        personnes, affectations = self.fiches()
        return deblocage.debloquer(portail, self.cfg, personnes, affectations, niveaux, matricule, par, self.journal)

    def demandes(self) -> None:
        if not deblocage.en_attente(self.cfg.repertoire_demandes):
            return
        portail = self.portail()
        niveaux = portail.niveaux()
        personnes, affectations = self.fiches()

        def executer(matricule: str, par: str) -> str:
            return deblocage.debloquer(portail, self.cfg, personnes, affectations, niveaux, matricule, par, self.journal)

        deblocage.traiter(self.cfg.repertoire_demandes, self.cfg.repertoire_traitees, executer, self.journal)


def analyser(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="ponctualite", description="Règle de ponctualité du contrôle d'accès.")
    parser.add_argument("action", choices=["matin", "rapport", "nuit", "autoriser", "demandes", "etat"])
    parser.add_argument("matricule", nargs="?", help="pour « autoriser »")
    parser.add_argument("--config", default="/etc/ponctualite/config.json")
    parser.add_argument("--essai", action="store_true", help="calcule sans rien modifier dans le portail ni écrire aux RH")
    parser.add_argument("--date", help="AAAA-MM-JJ (par défaut : aujourd'hui)")
    args = parser.parse_args(argv)
    if args.action == "autoriser" and not args.matricule:
        parser.error("autoriser : matricule manquant")
    return args


def main(argv: list[str] | None = None) -> int:
    args = analyser(argv)
    try:
        cfg = charger(args.config)
    except (OSError, ValueError, ErreurConfiguration) as e:
        print(f"Configuration illisible : {e}", file=sys.stderr)
        return 2
    journal = Journal(cfg.journal)
    app = Application(cfg, journal)
    jour = args.date or cfg.aujourdhui()
    try:
        if args.action == "matin":
            app.matin(jour, args.essai)
        elif args.action == "rapport":
            app.rapport(jour, args.essai)
        elif args.action == "nuit":
            app.nuit(args.essai)
        elif args.action == "autoriser":
            print(app.autoriser(args.matricule, "DSI (ligne de commande)"))
        elif args.action == "demandes":
            app.demandes()
        else:
            decision = lire_json(app.fichier_decision(jour, False))
            print(json.dumps(decision, ensure_ascii=False, indent=1) if decision else f"Aucune décision le {jour}.")
    except (Arret, ErreurPortail) as e:
        journal(f"ARRÊT : {e}")
        app.alerter("Règle de ponctualité non appliquée",
                    f"Le programme s'est arrêté : {e}\n\nLa remise à zéro de la nuit rouvre l'accès à tous.")
        return 1
    except Exception as e:  # toute erreur imprévue est signalée à la DSI
        journal(f"ERREUR : {type(e).__name__} : {e}")
        app.alerter("Erreur inattendue", f"{' '.join(sys.argv[1:])} : {type(e).__name__} : {e}\n\n{traceback.format_exc()[-1500:]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
