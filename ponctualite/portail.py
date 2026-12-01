"""Client minimal de l'OpenAPI du portail de contrôle d'accès (Hik-Connect / HikCentral Connect).

Seuls les appels utiles à la règle sont couverts. Le transport HTTP est injectable : les tests
remplacent le portail par un faux qui enregistre les appels (tests/test_portail.py).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable

from .regle import Personne

Transport = Callable[[str, dict, "str | None"], dict]


class ErreurPortail(RuntimeError):
    """Le portail a refusé une lecture indispensable : la règle ne peut pas être appliquée."""


def transport_https(hote: str, delai: float = 40) -> Transport:
    def envoyer(chemin: str, corps: dict, jeton: str | None) -> dict:
        entetes = {"Content-Type": "application/json", **({"Token": jeton} if jeton else {})}
        requete = urllib.request.Request(f"https://{hote}{chemin}", data=json.dumps(corps).encode(),
                                         headers=entetes, method="POST")
        with urllib.request.urlopen(requete, timeout=delai) as reponse:
            return json.loads(reponse.read() or b"{}")
    return envoyer


class Portail:
    TAILLE_PAGE = 100
    TAILLE_LOT = 10  # personnes par appel de changement de niveau

    def __init__(self, transport: Transport, pause: float = 0.25, essais: int = 3, attente: float = 5):
        self.transport = transport
        self.pause = pause  # 5 requêtes par seconde au plus (limite du portail)
        self.essais, self.attente = essais, attente
        self.jeton: str | None = None
        self.avertissements: list[str] = []

    # --- appels -----------------------------------------------------------------------------
    def appel(self, chemin: str, corps: dict) -> dict:
        """Appel avec reprises espacées en cas d'erreur réseau ; renvoie toujours une réponse au format du portail."""
        derniere = None
        for n in range(self.essais):
            try:
                reponse = self.transport(chemin, corps, self.jeton)
                time.sleep(self.pause)
                return reponse
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                derniere = e
                time.sleep(self.attente * (n + 1))
        return {"errorCode": "réseau", "message": str(derniere)[:120]}

    @staticmethod
    def reussi(reponse: dict) -> bool:
        return str(reponse.get("errorCode")) == "0"

    def exiger(self, reponse: dict, quoi: str) -> dict:
        if not self.reussi(reponse):
            raise ErreurPortail(f"{quoi} ({reponse.get('errorCode')} {reponse.get('message', '')})".strip())
        return reponse.get("data") or {}

    # --- lectures ---------------------------------------------------------------------------
    def connecter(self, app_key: str, secret_key: str) -> None:
        data = self.exiger(self.appel("/api/hccgw/platform/v1/token/get", {"appKey": app_key, "secretKey": secret_key}),
                           "jeton refusé par le portail")
        self.jeton = data["accessToken"]

    def niveaux(self) -> dict[str, str]:
        """Niveaux d'accès du portail : nom -> identifiant."""
        data = self.exiger(self.appel("/api/hccgw/acspm/v1/accesslevel/list",
                                      {"accessLevelSearchRequest": {"pageIndex": 1, "pageSize": 50}}),
                           "niveaux d'accès illisibles")
        liste = (data.get("accessLevelResponse") or {}).get("accessLevelList") or []
        return {n["name"]: n["id"] for n in liste}

    def personnes(self, exclus: frozenset[str] = frozenset()) -> list[Personne]:
        """Toutes les fiches, avec le nom de leur groupe (si les groupes sont illisibles, la règle s'applique quand même)."""
        brutes, page = [], 1
        while True:
            data = self.exiger(self.appel("/api/hccgw/person/v1/persons/list",
                                          {"pageIndex": page, "pageSize": self.TAILLE_PAGE}),
                               "liste des personnes illisible")
            lot = data.get("personList") or []
            brutes += [x["personInfo"] for x in lot if x["personInfo"]["personCode"] not in exclus]
            if len(lot) < self.TAILLE_PAGE:
                break
            page += 1
        reponse = self.appel("/api/hccgw/person/v1/groups/search", {"pageIndex": 1, "pageSize": 100})
        if self.reussi(reponse):
            groupes = {g["groupId"]: g["groupName"] for g in (reponse.get("data") or {}).get("personGroupList") or []}
        else:
            groupes = {}
            self.avertissements.append(f"groupes du portail illisibles ({reponse.get('errorCode')}) : "
                                       "site des fiches hors liste RH inconnu")
        return [Personne(id=x["personId"], matricule=x["personCode"],
                         nom=f"{x.get('firstName', '')} {x.get('lastName', '')}".strip(),
                         groupe=groupes.get(x.get("groupId"), ""), photo=bool(x.get("headPicUrl")))
                for x in brutes]

    def passages(self, jour: str, fin: str, decalage: str = "+00:00") -> dict[str, list[str]]:
        """Identifications réussies du jour, de 00:00:00 à `fin` : matricule -> heures (HH:MM:SS)."""
        heures, page = {}, 1
        while True:
            critere = {"beginTime": f"{jour}T00:00:00{decalage}", "endTime": f"{jour}T{fin}{decalage}",
                       "type": 1, "swipeAuthResult": 1}
            data = self.exiger(self.appel("/api/hccgw/acs/v1/event/certificaterecords/search",
                                          {"pageIndex": page, "pageSize": 200, "searchCriteria": critere}),
                               "passages illisibles")
            lot = data.get("recordList") or []
            for x in lot:
                matricule = ((x.get("personInfo") or {}).get("baseInfo") or {}).get("personCode")
                if matricule:
                    heures.setdefault(matricule, []).append((x.get("deviceTime") or x.get("occurTime") or "")[11:19])
            if len(lot) < 200:
                return heures
            page += 1

    def lecteurs(self) -> dict[str, bool] | None:
        """État des lecteurs : identifiant -> en ligne ; None si le portail ne répond pas."""
        reponse = self.appel("/api/hccgw/resource/v1/devices/get", {"pageIndex": 1, "pageSize": 50})
        if not self.reussi(reponse):
            return None
        appareils = (reponse.get("data") or {}).get("device") or []
        etat = {x["id"]: x.get("onlineStatus") == 1 for x in appareils if x.get("category") == "accessControllerDevice"}
        return etat or None

    # --- écriture ---------------------------------------------------------------------------
    def basculer(self, ids: list[str], ajouter: str, retirer: str, essai: bool = False) -> list[str]:
        """Passe des personnes d'un niveau d'accès à l'autre ; renvoie la liste des échecs.

        L'ajout précède le retrait : entre les deux appels, la personne a les deux niveaux, son accès
        reste donc ouvert. Si l'ajout échoue, le retrait n'est pas fait (jamais de personne sans niveau).
        Les autres niveaux de la personne (accès de la direction à d'autres portes, par exemple) ne sont
        pas touchés, car on n'envoie jamais la liste complète de ses niveaux.
        """
        echecs = []
        if essai:
            return echecs
        for i in range(0, len(ids), self.TAILLE_LOT):
            lot = ids[i:i + self.TAILLE_LOT]
            for operation, niveau in (("add", ajouter), ("delete", retirer)):
                extra = {"deleteAll": False} if operation == "delete" else {}
                corps = {"personList": [{"personId": p, "accessLevelIdList": [niveau], **extra} for p in lot]}
                reponse = self.appel(f"/api/hccgw/acspm/v1/accesslevel/person/{operation}", corps)
                data = reponse.get("data")
                if not self.reussi(reponse) or (isinstance(data, dict) and data.get("accessLevelFailed")):
                    echecs.append(f"{operation} {reponse.get('errorCode')} {json.dumps(data)[:150]}")
                    break  # ajout refusé : on ne retire rien à ce lot
        return echecs
