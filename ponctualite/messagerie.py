"""Composition et envoi des courriels (rapport aux RH, alertes à la DSI) par un relais SMTP local."""
from __future__ import annotations

import subprocess
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

XLSX = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def composer(expediteur: str, a: list[str], sujet: str, corps: str, repondre_a: str | None = None,
             cache: tuple[str, ...] = (), pieces: list[tuple[str, bytes]] = ()) -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = expediteur, ", ".join(a), sujet
    if repondre_a:
        m["Reply-To"] = repondre_a  # les RH répondent à la DSI pour demander un déblocage
    if cache:
        m["Bcc"] = ", ".join(cache)  # msmtp -t lit ce champ puis le retire du message envoyé
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=parseaddr(expediteur)[1].rpartition("@")[2] or None)
    m.set_content(corps)
    for nom, donnees in pieces:
        m.add_attachment(donnees, maintype=XLSX[0], subtype=XLSX[1], filename=nom)
    return m


def envoyer(message: EmailMessage, commande: tuple[str, ...]) -> tuple[bool, str]:
    """Transmet le message au relais ; renvoie (réussi, erreur éventuelle)."""
    try:
        r = subprocess.run(list(commande), input=bytes(message), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:150]
    return r.returncode == 0, r.stderr[:150].decode(errors="replace")
