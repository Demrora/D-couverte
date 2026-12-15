"""Notifications (ntfy, Discord, Telegram)."""
import threading, time
import urllib.error, urllib.parse, urllib.request

from config import REG
from base import db, http_json, log, verrou_db
from reglages import _liste


def T(fr, en):
    """Texte envoyé hors de la page (notifications) : dans la langue réglée."""
    return en if REG.get("langue") == "en" else fr


def canaux_notif() -> list[str]:
    return [n for n, ok in (("ntfy", REG.get("notif_ntfy")), ("Discord", REG.get("notif_discord")),
                            ("Telegram", REG.get("notif_telegram_jeton") and REG.get("notif_telegram_chat"))) if ok]


def _envoyer_notif(titre, message):
    """Envoie à chaque canal réglé ; renvoie {canal: "ok" ou message d'erreur}."""
    res = {}
    def essai(canal, f):
        try:
            f(); res[canal] = "ok"
        except Exception as e:
            res[canal] = f"{getattr(e, 'code', '') or type(e).__name__}"
            log("notification", canal, res[canal])
    if REG.get("notif_ntfy"):
        u = urllib.parse.urlparse(REG["notif_ntfy"].strip())
        base, _, sujet = u.path.rstrip("/").rpartition("/")      # serveur ntfy éventuellement sous une sous-adresse
        h = {"Authorization": f"Bearer {REG['notif_ntfy_jeton']}"} if REG.get("notif_ntfy_jeton") else {}
        essai("ntfy", lambda: http_json(f"{u.scheme}://{u.netloc}{base}/", h, "POST",
                                         {"topic": sujet, "title": titre, "message": message}, timeout=20))
    if REG.get("notif_discord"):
        essai("Discord", lambda: http_json(REG["notif_discord"].strip(), None, "POST", {"content": f"**{titre}**\n{message}"[:1900]}, timeout=20))
    if REG.get("notif_telegram_jeton") and REG.get("notif_telegram_chat"):
        essai("Telegram", lambda: http_json(f"https://api.telegram.org/bot{REG['notif_telegram_jeton'].strip()}/sendMessage", None, "POST",
                                            {"chat_id": REG["notif_telegram_chat"].strip(), "text": f"{titre}\n{message}"}, timeout=20))
    return res


def notifier(evenement: str, titre: str, message: str) -> None:
    """evenement : album | introuvable | film | serie (cochés dans les réglages). Envoi en arrière-plan."""
    if evenement in _liste(REG.get("notif_evenements")) and canaux_notif():
        threading.Thread(target=_envoyer_notif, args=(titre, message), daemon=True).start()


def deja_notifie(cle_: str) -> bool:
    """Vrai si cette arrivée a déjà été signalée (et la note comme signalée)."""
    with verrou_db, db() as c:
        if c.execute("SELECT 1 FROM cache WHERE cle = ?", ("notif:" + cle_,)).fetchone():
            return True
        c.execute("INSERT INTO cache VALUES (?, '1', ?)", ("notif:" + cle_, time.time()))
    return False
