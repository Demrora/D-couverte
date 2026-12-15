"""Accès : mot de passe, sessions, limite d'essais."""
import hashlib, hmac, secrets, threading, time
from collections import defaultdict

from config import REG
from base import db, log, verrou_db


# ------------------------------------------------------------------ accès (mot de passe, proxy de confiance, clé API)
SESSION_J = 90
_essais = defaultdict(list)                  # adresse -> horodatages des échecs de connexion ("*" : toutes adresses)
_verrou_connexion = threading.Lock()          # un seul essai de mot de passe à la fois : pas d'essais en parallèle
ESSAIS_MAX, ESSAIS_MAX_TOTAL = 10, 30         # échecs permis en 10 minutes : par adresse, et en tout


def empreinte(mdp: str, sel: str | None = None, tours: int = 200_000) -> str:
    sel = sel or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", mdp.encode(), bytes.fromhex(sel), tours).hex()
    return f"pbkdf2${tours}${sel}${h}"


def mdp_correct(mdp: str) -> bool:
    enr = str(REG.get("mot_de_passe") or "")
    if enr and not enr.startswith("pbkdf2$"):       # donné en clair par la variable MOT_DE_PASSE
        return hmac.compare_digest(mdp.encode(), enr.encode())
    try:
        _, tours, sel, h = enr.split("$")
        return hmac.compare_digest(empreinte(mdp, sel, int(tours)), REG["mot_de_passe"])
    except ValueError:                              # empreinte enregistrée abîmée
        return False


def secret_session() -> str:
    with verrou_db, db() as c:
        r = c.execute("SELECT valeur FROM reglages WHERE cle = '_secret_session'").fetchone()
        if r:
            return r["valeur"]
        v = secrets.token_hex(32)
        c.execute("INSERT INTO reglages VALUES ('_secret_session', ?)", (v,))
        return v


def _signature(expire):
    # l'empreinte du mot de passe fait partie de la signature : changer le mot de passe déconnecte tout le monde
    return hmac.new(secret_session().encode(), f"{expire}|{REG.get('mot_de_passe', '')}".encode(), hashlib.sha256).hexdigest()


def jeton_session() -> str:
    expire = int(time.time()) + SESSION_J * 86400
    return f"{expire}.{_signature(expire)}"


def session_valide(jeton: str) -> bool:
    try:
        expire, sig = jeton.split(".")
        return int(expire) > time.time() and hmac.compare_digest(sig, _signature(int(expire)))
    except ValueError:                              # cookie mal formé
        return False


def acces_protege() -> bool:
    return bool(REG.get("mot_de_passe") or REG.get("auth_entete"))


def essayer_mot_de_passe(adresse: str, mdp: str) -> str:
    """Un essai de connexion : « ok », « faux » ou « trop » (trop d'échecs en 10 minutes, depuis cette adresse ou en tout).
    Les essais passent un par un : en cas d'échec, l'attente d'une seconde ralentit aussi les essais suivants."""
    with _verrou_connexion:
        for k in (adresse, "*"):
            _essais[k] = [t for t in _essais[k] if time.time() - t < 600]
        if len(_essais[adresse]) >= ESSAIS_MAX or len(_essais["*"]) >= ESSAIS_MAX_TOTAL:
            return "trop"
        if not mdp_correct(mdp):
            _essais[adresse].append(time.time())
            _essais["*"].append(time.time())
            time.sleep(1)
            log("connexion refusée depuis", adresse)
            return "faux"
        _essais.pop(adresse, None)
        return "ok"


def requete_autorisee(entetes, jeton: str) -> bool:
    """Accès libre si aucune protection n'est réglée ; sinon en-tête du proxy de confiance, clé API (X-Api-Key) ou
    session valide (cookie)."""
    if not acces_protege():
        return True
    if REG.get("auth_entete") and entetes.get(REG["auth_entete"]):
        return True
    cle = entetes.get("X-Api-Key") or ""
    if cle and REG.get("cle_api") and hmac.compare_digest(cle, REG["cle_api"]):
        return True
    return bool(REG.get("mot_de_passe")) and session_valide(jeton)
