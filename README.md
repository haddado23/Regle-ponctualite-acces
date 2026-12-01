# Règle de ponctualité pour un contrôle d'accès biométrique

> **Summary (English).** This tool turns a management decision into an automated, auditable information-system process. Staff badge in on face-recognition readers managed in a cloud access-control portal (Hik-Connect OpenAPI). On every working day, one minute after the 7:30 cut-off, people who badged in keep access for the whole day; the others can no longer enter through the reader until the nightly reset, unless IT unlocks them with HR approval. HR receives a short report with Excel attachments, and every action is logged. The design rests on one principle: **when in doubt, nobody is locked out**. A reader goes offline, too few badge events arrive, or a holiday occurs, and the rule abstains for that zone. Access-level changes are add-then-remove, so a person is never left without access. The core decision logic is pure and covered by unit tests. The code (Python 3.9+, standard library only) and its comments are in French.

## Contexte

L'heure d'arrivée du personnel est fixée à 7 h 30. Le siège, un atelier et une succursale dans un second pays sont équipés de lecteurs à reconnaissance faciale, administrés dans un portail en ligne.

J'ai conçu cet outil, en tant que responsable des systèmes d'information, pour que cette règle soit appliquée par le système d'information lui-même, sans contrôle manuel quotidien. Il est exploité en production depuis octobre 2026, d'abord au siège, puis étendu site par site.

Ce dépôt en est une **version publique, restructurée et anonymisée**. Les noms, adresses, identifiants d'appareils et paramètres propres à l'entreprise ont été retirés et remplacés par une configuration d'exemple.

## Une journée type

| Heure (cron)         | Action      | Effet |
|----------------------|-------------|-------|
| 7 h 31, lundi–vendredi | `matin`     | Lit les passages de 0 h à 7 h 30 min 59 s. Les personnes passées gardent le niveau « Journée » (accès toute la journée) ; les autres passent sur « Retardataires » (entrée possible seulement avant 7 h 30). |
| 8 h 00, lundi–vendredi | `rapport`   | Envoie aux RH la situation par site, la liste des personnes bloquées par département et deux classeurs Excel : les arrivées du jour et les derniers passages de la veille. |
| Dans la journée        | `autoriser` / `demandes` | Rétablit l'accès d'une personne jusqu'au soir (DSI, avec l'accord des RH), en ligne de commande ou depuis une page web interne. |
| 1 h 30, chaque nuit    | `nuit`      | Remet tout le monde sur « Journée », puis signale à la DSI les fiches ajoutées ou retirées dans le portail, avec ce qu'elles ont à corriger. |

## Principes de conception

- **En cas de doute, personne n'est bloqué.** Avant d'appliquer la règle, chaque zone passe des garde-fous : état des lecteurs lisible, lecteur principal en ligne, nombre minimal de passages (sinon panne probable du lecteur ou du réseau), jour ouvré selon le calendrier de la zone. Si l'un échoue, la règle s'abstient dans cette zone et la DSI est alertée. La remise à zéro de la nuit garantit que l'accès est rouvert à tous si le programme s'arrête.
- **Jamais de personne sans accès.** Un changement de niveau est un ajout, puis un retrait (`portail.Portail.basculer`) ; si l'ajout échoue, rien n'est retiré. Les autres niveaux d'une personne, par exemple l'accès de la direction aux portes d'un autre site, ne sont pas touchés.
- **Une décision de gestion, une ligne de configuration.** L'heure limite, les sites, les seuils, la politique en cas de panne de lecteur, les destinataires et les jours fériés sont dans `config.exemple.json`. La mise en route progressive d'un site (`regle_active`) ou une exception individuelle décidée par les RH (`horaires_libres`) ne demandent aucune modification du code.
- **L'humain garde la main.** Les RH reçoivent chaque matin la liste nominative et peuvent faire débloquer une personne d'un simple courriel. Le mode `--essai` calcule tout sans rien modifier et n'écrit qu'à la DSI : il sert à valider la règle avant de la mettre en service sur un site.
- **Traçabilité et séparation des droits.** Chaque action laisse une ligne dans un journal d'audit horodaté. La page web interne ne peut que déposer une demande de déblocage ; seul le service, qui détient les clés du portail, la vérifie et l'exécute (`deblocage.py` : liens symboliques refusés, taille et contenu contrôlés).
- **Qualité des données de référence.** La liste du personnel exportée par les RH prime ; à défaut, le site d'une fiche est déduit du portail (groupe, plage de matricules). Les fiches non rattachées restent soumises à la règle, mais sont signalées « à classer » dans le rapport. Le contrôle de nuit repère les fiches sans photo, les matricules hors format et les doublons probables.
- **Logique pure, effets en bordure.** `regle.py` décide sans appel réseau ni écriture ; le portail, la messagerie et les fichiers sont à la périphérie. La règle se teste donc entièrement hors ligne.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `ponctualite/regle.py` | Cœur : rattachement des fiches, garde-fous, décision du jour, plan des changements |
| `ponctualite/portail.py` | Client minimal de l'OpenAPI du portail (reprises réseau, pagination, bascule ajout puis retrait) |
| `ponctualite/rapport.py` | Texte du rapport aux RH et classeurs Excel |
| `ponctualite/classeur.py` | Écriture d'un .xlsx avec la seule bibliothèque standard |
| `ponctualite/controles.py` | Contrôle nocturne des fiches ajoutées ou retirées |
| `ponctualite/deblocage.py` | Déblocage individuel et traitement des demandes de la page web |
| `ponctualite/config.py` | Chargement et validation de la configuration |
| `ponctualite/calendrier.py`, `journal.py`, `messagerie.py` | Jours fériés, journal d'audit, envoi des courriels |
| `ponctualite/__main__.py` | Orchestration des actions (`matin`, `rapport`, `nuit`, `autoriser`, `demandes`, `etat`) |
| `tests/` | 43 tests unitaires et de parcours, avec un faux portail |

## Utilisation

Python 3.9 ou plus, sans dépendance externe. L'envoi des courriels passe par un relais SMTP local (msmtp).

```bash
python3 -m unittest                                   # tests
python3 -m ponctualite matin --essai --config config.json --date 2026-12-01
python3 -m ponctualite autoriser 0042 --config config.json
```

Planification (`/etc/cron.d/ponctualite`, avec l'outil installé dans `/opt/ponctualite`) :

```
31 7 * * 1-5  root  cd /opt/ponctualite && python3 -m ponctualite matin   --config /etc/ponctualite/config.json
0  8 * * 1-5  root  cd /opt/ponctualite && python3 -m ponctualite rapport --config /etc/ponctualite/config.json
30 1 * * *    root  cd /opt/ponctualite && python3 -m ponctualite nuit    --config /etc/ponctualite/config.json
```

Les clés de l'API (`appKey`, `secretKey`) sont dans un fichier séparé, lisible par root seul (droits 600), jamais dans le dépôt.

## Données personnelles

L'outil traite des données de présence. Il s'en tient au nécessaire : matricule, nom, site, département et heures de passage du jour et de la veille. Le rapport nominatif ne va qu'aux RH, avec copie cachée à la direction, et chaque exception passe par les RH.

## Non inclus

La page web d'état et de déblocage, les scripts de déploiement et l'export de la liste du personnel restent internes à l'entreprise.

## Méthode de développement

J'ai défini la règle de gestion et les garde-fous, piloté le déploiement, et j'assure l'exploitation. Le code a été écrit avec l'assistance d'un agent de programmation (Claude Code), sous ma conception et ma supervision.

## Licence

MIT, voir `LICENSE`.
