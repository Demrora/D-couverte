"""Outils communs : journal, base SQLite, cache, appels HTTP."""
import contextlib, json, os, re, sqlite3, threading, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from collections.abc import Iterator
from typing import Any

import config as C
from config import DB


verrou_db = threading.Lock()
verrou_mb = threading.Lock()
verrou_lidarr = threading.Lock()
etat = {"calcul": "jamais", "en_cours": False, "erreur": "", "progression": ""}
dernier_mb = [0.0]


ECHELLE_PAUSES = 1.0      # les tests la mettent à 0 : mêmes étapes, sans attendre


def pause(secondes: float) -> None:
    """Attente laissée à un service (Lidarr, MusicBrainz, indexeurs) entre deux étapes."""
    time.sleep(secondes * ECHELLE_PAUSES)


def log(*a: object) -> None:
    print(time.strftime("%F %T"), *a, flush=True)


# ------------------------------------------------------------------ base
@contextlib.contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Connexion à la base, pour un bloc « with » : validée à la fin du bloc (annulée en cas d'erreur), puis fermée."""
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def probleme_dossier(dossier: str) -> str | None:
    """None si le dossier des données (/data) existe ou peut être créé, et si on peut y écrire ; sinon un message qui dit
    quoi faire. Cas courant : Docker a créé le dossier de l'hôte en root, alors que Découverte tourne en 1000:1000."""
    test = os.path.join(dossier, ".ecriture-test")
    try:
        os.makedirs(dossier, exist_ok=True)
        with open(test, "w") as f:
            f.write("ok")
        os.remove(test)
        return None
    except OSError as e:
        qui = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "?"
        return (f"Impossible d'écrire dans {dossier} ({type(e).__name__}). Découverte tourne avec l'utilisateur {qui}.\n"
                f"  Solution : sur l'hôte, donnez le dossier monté sur {dossier} à cet utilisateur, par exemple\n"
                f"    sudo chown -R {qui} ./config/decouverte\n"
                f"  ou mettez dans le compose « user: » avec le propriétaire du dossier (ex. user: \"1000:1000\"), puis relancez.\n"
                f"Cannot write to {dossier}: give the mounted folder to user {qui} (chown), or set « user: » in the compose file.")


def init_db() -> None:
    with verrou_db, db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS cache (cle TEXT PRIMARY KEY, valeur TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS reco (id INTEGER PRIMARY KEY CHECK (id = 1), json TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS refus (mbid TEXT PRIMARY KEY, artiste TEXT, album TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS vues (mbid TEXT PRIMARY KEY, premiere REAL, derniere REAL, pause_jusqua REAL);
        CREATE TABLE IF NOT EXISTS selection (jour TEXT PRIMARY KEY, json TEXT);
        CREATE TABLE IF NOT EXISTS reglages (cle TEXT PRIMARY KEY, valeur TEXT);
        CREATE TABLE IF NOT EXISTS demandes (mbid TEXT PRIMARY KEY, artiste TEXT, album TEXT, artiste_mbid TEXT,
            lidarr_artiste_id INTEGER, lidarr_album_id INTEGER, statut TEXT, detail TEXT, ts REAL, maj REAL);
        """)


MIGRATIONS = (       # (colonne, requête qui l'ajoute) : requêtes écrites en entier, rien n'est assemblé
    ("origine", "ALTER TABLE demandes ADD COLUMN origine TEXT DEFAULT 'decouverte'"),
    ("annee", "ALTER TABLE demandes ADD COLUMN annee TEXT DEFAULT ''"),
    ("type", "ALTER TABLE demandes ADD COLUMN type TEXT DEFAULT ''"),
    ("retire", "ALTER TABLE demandes ADD COLUMN retire INTEGER DEFAULT 0"),
)


def migrer_db() -> None:
    """Liste de souhaits : colonnes ajoutées à « demandes » (les anciennes lignes restent « découverte »)."""
    with verrou_db, db() as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(demandes)")}
        for col, requete in MIGRATIONS:
            if col not in cols:
                c.execute(requete)


def cache_get(cle: str, ttl: float) -> Any:
    with verrou_db, db() as c:
        r = c.execute("SELECT valeur, ts FROM cache WHERE cle = ?", (cle,)).fetchone()
    if r and time.time() - r["ts"] < ttl:
        return json.loads(r["valeur"])
    return None


def cache_set(cle: str, valeur: Any) -> None:
    with verrou_db, db() as c:
        c.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (cle, json.dumps(valeur), time.time()))


# ------------------------------------------------------------------ HTTP sortant
CACHE_DUREE_MAX_J = 45       # plus que la plus longue durée de cache (30 j) : rien d'utile n'est effacé
CACHE_A_GARDER = ("notif:%", "serie-demandee:%")    # mémoire des notifications et des séries demandées : jamais effacée


def purger_cache() -> int:
    """Efface les réponses de Deezer, MusicBrainz, etc. devenues trop vieilles pour servir. Renvoie le nombre effacé."""
    with verrou_db, db() as c:
        n = c.execute("DELETE FROM cache WHERE ts < ? AND cle NOT LIKE ? AND cle NOT LIKE ?",
                      (time.time() - CACHE_DUREE_MAX_J * 86400, *CACHE_A_GARDER)).rowcount
    if n:
        with verrou_db, db() as c:
            c.execute("VACUUM")
        log(f"cache : {n} réponses périmées effacées")
    return n


def http_json(url: str, headers: dict | None = None, methode: str = "GET", donnees: Any = None, timeout: float = 60) -> Any:
    req = urllib.request.Request(url, method=methode, headers={"User-Agent": C.UA, "Accept": "application/json", **(headers or {})},
                                 data=json.dumps(donnees).encode() if donnees is not None else None)
    if donnees is not None:
        req.add_header("Content-Type", "application/json")
    b = urllib.request.urlopen(req, timeout=timeout).read()
    return json.loads(b) if b else None


# ------------------------------------------------------------------ normalisation
def cle(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", (s or "").casefold().replace("&", " and "))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s*[\[(][^\])]*(deluxe|edition|remaster|explicit|expanded|anniversary|version|bonus)[^\])]*[\])]", "", s)
    s = re.sub(r"^the\s+", "", s)
    return re.sub(r"[^a-z0-9]", "", s)
