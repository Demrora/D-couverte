#!/usr/bin/env python3
"""Découverte — suggestions d'albums (écoutes Plex + Deezer + MusicBrainz) -> demande d'album à Lidarr ; propositions de films -> Radarr.
Python standard uniquement (aucune dépendance). Données : /data/decouverte.db (SQLite).
Règles Lidarr : jamais de Refresh Artist, jamais de recherche globale ; un nouvel artiste est ajouté
avec Monitor = None, sans recherche ; seul l'album demandé est surveillé (contrôle avant la recherche) ;
une fois l'album disponible, album et artiste sont dé-surveillés."""
import datetime, hashlib, hmac, html, json, os, random, re, secrets, sqlite3, sys, threading, time, traceback, unicodedata
import urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import films, langues, notes_albums, series      # modules voisins (même dossier)

VERSION = "3.1"
# Réglages modifiables dans la page « Réglages » (⚙) : voir REGLAGES et appliquer_reglages() plus bas.
# Les valeurs ci-dessous ne sont que provisoires, avant la lecture de la base.
SERVEUR, PLEX_URL, PLEX_TOKEN, JELLYFIN_URL, JELLYFIN_KEY, JELLYFIN_USER, MB_CONTACT = "plex", "", "", "", "", "", ""
LIDARR = LIDARR_KEY = PROWLARR = PROWLARR_KEY = RADARR = RADARR_KEY = RACINE = ""
PROFIL_QUALITE = PROFIL_META = PROFIL_META_TOUT = PROFIL_FILMS = 0
QUALITE, PERIODE, JOURS_ECOUTES, RESERVE, AFFICHES, HEURE_RECALCUL_UTC = "sans_perte", "3month", 90, 180, 60, 2
INDEXEURS_EXCLUS, INDEXEURS_PREFERES = [], []
FILMS_OBJECTIF, FILMS_BIBS, FILMS_DOSSIER, FILMS_DOSSIER_ANIM = 1000, [], "", ""
# Réglages d'installation (chemins vus DANS le conteneur) : variables d'environnement seulement
MUSIQUE = os.environ.get("MUSIQUE_LOCALE", "/musique")          # bibliothèque musicale montée en lecture seule (facultatif)
DB = os.environ.get("DB", "/data/decouverte.db")
DATA = os.path.dirname(DB) or "."
FILMS_FICHIER = os.path.join(DATA, "films-propositions.json")     # calculé par films.py
SERIES_FICHIER = os.path.join(DATA, "series-propositions.json")   # calculé par series.py
NOTES_FICHIER = os.path.join(DATA, "notes-albums.json")           # calculé par notes_albums.py
COURSES = os.environ.get("COURSES", "/courses/suivi-courses.csv")   # liste de courses externe (facultatif, lecture seule)
PORT = int(os.environ.get("PORT", "8689"))
NB_TOP, NB_SIMILAIRES, ALBUMS_PAR_ARTISTE = 40, 15, 3
ROTATION_J, PAUSE_J = 7, 21                                         # affiché 7 j sans réaction -> pause 21 j
UA = f"Decouverte/{VERSION}"

verrou_db = threading.Lock()
verrou_mb = threading.Lock()
verrou_lidarr = threading.Lock()
etat = {"calcul": "jamais", "en_cours": False, "erreur": "", "progression": ""}
dernier_mb = [0.0]


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


# ------------------------------------------------------------------ base
def db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db():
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


def migrer_db():
    """Liste de souhaits : colonnes ajoutées à « demandes » (les anciennes lignes restent « découverte »)."""
    with verrou_db, db() as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(demandes)")}
        for col, defn in (("origine", "TEXT DEFAULT 'decouverte'"), ("annee", "TEXT DEFAULT ''"),
                          ("type", "TEXT DEFAULT ''"), ("retire", "INTEGER DEFAULT 0")):
            if col not in cols:
                c.execute(f"ALTER TABLE demandes ADD COLUMN {col} {defn}")


def cache_get(cle, ttl):
    with verrou_db, db() as c:
        r = c.execute("SELECT valeur, ts FROM cache WHERE cle = ?", (cle,)).fetchone()
    if r and time.time() - r["ts"] < ttl:
        return json.loads(r["valeur"])
    return None


def cache_set(cle, valeur):
    with verrou_db, db() as c:
        c.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (cle, json.dumps(valeur), time.time()))


# ------------------------------------------------------------------ HTTP sortant
def http_json(url, headers=None, methode="GET", donnees=None, timeout=60):
    req = urllib.request.Request(url, method=methode, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})},
                                 data=json.dumps(donnees).encode() if donnees is not None else None)
    if donnees is not None:
        req.add_header("Content-Type", "application/json")
    b = urllib.request.urlopen(req, timeout=timeout).read()
    return json.loads(b) if b else None


# ------------------------------------------------------------------ réglages (page ⚙)
# Ordre de priorité : valeur enregistrée dans la page > variable d'environnement > valeur par défaut.
REGLAGES = {   # clé : (variable d'environnement, défaut, secret)
    "langue": ("LANGUE", "", False),                           # fr | en (vide = langue du navigateur)
    "serveur": ("SERVEUR", "plex", False),                     # plex | jellyfin
    "plex_url": ("PLEX_URL", "http://plex:32400", False),
    "plex_token": ("PLEX_TOKEN", "", True),
    "jellyfin_url": ("JELLYFIN_URL", "http://jellyfin:8096", False),
    "jellyfin_cle": ("JELLYFIN_API_KEY", "", True),
    "jellyfin_utilisateur": ("JELLYFIN_USER", "", False),     # vide = écoutes de tous les utilisateurs
    "mb_contact": ("MB_CONTACT", "", False),
    "lidarr_url": ("LIDARR_URL", "http://lidarr:8686", False),
    "lidarr_cle": ("LIDARR_API_KEY", "", True),
    "profil_qualite": ("PROFIL_QUALITE", "", False),
    "profil_meta": ("PROFIL_META", "", False),
    "profil_meta_tout": ("PROFIL_META_TOUT", "", False),
    "racine": ("RACINE", "", False),
    "qualite": ("QUALITE", "sans_perte", False),               # sans_perte | toutes
    "prowlarr_url": ("PROWLARR_URL", "http://prowlarr:9696", False),
    "prowlarr_cle": ("PROWLARR_API_KEY", "", True),
    "indexeurs_exclus": ("INDEXEURS_EXCLUS", "", False),
    "indexeurs_preferes": ("INDEXEURS_PREFERES", "", False),
    "radarr_url": ("RADARR_URL", "http://radarr:7878", False),
    "radarr_cle": ("RADARR_API_KEY", "", True),
    "profil_films": ("PROFIL_FILMS", "", False),
    "films_dossier": ("FILMS_DOSSIER", "", False),                 # dossier racine Radarr des films
    "films_dossier_animation": ("FILMS_DOSSIER_ANIMATION", "", False),  # facultatif : films d'animation
    "films_objectif": ("FILMS_OBJECTIF", "1000", False),
    "films_bibliotheques": ("FILMS_BIBLIOTHEQUES", "", False),     # bibliothèques comptées pour l'objectif (vide = toutes)
    "films_max_actifs": ("FILMS_MAX_ACTIFS", "6", False),
    "films_max_passage": ("FILMS_MAX_PASSAGE", "4", False),
    "films_min_libre_go": ("FILMS_MIN_LIBRE_GO", "25", False),
    "films_chemin_disque": ("FILMS_CHEMIN_DISQUE", "", False),     # dossier (dans le conteneur) dont on surveille l'espace libre
    "films_chemin_nas": ("FILMS_CHEMIN_NAS", "", False),           # dossier (dans le conteneur) qui doit répondre
    "periode": ("PERIODE", "3month", False),
    "reserve": ("RESERVE", "180", False),
    "affiches": ("AFFICHES", "60", False),
    "heure_recalcul_utc": ("HEURE_RECALCUL_UTC", "2", False),
    "mot_de_passe": ("MOT_DE_PASSE", "", True),                  # gardé sous forme d'empreinte (PBKDF2)
    "auth_entete": ("AUTH_ENTETE", "", False),                    # ex. Remote-User (Authelia, Authentik) : proxy de confiance
    "cle_api": ("CLE_API", "", True),                              # pour les scripts : en-tête X-Api-Key
    "tmdb_cle": ("TMDB_API_KEY", "", True),                        # clé gratuite themoviedb.org (onglet Séries)
    "sonarr_url": ("SONARR_URL", "http://sonarr:8989", False),
    "sonarr_cle": ("SONARR_API_KEY", "", True),
    "profil_series": ("PROFIL_SERIES", "", False),
    "series_dossier": ("SERIES_DOSSIER", "", False),
    "series_surveiller": ("SERIES_SURVEILLER", "firstSeason", False),  # firstSeason | all | pilot | future
    "series_nombre": ("SERIES_NOMBRE", "40", False),
    "notif_ntfy": ("NOTIF_NTFY", "", True),                        # ex. https://ntfy.sh/mon-sujet
    "notif_ntfy_jeton": ("NOTIF_NTFY_JETON", "", True),            # facultatif : serveur ntfy protégé
    "notif_discord": ("NOTIF_DISCORD", "", True),                  # adresse du webhook Discord
    "notif_telegram_jeton": ("NOTIF_TELEGRAM_JETON", "", True),    # jeton du bot Telegram
    "notif_telegram_chat": ("NOTIF_TELEGRAM_CHAT", "", False),     # identifiant de la conversation
    "notif_evenements": ("NOTIF_EVENEMENTS", "album,introuvable,film,serie", False),
}
# clé secrète -> réglage d'adresse : une clé n'est jamais renvoyée vers une NOUVELLE adresse sans être ressaisie
CLE_URL = {"plex_token": "plex_url", "jellyfin_cle": "jellyfin_url", "lidarr_cle": "lidarr_url",
           "prowlarr_cle": "prowlarr_url", "radarr_cle": "radarr_url", "sonarr_cle": "sonarr_url"}
PERIODES = {"1month": 30, "3month": 90, "6month": 180, "12month": 365}
REG = {}


def _entier(v, defaut=0):
    v = str(v or "").strip()
    return int(v) if v.isdigit() else defaut


def _liste(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def lire_reglages():
    with verrou_db, db() as c:
        en_base = {r["cle"]: r["valeur"] for r in c.execute("SELECT cle, valeur FROM reglages")}
    return {k: en_base[k] if k in en_base else os.environ.get(env, defaut) for k, (env, defaut, _) in REGLAGES.items()}


def appliquer_reglages(v=None):
    global SERVEUR, PLEX_URL, PLEX_TOKEN, JELLYFIN_URL, JELLYFIN_KEY, JELLYFIN_USER, MB_CONTACT, UA
    global LIDARR, LIDARR_KEY, PROWLARR, PROWLARR_KEY, RADARR, RADARR_KEY, RACINE
    global PROFIL_QUALITE, PROFIL_META, PROFIL_META_TOUT, PROFIL_FILMS, QUALITE, PERIODE, JOURS_ECOUTES
    global RESERVE, AFFICHES, HEURE_RECALCUL_UTC, INDEXEURS_EXCLUS, INDEXEURS_PREFERES
    global FILMS_OBJECTIF, FILMS_BIBS, FILMS_DOSSIER, FILMS_DOSSIER_ANIM, SONARR, SONARR_KEY, PROFIL_SERIES, SERIES_DOSSIER
    v = v or lire_reglages()
    REG.clear(); REG.update(v)
    url = lambda k: str(v[k] or "").strip().rstrip("/")
    SERVEUR = "jellyfin" if v["serveur"] == "jellyfin" else "plex"
    PLEX_URL, PLEX_TOKEN = url("plex_url"), v["plex_token"]
    JELLYFIN_URL, JELLYFIN_KEY, JELLYFIN_USER = url("jellyfin_url"), v["jellyfin_cle"], str(v["jellyfin_utilisateur"] or "").strip()
    MB_CONTACT = str(v["mb_contact"] or "").strip()
    UA = f"Decouverte/{VERSION} ( {MB_CONTACT} )"
    LIDARR, LIDARR_KEY = url("lidarr_url"), v["lidarr_cle"]
    PROWLARR, PROWLARR_KEY = url("prowlarr_url"), v["prowlarr_cle"]
    RADARR, RADARR_KEY = url("radarr_url"), v["radarr_cle"]
    RACINE = str(v["racine"] or "").strip()
    PROFIL_QUALITE, PROFIL_META = _entier(v["profil_qualite"]), _entier(v["profil_meta"])
    PROFIL_META_TOUT = _entier(v["profil_meta_tout"]) or PROFIL_META        # facultatif : EP, live, compilations…
    PROFIL_FILMS = _entier(v["profil_films"])
    QUALITE = "toutes" if v["qualite"] == "toutes" else "sans_perte"
    PERIODE = v["periode"] if v["periode"] in PERIODES else "3month"
    JOURS_ECOUTES = PERIODES[PERIODE]
    RESERVE, AFFICHES = _entier(v["reserve"], 180) or 180, _entier(v["affiches"], 60) or 60
    HEURE_RECALCUL_UTC = min(_entier(v["heure_recalcul_utc"], 2), 23)
    INDEXEURS_EXCLUS, INDEXEURS_PREFERES = _liste(v["indexeurs_exclus"]), _liste(v["indexeurs_preferes"])
    FILMS_OBJECTIF, FILMS_BIBS = _entier(v["films_objectif"], 1000) or 1000, _liste(v["films_bibliotheques"])
    FILMS_DOSSIER, FILMS_DOSSIER_ANIM = str(v["films_dossier"] or "").strip(), str(v["films_dossier_animation"] or "").strip()
    SONARR, SONARR_KEY = url("sonarr_url"), v["sonarr_cle"]
    PROFIL_SERIES, SERIES_DOSSIER = _entier(v["profil_series"]), str(v["series_dossier"] or "").strip()
    series.CFG.clear()
    series.CFG.update(data=DATA, fichier=SERIES_FICHIER, ua=UA, serveur=SERVEUR, plex_url=PLEX_URL, plex_token=PLEX_TOKEN,
                      jellyfin_url=JELLYFIN_URL, jellyfin_cle=JELLYFIN_KEY, jellyfin_utilisateur=JELLYFIN_USER,
                      sonarr_url=SONARR, sonarr_cle=SONARR_KEY, tmdb_cle=str(v["tmdb_cle"] or "").strip(),
                      nombre=min(_entier(v["series_nombre"], 40) or 40, 200), langue="en-US" if v["langue"] == "en" else "fr-FR")
    films.CFG.clear()
    films.CFG.update(data=DATA, fichier=FILMS_FICHIER, ua=UA, langue="en" if v["langue"] == "en" else "fr", serveur=SERVEUR, plex_url=PLEX_URL, plex_token=PLEX_TOKEN,
                     jellyfin_url=JELLYFIN_URL, jellyfin_cle=JELLYFIN_KEY, jellyfin_utilisateur=JELLYFIN_USER,
                     radarr_url=RADARR, radarr_cle=RADARR_KEY, objectif=FILMS_OBJECTIF, bibliotheques=FILMS_BIBS,
                     max_actifs=_entier(v["films_max_actifs"], 6), max_par_passage=_entier(v["films_max_passage"], 4),
                     min_libre_go=_entier(v["films_min_libre_go"], 25), chemin_disque=str(v["films_chemin_disque"] or "").strip(),
                     chemin_nas=str(v["films_chemin_nas"] or "").strip())


# ------------------------------------------------------------------ séries (Sonarr)
def series_propositions():
    doc = json.load(open(SERIES_FICHIER, encoding="utf-8"))
    sn = {x["tvdbId"]: x for x in series.sonarr("series") or []}
    en_file = {q.get("seriesId") for q in (series.sonarr("queue?pageSize=500") or {}).get("records", [])}
    for x in doc["series"]:
        m = sn.get(x["tvdb"])
        if not m:
            x["statut"] = ""
        elif (m.get("statistics") or {}).get("episodeFileCount"):
            x["statut"] = "disponible"
        elif m["id"] in en_file:
            x["statut"] = "en téléchargement"
        else:
            x["statut"] = "demandé"
    ec = series.ecartees()
    doc["series"] = [x for x in doc["series"] if x["statut"] or x["tmdb"] not in ec]
    doc["recharge"], doc["calcul_erreur"] = series.etat["en_cours"], series.etat["erreur"]
    return doc


def demander_serie(tmdb_id):
    doc = json.load(open(SERIES_FICHIER, encoding="utf-8"))
    x = next((s for s in doc["series"] if s["tmdb"] == tmdb_id), None)
    if not x:
        return 404, "série absente des propositions"
    if any(m["tvdbId"] == x["tvdb"] for m in series.sonarr("series") or []):
        return 409, "déjà dans Sonarr"
    m = (series.sonarr(f"series/lookup?term=tvdb:{x['tvdb']}") or [None])[0]
    if not m:
        return 404, "Sonarr ne trouve pas cette série"
    surv = REG.get("series_surveiller") if REG.get("series_surveiller") in ("firstSeason", "all", "pilot", "future") else "firstSeason"
    m.update({"qualityProfileId": PROFIL_SERIES, "rootFolderPath": SERIES_DOSSIER, "monitored": True, "seasonFolder": True,
              "addOptions": {"monitor": surv, "searchForMissingEpisodes": True}})
    try:                                        # Sonarr v3 demande aussi un profil de langue (supprimé dans la v4)
        lp = series.sonarr("languageprofile")
        if lp:
            m["languageProfileId"] = lp[0]["id"]
    except Exception:
        pass
    series.sonarr("series", "POST", m)
    cache_set(f"serie-demandee:{x['tvdb']}", x["titre"])
    log("séries : ajoutée à Sonarr", x["titre"], f"({x.get('annee')})", surv)
    return 200, "ajoutée à Sonarr"


def notifier_series_arrivees():
    if "serie" not in _liste(REG.get("notif_evenements")) or not canaux_notif():
        return
    with verrou_db, db() as c:
        dem = {int(r["cle"].split(":")[1]): json.loads(r["valeur"]) for r in c.execute("SELECT cle, valeur FROM cache WHERE cle LIKE 'serie-demandee:%'")}
    if not dem:
        return
    for m in series.sonarr("series") or []:
        if m["tvdbId"] in dem and (m.get("statistics") or {}).get("episodeFileCount") and not deja_notifie(f"serie:{m['tvdbId']}"):
            notifier("serie", T("📺 Série arrivée", "📺 Show arrived"), dem[m["tvdbId"]] + T(" : les premiers épisodes sont là", ": the first episodes are here"))


# ------------------------------------------------------------------ notifications (ntfy, Discord, Telegram)
def page_langue():
    """Script de traduction : langue réglée, ou celle du navigateur tant que rien n'est enregistré."""
    lg = REG.get("langue") or ""
    if lg == "fr":
        return "<script>window.tr=s=>s;window.LANGUE='fr'</script>"
    return langues.script("en", "true" if lg == "en" else "!(navigator.language||'').toLowerCase().startsWith('fr')")


def T(fr, en):
    """Texte envoyé hors de la page (notifications) : dans la langue réglée."""
    return en if REG.get("langue") == "en" else fr


def canaux_notif():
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
        h = {"Authorization": f"Bearer {REG['notif_ntfy_jeton']}"} if REG.get("notif_ntfy_jeton") else {}
        essai("ntfy", lambda: http_json(f"{u.scheme}://{u.netloc}/", h, "POST",
                                         {"topic": u.path.strip("/"), "title": titre, "message": message}, timeout=20))
    if REG.get("notif_discord"):
        essai("Discord", lambda: http_json(REG["notif_discord"].strip(), None, "POST", {"content": f"**{titre}**\n{message}"[:1900]}, timeout=20))
    if REG.get("notif_telegram_jeton") and REG.get("notif_telegram_chat"):
        essai("Telegram", lambda: http_json(f"https://api.telegram.org/bot{REG['notif_telegram_jeton'].strip()}/sendMessage", None, "POST",
                                            {"chat_id": REG["notif_telegram_chat"].strip(), "text": f"{titre}\n{message}"}, timeout=20))
    return res


def notifier(evenement, titre, message):
    """evenement : album | introuvable | film | serie (cochés dans les réglages). Envoi en arrière-plan."""
    if evenement in _liste(REG.get("notif_evenements")) and canaux_notif():
        threading.Thread(target=_envoyer_notif, args=(titre, message), daemon=True).start()


def deja_notifie(cle_):
    """Vrai si cette arrivée a déjà été signalée (et la note comme signalée)."""
    with verrou_db, db() as c:
        if c.execute("SELECT 1 FROM cache WHERE cle = ?", ("notif:" + cle_,)).fetchone():
            return True
        c.execute("INSERT INTO cache VALUES (?, '1', ?)", ("notif:" + cle_, time.time()))
    return False


def notifier_films_arrives():
    """Films proposés par Découverte et arrivés dans Radarr depuis le dernier passage. Au premier passage, rien n'est
    envoyé : les films déjà présents sont seulement notés."""
    if not os.path.exists(FILMS_FICHIER) or "film" not in _liste(REG.get("notif_evenements")) or not canaux_notif():
        return
    premier = cache_get("notif:films-init", 10 ** 9) is None
    props = {f["tmdb"]: f for f in json.load(open(FILMS_FICHIER, encoding="utf-8"))["films"]}
    for m in radarr("movie") or []:
        f = props.get(m["tmdbId"])
        if f and m.get("hasFile") and not deja_notifie(f"film:{m['tmdbId']}") and not premier:
            notifier("film", T("🎬 Film arrivé", "🎬 Movie arrived"), f"{f.get('titre_fr') or f['titre']} ({f.get('annee') or ''})")
    cache_set("notif:films-init", 1)


# ------------------------------------------------------------------ installation sur l'écran d'accueil (PWA)
_icones = {}


def icone_png(taille):
    """Icône de l'app (dégradé violet -> rose, anneau blanc), dessinée en Python standard et gardée en mémoire."""
    if taille in _icones:
        return _icones[taille]
    import struct, zlib
    c, r_ext, r_int, r_pt = taille / 2, taille * 0.32, taille * 0.24, taille * 0.075
    lignes = bytearray()
    for y in range(taille):
        lignes.append(0)
        for x in range(taille):
            t = (x + y) / (2 * taille)
            fond = (round(124 + (255 - 124) * t), round(92 + (92 - 92) * t), round(255 + (138 - 255) * t))
            d = ((x + .5 - c) ** 2 + (y + .5 - c) ** 2) ** .5
            blanc = max(0.0, min(1.0, min(r_ext - d, d - r_int) + .5), min(1.0, max(0.0, r_pt - d + .5)))
            lignes += bytes(round(f + (255 - f) * blanc) for f in fond)
    morceau = lambda typ, data: struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xffffffff)
    _icones[taille] = (b"\x89PNG\r\n\x1a\n" + morceau(b"IHDR", struct.pack(">IIBBBBB", taille, taille, 8, 2, 0, 0, 0))
                       + morceau(b"IDAT", zlib.compress(bytes(lignes), 9)) + morceau(b"IEND", b""))
    return _icones[taille]


MANIFESTE = json.dumps({"name": "Découverte", "short_name": "Découverte", "start_url": "./", "scope": "./", "display": "standalone",
                        "background_color": "#000000", "theme_color": "#0d0f14", "lang": "fr",
                        "icons": [{"src": "icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                                  {"src": "icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}, ensure_ascii=False)
# Service worker minimal : rend l'app installable ; aucune mise en cache (les données doivent toujours être fraîches).
SERVICE_WORKER = "self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('activate',e=>self.clients.claim());" \
                 "self.addEventListener('fetch',()=>{});"


# ------------------------------------------------------------------ accès (mot de passe, proxy de confiance, clé API)
SESSION_J = 90
_essais = defaultdict(list)                  # adresse -> horodatages des échecs de connexion ("*" : toutes adresses)
_verrou_connexion = threading.Lock()          # un seul essai de mot de passe à la fois : pas d'essais en parallèle
ESSAIS_MAX, ESSAIS_MAX_TOTAL = 10, 30         # échecs permis en 10 minutes : par adresse, et en tout


def empreinte(mdp, sel=None, tours=200_000):
    sel = sel or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", mdp.encode(), bytes.fromhex(sel), tours).hex()
    return f"pbkdf2${tours}${sel}${h}"


def mdp_correct(mdp):
    enr = str(REG.get("mot_de_passe") or "")
    if enr and not enr.startswith("pbkdf2$"):       # donné en clair par la variable MOT_DE_PASSE
        return hmac.compare_digest(mdp.encode(), enr.encode())
    try:
        _, tours, sel, h = enr.split("$")
        return hmac.compare_digest(empreinte(mdp, sel, int(tours)), REG["mot_de_passe"])
    except Exception:
        return False


def secret_session():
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


def jeton_session():
    expire = int(time.time()) + SESSION_J * 86400
    return f"{expire}.{_signature(expire)}"


def session_valide(jeton):
    try:
        expire, sig = jeton.split(".")
        return int(expire) > time.time() and hmac.compare_digest(sig, _signature(int(expire)))
    except Exception:
        return False


def acces_protege():
    return bool(REG.get("mot_de_passe") or REG.get("auth_entete"))


PAGE_CONNEXION = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Découverte</title><link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="icone-180.png"><meta name="theme-color" content="#0d0f14">
<style>:root{color-scheme:dark light;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d0f14;color:#eef0f4}
@media (prefers-color-scheme: light){body{background:#f4f5f9;color:#161a22}form{background:#fff!important}input{background:#f4f5f9!important;color:#161a22!important}}
form{background:#161a22;padding:28px;border-radius:22px;width:min(340px,86vw);display:grid;gap:14px;box-shadow:0 10px 40px #0004}
.logo{width:56px;height:56px;border-radius:16px;background:linear-gradient(135deg,#7c5cff,#ff5c8a);display:grid;place-items:center;margin:0 auto}
.logo i{width:22px;height:22px;border-radius:50%;border:5px solid #fff}h1{margin:0;text-align:center;font-size:22px}
input{font:inherit;font-size:16px;padding:12px 14px;border-radius:12px;border:1px solid #ffffff22;background:#0d0f14;color:#eef0f4}
button{font:inherit;font-weight:700;padding:12px;border:0;border-radius:12px;background:#7c5cff;color:#fff;cursor:pointer}
p{margin:0;color:#e5484d;text-align:center;font-size:14px;min-height:1em}</style></head><body>
<form method="post" action="connexion"><div class="logo"><i></i></div><h1>Découverte</h1>
<input type="password" name="mdp" placeholder="Mot de passe" autocomplete="current-password" autofocus required>
<button>Se connecter</button><p>__ERREUR__</p></form>
<script>if(navigator.language&&!navigator.language.startsWith("fr")){document.documentElement.lang="en";
document.querySelector("input").placeholder="Password";document.querySelector("button").textContent="Sign in";
const p=document.querySelector("p");if(p.textContent)p.textContent=p.textContent.startsWith("Trop")?"Too many attempts, try again in a few minutes":"Wrong password"}</script>
</body></html>"""


def serveur_regle():
    return bool(JELLYFIN_URL and JELLYFIN_KEY) if SERVEUR == "jellyfin" else bool(PLEX_URL and PLEX_TOKEN)


def manquants():
    """Ce qu'il faut encore régler avant de pouvoir calculer et demander des albums."""
    m = []
    if SERVEUR == "jellyfin":
        if not (JELLYFIN_URL and JELLYFIN_KEY):
            m.append("Jellyfin")
    elif not (PLEX_URL and PLEX_TOKEN):
        m.append("Plex")
    if not MB_CONTACT:
        m.append("contact MusicBrainz")
    if not (LIDARR and LIDARR_KEY):
        m.append("Lidarr")
    elif not (PROFIL_QUALITE and PROFIL_META and RACINE):
        m.append("profils et dossier Lidarr")
    return m


def series_actives():
    return serveur_regle() and bool(SONARR and SONARR_KEY and PROFIL_SERIES and SERIES_DOSSIER and REG.get("tmdb_cle"))


def films_actifs():
    return serveur_regle() and bool(RADARR and RADARR_KEY and PROFIL_FILMS and FILMS_DOSSIER)


def nom_serveur():
    return "Jellyfin" if SERVEUR == "jellyfin" else "Plex"


def etat_reglages():
    valeurs = {k: ("" if REGLAGES[k][2] else REG.get(k, "")) for k in REGLAGES}
    valeurs["acces_protege"] = acces_protege()
    definis = {k: bool(REG.get(k)) for k in REGLAGES if REGLAGES[k][2]}
    m = manquants()
    return {"valeurs": valeurs, "definis": definis, "manque": m, "complet": not m, "films": films_actifs(), "series": series_actives(), "version": VERSION}


def enregistrer_reglages(nouveaux, effacer=()):
    """Enregistre les réglages envoyés par la page. Une clé secrète vide = inchangée. Renvoie un message d'erreur ou None."""
    actuel = lire_reglages()
    a_ecrire = {}
    for k, val in nouveaux.items():
        if k not in REGLAGES:
            continue
        val = str(val if val is not None else "").strip()[:500]
        if REGLAGES[k][2] and not val:
            continue                                    # clé secrète laissée vide : on garde l'ancienne
        a_ecrire[k] = val
    for k in effacer:
        if k in REGLAGES and REGLAGES[k][2]:
            a_ecrire[k] = ""
    if a_ecrire.get("mot_de_passe"):
        if len(a_ecrire["mot_de_passe"]) < 8:
            return "Le mot de passe doit faire au moins 8 caractères."
        a_ecrire["mot_de_passe"] = empreinte(a_ecrire["mot_de_passe"])
    for k_cle, k_url in CLE_URL.items():               # adresse changée : la clé doit être ressaisie
        nouvelle_url = a_ecrire.get(k_url, actuel[k_url]).rstrip("/")
        if nouvelle_url != str(actuel[k_url] or "").rstrip("/") and actuel[k_cle] and k_cle not in a_ecrire:
            return f"Tu as changé l'adresse de {k_url.split('_')[0].capitalize()} : saisis aussi sa clé de nouveau."
    if a_ecrire.get("serveur", "plex") not in ("plex", "jellyfin") or a_ecrire.get("qualite", "toutes") not in ("sans_perte", "toutes"):
        return "valeur invalide"
    with verrou_db, db() as c:
        c.executemany("INSERT OR REPLACE INTO reglages VALUES (?, ?)", a_ecrire.items())
    appliquer_reglages()
    return None


def tester_service(service, url, cle):
    """Teste la connexion à un service avec les valeurs saisies (clé vide = clé enregistrée, seulement si l'adresse
    n'a pas changé) et renvoie les choix utiles à la page (profils, dossiers, indexeurs, utilisateurs)."""
    if service == "tmdb":
        cle = cle or REG.get("tmdb_cle", "")
        if not cle:
            return {"ok": False, "message": "Clé manquante."}
        try:
            n = len((series.tmdb("genre/tv/list", cle) or {}).get("genres", []))
            return {"ok": True, "message": f"TMDB répond ({n} genres de séries)"}
        except urllib.error.HTTPError as e:
            return {"ok": False, "message": "Clé refusée" if e.code in (401, 403) else f"TMDB répond avec l'erreur {e.code}"}
        except Exception as e:
            return {"ok": False, "message": f"TMDB ne répond pas ({type(e).__name__})"}
    k_url = {"plex": "plex_url", "jellyfin": "jellyfin_url", "lidarr": "lidarr_url", "prowlarr": "prowlarr_url", "radarr": "radarr_url", "sonarr": "sonarr_url"}.get(service)
    if not k_url:
        return {"ok": False, "message": "service inconnu"}
    k_cle = next(k for k, u in CLE_URL.items() if u == k_url)
    url = str(url or "").strip().rstrip("/")
    if not re.match(r"https?://[^\s/]+", url):
        return {"ok": False, "message": "Adresse invalide : elle doit commencer par http:// ou https://"}
    if not cle:
        if url != str(REG.get(k_url) or "").rstrip("/"):
            return {"ok": False, "message": "Saisis la clé pour cette nouvelle adresse."}
        cle = REG.get(k_cle, "")
    if not cle:
        return {"ok": False, "message": "Clé manquante."}
    try:
        if service == "plex":
            d = http_json(f"{url}/library/sections", {"X-Plex-Token": cle}, timeout=15) or {}
            dirs = (d.get("MediaContainer") or {}).get("Directory", [])
            secs = [x.get("title") for x in dirs if x.get("type") == "artist"]
            return {"ok": True, "message": "Plex répond" + (f" · musique : {', '.join(secs)}" if secs else " · aucune bibliothèque de musique trouvée"),
                    "bibs_films": [x.get("title") for x in dirs if x.get("type") == "movie"]}
        if service == "jellyfin":
            h = {"Authorization": f'MediaBrowser Token="{cle}"', "X-Emby-Token": cle}
            info = http_json(f"{url}/System/Info", h, timeout=15) or {}
            users = [u.get("Name") for u in (http_json(f"{url}/Users", h, timeout=15) or [])]
            try:                                    # bibliothèques de films (facultatif : réservé aux administrateurs)
                bibs = [b.get("Name") for b in (http_json(f"{url}/Library/VirtualFolders", h, timeout=15) or []) if b.get("CollectionType") == "movies"]
            except Exception:
                bibs = []
            return {"ok": True, "message": f"{info.get('ProductName') or 'Jellyfin'} {info.get('Version', '')} répond", "utilisateurs": users, "bibs_films": bibs}
        if service == "lidarr":
            h = {"X-Api-Key": cle}
            st = http_json(f"{url}/api/v1/system/status", h, timeout=15) or {}
            return {"ok": True, "message": f"Lidarr {st.get('version', '')} répond",
                    "profils": [{"id": x["id"], "nom": x["name"]} for x in http_json(f"{url}/api/v1/qualityprofile", h, timeout=15) or []],
                    "metas": [{"id": x["id"], "nom": x["name"]} for x in http_json(f"{url}/api/v1/metadataprofile", h, timeout=15) or []],
                    "dossiers": [x["path"] for x in http_json(f"{url}/api/v1/rootfolder", h, timeout=15) or []]}
        if service == "prowlarr":
            ix = sorted(x["name"] for x in http_json(f"{url}/api/v1/indexer", {"X-Api-Key": cle}, timeout=15) or [] if x.get("enable", True))
            return {"ok": True, "message": f"Prowlarr répond · {len(ix)} indexeur(s) actif(s)", "indexeurs": ix}
        if service in ("radarr", "sonarr"):
            h = {"X-Api-Key": cle}
            st = http_json(f"{url}/api/v3/system/status", h, timeout=15) or {}
            return {"ok": True, "message": f"{service.capitalize()} {st.get('version', '')} répond",
                    "profils": [{"id": x["id"], "nom": x["name"]} for x in http_json(f"{url}/api/v3/qualityprofile", h, timeout=15) or []],
                    "dossiers": [x["path"] for x in http_json(f"{url}/api/v3/rootfolder", h, timeout=15) or []]}
    except urllib.error.HTTPError as e:
        return {"ok": False, "message": "Clé refusée" if e.code in (401, 403) else f"Le service répond avec l'erreur {e.code}"}
    except Exception as e:
        return {"ok": False, "message": f"Pas de réponse à cette adresse ({type(e).__name__})"}


def top_artistes(n):
    return jellyfin_top_artistes(n) if SERVEUR == "jellyfin" else plex_top_artistes(n)


def jellyfin_top_artistes(n):
    """Artistes les plus écoutés dans Jellyfin (ou Emby) sur la période : morceaux lus depuis la date de début, pondérés
    par leur nombre de lectures. Jellyfin ne garde que la DERNIÈRE date de lecture de chaque morceau : c'est une approximation."""
    from collections import Counter
    h = {"Authorization": f'MediaBrowser Token="{JELLYFIN_KEY}"', "X-Emby-Token": JELLYFIN_KEY}
    depuis = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - JOURS_ECOUTES * 86400))
    users = http_json(f"{JELLYFIN_URL}/Users", h, timeout=60) or []
    if JELLYFIN_USER:
        users = [u for u in users if u.get("Name", "").casefold() == JELLYFIN_USER.casefold()]
    c = Counter()
    for u in users:
        for page in range(40):                          # 40 x 500 morceaux au plus par utilisateur
            d = http_json(f"{JELLYFIN_URL}/Items?userId={u['Id']}&IncludeItemTypes=Audio&Recursive=true&Filters=IsPlayed"
                          f"&SortBy=DatePlayed&SortOrder=Descending&EnableUserData=true&EnableImages=false"
                          f"&StartIndex={page * 500}&Limit=500", h, timeout=180) or {}
            items, fini = d.get("Items", []), False
            for x in items:
                ud = x.get("UserData") or {}
                if str(ud.get("LastPlayedDate") or "")[:19] < depuis:
                    fini = True; break
                nom = (x.get("AlbumArtist") or (x.get("Artists") or [""])[0] or "").strip()
                if nom and cle(nom) not in ("variousartists", "various", "va", "artistesdivers"):
                    c[nom] += min(int(ud.get("PlayCount") or 1), 20)
            if fini or len(items) < 500:
                break
    return [nom for nom, _ in c.most_common(n)]


def plex_top_artistes(n):
    """Artistes les plus écoutés dans Plex (historique de lecture, titres de musique seulement) sur la période."""
    from collections import Counter
    depuis = int(time.time() - JOURS_ECOUTES * 86400)
    d = http_json(f"{PLEX_URL}/status/sessions/history/all?viewedAt>={depuis}&X-Plex-Container-Size=50000",
                  headers={"X-Plex-Token": PLEX_TOKEN}, timeout=180) or {}
    c = Counter()
    for x in (d.get("MediaContainer") or {}).get("Metadata", []):
        if x.get("type") != "track": continue
        nom = (x.get("grandparentTitle") or "").split(";")[0].strip()
        if nom and cle(nom) not in ("variousartists", "various", "va", "artistesdivers"):
            c[nom] += 1
    return [nom for nom, _ in c.most_common(n)]


def deezer(chemin, ttl=7 * 86400):
    url = "https://api.deezer.com/" + chemin
    v = cache_get("dz:" + url, ttl)
    if v is not None:
        return v
    for essai in range(4):
        try:
            v = http_json(url)
            if isinstance(v, dict) and (v.get("error") or {}).get("code") == 4:    # quota (50 requêtes / 5 s) : on patiente
                time.sleep(6); continue
            break
        except Exception:
            if essai == 3: raise
            time.sleep(3 * (essai + 1))
    time.sleep(0.15)
    if isinstance(v, dict) and v.get("error"):
        raise RuntimeError(f"Deezer {chemin} : {v['error'].get('message')}")
    cache_set("dz:" + url, v)
    return v


def deezer_id(nom):
    r = deezer("search/artist?limit=5&q=" + urllib.parse.quote(nom), ttl=30 * 86400)
    for a in r.get("data", []):
        if cle(a.get("name")) == cle(nom):
            return a["id"]
    return None


FANS = {}                     # (id Deezer de l'artiste, cle(titre)) -> fans Deezer de l'album (popularité, affichée dans la fiche)


def deezer_albums(id_):
    """Albums studio d'un artiste, du plus populaire (fans Deezer) au moins populaire."""
    al = [a for a in deezer(f"artist/{id_}/albums?limit=100").get("data", []) if a.get("record_type") == "album"]
    for a in al:
        FANS[(id_, cle(a["title"]))] = a.get("fans")
    return [a["title"] for a in sorted(al, key=lambda a: -(a.get("fans") or 0))][:8]


def mb(chemin, ttl=30 * 86400):
    url = "https://musicbrainz.org/ws/2/" + chemin + ("&" if "?" in chemin else "?") + "fmt=json"
    v = cache_get("mb:" + url, ttl)
    if v is not None:
        return v
    for essai in range(4):
        with verrou_mb:                                 # 1 requête par seconde maximum
            attente = 1.1 - (time.time() - dernier_mb[0])
            if attente > 0:
                time.sleep(attente)
            dernier_mb[0] = time.time()
            try:
                v = http_json(url); break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    v = {}; break
                if essai == 3: raise
            except Exception:
                if essai == 3: raise
        time.sleep(5 * (essai + 1))
    cache_set("mb:" + url, v)
    return v


def lidarr(chemin, methode="GET", donnees=None):
    return http_json(f"{LIDARR}/api/v1/{chemin}", {"X-Api-Key": LIDARR_KEY}, methode, donnees, timeout=300)


def radarr(chemin, methode="GET", donnees=None):
    return http_json(f"{RADARR}/api/v3/{chemin}", {"X-Api-Key": RADARR_KEY}, methode, donnees, timeout=120)


_radarr_cache = {"t": 0, "films": {}, "file": set()}


def etat_radarr(force=False):
    """tmdbId -> film Radarr, et ids des films en cours de téléchargement (cache 60 s)."""
    if force or time.time() - _radarr_cache["t"] > 60:
        _radarr_cache["films"] = {m["tmdbId"]: m for m in radarr("movie")}
        _radarr_cache["file"] = {r.get("movieId") for r in radarr("queue?pageSize=500").get("records", [])}
        _radarr_cache["t"] = time.time()
    return _radarr_cache["films"], _radarr_cache["file"]


ETIQUETTE_ATTENTE = "attente-decouverte"
_etiquette = {"id": None}


def etiquette_attente():
    """Id de l'étiquette Radarr de la file d'attente des films (créée au besoin)."""
    if _etiquette["id"] is None:
        t = next((x for x in radarr("tag") if x["label"] == ETIQUETTE_ATTENTE), None) or radarr("tag", "POST", {"label": ETIQUETTE_ATTENTE})
        _etiquette["id"] = t["id"]
    return _etiquette["id"]


def films_propositions():
    doc = json.load(open(FILMS_FICHIER, encoding="utf-8"))
    radarr_films, en_file = etat_radarr()
    tag = etiquette_attente()
    attente = sorted((m for m in radarr_films.values() if tag in (m.get("tags") or []) and not m.get("hasFile")), key=lambda m: m.get("added", ""))
    rang = {m["tmdbId"]: i + 1 for i, m in enumerate(attente)}
    doc["en_attente"] = len(attente)
    try:                                       # facultatif : films rangés ailleurs par un script de l'utilisateur (tmdb -> libellé)
        en_serie = json.load(open(os.path.join(DATA, "films-en-serie.json"), encoding="utf-8"))
    except Exception:
        en_serie = {}
    for f in doc["films"]:
        m = radarr_films.get(f["tmdb"])
        f["rang"] = rang.get(f["tmdb"])
        if str(f["tmdb"]) in en_serie:
            f["statut"], f["serie"] = "disponible", en_serie[str(f["tmdb"])]
            continue
        if not m:
            f["statut"] = ""
        elif f["rang"]:
            f["statut"] = "attente"
        elif m.get("hasFile"):
            f["statut"] = "disponible"
        elif m["id"] in en_file:
            f["statut"] = "en téléchargement"
        else:
            f["statut"] = "demandé"
    doc["demandes"] = sum(1 for f in doc["films"] if f["statut"])
    doc["arrives"] = sum(1 for f in doc["films"] if f["statut"] == "disponible")
    doc["recharge"] = films.etat["en_cours"]
    doc["calcul_erreur"] = films.etat["erreur"]
    return doc


def demander_film(tmdb, rafraichir=True):
    doc = json.load(open(FILMS_FICHIER, encoding="utf-8"))
    f = next((x for x in doc["films"] if x["tmdb"] == tmdb), None)
    if not f:
        return 404, "film absent des propositions"
    radarr_films, _ = etat_radarr(force=rafraichir)
    if tmdb in radarr_films:
        return 409, "déjà demandé"
    m = radarr(f"movie/lookup/tmdb?tmdbId={tmdb}")
    dossier = FILMS_DOSSIER_ANIM if FILMS_DOSSIER_ANIM and "Animation" in (f.get("genres") or []) else FILMS_DOSSIER
    f["dossier"] = dossier or f.get("dossier")
    m.update({"qualityProfileId": PROFIL_FILMS, "rootFolderPath": f["dossier"], "monitored": True, "tags": [etiquette_attente()],
              "minimumAvailability": "released", "addOptions": {"searchForMovie": False, "monitor": "movieOnly"}})
    radarr("movie", "POST", m)                 # pas de recherche ici : le distributeur (films.distribuer) la lance à son tour
    if rafraichir:
        etat_radarr(force=True)
    log("films : mis en file d'attente", f["titre"], f"({f['annee']})", "->", f["dossier"])
    return 200, "en file d'attente"


def demander_films(categorie=None):
    """« Tout demander » : met en file d'attente chaque film libre (d'une catégorie, ou de toute la liste)."""
    doc = films_propositions()
    libres = [f for f in doc["films"] if not f["statut"] and (categorie is None or f["categorie"] == categorie)]
    n = 0
    for f in libres:
        try:
            code, _ = demander_film(f["tmdb"], rafraichir=False)
            n += code == 200
        except Exception as e:
            log("films : demande groupée", f["titre"], e)
    etat_radarr(force=True)
    return n


# ------------------------------------------------------------------ normalisation
def cle(s):
    s = unicodedata.normalize("NFKD", (s or "").casefold().replace("&", " and "))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s*[\[(][^\])]*(deluxe|edition|remaster|explicit|expanded|anniversary|version|bonus)[^\])]*[\])]", "", s)
    s = re.sub(r"^the\s+", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


# ------------------------------------------------------------------ ce que je possède
def possede():
    """(artistes, albums) déjà présents : Lidarr (albums avec fichiers ou en cours) + dossiers de Musique-FLAC."""
    albums_mbid, noms = set(), set()
    artistes = [(a["id"], a["artistName"]) for a in lidarr("artist")]
    for i, (aid, nom) in enumerate(artistes, 1):          # artiste par artiste : la liste complète dépasse 256 Mo
        if i % 100 == 0:
            etat["progression"] = f"albums déjà possédés ({i}/{len(artistes)} artistes)"
        for a in lidarr(f"album?artistId={aid}"):
            avec = a.get("statistics", {}).get("trackFileCount", 0) > 0
            if avec or a.get("monitored"):
                albums_mbid.add(a["foreignAlbumId"])
            if avec:
                noms.add((cle(nom), cle(a["title"])))
    if os.path.isdir(MUSIQUE):
        for art in os.listdir(MUSIQUE):
            p = os.path.join(MUSIQUE, art)
            if os.path.isdir(p) and not art.startswith("@"):
                for alb in os.listdir(p):
                    if not alb.startswith("@"):
                        noms.add((cle(art), cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", alb))))
    return albums_mbid, noms


# ------------------------------------------------------------------ liste de courses : ne jamais la doubler
_courses = {"mtime": None, "ids": set(), "noms": set()}


def courses_exclues():
    """Albums présents dans la liste de courses (tous statuts) : identifiants MusicBrainz + (artiste, titre) normalisés."""
    import csv
    try:
        m = os.path.getmtime(COURSES)
    except OSError:
        return _courses["ids"], _courses["noms"]
    if m != _courses["mtime"]:
        ids, noms = set(), set()
        with open(COURSES, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f, delimiter=";"):
                if r.get("mb_album_id"):
                    ids.add(r["mb_album_id"])
                for art, alb in ((r.get("mb_artiste"), r.get("mb_album")), (r.get("artiste"), r.get("album"))):
                    if art and alb:
                        noms.add((cle(art), cle(alb)))
        _courses.update(mtime=m, ids=ids, noms=noms)
        log(f"liste de courses relue : {len(ids)} albums identifiés, {len(noms)} noms")
    return _courses["ids"], _courses["noms"]


def dans_courses(x):
    ids, noms = courses_exclues()
    return x["mbid"] in ids or (cle(x["artiste"]), cle(x["titre"])) in noms


# ------------------------------------------------------------------ « autre tome » (JVLIVS / JVLIVS III…)
ROMAINS = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
MOTS_TOME = {"vol", "volume", "part", "partie", "tome", "chapter", "chapitre", "pt"}
TECHNIQUES = {"bit", "bits", "khz", "hz", "cd", "cds", "kbps", "lp", "flac", "mp3"}


def mots(t):
    t = unicodedata.normalize("NFKD", (t or "").casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return [m for m in re.split(r"[^a-z0-9]+", t) if m]


def numero(jetons):
    j = list(jetons[:2])
    if j and j[0] in MOTS_TOME:
        j = j[1:]
    if not j:
        return None
    if len(j) > 1 and j[1] in TECHNIQUES:                   # « 24 bit », « 96 khz », « 2 cd » : pas un numéro de tome
        return None
    if j[0] in ROMAINS:
        return ROMAINS[j[0]]
    return int(j[0]) if re.fullmatch(r"\d{1,2}", j[0]) else None


def suite_suspecte(titre_voulu, titre_pris):
    """Vrai si la version prise est un AUTRE tome que l'album voulu (même règle que le script des courses)."""
    v, p = mots(titre_voulu), mots(titre_pris)
    tome_v, base = None, v
    for k in (2, 1):
        if len(v) > k and numero(v[-k:]) is not None and (k == 1 or v[-2] in MOTS_TOME):
            tome_v, base = numero(v[-k:]), v[:-k]
            break
    if not base:
        return False
    pos = [i for i in range(len(p) - len(base) + 1) if p[i:i + len(base)] == base]
    return bool(pos) and numero(p[pos[-1] + len(base):]) != tome_v


def verifier_prise(d, hist=None):
    """Si la version prise pour cette demande est un autre tome -> « mauvais album » (téléchargement laissé)."""
    hist = hist if hist is not None else lidarr("history?pageSize=200&sortKey=date&sortDirection=descending")["records"]
    debut = (d.get("debut") or "")[:19]
    for h in hist:
        if h["eventType"] == "grabbed" and h.get("albumId") == d["lidarr_album_id"] and h["date"] >= debut \
                and suite_suspecte(d["album"], h["sourceTitle"]):
            maj_demande(d["mbid"], statut="mauvais album", detail=f"version prise = autre tome : {h['sourceTitle'][:70]} (laissée dans qBittorrent)")
            log("MAUVAIS ALBUM", d["artiste"], d["album"], "->", h["sourceTitle"])
            demonitorer(d)
            return True
    return False


# ------------------------------------------------------------------ recherche de secours (titre simplifié via Prowlarr)
TYPO = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "’": "'", "‘": "'", "´": "'", "`": "'", "“": '"', "”": '"',
                      "Ÿ": "Y", "ÿ": "y", "·": " ", "•": " ", "…": " ", "№": "No"})


def simplifier(s):
    """« Angèle – Nonante‐cinq » -> « Angele - Nonante-cinq » (sans accents ni typographie spéciale)."""
    s = unicodedata.normalize("NFKD", (s or "").translate(TYPO))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^A-Za-z0-9' -]", " ", s).split())


def plat(s):
    return re.sub(r"[^a-z0-9]", "", simplifier(s).casefold())


TECH_SECOURS = {"mp3", "aac", "kbps", "320", "v0", "vbr", "cbr", "flac", "alac", "lossless", "bit", "bits", "khz", "hz", "web", "webrip", "cd", "cdrip", "eac", "hi", "res", "hires", "deluxe",
                "edition", "remaster", "remastered", "bonus", "track", "tracks", "version", "expanded", "explicit", "album", "vinyl", "rip",
                "the", "and", "et", "de", "le", "la", "les", "feat", "ft", "ost", "original", "soundtrack", "mp4", "24bits", "16bits", "notag"}


def reste_mots(titre, artiste, album):
    """Mots du nom de la version qui ne sont ni l'artiste, ni l'album, ni l'année, ni une mention technique, ni le groupe final."""
    mots_t = re.findall(r"[a-z0-9]+", simplifier(titre).casefold())
    if mots_t and "-" in titre.rsplit(" ", 1)[-1] + titre[-15:]:
        mots_t = mots_t[:-1]                                  # nom du groupe de diffusion en fin de titre (« -NOTAG »)
    connus = set(re.findall(r"[a-z0-9]+", simplifier(artiste).casefold())) | set(re.findall(r"[a-z0-9]+", simplifier(album).casefold()))
    return [m for m in mots_t if m not in connus and m not in TECH_SECOURS and not re.fullmatch(r"(19|20)\d\d|\d{1,3}|\d+(bit|khz)", m)]


def nom_pour_lidarr(r, artiste, album):
    """Lidarr ne sait pas lire « Artiste.Album.2023.FLAC… » : on présente « Artiste - Album (2023) [FLAC 24bit] ». Le lien ne change pas."""
    t = r["title"]
    annee = re.search(r"(?<!\d)(19|20)\d\d(?!\d)", t)
    qualite = " ".join(dict.fromkeys(m.upper() if m.lower() in ("flac", "alac") else m for m in re.findall(r"(?i)flac|alac|24.?bit|16.?bit|mp3|aac|320|v0", t)))
    qualite = qualite or ("FLAC" if QUALITE == "sans_perte" else "")
    return f"{simplifier(artiste) or artiste} - {simplifier(album) or album}" + (f" ({annee.group(0)})" if annee else "") + (f" [{qualite}]" if qualite else "")


def versions_lossless(artiste, album, prowlarr_url, prowlarr_cle, journal, requetes_max=2, sans_perte=None):
    """Versions de l'album (sans perte seulement si le réglage « qualité » le demande) chez les indexeurs (Prowlarr), meilleures d'abord (indexeurs préférés, puis sources). Indexeurs exclus ignorés."""
    vus, resultats = set(), []
    sa, sal = simplifier(artiste) or artiste, simplifier(album) or album
    for q in (f"{sa} {sal}".strip(), sal if len(plat(album)) >= 8 else None)[:requetes_max]:
        if not q:
            continue
        url = f"{prowlarr_url}/api/v1/search?type=search&limit=100&query=" + urllib.parse.quote(q)
        try:
            req = urllib.request.Request(url, headers={"X-Api-Key": prowlarr_cle, "Accept": "application/json"})
            for r in json.load(urllib.request.urlopen(req, timeout=120)):
                if r.get("guid") not in vus:
                    vus.add(r.get("guid")); resultats.append(r)
        except Exception as e:
            journal(f"secours : recherche Prowlarr impossible ({type(e).__name__})")
    pa, pal = plat(artiste) or re.sub(r"\W", "", artiste.casefold()), plat(album) or re.sub(r"\W", "", album.casefold())
    plat_titre = lambda t: plat(t) or re.sub(r"\W", "", t.casefold())
    # artiste principal (avant « & », « feat. », « , »…) : son nom doit TOUJOURS figurer dans la version (faille « Black Sheep » du 2026-10-29)
    _princ = re.split(r"\s*(?:&|,|\bfeat\.?|\bft\.?|\band\b|\bet\b|\bx\b|\bwith\b)\s*", artiste, flags=re.I)[0] or artiste
    pa_princ = (plat(_princ) or re.sub(r"\W", "", _princ.casefold()))[:12] or pa[:12]
    if sans_perte is None:
        sans_perte = QUALITE == "sans_perte"
    def bon(r):
        t, tp = r.get("title", ""), plat_titre(r.get("title", ""))
        qualite_ok = (re.search(r"flac|alac|lossless|24.?bit", t, re.I) and not re.search(r"\bmp3\b|320\s?kbps|\baac\b", t, re.I)) if sans_perte else True
        return (pal in tp and pa_princ in tp and qualite_ok and int(r.get("seeders") or 0) >= 1
                and int(r.get("size") or 0) > (40 if sans_perte else 20) * 1024 * 1024 and not suite_suspecte(album, t) and (r.get("downloadUrl") or r.get("magnetUrl"))
                and not reste_mots(t, artiste, album))                    # rien d'autre que artiste/album/année/technique
    candidats = [r for r in resultats if bon(r) and not str(r.get("indexer", "")).startswith(tuple(INDEXEURS_EXCLUS) or ("\0",))]
    return sorted(candidats, key=lambda r: (str(r.get("indexer", "")).startswith(tuple(INDEXEURS_PREFERES) or ("\0",)), int(r.get("seeders") or 0)), reverse=True)


def recherche_secours(artiste, album, prowlarr_url, prowlarr_cle, lidarr_post, journal, lidarr_get=None):
    """Cherche l'album sur les indexeurs (Prowlarr) avec un titre simplifié, puis PROPOSE à Lidarr les meilleures versions
    lossless (release/push). Lidarr refait tous ses contrôles avant d'accepter. Renvoie le titre accepté, ou None."""
    plat_titre = lambda t: plat(t) or re.sub(r"\W", "", t.casefold())
    candidats = versions_lossless(artiste, album, prowlarr_url, prowlarr_cle, journal)
    if candidats and lidarr_get:                 # liste noire : Lidarr compare les NOMS, or on présente un nom simplifié
        try:
            bloques = {plat_titre(b.get("sourceTitle", "")) for b in lidarr_get("blocklist?pageSize=2000")["records"]}
        except Exception as e:
            journal(f"secours : liste noire illisible ({type(e).__name__}) : aucune proposition, par prudence")
            return None
        ecartes = [r for r in candidats if plat_titre(r["title"]) in bloques or plat_titre(nom_pour_lidarr(r, artiste, album)) in bloques]
        if ecartes:
            journal(f"secours : {len(ecartes)} version(s) écartée(s) car sur liste noire : " + ", ".join(r["title"][:50] for r in ecartes[:3]))
        candidats = [r for r in candidats if r not in ecartes]
        if not candidats:
            journal(f"secours : seules des versions sur liste noire pour « {simplifier(artiste)} – {simplifier(album)} »")
            return None
    for r in candidats[:3]:
        proposition = {"title": nom_pour_lidarr(r, artiste, album), "downloadUrl": r.get("downloadUrl") or r.get("magnetUrl"), "protocol": "torrent",
                       "publishDate": r.get("publishDate"), "indexer": r.get("indexer"), "size": r.get("size"), "guid": r.get("guid")}
        try:
            decisions = lidarr_post("release/push", proposition) or []
        except Exception as e:
            journal(f"secours : proposition refusée par Lidarr ({type(e).__name__}: {str(e)[:80]})")
            continue
        decisions = decisions if isinstance(decisions, list) else [decisions]
        if any(not d.get("rejected") for d in decisions):
            journal(f"secours : version proposée et acceptée par Lidarr : {r['title'][:80]} ({r.get('indexer')}) présentée comme « {proposition['title']} »")
            return r["title"]
        journal(f"secours : refusée par Lidarr : {r['title'][:60]} -> {[x for d in decisions for x in d.get('rejections', [])][:2]}")
    if not candidats:
        journal(f"secours : aucune version lossless trouvée pour « {simplifier(artiste)} – {simplifier(album)} »")
    return None


# ------------------------------------------------------------------ MusicBrainz : release-group studio
def release_group(artiste, titre, mbid_lastfm):
    """Retourne {mbid, titre, annee, artiste_mbid, artiste} pour un album studio, ou None."""
    rg = None
    if mbid_lastfm:
        r = mb(f"release/{mbid_lastfm}?inc=release-groups+artist-credits")
        if r and r.get("release-group"):
            rg = r["release-group"]; rg.setdefault("artist-credit", r.get("artist-credit", []))
        if not rg:
            r = mb(f"release-group/{mbid_lastfm}?inc=artist-credits")
            if r and r.get("id"):
                rg = r
    if not rg:
        q = f'releasegroup:"{titre.replace(chr(34), "")}" AND artist:"{artiste.replace(chr(34), "")}"'
        r = mb("release-group?limit=10&query=" + urllib.parse.quote(q))
        for x in (r or {}).get("release-groups", []):
            noms = " ".join(c.get("name", "") + c.get("joinphrase", "") for c in x.get("artist-credit", []))
            if cle(x.get("title")) == cle(titre) and cle(artiste) in cle(noms):
                rg = x; break
    if not rg:
        return None
    if rg.get("primary-type") != "Album" or rg.get("secondary-types"):
        return None                                   # pas de compilation, live, single, bootleg…
    credit = rg.get("artist-credit") or [{}]
    art = credit[0].get("artist", {})
    return {"mbid": rg["id"], "titre": rg.get("title", titre), "annee": (rg.get("first-release-date") or "")[:4],
            "artiste_mbid": art.get("id", ""), "artiste": art.get("name", artiste)}


# ------------------------------------------------------------------ disponibilité FLAC (2026-12-14)
def dispo_flac(artiste, album):
    """Vrai si au moins une version lossless (>= 1 source) existe chez les indexeurs. Une recherche Prowlarr, en cache
    (14 j si trouvée, 7 j sinon)."""
    k = "flac:" + cle(artiste) + "|" + cle(album)
    v = cache_get(k, 14 * 86400)
    if v is not None and (v.get("ok") or time.time() - v.get("t", 0) < 7 * 86400):
        return v.get("ok")
    if QUALITE != "sans_perte" or not PROWLARR_KEY:
        return True
    try:
        ok = bool(versions_lossless(artiste, album, PROWLARR, PROWLARR_KEY, lambda *a: None, requetes_max=1))
    except Exception as e:
        log("dispo flac", artiste, album, e); return False
    cache_set(k, {"ok": ok, "t": time.time()})
    time.sleep(2)                                    # ménager les indexeurs
    return ok


# ------------------------------------------------------------------ indice composite des albums (2026-12-14)
_notes = {"t": 0, "d": {"wd": {}, "pf": {}}}


def notes_fichier():
    try:
        t_ = os.path.getmtime(NOTES_FICHIER)
        if t_ != _notes["t"]:
            _notes.update(t=t_, d=json.load(open(NOTES_FICHIER)))
    except Exception:
        pass
    return _notes["d"]


def note_mb(mbid, reseau=False):
    """Note des membres MusicBrainz (sur 5) et nombre de votes ; sans réseau = cache seulement."""
    if not mbid:
        return None, 0
    url = f"release-group/{mbid}?inc=ratings"
    v = mb(url) if reseau else cache_get("mb:https://musicbrainz.org/ws/2/" + url + "&fmt=json", 30 * 86400)
    r = (v or {}).get("rating") or {}
    return r.get("value"), r.get("votes-count") or 0


def indice(c):
    """Indice composite sur 10 (moyenne des critiques ; MusicBrainz pèse selon ses votes, 0,7 max) + détail pour la fiche."""
    d = notes_fichier(); det = []; somme = poids = 0.0
    for src, (n, brut) in (d.get("wd", {}).get(c.get("mbid")) or {}).items():
        det.append({"source": src, "note": n, "brut": brut}); somme += n; poids += 1
    p = d.get("pf", {}).get(cle(c.get("artiste")) + "|" + cle(c.get("titre")))
    if p and not any(x["source"] == "Pitchfork" for x in det):
        det.append({"source": "Pitchfork", "note": p[0], "brut": f"{p[0]}/10" + (f" ({p[2]})" if p[2] else "")}); somme += p[0]; poids += 1
    v, n = note_mb(c.get("mbid"))
    if v and n >= 2:
        w = min(n, 10) / 10 * 0.7
        det.append({"source": "MusicBrainz (membres)", "note": round(v * 2, 1), "brut": f"{v}/5 ({n} votes)"}); somme += v * 2 * w; poids += w
    if c.get("fans"):
        det.append({"source": "Deezer (popularité)", "note": None, "brut": f"{c['fans']:,} fans".replace(",", " ")})
    return (round(somme / poids, 1) if poids >= 0.7 else None), det


def rechauffer_notes(cartes):
    for i, c in enumerate(cartes, 1):
        try:
            note_mb(c.get("mbid"), reseau=True)
        except Exception as e:
            log("note musicbrainz", c.get("titre"), e)


NOUVEAUTES_MAX, NOUVEAUTES_JOURS = 30, 365


def nouveautes(mes, albums_mbid, noms, refus, demandes, vus):
    """Albums studio sortis depuis moins d'un an par les artistes que l'utilisateur écoute (Plex ou Jellyfin), disponibles en FLAC si demandé."""
    auj = datetime.date.today().isoformat()
    limite = (datetime.date.today() - datetime.timedelta(days=NOUVEAUTES_JOURS)).isoformat()
    cartes = []
    for i, a in enumerate(mes, 1):
        if len(cartes) >= NOUVEAUTES_MAX:
            break
        etat["progression"] = f"nouveautés de {a} ({i}/{len(mes)}) — {len(cartes)} trouvées"
        try:
            id_ = deezer_id(a)
            al = deezer(f"artist/{id_}/albums?limit=50", ttl=86400).get("data", []) if id_ else []
        except Exception as e:
            log("nouveautés deezer", a, e); continue
        for x in al:
            if x.get("record_type") != "album" or not (limite <= (x.get("release_date") or "") <= auj):
                continue
            try:
                rg = release_group(a, x["title"], "")
            except Exception as e:
                log("nouveautés musicbrainz", a, x["title"], e); continue
            if not rg or rg["mbid"] in vus or rg["mbid"] in albums_mbid or rg["mbid"] in refus \
                    or (cle(rg["artiste"]), cle(rg["titre"])) in noms or (cle(a), cle(rg["titre"])) in noms or dans_courses(rg):
                continue
            if not dispo_flac(rg["artiste"], rg["titre"]):
                continue
            vus.add(rg["mbid"])
            cartes.append({**rg, "score": 10.0, "parce_que": [a], "nouveaute": True, "flac": QUALITE == "sans_perte", "demande": rg["mbid"] in demandes, "fans": x.get("fans")})
    return cartes


# ------------------------------------------------------------------ calcul des recommandations
def calculer():
    if etat["en_cours"]:
        return
    if manquants():
        etat["erreur"] = "réglages incomplets : " + ", ".join(manquants())
        return
    etat.update(en_cours=True, erreur="", progression=f"lecture de vos écoutes {nom_serveur()}")
    try:
        mes = top_artistes(NB_TOP)
        if not mes:
            raise RuntimeError(f"aucune écoute trouvée dans {nom_serveur()} sur la période")
        mes_cles = {cle(n) for n in mes}
        score, parce_que, ids = defaultdict(float), defaultdict(list), {}
        for i, a in enumerate(mes, 1):
            etat["progression"] = f"artistes similaires {i}/{len(mes)}"
            try:
                id_ = deezer_id(a)
                sim = deezer(f"artist/{id_}/related?limit={NB_SIMILAIRES}").get("data", []) if id_ else []
            except Exception as e:
                log("similaires", a, e); continue
            for rang, s in enumerate(sim):
                if cle(s["name"]) in mes_cles:
                    continue
                score[s["name"]] += 1 - rang / max(len(sim), 1)          # le premier similaire compte le plus
                parce_que[s["name"]].append(a)
                ids[s["name"]] = s["id"]
        classes = sorted(score, key=lambda n: -score[n])
        etat["progression"] = "albums déjà possédés"
        albums_mbid, noms = possede()
        with verrou_db, db() as c:
            refus = {r["mbid"] for r in c.execute("SELECT mbid FROM refus")}
            demandes = {r["mbid"] for r in c.execute("SELECT mbid FROM demandes")}
        cartes = nouveautes(mes, albums_mbid, noms, refus, demandes, set())
        nb_nouv = len(cartes)
        for n, nom in enumerate(classes, 1):
            if len(cartes) >= RESERVE + nb_nouv:
                break
            etat["progression"] = f"albums de {nom} ({n}/{len(classes)}) — {len(cartes)} trouvés"
            try:
                tops = deezer_albums(ids[nom])
            except Exception as e:
                log("albums deezer", nom, e); continue
            pris = 0
            for titre in tops:
                if pris >= ALBUMS_PAR_ARTISTE:
                    break
                try:
                    rg = release_group(nom, titre, "")
                except Exception as e:
                    log("musicbrainz", nom, titre, e); continue
                if not rg or rg["mbid"] in {c["mbid"] for c in cartes}:
                    continue
                if rg["mbid"] in albums_mbid or rg["mbid"] in refus or (cle(rg["artiste"]), cle(rg["titre"])) in noms \
                        or (cle(nom), cle(rg["titre"])) in noms or dans_courses(rg):
                    continue
                if not dispo_flac(rg["artiste"], rg["titre"]):      # 2026-12-14 : on ne propose que ce qui existe en FLAC
                    continue
                pris += 1
                cartes.append({**rg, "score": round(score[nom], 3), "parce_que": parce_que[nom][:4],
                               "demande": rg["mbid"] in demandes, "flac": QUALITE == "sans_perte", "fans": FANS.get((ids[nom], cle(titre)))})
        etat["progression"] = "notes MusicBrainz des albums"
        rechauffer_notes(cartes)
        with verrou_db, db() as c:
            c.execute("INSERT OR REPLACE INTO reco VALUES (1, ?, ?)", (json.dumps(cartes), time.time()))
            c.execute("DELETE FROM selection")              # nouvelle réserve -> nouvelle sélection du jour
        etat["calcul"] = time.strftime("%d/%m à %H:%M")
        log(f"recommandations : {len(cartes)} albums")
    except Exception as e:
        etat["erreur"] = f"{type(e).__name__}: {e}"
        log("ERREUR calcul", traceback.format_exc())
    finally:
        etat.update(en_cours=False, progression="")


# ------------------------------------------------------------------ demandes vers Lidarr
def maj_demande(mbid, **champs):
    champs["maj"] = time.time()
    with verrou_db, db() as c:
        avant = c.execute("SELECT statut, artiste, album FROM demandes WHERE mbid = ?", (mbid,)).fetchone()
        c.execute(f"UPDATE demandes SET {', '.join(k + ' = ?' for k in champs)} WHERE mbid = ?", (*champs.values(), mbid))
    st = champs.get("statut")
    if avant and st != avant["statut"]:
        if st == "disponible":
            notifier("album", T("🎵 Album disponible", "🎵 Album available"), f"{avant['artiste']} — {avant['album']}")
        elif st == "introuvable":
            notifier("introuvable", T("Album introuvable", "Album not found"), f"{avant['artiste']} — {avant['album']}")


def demander(carte):
    mbid = carte["mbid"]
    with verrou_db, db() as c:
        c.execute("INSERT OR REPLACE INTO demandes (mbid, artiste, album, artiste_mbid, lidarr_artiste_id, lidarr_album_id, "
                  "statut, detail, ts, maj, origine, annee, type, retire) VALUES (?, ?, ?, ?, NULL, NULL, 'en préparation', '', ?, ?, ?, ?, ?, 0)",
                  (mbid, carte["artiste"], carte["titre"], carte["artiste_mbid"], time.time(), time.time(),
                   carte.get("origine", "decouverte"), carte.get("annee", ""), carte.get("type", "")))
    threading.Thread(target=_demander, args=(carte,), daemon=True).start()


def attendre_lidarr(artiste_id):
    """F1 : attend la fin des commandes Lidarr en cours sur cet artiste (ajout, rafraîchissement, analyse)."""
    for _ in range(90):
        actives = [c for c in lidarr("command") if c.get("status") in ("queued", "started")
                   and (c.get("body", {}).get("artistId") == artiste_id or artiste_id in (c.get("body", {}).get("artistIds") or []))]
        if not actives:
            break
        time.sleep(5)
    time.sleep(10)


def nettoyer_piege(artiste_id, garder):
    """F2 : décoche les albums cochés par le piège chez un artiste NON surveillé (sans danger : rien n'est cherché)."""
    if lidarr(f"artist/{artiste_id}")["monitored"]:
        return []
    cibles = [x for x in lidarr(f"album?artistId={artiste_id}") if x["monitored"] and x["id"] not in garder]
    if cibles:
        lidarr("album/monitor", "PUT", {"albumIds": [x["id"] for x in cibles], "monitored": False})
        log("piège décoché :", len(cibles), "album(s) chez l'artiste", artiste_id)
    return [x["title"] for x in cibles]


def _demander(carte):
    mbid = carte["mbid"]
    trouve = lambda aid: next((x for x in lidarr(f"album?artistId={aid}") if x["foreignAlbumId"] == mbid), None)
    try:
        with verrou_lidarr:
            artistes = {a["foreignArtistId"]: a for a in lidarr("artist")}
            art = artistes.get(carte["artiste_mbid"])
            if not art:
                look = lidarr("artist/lookup?term=" + urllib.parse.quote("lidarr:" + carte["artiste_mbid"]))
                if not look:
                    raise RuntimeError("artiste introuvable dans Lidarr")
                a = look[0]
                a.update({"qualityProfileId": PROFIL_QUALITE, "metadataProfileId": carte.get("profil_meta", PROFIL_META), "rootFolderPath": RACINE,
                          "monitored": False, "monitorNewItems": "none",
                          "addOptions": {"monitor": "none", "searchForMissingAlbums": False}})
                art = lidarr("artist", "POST", a)
                log("artiste ajouté", art["artistName"], art["id"])
                time.sleep(5)
                attendre_lidarr(art["id"])                    # F1 : laisser Lidarr finir l'ajout
            alb = trouve(art["id"])
            if not alb:                                       # F3 : rafraîchissement ciblé, artiste NON surveillé
                if lidarr(f"artist/{art['id']}")["monitored"]:
                    raise RuntimeError("album inconnu de Lidarr et artiste occupé (autre demande en cours) : réessayez plus tard")
                maj_demande(mbid, detail="mise à jour de la discographie dans Lidarr…")
                if carte.get("profil_meta") and art.get("metadataProfileId") != carte["profil_meta"]:
                    a = lidarr(f"artist/{art['id']}")             # EP / live / compilation : profil élargi pour CET artiste
                    a["metadataProfileId"] = carte["profil_meta"]
                    lidarr(f"artist/{art['id']}", "PUT", a)
                lidarr("command", "POST", {"name": "RefreshArtist", "artistId": art["id"]})
                time.sleep(5)
                attendre_lidarr(art["id"])
                alb = trouve(art["id"])
            if not alb:
                raise RuntimeError("album inconnu de Lidarr, même après mise à jour de l'artiste")
            maj_demande(mbid, lidarr_artiste_id=art["id"], lidarr_album_id=alb["id"])
            with verrou_db, db() as c:
                autorises = {r["lidarr_album_id"] for r in c.execute(
                    "SELECT lidarr_album_id FROM demandes WHERE lidarr_artiste_id = ? AND mbid != ? AND statut IN ('en préparation', 'demandé', 'en téléchargement')",
                    (art["id"], mbid))}
            nettoyer_piege(art["id"], autorises)                  # F2
            autres = [x["title"] for x in lidarr(f"album?artistId={art['id']}") if x["monitored"] and x["id"] not in autorises | {alb["id"]}]
            if autres:
                raise RuntimeError("d'autres albums de cet artiste sont surveillés (courses de nuit ?) : " + ", ".join(autres[:5]))
            for essai in range(2):
                a = lidarr(f"artist/{art['id']}")
                a["monitored"] = True; a["monitorNewItems"] = "none"
                lidarr(f"artist/{art['id']}", "PUT", a)
                lidarr("album/monitor", "PUT", {"albumIds": [alb["id"]], "monitored": True})
                time.sleep(20)                                     # contrôle différé
                if lidarr(f"album/{alb['id']}")["monitored"] and lidarr(f"artist/{art['id']}")["monitored"]:
                    break
                log("Lidarr a décoché l'album ou l'artiste après coup, nouvelle tentative", carte["titre"])
                attendre_lidarr(art["id"])
            else:
                raise RuntimeError("l'album ne reste pas surveillé dans Lidarr")
            surv = {x["id"] for x in lidarr(f"album?artistId={art['id']}") if x["monitored"]}
            if surv - autorises - {alb["id"]} or lidarr(f"artist/{art['id']}")["monitorNewItems"] != "none":
                lidarr("album/monitor", "PUT", {"albumIds": list(surv - autorises), "monitored": False})
                raise RuntimeError("contrôle avant recherche échoué : d'autres albums se sont retrouvés surveillés (annulé)")
            debut = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
            cmd = lidarr("command", "POST", {"name": "AlbumSearch", "albumIds": [alb["id"]]})
        maj_demande(mbid, statut="demandé", detail=debut)
        log("demande lancée", carte["artiste"], carte["titre"])
        for _ in range(24):                                       # vérifier ce qui a été pris (autre tome ?)
            time.sleep(5)
            if lidarr(f"command/{cmd['id']}")["status"] in ("completed", "failed", "aborted"):
                break
        d = {"mbid": mbid, "artiste": carte["artiste"], "album": carte["titre"], "debut": debut,
             "lidarr_album_id": alb["id"], "lidarr_artiste_id": art["id"]}
        if not verifier_prise(d) and PROWLARR_KEY:                 # rien de pris ? recherche de secours (titre simplifié)
            hist = lidarr("history?pageSize=100&sortKey=date&sortDirection=descending")["records"]
            if not any(h["eventType"] == "grabbed" and h.get("albumId") == alb["id"] and h["date"] >= debut for h in hist):
                if recherche_secours(carte["artiste"], carte["titre"], PROWLARR, PROWLARR_KEY,
                                     lambda p, x: lidarr(p, "POST", x), lambda m: log(m), lambda p: lidarr(p)):
                    time.sleep(15)
                    verifier_prise(d)
    except Exception as e:
        maj_demande(mbid, statut="erreur", detail=str(e)[:300])
        log("ERREUR demande", carte["artiste"], carte["titre"], e)


def demonitorer(d):
    lidarr("album/monitor", "PUT", {"albumIds": [d["lidarr_album_id"]], "monitored": False})
    with verrou_db, db() as c:
        autres = c.execute("SELECT COUNT(*) FROM demandes WHERE lidarr_artiste_id = ? AND mbid != ? AND statut IN ('demandé', 'en téléchargement')",
                           (d["lidarr_artiste_id"], d["mbid"])).fetchone()[0]
    # l'artiste n'est dé-surveillé que si plus AUCUN album n'est surveillé chez lui (ex. courses de nuit en cours)
    encore = any(x["monitored"] for x in lidarr(f"album?artistId={d['lidarr_artiste_id']}"))
    if not autres and not encore:
        a = lidarr(f"artist/{d['lidarr_artiste_id']}")
        a["monitored"] = False; a["monitorNewItems"] = "none"
        lidarr(f"artist/{d['lidarr_artiste_id']}", "PUT", a)


def suivre():
    """Statut des demandes : demandé -> en téléchargement -> disponible (ou introuvable)."""
    with verrou_db, db() as c:
        ds = [dict(r) for r in c.execute("SELECT * FROM demandes WHERE statut IN ('demandé', 'en téléchargement')")]
    if not ds:
        return
    file = {r["albumId"]: r for r in lidarr("queue?pageSize=500")["records"]}
    hist = lidarr("history?pageSize=500&sortKey=date&sortDirection=descending")["records"]
    for d in ds:
        try:
            if d["statut"] == "demandé" and verifier_prise({**d, "debut": d["detail"]}, hist):
                continue
            alb = lidarr(f"album/{d['lidarr_album_id']}")
            st = alb.get("statistics", {})
            avec, total = st.get("trackFileCount", 0), st.get("trackCount", 0)
            prises = [h for h in hist if h.get("albumId") == d["lidarr_album_id"] and h["eventType"] == "grabbed" and h["date"] >= d["detail"][:19]]
            # Disponible = album COMPLET, ou au moins un téléchargement arrivé depuis la demande.
            # Des pistes déjà là avant la demande (album « à compléter ») ne suffisent pas (défaut corrigé le 2026-12-03).
            if avec > 0 and d["lidarr_album_id"] not in file and (avec >= total or prises or d["statut"] == "en téléchargement"):
                maj_demande(d["mbid"], statut="disponible", detail=f"{avec}/{total} pistes")
                demonitorer(d)
            elif d["lidarr_album_id"] in file:
                q = file[d["lidarr_album_id"]]
                pct = 100 - round(100 * q.get("sizeleft", 0) / q["size"]) if q.get("size") else 0
                maj_demande(d["mbid"], statut="en téléchargement", detail=f"{pct} %")
            else:
                if not prises and time.time() - d["maj"] > 600 and d["statut"] == "demandé":
                    maj_demande(d["mbid"], statut="introuvable", detail=(f"toujours {avec}/{total} pistes : " if avec else "") + "aucune version lossless trouvée sur les indexeurs")
                    demonitorer(d)
                elif d["statut"] == "en téléchargement":    # téléchargement retiré (bloqué / liste noire) sans aucun fichier
                    maj_demande(d["mbid"], statut="introuvable", detail="téléchargement retiré (bloqué), aucune autre version")
                    demonitorer(d)
        except Exception as e:
            log("suivi", d["artiste"], d["album"], e)


# ------------------------------------------------------------------ liste de souhaits
MBID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
EN_COURS = ("en préparation", "demandé", "en téléchargement")


def chercher_artistes(q):
    """Recherche d'artistes : Lidarr (mêmes identifiants) + une requête MusicBrainz pour pays et années ; MusicBrainz seul en secours."""
    res, ordre = {}, []
    try:
        dans = {a["foreignArtistId"]: a["id"] for a in lidarr("artist")}
        for a in lidarr("artist/lookup?term=" + urllib.parse.quote(q))[:15]:
            m = a.get("foreignArtistId")
            if not m or m in res:
                continue
            ordre.append(m)
            res[m] = {"mbid": m, "nom": a.get("artistName", ""), "description": a.get("disambiguation") or "",
                      "resume": (a.get("overview") or "")[:220], "type": a.get("artistType") or "",
                      "dans_lidarr": m in dans, "pays": "", "annees": ""}
    except Exception as e:
        log("souhaits : recherche Lidarr impossible, MusicBrainz seul :", e)
    try:
        for a in mb("artist?limit=15&query=" + urllib.parse.quote(q), ttl=86400).get("artists", []):
            m = a["id"]
            vie = a.get("life-span") or {}
            debut, fin = (vie.get("begin") or "")[:4], (vie.get("end") or "")[:4]
            annees = f"{debut}–{fin}" if debut and fin else (f"depuis {debut}" if debut and not vie.get("ended") else debut)
            info = {"pays": a.get("country") or (a.get("area") or {}).get("name", ""), "annees": annees}
            if m in res:
                res[m].update(info)
                if not res[m]["description"]:
                    res[m]["description"] = a.get("disambiguation") or ""
            elif len(ordre) < 15 and int(a.get("score", 0)) >= 60:
                ordre.append(m)
                res[m] = {"mbid": m, "nom": a.get("name", ""), "description": a.get("disambiguation") or "", "resume": "",
                          "type": a.get("type") or "", "dans_lidarr": False, **info}
    except Exception as e:
        log("souhaits : recherche MusicBrainz impossible :", e)
    return [res[m] for m in ordre]


TYPES_TOUT = {"Live", "Compilation", "Soundtrack", "Remix", "Mixtape/Street", "DJ-mix"}


def discographie(artiste_mbid, tout=False):
    """Albums (release-groups) d'un artiste depuis MusicBrainz, avec leur statut (possédé, demandé, disponible)."""
    groupes, offset = [], 0
    while True:
        r = mb(f"release-group?artist={artiste_mbid}&release-group-status=website-default&limit=100&offset={offset}", ttl=7 * 86400)   # disques officiels seulement (pas de bootlegs)
        groupes += r.get("release-groups", [])
        offset += 100
        if offset >= int(r.get("release-group-count", 0)) or offset >= 500:
            break
    nom = ""
    try:
        nom = mb(f"artist/{artiste_mbid}", ttl=30 * 86400).get("name", "")
    except Exception:
        pass
    # ce que je possède déjà : albums Lidarr avec fichiers + dossiers de Musique-FLAC au nom de l'artiste
    possedes_mbid, possedes_noms = set(), set()
    try:
        art = next((a for a in lidarr("artist") if a["foreignArtistId"] == artiste_mbid), None)
        if art:
            nom = nom or art["artistName"]
            for a in lidarr(f"album?artistId={art['id']}"):
                if a.get("statistics", {}).get("trackFileCount", 0) > 0:
                    possedes_mbid.add(a["foreignAlbumId"]); possedes_noms.add(cle(a["title"]))
    except Exception as e:
        log("souhaits : Lidarr indisponible pour les statuts :", e)
    if os.path.isdir(MUSIQUE) and nom:
        for d in os.listdir(MUSIQUE):
            if cle(d) == cle(nom) and os.path.isdir(os.path.join(MUSIQUE, d)):
                possedes_noms |= {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))}
    with verrou_db, db() as c:
        dem = {r["mbid"]: dict(r) for r in c.execute("SELECT mbid, statut, detail FROM demandes")}
    albums = []
    for g in groupes:
        prim, sec = g.get("primary-type"), g.get("secondary-types") or []
        if tout:
            if prim not in ("Album", "EP") or (set(sec) - TYPES_TOUT):
                continue
        elif prim != "Album" or sec:
            continue
        etiquette = " · ".join(sec) if sec else prim
        d = dem.get(g["id"])
        statut = "possede" if (g["id"] in possedes_mbid or cle(g["title"]) in possedes_noms) else (d["statut"] if d else "")
        albums.append({"mbid": g["id"], "titre": g["title"], "annee": (g.get("first-release-date") or "")[:4],
                       "type": etiquette, "studio": prim == "Album" and not sec, "statut": statut,
                       "detail": d["detail"] if d and d["statut"] not in ("demandé",) else ""})
    albums.sort(key=lambda a: (bool(a["annee"]), a["annee"]), reverse=True)     # plus récents d'abord, sans date à la fin
    return {"artiste": nom, "mbid": artiste_mbid, "albums": albums}


def chercher_albums(q):
    """Recherche d'albums par titre (et nom d'artiste) dans MusicBrainz, avec le même statut que la discographie."""
    termes = re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', " ", q).strip()
    requete = f"(artist:({termes}) AND releasegroup:({termes})) OR releasegroup:({termes})"
    r = mb("release-group?limit=100&query=" + urllib.parse.quote(requete), ttl=86400)
    with verrou_db, db() as c:
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT mbid, statut, detail FROM demandes")}
    dossiers = {}
    if os.path.isdir(MUSIQUE):
        dossiers = {cle(d): d for d in os.listdir(MUSIQUE)}
    possedes_par_artiste = {}
    albums = []
    for g in r.get("release-groups", []):
        prim, sec = g.get("primary-type"), g.get("secondary-types") or []
        if prim not in ("Album", "EP") or (set(sec) - TYPES_TOUT) or int(g.get("score", 0)) < 50:
            continue
        credit = (g.get("artist-credit") or [{}])[0]
        art = credit.get("artist") or {}
        if not art.get("id"):
            continue
        nom = art.get("name", "")
        if nom not in possedes_par_artiste:
            d = dossiers.get(cle(nom))
            possedes_par_artiste[nom] = {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))} if d else set()
        dd = dem.get(g["id"])
        statut = "possede" if cle(g["title"]) in possedes_par_artiste[nom] else (dd["statut"] if dd else "")
        albums.append({"mbid": g["id"], "titre": g["title"], "artiste": nom, "artiste_mbid": art["id"],
                       "annee": (g.get("first-release-date") or "")[:4], "type": " · ".join(sec) if sec else prim,
                       "studio": prim == "Album" and not sec, "statut": statut,
                       "detail": dd["detail"] if dd and dd["statut"] not in ("demandé",) else "", "_editions": int(g.get("count", 0) or 0)})
    # tri : l'artiste nommé dans la recherche d'abord, « Various Artists » en dernier, puis l'ordre de MusicBrainz
    mots_q = set(cle(q).split())
    def rang(a):
        mots_a, mots_t = set(cle(a["artiste"]).split()), set(cle(a["titre"]).split())
        artiste_nomme = bool(mots_a) and mots_a <= mots_q
        reste = mots_q - mots_a if artiste_nomme else mots_q          # ce qui reste de la recherche = le titre cherché
        titre_exact = bool(mots_t) and mots_t == reste
        return (0 if titre_exact else 1, 0 if artiste_nomme else 1, 1 if a["artiste"] == "Various Artists" else 0,
                0 if a["studio"] else 1, -a["_editions"])
    albums.sort(key=rang)
    for a in albums:
        a.pop("_editions", None)
    return albums[:25]


def chercher_morceaux(q):
    """Recherche par titre de morceau (et artiste) : renvoie les albums qui contiennent ce morceau (MusicBrainz recordings)."""
    termes = re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', " ", q).strip()
    requete = f"(artist:({termes}) AND recording:({termes})) OR recording:({termes})"
    r = mb("recording?limit=100&query=" + urllib.parse.quote(requete), ttl=86400)
    with verrou_db, db() as c:
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT mbid, statut, detail FROM demandes")}
    dossiers = {cle(d): d for d in os.listdir(MUSIQUE)} if os.path.isdir(MUSIQUE) else {}
    possedes_par_artiste, groupes = {}, {}
    for rec in r.get("recordings", []):
        if int(rec.get("score", 0)) < 60:
            continue
        for rel in rec.get("releases", []):
            g = rel.get("release-group") or {}
            prim, sec = g.get("primary-type"), g.get("secondary-types") or []
            if not g.get("id") or prim not in ("Album", "EP", "Single") or (set(sec) - TYPES_TOUT):
                continue
            credit = (rel.get("artist-credit") or rec.get("artist-credit") or [{}])[0]
            art = credit.get("artist") or {}
            if not art.get("id"):
                continue
            annee = (rel.get("date") or "")[:4]
            x = groupes.get(g["id"])
            if x:
                x["_editions"] += 1
                if annee and (not x["annee"] or annee < x["annee"]):
                    x["annee"] = annee
                continue
            nom = art.get("name", "")
            groupes[g["id"]] = {"mbid": g["id"], "titre": g.get("title", ""), "artiste": nom, "artiste_mbid": art["id"],
                                "annee": annee, "type": " · ".join(sec) if sec else prim, "studio": prim == "Album" and not sec,
                                "morceau": rec.get("title", ""), "_prim": prim, "_score": int(rec.get("score", 0)), "_editions": 1}
    albums = list(groupes.values())
    if any(a["_prim"] != "Single" for a in albums):              # les singles seulement si le morceau n'est sur aucun album/EP
        albums = [a for a in albums if a["_prim"] != "Single"]
    for a in albums:
        nom = a["artiste"]
        if nom not in possedes_par_artiste:
            d = dossiers.get(cle(nom))
            possedes_par_artiste[nom] = {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))} if d else set()
        dd = dem.get(a["mbid"])
        a["statut"] = "possede" if cle(a["titre"]) in possedes_par_artiste[nom] else (dd["statut"] if dd else "")
        a["detail"] = dd["detail"] if dd and dd["statut"] not in ("demandé",) else ""
    mots_q = set(cle(q).split())
    def rang(a):
        mots_a = set(cle(a["artiste"]).split())
        artiste_nomme = bool(mots_a) and mots_a <= mots_q
        ordre_type = {"Album": 0, "EP": 1, "Single": 2}.get(a["_prim"], 3)
        return (0 if artiste_nomme else 1, 1 if a["artiste"] == "Various Artists" else 0, 0 if a["studio"] else 1,
                ordre_type, -a["_score"], a["annee"] or "9999", -a["_editions"])
    albums.sort(key=rang)
    for a in albums:
        for k in ("_prim", "_score", "_editions"):
            a.pop(k, None)
    return albums[:25]


def ma_liste():
    with verrou_db, db() as c:
        rows = [dict(r) for r in c.execute("SELECT mbid, artiste, album, annee, type, statut, detail, ts FROM demandes "
                                           "WHERE origine = 'souhaits' AND COALESCE(retire, 0) = 0 ORDER BY ts DESC")]
    for r in rows:
        r["titre"] = r.pop("album")
        if r["statut"] == "demandé":
            r["detail"] = ""
    return rows


def retirer(mbid, arreter):
    with verrou_db, db() as c:
        r = c.execute("SELECT * FROM demandes WHERE mbid = ? AND origine = 'souhaits'", (mbid,)).fetchone()
    if not r:
        return 404, "album absent de la liste"
    d = dict(r)
    if d["statut"] == "en préparation":
        return 409, "envoi à Lidarr en cours : réessayez dans une minute"
    if arreter and d["statut"] in ("demandé", "en téléchargement") and d["lidarr_album_id"]:
        demonitorer(d)                      # décoche l'album (et l'artiste s'il n'a plus rien de surveillé) — aucun fichier supprimé
        maj_demande(mbid, statut="retiré", retire=1, detail="surveillance arrêtée")
        return 200, "retiré, surveillance arrêtée"
    maj_demande(mbid, retire=1)             # masqué ; le suivi continue jusqu'à l'arrivée de l'album
    return 200, "retiré de la liste"


# ------------------------------------------------------------------ tâches de fond
def en_fond(f, *a):
    threading.Thread(target=f, args=a, daemon=True).start()


def maj_notes():
    try:
        notes_albums.mettre_a_jour(DATA, UA)
    except Exception as e:
        log("notes des albums", e)


def boucle():
    """Toutes les minutes : suivi des albums demandés. Chaque nuit : suggestions. Toutes les 15 min : file d'attente des
    films. Chaque lundi : propositions de films. Chaque mardi : séries. Chaque dimanche : notes des albums.
    Chaque partie ne dépend que de ses propres réglages : films et séries marchent sans la musique, et inversement."""
    dernier_jour, dernier_films, dernier_notes, derniere_file, dernier_series, derniere_serie_notif = None, None, None, 0, None, 0
    while True:
        musique = not manquants()             # musique pas encore réglée : seuls films et séries tournent
        t = time.gmtime()
        if musique:
            try:
                suivre()
            except Exception as e:
                log("suivi", e)
            if t.tm_hour == HEURE_RECALCUL_UTC and dernier_jour != t.tm_yday:
                dernier_jour = t.tm_yday
                calculer()
        if films_actifs():
            if time.time() - derniere_file > 15 * 60:
                derniere_file = time.time()
                try:
                    films.distribuer()
                    notifier_films_arrives()
                except Exception as e:
                    log("films : file d'attente", e)
            premier = not os.path.exists(FILMS_FICHIER) and dernier_films is None
            if premier or (t.tm_wday == 0 and t.tm_hour == (HEURE_RECALCUL_UTC + 1) % 24 and dernier_films != t.tm_yday):
                dernier_films = t.tm_yday
                en_fond(films.recalculer)
        if series_actives():
            if time.time() - derniere_serie_notif > 15 * 60:
                derniere_serie_notif = time.time()
                try:
                    notifier_series_arrivees()
                except Exception as e:
                    log("séries : suivi", e)
            premier = not os.path.exists(SERIES_FICHIER) and dernier_series is None
            if premier or (t.tm_wday == 1 and t.tm_hour == (HEURE_RECALCUL_UTC + 1) % 24 and dernier_series != t.tm_yday):
                dernier_series = t.tm_yday
                en_fond(series.recalculer)
        if musique and ((not os.path.exists(NOTES_FICHIER) and dernier_notes is None)
                        or (t.tm_wday == 6 and t.tm_hour == (HEURE_RECALCUL_UTC + 2) % 24 and dernier_notes != t.tm_yday)):
            dernier_notes = t.tm_yday
            en_fond(maj_notes)
        time.sleep(60)


# ------------------------------------------------------------------ sélection du jour (rotation)
def selection_du_jour():
    """AFFICHES albums tirés dans la réserve : on garde ceux affichés depuis moins de ROTATION_J jours,
    on met en pause PAUSE_J jours ceux affichés depuis plus longtemps sans réaction, on complète au hasard
    (pondéré par le score, graine = date du jour)."""
    jour = datetime.date.today().isoformat()
    with verrou_db, db() as c:
        r = c.execute("SELECT json FROM selection WHERE jour = ?", (jour,)).fetchone()
        if r:
            return json.loads(r["json"])
        reco = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        reserve = json.loads(reco["json"]) if reco else []
        refus = {x["mbid"] for x in c.execute("SELECT mbid FROM refus")}
        dem = {x["mbid"] for x in c.execute("SELECT mbid FROM demandes")}
        vues = {x["mbid"]: dict(x) for x in c.execute("SELECT * FROM vues")}
        now = time.time()
        garder, libres = [], []
        for x in reserve:
            if x["mbid"] in refus or x["mbid"] in dem or dans_courses(x):
                continue
            v = vues.get(x["mbid"])
            if v and v["pause_jusqua"] and v["pause_jusqua"] > now:
                continue
            if v and v["premiere"] and now - v["premiere"] < ROTATION_J * 86400:
                garder.append(x)
            elif v and v["premiere"] and not (v["pause_jusqua"] and v["pause_jusqua"] <= now):
                c.execute("UPDATE vues SET pause_jusqua = ?, premiere = NULL WHERE mbid = ?", (now + PAUSE_J * 86400, x["mbid"]))
            else:
                libres.append(x)
        hasard = random.Random(jour)
        libres.sort(key=lambda x: -hasard.random() ** (1 / max(x.get("score", 0.01), 0.01)))
        choix = garder[:AFFICHES]
        par_artiste = defaultdict(int)
        for x in choix:
            par_artiste[x["artiste"]] += 1
        for x in libres:
            if len(choix) >= AFFICHES:
                break
            if par_artiste[x["artiste"]] < 2:            # pas plus de 2 albums du même artiste à la fois
                choix.append(x); par_artiste[x["artiste"]] += 1
        for x in choix:
            v = vues.get(x["mbid"])
            if not v or not v["premiere"]:
                c.execute("INSERT OR REPLACE INTO vues VALUES (?, ?, ?, NULL)", (x["mbid"], now, now))
            else:
                c.execute("UPDATE vues SET derniere = ? WHERE mbid = ?", (now, x["mbid"]))
        choix.sort(key=lambda x: -x.get("score", 0))
        c.execute("DELETE FROM selection")
        c.execute("INSERT INTO selection VALUES (?, ?)", (jour, json.dumps(choix)))
    return choix


# ------------------------------------------------------------------ pages
def cartes_avec_statut():
    sel = selection_du_jour()
    with verrou_db, db() as c:
        r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT * FROM demandes")}
        refus = {x["mbid"] for x in c.execute("SELECT mbid FROM refus")}
    reserve = {x["mbid"]: x for x in (json.loads(r["json"]) if r else [])}
    cartes = [x for x in sel if x["mbid"] not in refus and not dans_courses(x)]
    for x in cartes:
        d = dem.get(x["mbid"])
        x["statut"] = d["statut"] if d else ""
        x["detail"] = d["detail"] if d and d["statut"] != "demandé" else ""
    # les demandes passées qui ne sont plus dans les recommandations restent visibles en haut
    vus = {x["mbid"] for x in cartes}
    demandes = []
    for d in sorted(dem.values(), key=lambda d: -d["ts"]):
        if (d.get("origine") or "decouverte") != "decouverte":
            continue
        base = reserve.get(d["mbid"], {"mbid": d["mbid"], "artiste": d["artiste"], "titre": d["album"], "annee": "", "parce_que": []})
        demandes.append({**base, "statut": d["statut"], "detail": d["detail"] if d["statut"] != "demandé" else "", "quand": d["ts"]})
    for x in cartes + demandes:
        x["note"], x["notes"] = indice(x)
    return [x for x in cartes if not x["statut"]], demandes


PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">__I18N__
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Découverte</title>
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Découverte"><meta name="theme-color" content="#0d0f14">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Crect width='100' height='100' rx='22' fill='%237c5cff'/%3E%3Ccircle cx='50' cy='50' r='28' fill='none' stroke='white' stroke-width='8'/%3E%3Ccircle cx='50' cy='50' r='7' fill='white'/%3E%3C/svg%3E">
<link rel="apple-touch-icon" href="icone-180.png"><link rel="manifest" href="manifest.webmanifest">
<style>
:root{--fond:#0d0f14;--surface:#161a22;--surface2:#1e2430;--ligne:#ffffff14;--texte:#eef0f4;--doux:#9aa3b2;--accent:#7c5cff;--accent2:#ff5c8a;
--ok:#3ccf8e;--att:#f5b84b;--err:#ff6b6b;--ombre:0 10px 30px #0006;color-scheme:dark}
@media (prefers-color-scheme: light){:root{--fond:#f4f5f9;--surface:#fff;--surface2:#eef0f6;--ligne:#0000000f;--texte:#161a22;--doux:#5d6677;--ombre:0 8px 24px #1a1f3a1a;color-scheme:light}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--fond);color:var(--texte);font:15px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text",Inter,system-ui,sans-serif}
.hero{position:relative;padding:calc(18px + env(safe-area-inset-top)) 20px 18px;background:
radial-gradient(1200px 300px at 0% -20%,#7c5cff55,transparent 60%),radial-gradient(900px 260px at 100% -30%,#ff5c8a40,transparent 60%)}
.hero-h{display:flex;align-items:center;gap:12px;max-width:1300px;margin:0 auto}
.logo{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,var(--accent),var(--accent2));display:grid;place-items:center;box-shadow:0 6px 20px #7c5cff55}
.logo i{width:18px;height:18px;border-radius:50%;border:4px solid #fff;display:block}
h1{margin:0;font-size:24px;letter-spacing:-.02em}.sous{color:var(--doux);font-size:13px}
.hero-h .esp{flex:1}
.btn{border:0;border-radius:999px;padding:9px 14px;font:inherit;font-size:14px;font-weight:600;cursor:pointer;display:inline-flex;gap:6px;align-items:center;justify-content:center;text-decoration:none;transition:transform .12s,opacity .2s}
.btn:active{transform:scale(.96)}.btn[disabled]{opacity:.5}
.prim{background:linear-gradient(135deg,var(--accent),#9b7bff);color:#fff;box-shadow:0 6px 18px #7c5cff44}
.ghost{background:var(--surface2);color:var(--texte)}
.onglets{display:flex;gap:6px;max-width:1300px;margin:16px auto 0;background:var(--surface);padding:5px;border-radius:999px;width:fit-content;border:1px solid var(--ligne)}
.onglet{padding:8px 16px;border-radius:999px;font-weight:600;font-size:14px;color:var(--doux);cursor:pointer;border:0;background:none;font-family:inherit}
.onglet.on{background:var(--surface2);color:var(--texte)}
.onglet b{font-size:12px;background:var(--accent);color:#fff;border-radius:999px;padding:1px 7px;margin-left:6px}
.prog{max-width:1300px;margin:12px auto 0;font-size:13px;color:var(--doux);display:flex;gap:8px;align-items:center}
.spin{width:14px;height:14px;border:2px solid var(--doux);border-top-color:transparent;border-radius:50%;animation:t 1s linear infinite}@keyframes t{to{transform:rotate(1turn)}}
main{max-width:1300px;margin:0 auto;padding:8px 16px calc(40px + env(safe-area-inset-bottom));display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:18px}
@media (max-width:420px){main{grid-template-columns:1fr 1fr;gap:12px;padding:8px 12px 40px}}
.c{background:var(--surface);border-radius:18px;overflow:hidden;border:1px solid var(--ligne);display:flex;flex-direction:column;transition:transform .2s,box-shadow .2s;animation:in .35s ease both}
@keyframes in{from{opacity:0;transform:translateY(8px)}}
@media (hover:hover){.c:hover{transform:translateY(-4px);box-shadow:var(--ombre)}}
.pochette{position:relative;aspect-ratio:1;cursor:pointer;overflow:hidden;background:var(--surface2)}
.pochette img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .4s}
@media (hover:hover){.c:hover .pochette img{transform:scale(1.04)}}
.repli{position:absolute;inset:0;display:grid;place-items:center;font-size:42px;font-weight:800;color:#fff;letter-spacing:-.03em}
.annee{position:absolute;top:8px;left:8px;background:#000a;color:#fff;font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;backdrop-filter:blur(6px)}
.statut{position:absolute;bottom:8px;left:8px;right:8px;font-size:12px;font-weight:700;padding:6px 10px;border-radius:10px;backdrop-filter:blur(8px);text-align:center}
.s-demandé,.s-en-préparation{background:#f5b84bdd;color:#2b1d00}.s-en-téléchargement{background:#7c5cffdd;color:#fff}
.s-disponible{background:#3ccf8edd;color:#00230f}.s-introuvable,.s-erreur,.s-mauvais-album{background:#ff6b6bdd;color:#2b0000}
.corps{padding:12px 12px 14px;display:flex;flex-direction:column;gap:4px;flex:1}
.titre{font-weight:700;font-size:15px;line-height:1.25;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.artiste{color:var(--doux);font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin:6px 0 4px;flex:1;align-content:flex-start}
.chip{font-size:11px;background:var(--surface2);color:var(--doux);padding:3px 8px;border-radius:999px;max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.chip.l{background:none;padding-left:0}
.acts{display:grid;grid-template-columns:1fr auto auto;gap:6px;margin-top:6px}
.acts .btn{padding:8px 10px;font-size:13px}.ico{width:36px;padding:8px 0!important}
.vide{grid-column:1/-1;text-align:center;color:var(--doux);padding:60px 20px}
.toast{position:fixed;left:50%;bottom:calc(24px + env(safe-area-inset-bottom));transform:translate(-50%,30px);opacity:0;background:var(--texte);color:var(--fond);padding:10px 16px;border-radius:999px;font-weight:600;font-size:14px;transition:.25s;z-index:20;max-width:90vw;text-align:center}
.toast.on{opacity:1;transform:translate(-50%,0)}
.voile{position:fixed;inset:0;background:#000a;backdrop-filter:blur(6px);display:none;align-items:flex-end;justify-content:center;z-index:10}
.voile.on{display:flex}@media (min-width:700px){.voile{align-items:center}}
.fiche{background:var(--surface);width:min(520px,100%);border-radius:24px 24px 0 0;padding:18px 18px calc(22px + env(safe-area-inset-bottom));animation:monte .25s ease}
@media (min-width:700px){.fiche{border-radius:24px}}@keyframes monte{from{transform:translateY(40px);opacity:0}}
.fiche-h{display:flex;gap:16px}.fiche-h img,.fiche-h .mini{width:132px;height:132px;border-radius:14px;object-fit:cover;flex:none;background:var(--surface2)}
.fiche h2{margin:2px 0 4px;font-size:20px;letter-spacing:-.01em}.fiche .liens{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.fiche .acts2{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:16px}
/* barre d'onglets fixe en bas (toutes les pages) */
body{padding-bottom:calc(68px + env(safe-area-inset-bottom))}
.toast{bottom:calc(84px + env(safe-area-inset-bottom))}
.barre{position:fixed;left:0;right:0;bottom:0;z-index:9;display:flex;justify-content:center;gap:4px;padding:8px 12px calc(8px + env(safe-area-inset-bottom));
background:color-mix(in srgb,var(--fond) 82%,transparent);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);border-top:1px solid var(--ligne)}
.barre button{flex:1;max-width:220px;border:0;background:none;color:var(--doux);font:inherit;font-size:11px;font-weight:600;display:flex;flex-direction:column;align-items:center;gap:3px;padding:6px 0;border-radius:12px;cursor:pointer}
.barre button svg{width:24px;height:24px}.barre button.on{color:var(--accent)}
/* liste de souhaits */
.recherche{max-width:1300px;margin:16px auto 0;display:flex;gap:8px}
.recherche input{flex:1;min-width:0;border:1px solid var(--ligne);background:var(--surface);color:var(--texte);border-radius:999px;padding:11px 16px;font:inherit;font-size:16px;outline:none}
.recherche input:focus{border-color:var(--accent)}
.liste{max-width:1300px;margin:0 auto;padding:12px 16px;display:flex;flex-direction:column;gap:10px}
.art{background:var(--surface);border:1px solid var(--ligne);border-radius:16px;padding:12px 14px;cursor:pointer;display:flex;gap:12px;align-items:center;animation:in .3s ease both}
.art .av{width:46px;height:46px;border-radius:50%;flex:none;display:grid;place-items:center;font-weight:800;font-size:18px;color:#fff}
.art .nm{font-weight:700;font-size:16px}.art .ds{color:var(--doux);font-size:13px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.badge{font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;background:#3ccf8e33;color:var(--ok);white-space:nowrap}
.tete{max-width:1300px;margin:12px auto 0;padding:0 16px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.tete h2{margin:0;font-size:20px;flex:1;min-width:160px}
.coche{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--doux);cursor:pointer}
.coche input{width:18px;height:18px;accent-color:var(--accent)}
.s-possede{background:#3ccf8edd;color:#00230f}.s-retiré{background:#9aa3b2dd;color:#111}
.ligne-l{background:var(--surface);border:1px solid var(--ligne);border-radius:16px;padding:10px;display:flex;gap:12px;align-items:center}
.ligne-l .mini{width:56px;height:56px;border-radius:10px;overflow:hidden;flex:none;position:relative;background:var(--surface2)}
.ligne-l .mini img{width:100%;height:100%;object-fit:cover}.ligne-l .mini .repli{font-size:22px}
.ligne-l .tx{flex:1;min-width:0}.ligne-l .tx .titre{-webkit-line-clamp:1}
.films-tete{max-width:1300px;margin:4px auto 0;padding:0 16px}
.jauge{height:8px;border-radius:999px;background:var(--surface2);overflow:hidden;margin-top:10px;display:flex}
.jauge i{display:block;height:100%}.jauge .j1{background:var(--accent)}.jauge .j2{background:#3ccf8e}.jauge .j3{background:#f5b84b}
.jauge-l{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--doux);margin-top:6px}
.jauge-l b{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.cat-f{max-width:1300px;margin:22px auto 0;padding:0 16px;display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.cat-f h2{margin:0;font-size:18px;letter-spacing:-.01em}.cat-f span{color:var(--doux);font-size:13px}
.s-attente{background:#9aa3b2dd;color:#10131a}.cat-f .btn{margin-left:auto;padding:6px 12px;font-size:13px}
.films-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;align-items:center}.films-actions span{font-size:12px;color:var(--doux)}
.c .affiche{aspect-ratio:2/3}.note-i{position:absolute;top:8px;right:8px;background:#f5c518;color:#000;font-size:12px;font-weight:800;padding:2px 7px;border-radius:6px}
.raison{font-size:12px;color:var(--doux);margin-top:4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pastille{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;margin-top:4px}

/* ===== 2026-12-14 : thèmes par onglet — Musique façon appli musicale iOS (rouge), Films façon base de films (noir/jaune) ===== */
body[data-v=D]{--fond:#000;--surface:#1c1c1e;--surface2:#2c2c2e;--texte:#fff;--doux:#8e8e93;--accent:#fa2d48;--ligne:#ffffff1a}
@media (prefers-color-scheme: light){body[data-v=D]{--fond:#fff;--surface:#f2f2f7;--surface2:#e5e5ea;--texte:#000;--doux:#8a8a8e;--ligne:#0000001a}}
body[data-v=F]{--fond:#000;--surface:#1a1a1a;--surface2:#2a2a2a;--texte:#fff;--doux:#a8a8a8;--accent:#f5c518;--ligne:#ffffff1f;color-scheme:dark}
body[data-v=T]{--fond:#0b0e14;--surface:#171b24;--surface2:#252b38;--texte:#fff;--doux:#9aa3b5;--accent:#4cc3ff;--ligne:#ffffff1f;color-scheme:dark}
body[data-v=D] .hero,body[data-v=F] .hero,body[data-v=T] .hero{background:none}
body[data-v=D] .logo,body[data-v=F] .logo,body[data-v=T] .logo{display:none}
body[data-v=T] .onglets{background:var(--surface);border:0}
body[data-v=D] h1{font-size:34px;font-weight:800;letter-spacing:-.03em}
body[data-v=D] #bR{width:44px;height:44px;padding:0;border-radius:50%;background:var(--surface);color:var(--accent);font-size:20px}
body[data-v=D] #bR .txt{display:none}
body[data-v=D] .onglets,body[data-v=F] .onglets{background:var(--surface);border:0}
body[data-v=D] .onglet.on{background:var(--accent);color:#fff}
body[data-v=D] .onglet b{background:#ffffff40}
body[data-v=D] .prim{background:var(--accent);box-shadow:none;color:#fff}
body[data-v=D] main#g{display:block;max-width:none;padding:0 0 30px}
body[data-v=D] .fiche{border-radius:16px 16px 0 0;background:color-mix(in srgb,var(--surface) 88%,transparent);backdrop-filter:blur(30px);-webkit-backdrop-filter:blur(30px)}
.rail{display:flex;gap:14px;overflow-x:auto;scroll-snap-type:x mandatory;scroll-padding-inline:16px;padding:4px 16px 12px;scrollbar-width:none;max-width:1300px;margin:0 auto}
.rail::-webkit-scrollbar{display:none}
.sec-h{max-width:1300px;margin:22px auto 8px;padding:0 16px;display:flex;align-items:baseline;gap:8px}
.sec-h h2{margin:0;font-size:22px;font-weight:800;letter-spacing:-.02em}.sec-h span{color:var(--doux);font-size:14px}
.am{flex:none;width:150px;scroll-snap-align:start;cursor:pointer;animation:in .35s ease both}.am.grand{width:230px}
.am .pc{position:relative;aspect-ratio:1;border-radius:10px;overflow:hidden;background:var(--surface2);box-shadow:0 6px 18px #0000004d}
.am .pc img{width:100%;height:100%;object-fit:cover;display:block}
.am .t{font-weight:600;font-size:14px;margin-top:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.am .a{color:var(--doux);font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.am .plus{position:absolute;right:8px;bottom:8px;width:34px;height:34px;border-radius:50%;border:0;background:var(--accent);color:#fff;font-size:22px;line-height:1;display:grid;place-items:center;box-shadow:0 4px 12px #0006;cursor:pointer}
.am .flac{position:absolute;left:8px;top:8px;font-size:10px;font-weight:800;padding:2px 7px;border-radius:999px;background:#000000aa;color:#fff;backdrop-filter:blur(8px)}
.am .statut{font-size:11px;padding:4px 6px}
.am .nt{position:absolute;right:8px;top:8px;font-size:11px;font-weight:800;padding:2px 7px;border-radius:999px;background:#000000aa;color:#fff;backdrop-filter:blur(8px)}
.notes{margin-top:14px;background:var(--surface2);border-radius:12px;padding:10px 12px}
.nt-g{display:flex;align-items:baseline;gap:8px;padding-bottom:6px}.nt-g b{font-size:24px;color:var(--accent)}.nt-g span{color:var(--doux);font-size:13px}
.nt-l{display:flex;justify-content:space-between;gap:10px;font-size:13px;padding:5px 0;border-top:1px solid var(--ligne)}.nt-l span{color:var(--doux)}
.lst{max-width:1300px;margin:0 auto;padding:0 16px}
.rw{display:flex;gap:12px;align-items:center;padding:8px 0;border-bottom:1px solid var(--ligne);cursor:pointer}
.rw .mi{width:52px;height:52px;border-radius:6px;overflow:hidden;flex:none;position:relative;background:var(--surface2)}
.rw .mi img{width:100%;height:100%;object-fit:cover}.rw .mi .repli{font-size:20px}
.rw .tx{flex:1;min-width:0}.rw .tx b{display:block;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rw .tx span{color:var(--doux);font-size:13px}.rw .st{font-size:12px;font-weight:700;color:var(--accent);text-align:right;max-width:40%}
.barre{left:16px;right:16px;bottom:calc(10px + env(safe-area-inset-bottom));padding:6px;border-radius:32px;border:1px solid var(--ligne);max-width:520px;margin:0 auto;
background:color-mix(in srgb,var(--surface) 70%,transparent);backdrop-filter:blur(24px) saturate(1.6);-webkit-backdrop-filter:blur(24px) saturate(1.6);box-shadow:0 10px 30px #00000055}
.barre button.on{background:color-mix(in srgb,var(--accent) 16%,transparent)}
body{padding-bottom:calc(96px + env(safe-area-inset-bottom))}
body[data-v=F] h1{font-size:30px;font-weight:900;letter-spacing:-.02em}
body[data-v=F] .onglet.on{background:var(--accent);color:#000}body[data-v=F] .onglet b{background:#000;color:var(--accent)}
body[data-v=F] .prim{background:var(--accent);color:#000;box-shadow:none}body[data-v=F] .ghost{background:var(--surface2);color:#fff}
body[data-v=F] .fiche{background:#1f1f1f}
.objF{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}.objF b{font-size:30px;font-weight:900;color:var(--accent)}.objF span{color:var(--doux)}
.jauge2{height:10px;border-radius:3px;background:#333;overflow:hidden;display:flex;margin-top:8px}.jauge2 i{display:block;height:100%}
.sec-f{max-width:1300px;margin:26px auto 10px;padding:0 16px;display:flex;align-items:center;gap:10px}
.sec-f h2{margin:0;font-size:20px;font-weight:800;padding-left:12px;border-left:4px solid var(--accent);line-height:1.15}
.sec-f span{color:var(--doux);font-size:13px}.sec-f .btn{margin-left:auto;padding:6px 4px;font-size:13px;background:none;color:var(--accent)}
.fm{flex:none;width:140px;scroll-snap-align:start;background:var(--surface);border-radius:8px;overflow:hidden;animation:in .35s ease both;position:relative}
.fm .af{position:relative;aspect-ratio:2/3;background:var(--surface2);cursor:pointer}.fm .af img{width:100%;height:100%;object-fit:cover;display:block}
.ruban{position:absolute;top:0;left:0;width:34px;height:44px;border:0;padding:0;background:none;cursor:pointer}.ruban svg{width:34px;height:44px;display:block}
.fm .co{padding:8px 9px 11px}
.etoile{font-size:13px;font-weight:700;display:flex;align-items:center;gap:4px}.etoile i{color:var(--accent);font-style:normal}
.fm .t{font-weight:600;font-size:14px;margin-top:4px;line-height:1.25;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:35px}
.fm .m{color:var(--doux);font-size:12px;margin-top:3px}.fm .stf{font-size:11px;font-weight:700;color:var(--accent);margin-top:4px}
.top .fm{width:150px;margin-left:38px;overflow:visible;background:none}
.top .rg{position:absolute;left:-40px;top:150px;font-size:86px;font-weight:900;line-height:1;color:#000;-webkit-text-stroke:2px #9a9a9a}
.top .fm .af{border-radius:8px;overflow:hidden}
.fiche-f{display:flex;gap:16px}.fiche-f img{width:120px;aspect-ratio:2/3;border-radius:8px;object-fit:cover;flex:none;background:var(--surface2)}
.genres{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}.genres span{border:1px solid #ffffff40;border-radius:999px;padding:3px 10px;font-size:12px}

/* ---------- réglages ---------- */
.barre button[hidden]{display:none}
#zR{max-width:640px;margin:0 auto;padding:0 16px 40px}
.reg{background:var(--surface);border:1px solid var(--ligne);border-radius:18px;padding:16px;margin:0 0 14px}
.reg h2{margin:0 0 4px;font-size:18px}.reg h2 em{font-style:normal;font-size:12px;font-weight:600;color:var(--doux);margin-left:6px}
.reg>p{margin:0 0 6px;color:var(--doux);font-size:14px}
.champ{display:block;margin:12px 0 0}.champ>span{display:block;font-size:13px;font-weight:600;margin-bottom:5px}
.champ input,.champ select{width:100%;box-sizing:border-box;font:inherit;font-size:16px;padding:10px 12px;border-radius:12px;border:1px solid var(--ligne);background:var(--fond);color:var(--texte)}
.champ small,.opt small{display:block;color:var(--doux);font-size:12px;margin-top:4px;font-weight:400}
.choix{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.choix.col{flex-direction:column}
.opt{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border:1px solid var(--ligne);border-radius:12px;cursor:pointer;flex:1;min-width:140px}
.opt input{margin-top:3px;accent-color:var(--accent)}
.reg-test{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:12px}
.reg-test span,#msgR{font-size:13px;font-weight:600}.rg-ok{color:#2fb171}.rg-ko{color:#e5484d}
.ix{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--ligne)}
.ix select{font:inherit;font-size:14px;padding:6px 10px;border-radius:10px;border:1px solid var(--ligne);background:var(--fond);color:var(--texte)}
.reg-info{background:color-mix(in srgb,var(--accent) 16%,transparent);border-radius:14px;padding:12px 14px;margin:0 0 14px;font-size:14px;line-height:1.45}
.reg-fin{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:6px 0 8px}
.reg-note{color:var(--doux);font-size:12px;line-height:1.45}
details.champ summary{cursor:pointer;font-size:14px;margin-top:6px}small.reg-note{display:block;margin-top:12px}
</style></head><body data-v="D">
<div id="vueD">
<section class="hero"><div class="hero-h"><div class="logo"><i></i></div>
<div><h1>Découverte</h1><div class="sous" id="sous">Albums choisis d'après tes écoutes</div></div><div class="esp"></div>
<button class="btn ghost" id="bR" onclick="rafraichir()">↻ <span class="txt">Rafraîchir</span></button></div>
<div class="onglets"><button class="onglet on" data-o="s" onclick="onglet('s')">Suggestions</button><button class="onglet" data-o="d" onclick="onglet('d')">Mes demandes<b id="nD" hidden></b></button></div>
<div class="prog" id="prog" hidden><span class="spin"></span><span id="progT"></span></div></section>
<main id="g"></main>
</div>
<div id="vueS" hidden>
<section class="hero"><div class="hero-h"><div class="logo"><i></i></div>
<div><h1>Liste de souhaits</h1><div class="sous" id="sousS">Cherche un artiste ou directement un album</div></div><div class="esp"></div></div>
<div class="onglets"><button class="onglet on" data-so="r" onclick="sousOnglet('r')">Rechercher</button><button class="onglet" data-so="l" onclick="sousOnglet('l')">Ma liste<b id="nL" hidden></b></button></div>
<div class="onglets" id="modeR" style="margin-top:0"><button class="onglet on" data-m="artiste" onclick="choisirMode('artiste')">Par artiste</button><button class="onglet" data-m="album" onclick="choisirMode('album')">Par album</button><button class="onglet" data-m="morceau" onclick="choisirMode('morceau')">Par morceau</button></div>
<form class="recherche" id="fR" onsubmit="event.preventDefault();chercher()"><input id="q" type="search" placeholder="Nom d'un artiste…" autocomplete="off" enterkeyhint="search"><button class="btn prim" type="submit">Chercher</button></form>
</section>
<div id="zS"></div>
</div>
<div id="vueF" hidden>
<section class="hero"><div class="hero-h"><div class="logo"><i></i></div>
<div><h1>Films</h1><div class="sous" id="sousF">Propositions de films pour ta bibliothèque</div></div><div class="esp"></div></div>
<div class="onglets"><button class="onglet on" data-sf="p" onclick="sousF('p')">Propositions<b id="nFP" hidden></b></button><button class="onglet" data-sf="d" onclick="sousF('d')">Mes demandes<b id="nFD" hidden></b></button></div></section>
<div class="films-tete" id="teteF"></div>
<div id="zF"><div class="prog" style="padding:0 16px"><span class="spin"></span>Chargement des propositions…</div></div>
</div>
<div id="vueT" hidden>
<section class="hero"><div class="hero-h"><div class="logo"><i></i></div>
<div><h1>Séries</h1><div class="sous" id="sousT">Des séries proches de celles que tu regardes</div></div><div class="esp"></div></div>
<div class="onglets"><button class="onglet on" data-st="p" onclick="sousT('p')">Propositions<b id="nTP" hidden></b></button><button class="onglet" data-st="d" onclick="sousT('d')">Mes demandes<b id="nTD" hidden></b></button></div></section>
<div class="films-tete" id="teteT"></div>
<div id="zT"><div class="prog" style="padding:0 16px"><span class="spin"></span>Chargement des propositions…</div></div>
</div>
<div id="vueR" hidden>
<section class="hero"><div class="hero-h"><div class="logo"><i></i></div>
<div><h1>Réglages</h1><div class="sous">Connexion à ton serveur multimédia et à tes outils de téléchargement</div></div><div class="esp"></div></div></section>
<div id="zR"><div class="prog" style="padding:0 16px"><span class="spin"></span>Chargement…</div></div>
</div>
<nav class="barre"><button id="tD" class="on" onclick="vue('D')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/></svg>Découverte</button>
<button id="tS" onclick="vue('S')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s-7.5-4.6-9.3-9.2C1.5 8.6 3.6 5 7.2 5c2 0 3.6 1.1 4.8 2.7C13.2 6.1 14.8 5 16.8 5c3.6 0 5.7 3.6 4.5 6.8C19.5 16.4 12 21 12 21z"/></svg>Liste de souhaits</button>
<button id="tF" onclick="vue('F')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4"/></svg>Films</button>
<button id="tT" hidden onclick="vue('T')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="6" width="20" height="14" rx="2"/><path d="M8 2l4 4 4-4"/></svg>Séries</button>
<button id="tR" onclick="vue('R')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>Réglages</button></nav>
<div class="voile" id="voile" onclick="if(event.target===this)fermer()"><div class="fiche" id="fiche"></div></div>
<div class="toast" id="toast"></div>
<script>
if("serviceWorker" in navigator)navigator.serviceWorker.register("sw.js").catch(()=>{});
{const f0=window.fetch;window.fetch=async(...a)=>{const r=await f0(...a);if(r.status===401)location.reload();return r}}
const LIB={"en préparation":"Envoi à Lidarr…","demandé":"Demandé · recherche en cours","en téléchargement":"Téléchargement","disponible":"✓ Disponible","introuvable":"Introuvable","erreur":"Erreur","mauvais album":"Mauvais album (autre tome)"};
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let D={cartes:[],demandes:[]},O="s";
function teinte(s){let h=0;for(const c of s)h=(h*31+c.charCodeAt(0))%360;return h}
function repli(c){const h=teinte(c.artiste+c.titre);return `<div class="repli" style="background:linear-gradient(135deg,hsl(${h} 65% 45%),hsl(${(h+50)%360} 70% 35%))">${esc((c.artiste||"?").trim()[0]||"?")}</div>`}
function img(c,cls=""){return `<img class="${cls}" decoding="async" src="https://coverartarchive.org/release-group/${c.mbid}/front-500" alt="" onerror="this.outerHTML=this.dataset.r" data-r='${repli(c).replace(/'/g,"&#39;")}'>`}
function yt(c){return "https://www.youtube.com/results?search_query="+encodeURIComponent(c.artiste+" "+c.titre+" album")}
function carte(c,i){const st=c.statut;const fini=!st||st==="erreur"||st==="introuvable";
 return `<article class="c" style="animation-delay:${Math.min(i,20)*25}ms"><div class="pochette" onclick="ouvrir('${c.mbid}')">${img(c)}
 ${c.annee?`<span class="annee">${esc(c.annee)}</span>`:""}${st?`<div class="statut s-${st.replace(/ /g,"-")}">${LIB[st]||esc(st)}${c.detail&&st!=="disponible"?" · "+esc(c.detail):""}</div>`:""}</div>
 <div class="corps"><div class="titre">${esc(c.titre)}</div><div class="artiste">${esc(c.artiste)}</div>
 <div class="chips">${c.flac?`<span class="chip l">✓ FLAC dispo</span>`:""}${(c.parce_que||[]).length?`<span class="chip l">${c.nouveaute?"Nouveauté de":"Parce que tu écoutes"}</span>`+c.parce_que.slice(0,3).map(p=>`<span class="chip">${esc(p)}</span>`).join(""):""}</div>
 <div class="acts">${fini?`<button class="btn prim" onclick="act('demander','${c.mbid}',this)">Demander</button>`:`<span></span>`}
 <a class="btn ghost ico" title="Écouter sur YouTube" target="_blank" rel="noopener" href="${yt(c)}">▶</a>
 ${!st?`<button class="btn ghost ico" title="Pas intéressé" onclick="act('refuser','${c.mbid}',this)">✕</button>`:"<span></span>"}</div></div></article>`}
function amC(c,i,grand){const st=c.statut;const fini=!st||st==="erreur"||st==="introuvable";
 return `<div class="am${grand?" grand":""}" style="animation-delay:${Math.min(i,12)*30}ms" onclick="ouvrir('${c.mbid}')"><div class="pc">${img(c)}
 ${c.flac&&!st?`<span class="flac">FLAC</span>`:""}${c.note?`<span class="nt">★ ${String(c.note).replace(".",",")}</span>`:""}${st?`<div class="statut s-${st.replace(/ /g,"-")}">${LIB[st]||esc(st)}</div>`:""}
 ${fini?`<button class="plus" title="Demander" onclick="event.stopPropagation();act('demander','${c.mbid}',this)">+</button>`:""}</div>
 <div class="t">${esc(c.titre)}</div><div class="a">${esc(c.artiste)}${c.annee?" · "+esc(c.annee):""}</div></div>`}
function rendu(){const g=document.getElementById("g");
 const n=D.demandes.filter(d=>["en préparation","demandé","en téléchargement"].includes(d.statut)).length;const b=document.getElementById("nD");b.hidden=!n;b.textContent=n;
 if(O==="d"){g.innerHTML=D.demandes.length?`<div class="lst">${D.demandes.map(c=>`<div class="rw" onclick="ouvrir('${c.mbid}')"><div class="mi">${img(c)}</div><div class="tx"><b>${esc(c.titre)}</b><span>${esc(c.artiste)}</span></div><div class="st">${LIB[c.statut]||esc(c.statut)}</div></div>`).join("")}</div>`:`<div class="vide">Aucune demande pour l'instant.</div>`;return}
 const l=D.cartes;if(!l.length){g.innerHTML=`<div class="vide">Aucune suggestion pour l'instant.<br>Touche ↻ pour lancer un calcul.</div>`;return}
 const nouv=l.filter(c=>c.nouveaute),autres=l.filter(c=>!c.nouveaute),grp={};
 for(const c of autres){const k=(c.parce_que||[])[0]||"";(grp[k]=grp[k]||[]).push(c)}
 for(const k in grp)grp[k].sort((a,b)=>(b.note||0)-(a.note||0));
 const ks=Object.keys(grp).filter(k=>k&&grp[k].length>=2).sort((a,b)=>grp[b].length-grp[a].length);
 const reste=autres.filter(c=>!ks.includes((c.parce_que||[])[0]||""));
 let h="",i=0;
 if(nouv.length)h+=`<div class="sec-h"><h2>Nouveautés de tes artistes</h2><span>${nouv.length}</span></div><div class="rail">${nouv.map(c=>amC(c,i++,true)).join("")}</div>`;
 for(const k of ks)h+=`<div class="sec-h"><h2>Parce que tu écoutes ${esc(k)}</h2></div><div class="rail">${grp[k].map(c=>amC(c,i++)).join("")}</div>`;
 if(reste.length)h+=`<div class="sec-h"><h2>D'autres idées pour toi</h2></div><div class="rail">${reste.map(c=>amC(c,i++)).join("")}</div>`;
 g.innerHTML=h}
async function charger(){try{const r=await (await fetch("api/reco")).json();D=r;
 const e=r.etat;document.getElementById("prog").hidden=!e.en_cours;document.getElementById("progT").textContent=e.progression||"";
 document.getElementById("sous").textContent=`${r.cartes.length} albums · écoutes des ${({"1month":"30 derniers jours","3month":"3 derniers mois","6month":"6 derniers mois","12month":"12 derniers mois"})[r.periode]||r.periode} · mis à jour le ${e.calcul}`+(e.erreur?" · ⚠ "+e.erreur:"");
 document.getElementById("bR").disabled=e.en_cours;rendu()}catch(x){toast("Connexion impossible")}}
function onglet(o){O=o;document.querySelectorAll(".onglet").forEach(b=>b.classList.toggle("on",b.dataset.o===o));rendu()}
function toast(t){const e=document.getElementById("toast");e.textContent=t;e.classList.add("on");clearTimeout(e._t);e._t=setTimeout(()=>e.classList.remove("on"),2600)}
async function act(a,m,b){if(b)b.disabled=true;const r=await fetch("api/"+a,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({mbid:m})});
 if(!r.ok){toast(await r.text());if(b)b.disabled=false;return}
 toast(a==="demander"?"Demande envoyée à Lidarr":"D'accord, on ne le proposera plus");fermer();await charger()}
async function rafraichir(){await fetch("api/rafraichir",{method:"POST"});toast("Calcul lancé (quelques minutes)");setTimeout(charger,1500)}
function ouvrir(m){const c=[...D.cartes,...D.demandes].find(x=>x.mbid===m);if(!c)return;const st=c.statut;const fini=!st||st==="erreur"||st==="introuvable";
 document.getElementById("fiche").innerHTML=`<div class="fiche-h">${img(c)}<div><div class="sous">${esc(c.annee||"")}</div><h2>${esc(c.titre)}</h2><div class="artiste" style="font-size:15px">${esc(c.artiste)}</div>
 ${st?`<div class="sous" style="margin-top:8px"><b>${LIB[st]||esc(st)}</b>${c.detail?" · "+esc(c.detail):""}</div>`:""}</div></div>
 ${(c.parce_que||[]).length?`<div class="chips" style="margin-top:14px"><span class="chip l">${c.nouveaute?"Nouveauté de":"Parce que tu écoutes"}</span>${c.parce_que.map(p=>`<span class="chip">${esc(p)}</span>`).join("")}</div>`:""}
 ${(c.notes||[]).length?`<div class="notes"><div class="nt-g">${c.note?`<b>★ ${String(c.note).replace(".",",")}</b><span>/10 · indice composite (${c.notes.filter(n=>n.note!=null).length} source${c.notes.filter(n=>n.note!=null).length>1?"s":""})</span>`:`<span>Pas assez de notes pour un indice</span>`}</div>${c.notes.map(n=>`<div class="nt-l"><span>${esc(n.source)}</span><b>${esc(n.brut)}</b></div>`).join("")}</div>`:""}
 <div class="liens"><a class="btn ghost" target="_blank" rel="noopener" href="${yt(c)}">▶ YouTube</a>
 <a class="btn ghost" target="_blank" rel="noopener" href="https://www.last.fm/music/${encodeURIComponent(c.artiste)}">Last.fm</a>
 <a class="btn ghost" target="_blank" rel="noopener" href="https://musicbrainz.org/release-group/${c.mbid}">MusicBrainz</a></div>
 <div class="acts2">${fini?`<button class="btn prim" onclick="act('demander','${c.mbid}',this)">Demander à Lidarr</button>`:`<span></span>`}
 ${!st?`<button class="btn ghost" onclick="act('refuser','${c.mbid}',this)">Pas intéressé</button>`:`<button class="btn ghost" onclick="fermer()">Fermer</button>`}</div>`;
 document.getElementById("voile").classList.add("on")}
function fermer(){document.getElementById("voile").classList.remove("on")}
document.addEventListener("keydown",e=>{if(e.key==="Escape")fermer()});
charger();setInterval(charger,15000);

/* ---------- barre d'onglets du bas ---------- */
let V="D";
function vue(v){V=v;document.body.dataset.v=v;for(const k of ["D","S","F","T","R"]){document.getElementById("vue"+k).hidden=v!==k;document.getElementById("t"+k).classList.toggle("on",v===k)}
 window.scrollTo(0,0);if(v==="S"&&SO==="l")chargerListe();if(v==="F")chargerFilms();if(v==="T")chargerSeries();if(v==="R")chargerReglages();}

/* ---------- films ---------- */
let FILMS=null,SF="p";
const ORDRE_D=[["en téléchargement","En téléchargement"],["demandé","Recherche lancée"],["attente","En file d'attente"],["disponible","Arrivés dans la bibliothèque"]];
function sousF(o){SF=o;rendreFilms();window.scrollTo(0,0)}
const LIB_F={"attente":"En file d'attente","demandé":"Recherche lancée","en téléchargement":"En téléchargement","disponible":"Dans la bibliothèque"};
function duree(m){return m?`${Math.floor(m/60)} h ${String(m%60).padStart(2,"0")}`:""}
async function chargerFilms(silencieux){const z=document.getElementById("zF");
 try{const r=await fetch("api/films");
  if(r.status===503){z.innerHTML=`<div class="prog" style="padding:0 16px"><span class="spin"></span>${esc(await r.text())}</div>`;clearTimeout(ATTF);ATTF=setTimeout(()=>{if(V==="F")chargerFilms(true)},15000);return}
  if(!r.ok)throw new Error(await r.text());FILMS=await r.json();rendreFilms();suivreRecharge()}
 catch(e){if(!silencieux)z.innerHTML=`<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="chargerFilms()">Réessayer</button></div>`}}
function rendreFilms(){const d=FILMS,z=document.getElementById("zF"),obj=d.objectif,pos=d.possedes;
 const LIBR=d.films.filter(f=>!f.statut),DEM=d.films.filter(f=>f.statut),n=LIBR.length;
 document.querySelectorAll("[data-sf]").forEach(b=>b.classList.toggle("on",b.dataset.sf===SF));
 const bP=document.getElementById("nFP"),bD=document.getElementById("nFD");bP.textContent=LIBR.length;bP.hidden=!LIBR.length;bD.textContent=DEM.length;bD.hidden=!DEM.length;
 const arr=d.arrives,dem=d.demandes-d.arrives,reste=Math.max(0,obj-pos-arr);
 document.getElementById("sousF").textContent=`Propositions pour atteindre ${obj} films`+(d.calcul_erreur?" · ⚠ "+d.calcul_erreur:"");
 document.getElementById("teteF").innerHTML=`<div class="objF"><b>${pos+arr}</b><span>/ ${obj} films dans ta bibliothèque</span></div>
  <div class="jauge2" role="img" aria-label="${pos+arr} films sur ${obj}"><i style="width:${100*pos/obj}%;background:var(--accent)"></i><i style="width:${100*arr/obj}%;background:#3ccf8e"></i><i style="width:${100*dem/obj}%;background:#f5c51866"></i></div>
  <div class="jauge-l"><span><b style="background:var(--accent)"></b>${pos} au départ</span><span><b style="background:#3ccf8e"></b>${arr} arrivés</span><span><b style="background:#f5c51866"></b>${dem} demandés</span><span>Encore ${reste} · ${n} proposés · calcul du ${esc(d.calcul)}</span></div>
  <div class="films-actions" ${SF==="d"?"hidden":""}>${n?`<button class="btn prim" onclick="toutDemander(null,this)">Tout demander</button>`:""}<button class="btn ghost" onclick="rechargerF(this)" ${d.recharge?"disabled":""}>${d.recharge?"Recalcul en cours…":"🔄 Recharger"}</button><span>${d.recharge?"Nouvelles propositions en préparation (quelques minutes). ":""}${d.en_attente?`${d.en_attente} en file d'attente : ils partent quelques-uns à la fois, quand le serveur a de la place.`:"Les films demandés partent quelques-uns à la fois, quand le serveur a de la place."}</span></div>`;
 let i=0;
 if(SF==="d"){z.innerHTML=DEM.length?ORDRE_D.map(([st,lib])=>{const fs=DEM.filter(f=>f.statut===st).sort((a,b)=>(a.rang||0)-(b.rang||0));if(!fs.length)return"";
   return `<div class="sec-f"><h2>${lib}</h2><span>${fs.length} films</span></div><div class="lst">${fs.map(ligneF).join("")}</div>`}).join(""):`<div class="vide">Aucun film demandé pour l'instant.</div>`;return}
 if(!n){z.innerHTML=`<div class="vide">Plus aucune proposition : tout a été demandé. Utilise « Recharger » pour en obtenir de nouvelles.</div>`;return}
 const top=[...LIBR].sort((a,b)=>(b.imdb||0)-(a.imdb||0)||(b.votes||0)-(a.votes||0)).slice(0,10);
 let h=`<div class="sec-f"><h2>Top 10 des propositions</h2><span>les mieux notées</span></div><div class="rail top">${top.map((f,k)=>carteF(f,i++,k+1)).join("")}</div>`;
 h+=d.ordre.map(cat=>{const fs=LIBR.filter(f=>f.categorie===cat);if(!fs.length)return"";
  return `<div class="sec-f"><h2>${esc(cat)}</h2><span>${fs.length}</span><button class="btn" data-cat="${esc(cat)}" onclick="toutDemander(this.dataset.cat,this)">Tout demander ›</button></div><div class="rail">${fs.map(f=>carteF(f,i++)).join("")}</div>`}).join("");
 z.innerHTML=h}
const GF={"Action":"Action","Adventure":"Aventure","Comedy":"Comédie","Drama":"Drame","Crime":"Policier","Thriller":"Thriller","Science Fiction":"Science-fiction","Fantasy":"Fantastique","Horror":"Horreur","Romance":"Romance","History":"Histoire","War":"Guerre","Family":"Famille","Mystery":"Mystère","Music":"Musique","Western":"Western","Animation":"Animation","Documentary":"Documentaire","TV Movie":"Téléfilm"};
function noteF(f){return f.imdb?String(f.imdb).replace(".",","):"–"}
function ruban(f){const libre=!f.statut;
 return `<button class="ruban" title="${libre?"Demander":"Déjà demandé"}" onclick="event.stopPropagation();${libre?`demanderF(${f.tmdb},this)`:""}"><svg viewBox="0 0 34 44"><path d="M0 0h34v44l-17-8-17 8z" fill="${libre?"#000000b3":"#f5c518"}"/><path d="${libre?"M17 12v14M10 19h14":"M10 20l5 5 9-10"}" stroke="${libre?"#fff":"#000"}" stroke-width="3" fill="none" stroke-linecap="round"/></svg></button>`}
function carteF(f,i,rang){const st=f.statut;
 return `<div class="fm" style="animation-delay:${Math.min(i,12)*25}ms">${rang?`<span class="rg">${rang}</span>`:""}<div class="af" onclick="ouvrirF(${f.tmdb})">${f.affiche?`<img loading="lazy" src="${esc(f.affiche)}" alt="">`:""}${ruban(f)}</div>
 <div class="co"><div class="etoile"><i>★</i>${noteF(f)}</div><div class="t">${esc(f.titre_fr)}</div><div class="m">${f.annee||""}${f.duree?" · "+duree(f.duree):""}</div>${st?`<div class="stf">${LIB_F[st]||esc(st)}${st==="attente"&&f.rang?` · ${f.rang}${f.rang===1?"er":"e"}`:""}</div>`:""}</div></div>`}
function ligneF(f){const st=f.statut;
 return `<div class="rw" onclick="ouvrirF(${f.tmdb})"><div class="mi" style="width:46px;height:69px">${f.affiche?`<img loading="lazy" src="${esc(f.affiche)}" alt="">`:""}</div>
 <div class="tx"><b>${esc(f.titre_fr)}</b><span>★ ${noteF(f)} · ${f.annee||""}${f.duree?" · "+duree(f.duree):""}</span></div>
 <div class="st">${LIB_F[st]||esc(st)}${st==="attente"&&f.rang?` · ${f.rang}${f.rang===1?"er":"e"}`:""}</div></div>`}
function ouvrirF(t){const f=FILMS.films.find(x=>x.tmdb===t);if(!f)return;const libre=!f.statut;
 document.getElementById("fiche").innerHTML=`<div class="fiche-f">${f.affiche?`<img src="${esc(f.affiche)}" alt="">`:""}<div style="min-width:0"><h2 style="margin-top:0">${esc(f.titre_fr)}</h2>
 <div class="sous">${f.titre_fr!==f.titre?esc(f.titre)+" · ":""}${f.annee||""}${f.duree?" · "+duree(f.duree):""}</div>
 <div class="etoile" style="font-size:18px;margin-top:8px"><i>★</i>${noteF(f)}<span class="sous" style="font-weight:400">/10${f.votes?" · "+Number(f.votes).toLocaleString("fr-BE")+" votes":""}</span></div>
 ${f.statut?`<div style="color:var(--accent);font-weight:700;margin-top:6px">${LIB_F[f.statut]||esc(f.statut)}</div>`:""}</div></div>
 <div class="genres">${(f.genres||[]).map(g=>`<span>${esc(GF[g]||g)}</span>`).join("")}</div>
 <p style="color:#ddd;font-size:14px;line-height:1.5">${esc(f.resume||"")}</p>
 <div class="raison" style="-webkit-line-clamp:3">${esc(f.raison||"")}</div>
 <div class="acts2">${libre?`<button class="btn prim" onclick="demanderF(${f.tmdb},this);fermer()">+ Demander</button>`:`<span></span>`}
 ${f.imdb_id?`<a class="btn ghost" target="_blank" rel="noopener" href="https://www.imdb.com/title/${esc(f.imdb_id)}/">Fiche IMDb</a>`:`<button class="btn ghost" onclick="fermer()">Fermer</button>`}</div>`;
 document.getElementById("voile").classList.add("on")}
async function demanderF(t,b){if(b)b.disabled=true;
 try{const r=await fetch("api/films/demander",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({tmdb:t})});const j=await r.json();
  toast(r.ok?"Film mis en file d'attente":j.message||"Demande refusée");}catch(e){toast("Demande impossible");if(b)b.disabled=false}
 chargerFilms(true)}
let ATTF=null;
async function rechargerF(b){if(!confirm("Remplacer toutes les propositions par de nouvelles ?\\nLes films affichés seront écartés pendant 6 mois (les films déjà demandés restent)."))return;
 if(b)b.disabled=true;
 try{const r=await fetch("api/films/recharger",{method:"POST"});const j=await r.json();toast(j.message||"Recalcul demandé")}catch(e){toast("Demande impossible");if(b)b.disabled=false}
 chargerFilms(true)}
function suivreRecharge(){clearTimeout(ATTF);if(FILMS&&FILMS.recharge)ATTF=setTimeout(()=>chargerFilms(true),15000)}
async function toutDemander(cat,b){if(b)b.disabled=true;
 try{const r=await fetch("api/films/tout",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({categorie:cat})});const j=await r.json();toast(j.message||"Fait")}
 catch(e){toast("Demande impossible")}chargerFilms(true)}

/* ---------- séries ---------- */
let SER=null,ST="p",ATTT=null;
const LIB_T={"demandé":"Recherche lancée","en téléchargement":"En téléchargement","disponible":"Dans la bibliothèque"};
function sousT(o){ST=o;rendreSeries();window.scrollTo(0,0)}
async function chargerSeries(silencieux){const z=document.getElementById("zT");
 try{const r=await fetch("api/series");
  if(r.status===503){z.innerHTML=`<div class="prog" style="padding:0 16px"><span class="spin"></span>${esc(await r.text())}</div>`;clearTimeout(ATTT);ATTT=setTimeout(()=>{if(V==="T")chargerSeries(true)},10000);return}
  if(!r.ok)throw new Error(await r.text());SER=await r.json();rendreSeries();clearTimeout(ATTT);if(SER.recharge)ATTT=setTimeout(()=>chargerSeries(true),10000)}
 catch(e){if(!silencieux)z.innerHTML=`<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="rechargerT(this,1)">Recharger</button></div>`}}
function noteT(x){return x.note?String(x.note).replace(".",","):"–"}
function infoT(x){return [x.annee,x.saisons?x.saisons+" saison"+(x.saisons>1?"s":""):"",x.en_cours?"en cours":""].filter(Boolean).join(" · ")}
function carteT(x,i,rang){const st=x.statut;
 return `<div class="fm" style="animation-delay:${Math.min(i,12)*25}ms">${rang?`<span class="rg">${rang}</span>`:""}<div class="af" onclick="ouvrirT(${x.tmdb})">${x.affiche?`<img loading="lazy" src="${esc(x.affiche)}" alt="">`:""}</div>
 <div class="co"><div class="etoile"><i>★</i>${noteT(x)}</div><div class="t">${esc(x.titre)}</div><div class="m">${esc(infoT(x))}</div>${st?`<div class="stf">${LIB_T[st]||esc(st)}</div>`:""}</div></div>`}
function ligneT(x){return `<div class="rw" onclick="ouvrirT(${x.tmdb})"><div class="mi" style="width:46px;height:69px">${x.affiche?`<img loading="lazy" src="${esc(x.affiche)}" alt="">`:""}</div>
 <div class="tx"><b>${esc(x.titre)}</b><span>★ ${noteT(x)} · ${esc(infoT(x))}</span></div><div class="st">${LIB_T[x.statut]||esc(x.statut)}</div></div>`}
function rendreSeries(){const d=SER,z=document.getElementById("zT"),LIBR=d.series.filter(x=>!x.statut),DEM=d.series.filter(x=>x.statut);
 document.querySelectorAll("[data-st]").forEach(b=>b.classList.toggle("on",b.dataset.st===ST));
 const bP=document.getElementById("nTP"),bD=document.getElementById("nTD");bP.textContent=LIBR.length;bP.hidden=!LIBR.length;bD.textContent=DEM.length;bD.hidden=!DEM.length;
 document.getElementById("sousT").textContent=`D'après les ${d.possedees} séries de ta bibliothèque · calcul du ${d.calcul}`+(d.calcul_erreur?" · ⚠ "+d.calcul_erreur:"");
 document.getElementById("teteT").innerHTML=ST==="d"?"":`<div class="films-actions"><button class="btn ghost" onclick="rechargerT(this)" ${d.recharge?"disabled":""}>${d.recharge?"Recalcul en cours…":"🔄 Recharger"}</button><span>Une série demandée part dans Sonarr tout de suite (${({firstSeason:"première saison",all:"toutes les saisons",pilot:"premier épisode",future:"nouveaux épisodes"})[(RG&&RG.valeurs.series_surveiller)||"firstSeason"]||""}).</span></div>`;
 let i=0;
 if(ST==="d"){z.innerHTML=DEM.length?`<div class="lst">${DEM.map(ligneT).join("")}</div>`:`<div class="vide">Aucune série demandée pour l'instant.</div>`;return}
 if(!LIBR.length){z.innerHTML=`<div class="vide">Plus aucune proposition. Utilise « Recharger » pour en obtenir de nouvelles.</div>`;return}
 const top=[...LIBR].sort((a,b)=>b.score-a.score).slice(0,10),vus=new Set(top.map(x=>x.tmdb)),grp={};
 for(const x of LIBR)if(!vus.has(x.tmdb)){const k=(x.parce_que||[])[0]||"";(grp[k]=grp[k]||[]).push(x)}
 let h=`<div class="sec-f"><h2>Top 10 pour toi</h2></div><div class="rail top">${top.map((x,k)=>carteT(x,i++,k+1)).join("")}</div>`;const reste=[];
 for(const [k,xs] of Object.entries(grp).sort((a,b)=>b[1].length-a[1].length)){if(k&&xs.length>=2)h+=`<div class="sec-f"><h2>Parce que tu regardes ${esc(k)}</h2><span>${xs.length}</span></div><div class="rail">${xs.map(x=>carteT(x,i++)).join("")}</div>`;else reste.push(...xs)}
 if(reste.length)h+=`<div class="sec-f"><h2>D'autres idées</h2><span>${reste.length}</span></div><div class="rail">${reste.map(x=>carteT(x,i++)).join("")}</div>`;
 z.innerHTML=h}
function ouvrirT(t){const x=SER.series.find(s=>s.tmdb===t);if(!x)return;const libre=!x.statut;
 document.getElementById("fiche").innerHTML=`<div class="fiche-f">${x.affiche?`<img src="${esc(x.affiche)}" alt="">`:""}<div style="min-width:0"><h2 style="margin-top:0">${esc(x.titre)}</h2>
 <div class="sous">${x.titre_original&&x.titre_original!==x.titre?esc(x.titre_original)+" · ":""}${esc(infoT(x))}</div>
 <div class="etoile" style="font-size:18px;margin-top:8px"><i>★</i>${noteT(x)}<span class="sous" style="font-weight:400">/10${x.votes?" · "+x.votes+" votes TMDB":""}</span></div>
 ${x.statut?`<div style="color:var(--accent);font-weight:700;margin-top:6px">${LIB_T[x.statut]||esc(x.statut)}</div>`:""}</div></div>
 <div class="genres">${(x.genres||[]).map(g=>`<span>${esc(g)}</span>`).join("")}</div>
 <p style="color:#ddd;font-size:14px;line-height:1.5">${esc(x.resume||"")}</p>
 ${(x.parce_que||[]).length?`<div class="raison">Parce que tu regardes ${x.parce_que.map(esc).join(", ")}</div>`:""}
 <div class="acts2">${libre?`<button class="btn prim" onclick="actT('demander',${x.tmdb},this)">+ Demander à Sonarr</button><button class="btn ghost" onclick="actT('refuser',${x.tmdb},this)">Pas intéressé</button>`
  :`<span></span><a class="btn ghost" target="_blank" rel="noopener" href="https://www.themoviedb.org/tv/${x.tmdb}">Fiche TMDB</a>`}</div>`;
 document.getElementById("voile").classList.add("on")}
async function actT(a,t,b){if(b)b.disabled=true;
 try{const r=await fetch("api/series/"+a,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({tmdb:t})});const j=await r.json();
  toast(r.ok&&a==="demander"?"Série ajoutée à Sonarr":j.message||"Demande refusée")}catch(e){toast("Demande impossible")}
 fermer();chargerSeries(true)}
async function rechargerT(b,sans){if(!sans&&!confirm("Remplacer les propositions par de nouvelles séries ? Celles affichées seront écartées pendant 6 mois (les séries déjà demandées restent)."))return;if(b)b.disabled=true;
 try{const j=await (await fetch("api/series/recharger",{method:"POST"})).json();toast(j.message||"Recalcul demandé")}catch(e){toast("Demande impossible")}
 setTimeout(()=>chargerSeries(true),1500)}

/* ---------- liste de souhaits ---------- */
const LIB_S={...LIB,"possede":"✓ Déjà possédé","demandé":"Demandé · en attente","disponible":"✓ Disponible","retiré":"Retiré"};
let SO="r",RES=[],ART=null,TOUT=false,LISTE=[],etape="res",MODE="artiste",RESA=[],QA="";
function choisirMode(m){MODE=m;document.querySelectorAll("[data-m]").forEach(b=>b.classList.toggle("on",b.dataset.m===m));
 document.getElementById("q").placeholder=m==="album"?"Titre d'un album (et artiste si besoin)…":m==="morceau"?"Titre d'un morceau (et artiste si besoin)…":"Nom d'un artiste…";
 etape=m==="album"||m==="morceau"?"albums":"res";rendreS();document.getElementById("q").focus()}
function sousOnglet(o){SO=o;document.querySelectorAll("[data-so]").forEach(b=>b.classList.toggle("on",b.dataset.so===o));
 document.getElementById("fR").style.display=o==="r"?"":"none";document.getElementById("modeR").style.display=o==="r"?"":"none";
 if(o==="l")chargerListe();else rendreS();}
function avatar(n){const h=teinte(n||"?");return `<div class="av" style="background:linear-gradient(135deg,hsl(${h} 60% 45%),hsl(${(h+50)%360} 65% 35%))">${esc((n||"?").trim()[0]||"?")}</div>`}
async function chercher(){const q=document.getElementById("q").value.trim();if(q.length<2){toast("Tape au moins 2 lettres");return}
 if(MODE==="album"||MODE==="morceau")return chercherAlbums(q);
 document.activeElement.blur();etape="res";document.getElementById("zS").innerHTML=`<div class="prog" style="padding:0 16px"><span class="spin"></span>Recherche de « ${esc(q)} »…</div>`;
 try{const r=await fetch("api/souhaits/artistes?q="+encodeURIComponent(q));if(!r.ok)throw new Error(await r.text());RES=await r.json();rendreS()}
 catch(e){document.getElementById("zS").innerHTML=`<div class="vide">Recherche impossible : ${esc(e.message)}</div>`}}
async function chercherAlbums(q,silencieux){QA=q;etape="albums";const z=document.getElementById("zS");
 if(!silencieux){document.activeElement.blur();z.innerHTML=`<div class="prog" style="padding:0 16px"><span class="spin"></span>Recherche ${MODE==="morceau"?"du morceau":"de l'album"} « ${esc(q)} »…</div>`}
 try{const r=await fetch((MODE==="morceau"?"api/souhaits/morceaux?q=":"api/souhaits/albums?q=")+encodeURIComponent(q));if(!r.ok)throw new Error(await r.text());RESA=await r.json();rendreS()}
 catch(e){z.innerHTML=`<div class="vide">Recherche impossible : ${esc(e.message)}</div>`}}
function rendreAlbums(){const z=document.getElementById("zS");
 z.innerHTML=RESA.length?`<main>${RESA.map((a,i)=>carteS(a,i)).join("")}</main>`
  :`<div class="vide">${QA?"Aucun album trouvé pour « "+esc(QA)+" ».<br>Essaie avec le nom de l'artiste en plus.":MODE==="morceau"?"Tape le titre d'un morceau : je te montre les albums qui le contiennent.":"Tape le titre d'un album."}</div>`}
function rendreS(){const z=document.getElementById("zS");if(SO!=="r")return;
 if(etape==="disco"&&ART)return rendreDisco();
 if(etape==="albums")return rendreAlbums();
 z.innerHTML=RES.length?`<div class="liste">${RES.map((a,i)=>`<div class="art" style="animation-delay:${i*30}ms" onclick="ouvrirArtiste('${a.mbid}')">${avatar(a.nom)}
  <div style="flex:1;min-width:0"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="nm">${esc(a.nom)}</span>${a.dans_lidarr?'<span class="badge">Déjà dans Lidarr</span>':""}</div>
  <div class="chips" style="margin:4px 0 2px">${[a.pays,a.annees,a.type].filter(Boolean).map(x=>`<span class="chip">${esc(x)}</span>`).join("")}</div>
  <div class="ds">${esc(a.description||a.resume||"")}</div></div></div>`).join("")}</div>`
  :`<div class="vide">Cherche un artiste pour voir sa discographie.</div>`}
async function ouvrirArtiste(m,silencieux){etape="disco";const z=document.getElementById("zS");
 if(!silencieux)z.innerHTML=`<div class="prog" style="padding:0 16px"><span class="spin"></span>Discographie (MusicBrainz)…</div>`;
 try{const r=await fetch(`api/souhaits/discographie?mbid=${m}&tout=${TOUT?1:0}`);if(!r.ok)throw new Error(await r.text());ART=await r.json();rendreDisco()}
 catch(e){z.innerHTML=`<div class="vide">${esc(e.message)}<br><br><button class="btn ghost" onclick="ouvrirArtiste('${m}')">Réessayer</button></div>`}}
function carteS(a,i){const st=a.statut;const libre=!st||st==="erreur"||st==="introuvable"||st==="retiré"||st==="mauvais album";
 const parAlbum=!!a.artiste_mbid,nomArt=parAlbum?a.artiste:ART.artiste,c={mbid:a.mbid,artiste:nomArt,titre:a.titre};
 return `<article class="c" style="animation-delay:${Math.min(i,20)*25}ms"><div class="pochette">${img(c)}
 ${a.annee?`<span class="annee">${esc(a.annee)}</span>`:""}${st?`<div class="statut s-${st.replace(/ /g,"-")}">${LIB_S[st]||esc(st)}${a.detail&&!["disponible","possede"].includes(st)?" · "+esc(a.detail):""}</div>`:""}</div>
 <div class="corps"><div class="titre">${esc(a.titre)}</div><div class="artiste">${parAlbum?`<a href="#" onclick="event.preventDefault();ouvrirArtiste('${a.artiste_mbid}')" title="Voir la discographie">${esc(a.artiste)}</a> · `:""}${esc(a.type)}</div><div class="chips">${a.morceau?`<span class="chip">♪ contient « ${esc(a.morceau)} »</span>`:""}</div>
 <div class="acts" style="grid-template-columns:1fr auto">${libre?`<button class="btn prim" onclick="demanderS('${a.mbid}',this,${parAlbum?`'${a.artiste_mbid}'`:"null"})">Demander</button>`:`<span></span>`}
 <a class="btn ghost ico" title="Écouter sur YouTube" target="_blank" rel="noopener" href="${yt(c)}">▶</a></div></div></article>`}
function rendreDisco(){const z=document.getElementById("zS");
 z.innerHTML=`<div class="tete"><button class="btn ghost" onclick="etape='res';rendreS()">‹ Résultats</button><h2>${esc(ART.artiste)}</h2>
 <label class="coche"><input type="checkbox" ${TOUT?"checked":""} onchange="TOUT=this.checked;ouvrirArtiste('${ART.mbid}')">EP, live, compilations</label></div>
 <main>${ART.albums.length?ART.albums.map(carteS).join(""):`<div class="vide">Aucun album ${TOUT?"":"studio "}trouvé.${TOUT?"":" Coche « EP, live, compilations »."}</div>`}</main>`}
async function demanderS(m,b,am){if(b)b.disabled=true;
 const r=await fetch("api/souhaits/demander",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({mbid:m,artiste_mbid:am||ART.mbid})});
 if(!r.ok){toast(await r.text());if(b)b.disabled=false;return}
 toast("Demande envoyée à Lidarr");if(am)chercherAlbums(QA,true);else ouvrirArtiste(ART.mbid,true);majCompteur()}
async function chargerListe(){try{LISTE=await (await fetch("api/souhaits/liste")).json()}catch(e){toast("Connexion impossible");return}
 majCompteur(LISTE);if(SO!=="l"||V!=="S")return;const z=document.getElementById("zS");
 const dt=t=>new Date(t*1000).toLocaleDateString("fr-BE",{day:"numeric",month:"short",year:"numeric"});
 const coul={"possede":"#3ccf8e","disponible":"#3ccf8e","en téléchargement":"#7c5cff","erreur":"#ff6b6b","introuvable":"#ff6b6b","mauvais album":"#ff6b6b"};
 z.innerHTML=LISTE.length?`<div class="liste">${LISTE.map(a=>{const c={mbid:a.mbid,artiste:a.artiste,titre:a.titre};const k=coul[a.statut]||"#f5b84b";
  return `<div class="ligne-l"><div class="mini">${img(c)}</div><div class="tx"><div class="titre">${esc(a.titre)}</div>
  <div class="artiste">${esc(a.artiste)}${a.annee?" · "+esc(a.annee):""} · demandé le ${dt(a.ts)}</div>
  <span class="pastille" style="background:${k}33;color:${k}">${LIB_S[a.statut]||esc(a.statut)}${a.detail?" · "+esc(a.detail):""}</span></div>
  <button class="btn ghost ico" title="Retirer de la liste" onclick="demanderRetrait('${a.mbid}')">✕</button></div>`}).join("")}</div>`
  :`<div class="vide">Ta liste est vide.<br>Cherche un artiste et demande un album.</div>`}
function majCompteur(l){if(l){const n=l.filter(a=>["en préparation","demandé","en téléchargement"].includes(a.statut)).length;
 const b=document.getElementById("nL");b.hidden=!n;b.textContent=n}else chargerListe()}
function demanderRetrait(m){const a=LISTE.find(x=>x.mbid===m);if(!a)return;const actif=["demandé","en téléchargement"].includes(a.statut);
 document.getElementById("fiche").innerHTML=`<h2 style="margin-top:0">Retirer « ${esc(a.titre)} » ?</h2>
 <div class="sous">${actif?"Cet album est encore surveillé par Lidarr. Faut-il aussi arrêter sa surveillance ?":"L'album sera retiré de ta liste."} Aucun fichier n'est supprimé.</div>
 <div style="display:grid;gap:8px;margin-top:16px">${actif?`<button class="btn prim" onclick="retirerS('${m}',true)">Retirer et arrêter la surveillance</button>
 <button class="btn ghost" onclick="retirerS('${m}',false)">Retirer seulement (le téléchargement continue)</button>`:`<button class="btn prim" onclick="retirerS('${m}',false)">Retirer de la liste</button>`}
 <button class="btn ghost" onclick="fermer()">Annuler</button></div>`;
 document.getElementById("voile").classList.add("on")}
async function retirerS(m,arreter){const r=await fetch("api/souhaits/retirer",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({mbid:m,arreter})});
 toast(await r.text());fermer();chargerListe()}
setInterval(()=>{if(V!=="S")return;if(SO==="l")chargerListe();else if(etape==="disco"&&ART&&ART.albums.some(a=>["en préparation","demandé","en téléchargement"].includes(a.statut)))ouvrirArtiste(ART.mbid,true)},15000);
majCompteur();

/* ---------- réglages ---------- */
let RG=null,OPT={},RG_PROTEGE=null;
const CLE_DE={plex:"plex_token",jellyfin:"jellyfin_cle",lidarr:"lidarr_cle",prowlarr:"prowlarr_cle",radarr:"radarr_cle",sonarr:"sonarr_cle",tmdb:"tmdb_cle"};
const VIDE={profil_qualite:"— teste la connexion pour choisir —",profil_meta:"— teste la connexion pour choisir —",racine:"— teste la connexion pour choisir —",
 profil_films:"— teste la connexion pour choisir —",profil_meta_tout:"Comme le profil des albums",jellyfin_utilisateur:"Tous les utilisateurs",
 films_dossier:"— teste la connexion pour choisir —",films_dossier_animation:"Le même dossier"};
const FACULTATIF=new Set(["profil_meta_tout","jellyfin_utilisateur","films_dossier_animation"]);
function majOnglets(){if(!RG)return;const sansMusique=!RG.complet&&(RG.films||RG.series);
 document.getElementById("tF").hidden=!RG.films;document.getElementById("tT").hidden=!RG.series;
 document.getElementById("tD").hidden=sansMusique;document.getElementById("tS").hidden=sansMusique;
 if((V==="F"&&!RG.films)||(V==="T"&&!RG.series)||(sansMusique&&(V==="D"||V==="S")))vue(RG.films?"F":RG.series?"T":"D")}
async function initReglages(){try{RG=await (await fetch("api/reglages")).json();RG_PROTEGE=RG.valeurs.acces_protege;majOnglets();if(!RG.complet&&!RG.films&&!RG.series)vue("R")}catch(e){}}
async function chargerReglages(){const z=document.getElementById("zR");
 try{RG=await (await fetch("api/reglages")).json();majOnglets();rendreReglages()}
 catch(e){z.innerHTML=`<div class="vide">Connexion impossible<br><br><button class="btn ghost" onclick="chargerReglages()">Réessayer</button></div>`}}
function inp(k,lib,aide,type){const sec=k in RG.definis,v=sec?"":(RG.valeurs[k]??"");
 const ph=sec?(RG.definis[k]?"•••••• enregistrée":"à saisir"):"";
 return `<label class="champ"><span>${lib}</span><input data-k="${k}" type="${sec?"password":(type||"text")}" value="${esc(v)}" placeholder="${esc(ph)}" autocomplete="off" autocapitalize="off" spellcheck="false">${aide?`<small>${aide}</small>`:""}</label>`}
function optsDe(k,cur){const L=OPT.lidarr,Ra=OPT.radarr,J=OPT.jellyfin;let o=null;
 if(k==="profil_qualite"&&L)o=L.profils.map(x=>({v:x.id,t:x.nom}));
 if((k==="profil_meta"||k==="profil_meta_tout")&&L)o=L.metas.map(x=>({v:x.id,t:x.nom}));
 if(k==="racine"&&L)o=L.dossiers.map(x=>({v:x,t:x}));
 if(k==="profil_films"&&Ra)o=Ra.profils.map(x=>({v:x.id,t:x.nom}));
 if(k==="jellyfin_utilisateur"&&J)o=J.utilisateurs.map(x=>({v:x,t:x}));
 if((k==="films_dossier"||k==="films_dossier_animation")&&Ra)o=(Ra.dossiers||[]).map(x=>({v:x,t:x}));
 const So=OPT.sonarr;if(k==="profil_series"&&So)o=So.profils.map(x=>({v:x.id,t:x.nom}));if(k==="series_dossier"&&So)o=(So.dossiers||[]).map(x=>({v:x,t:x}));
 if(!o)o=cur?[{v:cur,t:/^(racine|jellyfin_utilisateur|films_dossier|series_dossier)/.test(k)?cur:`n° ${cur} (enregistré)`}]:[];
 return o}
function optionsHTML(k,cur){cur=String(cur??"");const o=optsDe(k,cur);
 return (k in VIDE?`<option value="">${esc(VIDE[k])}</option>`:"")+o.map(x=>`<option value="${esc(x.v)}"${String(x.v)===cur?" selected":""}>${esc(x.t)}</option>`).join("")}
function sel(k,lib,aide){return `<label class="champ"><span>${lib}</span><select data-k="${k}">${optionsHTML(k,RG.valeurs[k])}</select>${aide?`<small>${aide}</small>`:""}</label>`}
function remplir(k){const e=document.querySelector(`#zR [data-k="${k}"]`);if(!e)return;const cur=e.value;e.innerHTML=optionsHTML(k,cur);
 if(!e.value&&!FACULTATIF.has(k)&&e.options.length>1){let i=1;
  if(k==="profil_qualite"){const q=document.querySelector('#zR [data-k="qualite"]:checked');const re=q&&q.value==="toutes"?null:/lossless|flac|sans perte/i;
   if(re)for(let j=1;j<e.options.length;j++)if(re.test(e.options[j].text)){i=j;break}}
  e.selectedIndex=i}}
function radio(k,val,lib,on,aide){return `<label class="opt"><input type="radio" name="r_${k}" data-k="${k}" value="${val}"${on?" checked":""}${k==="serveur"?' onchange="basculerServeur()"':""}><span><b>${lib}</b>${aide?`<small>${aide}</small>`:""}</span></label>`}
function bloc(titre,sous,corps){return `<section class="reg"><h2>${titre}</h2>${sous?`<p>${sous}</p>`:""}${corps}</section>`}
function btnTest(s){return `<div class="reg-test"><button class="btn ghost" type="button" onclick="tester('${s}',this)">Tester la connexion</button><span id="res_${s}"></span></div>`}
function lignesIx(){const sp=x=>String(x||"").split(",").map(t=>t.trim()).filter(Boolean),ex=sp(RG.valeurs.indexeurs_exclus),pr=sp(RG.valeurs.indexeurs_preferes),dom={};
 document.querySelectorAll("#zR [data-ix]").forEach(e=>dom[e.dataset.ix]=e.value);
 const noms=[...new Set([...((OPT.prowlarr||{}).indexeurs||[]),...ex,...pr,...Object.keys(dom)])].sort((a,b)=>a.localeCompare(b));
 if(!noms.length)return `<small>Teste la connexion à Prowlarr pour voir la liste de tes indexeurs.</small>`;
 return noms.map(n=>{const v=dom[n]??(ex.includes(n)?"x":pr.includes(n)?"p":"");
  return `<div class="ix"><span>${esc(n)}</span><select data-ix="${esc(n)}"><option value="">Normal</option><option value="p"${v==="p"?" selected":""}>Préféré</option><option value="x"${v==="x"?" selected":""}>Ignoré</option></select></div>`}).join("")}
function lignesBibs(){const sav=String(RG.valeurs.films_bibliotheques||"").split(",").map(t=>t.trim()).filter(Boolean),dom={};
 document.querySelectorAll("#zR [data-bib]").forEach(e=>dom[e.dataset.bib]=e.checked);
 const q=document.querySelector('#zR [data-k="serveur"]:checked'),srv=q?q.value:RG.valeurs.serveur,trouv=(OPT[srv]||{}).bibs_films||[];
 const noms=[...new Set([...trouv,...sav,...Object.keys(dom)])];
 if(!noms.length)return `<small>Teste la connexion au serveur multimédia (tout en haut) pour voir tes bibliothèques de films.</small>`;
 return noms.map(n=>`<label class="ix"><span>${esc(n)}</span><input type="checkbox" data-bib="${esc(n)}"${(dom[n]??sav.includes(n))?" checked":""}></label>`).join("")}
function basculerServeur(){const j=document.querySelector('#zR [data-k="serveur"]:checked').value==="jellyfin";
 document.getElementById("bPlex").hidden=j;document.getElementById("bJelly").hidden=!j;const b=document.getElementById("bibs");if(b)b.innerHTML=lignesBibs()}
function rendreReglages(){const v=RG.valeurs,j=v.serveur==="jellyfin",P={"1month":"30 derniers jours","3month":"3 derniers mois","6month":"6 derniers mois","12month":"12 derniers mois"};
 let h=RG.complet?"":RG.films||RG.series?`<div class="reg-info"><b>Musique pas encore réglée</b> (facultatif). Il manque : ${RG.manque.map(esc).join(", ")}</div>`
  :`<div class="reg-info"><b>Bienvenue !</b> Pour commencer, remplis ton serveur multimédia, puis au moins un service : Lidarr et le contact MusicBrainz (musique), Radarr (films) ou Sonarr (séries). Appuie ensuite sur « Enregistrer ». Le bouton « Tester la connexion » vérifie chaque service et remplit les menus.<br><b>Pour la musique, il manque :</b> ${RG.manque.map(esc).join(", ")}</div>`;
 h+=bloc("Serveur multimédia","Découverte lit ce que tu écoutes pour te proposer des albums.",
  `<div class="choix">${radio("serveur","plex","Plex",!j)}${radio("serveur","jellyfin","Jellyfin / Emby",j)}</div>
  <div id="bPlex"${j?" hidden":""}>${inp("plex_url","Adresse de Plex","Ex. http://192.168.1.10:32400")}${inp("plex_token","Jeton Plex","Le « X-Plex-Token » du compte propriétaire du serveur. Clé déjà enregistrée : laisse le champ vide pour la garder.")}${btnTest("plex")}</div>
  <div id="bJelly"${j?"":" hidden"}>${inp("jellyfin_url","Adresse de Jellyfin","Ex. http://192.168.1.10:8096")}${inp("jellyfin_cle","Clé API","Tableau de bord → Clés API → « + »")}${btnTest("jellyfin")}${sel("jellyfin_utilisateur","Écoutes prises en compte","Jellyfin ne garde que la dernière date d'écoute de chaque morceau : le classement est approximatif.")}</div>`);
 h+=bloc("Lidarr","Télécharge les albums que tu demandes.",inp("lidarr_url","Adresse de Lidarr","Ex. http://192.168.1.10:8686")+inp("lidarr_cle","Clé API","Lidarr → Settings → General → API Key")+btnTest("lidarr")
  +sel("profil_qualite","Profil de qualité")+sel("profil_meta","Profil de métadonnées des albums","Choisis celui qui ne garde que les albums studio")
  +sel("profil_meta_tout","Profil de métadonnées « tout »","Pour les EP, live et compilations demandés dans la liste de souhaits")+sel("racine","Dossier de la musique"));
 h+=bloc("Qualité de la musique","",`<div class="choix col">${radio("qualite","sans_perte","Sans perte uniquement (FLAC, ALAC)",v.qualite!=="toutes","Ne propose que les albums trouvés en sans perte chez tes indexeurs (vérifié avec Prowlarr).")}${radio("qualite","toutes","Toutes qualités",v.qualite==="toutes","Aucune vérification : Lidarr choisit la version selon son profil de qualité.")}</div>`);
 h+=bloc("Prowlarr <em>facultatif</em>","Vérifie qu'un album existe dans la qualité voulue, et lance une recherche de secours quand Lidarr ne trouve rien.",
  inp("prowlarr_url","Adresse de Prowlarr","Ex. http://192.168.1.10:9696")+inp("prowlarr_cle","Clé API","Prowlarr → Settings → General → API Key")+btnTest("prowlarr")
  +`<div class="champ"><span>Indexeurs</span><div id="ixs">${lignesIx()}</div><small>« Préféré » : essayé en premier · « Ignoré » : jamais utilisé par la recherche de secours</small></div>`);
 h+=bloc("MusicBrainz","La base de données musicale MusicBrainz demande un moyen de contact à chaque programme qui l'interroge.",inp("mb_contact","Ton adresse e-mail (ou l'adresse d'une page web)","Envoyée uniquement à MusicBrainz, dans chaque requête","email"));
 h+=bloc("Films <em>facultatif</em>","Fait apparaître l'onglet Films : des propositions pour faire grandir ta bibliothèque, recalculées chaque lundi, envoyées à Radarr quelques-unes à la fois.",
  inp("radarr_url","Adresse de Radarr","Ex. http://192.168.1.10:7878")+inp("radarr_cle","Clé API","Radarr → Settings → General → API Key")+btnTest("radarr")
  +sel("profil_films","Profil de qualité des films")+sel("films_dossier","Dossier des films")+sel("films_dossier_animation","Dossier des films d'animation")
  +inp("films_objectif","Objectif (nombre de films)","Les propositions visent ce nombre de films dans la bibliothèque","number")
  +`<div class="champ"><span>Bibliothèques comptées pour l'objectif</span><div id="bibs">${lignesBibs()}</div><small>Aucune cochée = toutes les bibliothèques de films</small></div>`
  +`<details class="champ"><summary><b>File d'attente des téléchargements</b></summary>`
  +inp("films_max_actifs","Téléchargements de films en même temps (maximum)","","number")+inp("films_max_passage","Recherches lancées par quart d'heure (maximum)","","number")
  +inp("films_chemin_disque","Dossier dont surveiller l'espace libre (facultatif)","Chemin DANS le conteneur, par ex. /telechargements (à monter dans Docker)")
  +inp("films_min_libre_go","Espace libre minimum (Go)","","number")
  +inp("films_chemin_nas","Dossier qui doit répondre (facultatif)","Chemin DANS le conteneur, par ex. un dossier du NAS : en pause s'il ne répond pas")+`</details>`
  +`<small class="reg-note">Tes listes personnelles (franchises suivies, rubriques à thème, films exclus…) : fichier films/listes.json dans le dossier de données, créé au premier calcul.</small>`);
 const SV={firstSeason:"La première saison",all:"Toutes les saisons",pilot:"Seulement le premier épisode",future:"Seulement les nouveaux épisodes"};
 h+=bloc("Séries <em>facultatif</em>","Fait apparaître l'onglet Séries : des séries proches de celles que tu regardes, ajoutées à Sonarr en un geste.",
  inp("tmdb_cle","Clé TMDB","Gratuite : crée un compte sur themoviedb.org → Paramètres → API. La « clé d'API » ou le « jeton d'accès en lecture » conviennent.")
  +`<div class="reg-test"><button class="btn ghost" type="button" onclick="tester('tmdb',this)">Tester la clé</button><span id="res_tmdb"></span></div>`
  +inp("sonarr_url","Adresse de Sonarr","Ex. http://192.168.1.10:8989")+inp("sonarr_cle","Clé API","Sonarr → Settings → General → API Key")+btnTest("sonarr")
  +sel("profil_series","Profil de qualité des séries")+sel("series_dossier","Dossier des séries")
  +`<label class="champ"><span>À télécharger pour une nouvelle série</span><select data-k="series_surveiller">${Object.entries(SV).map(([k,t])=>`<option value="${k}"${(v.series_surveiller||"firstSeason")===k?" selected":""}>${t}</option>`).join("")}</select><small>« La première saison » permet d'essayer sans remplir le disque.</small></label>`
  +inp("series_nombre","Nombre de propositions","","number"));
 const EV=String(v.notif_evenements||"").split(","),evt=(k,t)=>`<label class="ix"><span>${t}</span><input type="checkbox" data-ev="${k}"${EV.includes(k)?" checked":""}></label>`;
 h+=bloc("Notifications <em>facultatif</em>","Reçois un message quand quelque chose arrive.",
  inp("notif_ntfy","ntfy : adresse du sujet","Ex. https://ntfy.sh/mon-sujet-secret (ou ton propre serveur ntfy)")+inp("notif_ntfy_jeton","ntfy : jeton d'accès","Seulement si ton serveur ntfy est protégé")
  +inp("notif_discord","Discord : adresse du webhook","Salon → Modifier → Intégrations → Webhooks")
  +inp("notif_telegram_jeton","Telegram : jeton du bot","Donné par @BotFather")+inp("notif_telegram_chat","Telegram : identifiant de la conversation","Ex. 123456789")
  +`<div class="champ"><span>Me prévenir quand</span>${evt("album","un album demandé est disponible")}${evt("introuvable","un album est introuvable")}${evt("film","un film proposé est arrivé")}${evt("serie","une série demandée a ses premiers épisodes")}</div>`
  +`<div class="reg-test"><button class="btn ghost" type="button" onclick="testerNotif(this)">Envoyer un test</button><span id="res_notif"></span></div><small>Le test utilise les réglages enregistrés : appuie d'abord sur « Enregistrer ».</small>`);
 h+=bloc("Accès","Protège Découverte si elle est visible ailleurs que chez toi.",
  inp("mot_de_passe","Mot de passe","Au moins 8 caractères. Laisse vide pour ne rien changer"+(v.acces_protege?" · <a href='#' onclick='deconnexion();return false'>Se déconnecter</a>":""))
  +inp("auth_entete","Connexion par un proxy (facultatif)","Nom de l'en-tête envoyé par Authelia, Authentik… (ex. Remote-User). À n'utiliser que si Découverte n'est joignable QUE par ce proxy.")
  +`<div class="champ"><span>Clé API pour tes scripts</span><div class="reg-test"><button class="btn ghost" type="button" onclick="nouvelleCle(this)">${RG.definis.cle_api?"Remplacer la clé":"Créer une clé"}</button><span id="cleApi"></span></div><small>À envoyer dans l'en-tête X-Api-Key. Elle n'est affichée qu'une fois.</small></div>`
  +(RG.definis.mot_de_passe?`<label class="champ"><span><input type="checkbox" id="sansMdp"> Supprimer le mot de passe</span></label>`:""));
 h+=bloc("Avancé","",`<label class="champ"><span>Langue · Language</span><select data-k="langue"><option value="fr"${(v.langue||LANGUE)==="fr"?" selected":""}>Français</option><option value="en"${(v.langue||LANGUE)==="en"?" selected":""}>English</option></select></label>`+`<label class="champ"><span>Écoutes prises en compte</span><select data-k="periode">${Object.entries(P).map(([k,t])=>`<option value="${k}"${v.periode===k?" selected":""}>${t}</option>`).join("")}</select></label>`
  +inp("affiches","Albums affichés chaque jour","","number")+inp("reserve","Albums gardés en réserve","","number")+inp("heure_recalcul_utc","Heure du calcul de nuit (UTC)","De 0 à 23","number"));
 h+=`<div class="reg-fin"><button class="btn prim" onclick="enregistrer(this)">Enregistrer</button><span id="msgR"></span></div>
  <p class="reg-note">Les clés restent sur ton serveur : la page ne les réaffiche jamais. Si Découverte est visible hors de chez toi, mets un mot de passe (bloc « Accès ») ou passe par un VPN. Version ${esc(RG.version)}.</p>`;
 document.getElementById("zR").innerHTML=h}
function valeursForm(){const v={};document.querySelectorAll("#zR [data-k]").forEach(e=>{if(e.type==="radio"){if(e.checked)v[e.dataset.k]=e.value}else v[e.dataset.k]=e.value.trim()});
 const ex=[],pr=[];document.querySelectorAll("#zR [data-ix]").forEach(e=>{if(e.value==="x")ex.push(e.dataset.ix);if(e.value==="p")pr.push(e.dataset.ix)});
 v.indexeurs_exclus=ex.join(",");v.indexeurs_preferes=pr.join(",");
 if(document.querySelector("#zR [data-ev]"))v.notif_evenements=[...document.querySelectorAll("#zR [data-ev]")].filter(e=>e.checked).map(e=>e.dataset.ev).join(",");
 if(document.querySelector("#zR [data-bib]"))v.films_bibliotheques=[...document.querySelectorAll("#zR [data-bib]")].filter(e=>e.checked).map(e=>e.dataset.bib).join(",");
 return v}
async function testerNotif(b){const r=document.getElementById("res_notif");b.disabled=true;r.className="";r.textContent="Envoi…";
 try{const j=await (await fetch("api/notifications/tester",{method:"POST"})).json();r.className=j.ok?"rg-ok":"rg-ko";r.textContent=j.message}
 catch(e){r.className="rg-ko";r.textContent="✕ Envoi impossible"}b.disabled=false}
async function nouvelleCle(b){if(RG.definis.cle_api&&!confirm("Remplacer la clé ? L'ancienne ne marchera plus."))return;
 const j=await (await fetch("api/reglages/cle-api",{method:"POST"})).json();RG.definis.cle_api=true;b.textContent="Remplacer la clé";
 const e=document.getElementById("cleApi");e.className="rg-ok";e.textContent=j.cle;e.style.userSelect="all";e.style.wordBreak="break-all"}
async function deconnexion(){await fetch("deconnexion",{method:"POST"});location.reload()}
async function tester(s,b){const v=valeursForm(),r=document.getElementById("res_"+s);b.disabled=true;r.className="";r.textContent="Test en cours…";
 try{const j=await (await fetch("api/reglages/tester",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({service:s,url:v[s+"_url"],cle:v[CLE_DE[s]]})})).json();
  r.className=j.ok?"rg-ok":"rg-ko";r.textContent=(j.ok?"✓ ":"✕ ")+j.message;
  if(j.ok){OPT[s]=j;
   if(s==="lidarr")["profil_qualite","profil_meta","profil_meta_tout","racine"].forEach(remplir);
   if(s==="radarr")["profil_films","films_dossier","films_dossier_animation"].forEach(remplir);if(s==="sonarr")["profil_series","series_dossier"].forEach(remplir);if(s==="jellyfin")remplir("jellyfin_utilisateur");
   if((s==="plex"||s==="jellyfin")&&document.getElementById("bibs"))document.getElementById("bibs").innerHTML=lignesBibs();
   if(s==="prowlarr")document.getElementById("ixs").innerHTML=lignesIx()}}
 catch(e){r.className="rg-ko";r.textContent="✕ Connexion impossible"}b.disabled=false}
async function enregistrer(b){b.disabled=true;const m=()=>document.getElementById("msgR");
 try{const j=await (await fetch("api/reglages",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({valeurs:valeursForm(),effacer:(document.getElementById("sansMdp")||{}).checked?["mot_de_passe"]:[]})})).json();
  if(!j.ok){m().className="rg-ko";m().textContent="✕ "+j.message;b.disabled=false;return}
  const avant=RG.complet;RG=j;majOnglets();rendreReglages();
  m().className=j.complet?"rg-ok":"rg-ko";
  m().textContent=j.complet?(avant?"✓ Réglages enregistrés":"✓ C'est prêt ! Le premier calcul des suggestions démarre (quelques minutes)."):"Enregistré. Il manque encore : "+j.manque.join(", ");
  if((j.valeurs.langue||"fr")!==LANGUE){setTimeout(()=>location.reload(),900)}
  if(j.complet&&!avant)charger();toast("Réglages enregistrés");if(j.valeurs.acces_protege&&!RG_PROTEGE)setTimeout(()=>location.reload(),1200);RG_PROTEGE=j.valeurs.acces_protege}
 catch(e){m().className="rg-ko";m().textContent="✕ Enregistrement impossible";b.disabled=false}}
initReglages();
</script></body></html>"""


class Gestion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, corps, type_="application/json; charset=utf-8", entetes=()):
        b = corps.encode() if isinstance(corps, str) else corps
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(b)))
        if not any(k == "Cache-Control" for k, _ in entetes):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in entetes:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    PUBLIC = ("/sante", "/connexion", "/manifest.webmanifest", "/sw.js", "/icone-180.png", "/icone-192.png", "/icone-512.png")

    def cookie(self, nom):
        for morceau in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = morceau.strip().partition("=")
            if k == nom:
                return v
        return ""

    def autorise(self):
        """Accès libre si aucune protection n'est réglée ; sinon session valide, en-tête du proxy de confiance ou clé API."""
        if not acces_protege():
            return True
        if REG.get("auth_entete") and self.headers.get(REG["auth_entete"]):
            return True
        cle = self.headers.get("X-Api-Key") or ""
        if cle and REG.get("cle_api") and hmac.compare_digest(cle, REG["cle_api"]):
            return True
        return bool(REG.get("mot_de_passe")) and session_valide(self.cookie("decouverte_session"))

    def refuser(self, p):
        if p.startswith("/api/"):
            return self.envoyer(401, '{"erreur": "connexion requise"}')
        if not REG.get("mot_de_passe"):              # protection par proxy seulement, en-tête absent
            return self.envoyer(401, "Connexion requise : passe par ton proxy d'authentification.", "text/plain; charset=utf-8")
        return self.envoyer(200, PAGE_CONNEXION.replace("__ERREUR__", ""), "text/html; charset=utf-8")

    def adresse(self):
        """Adresse du visiteur. X-Forwarded-For n'est cru que s'il vient d'un proxy du réseau local, et on n'en garde que
        la DERNIÈRE adresse : celle qu'a ajoutée ce proxy (les précédentes peuvent être inventées par le visiteur)."""
        ip = self.client_address[0]
        fwd = self.headers.get("X-Forwarded-For")
        if fwd and re.match(r"(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|::1$|fd|fc)", ip):
            return fwd.split(",")[-1].strip() or ip
        return ip

    def meme_origine(self):
        """Protection contre les requêtes envoyées par un AUTRE site ouvert dans le navigateur (CSRF) : un navigateur
        indique toujours l'origine d'une requête POST ; les scripts (curl, Python) n'en envoient pas."""
        if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return False
        origine = self.headers.get("Origin")
        if not origine:
            return True
        hotes = {self.headers.get("Host", ""), *(h.strip() for h in (self.headers.get("X-Forwarded-Host") or "").split(","))} - {""}
        return urllib.parse.urlparse(origine).netloc in hotes

    def connexion(self):
        ip = self.adresse()
        n = int(self.headers.get("Content-Length") or 0)
        mdp = (urllib.parse.parse_qs(self.rfile.read(min(n, 4096)).decode(errors="replace")).get("mdp") or [""])[0]
        trop = PAGE_CONNEXION.replace("__ERREUR__", "Trop d'essais : réessaie dans quelques minutes")
        with _verrou_connexion:
            for k in (ip, "*"):
                _essais[k] = [t for t in _essais[k] if time.time() - t < 600]
            if len(_essais[ip]) >= ESSAIS_MAX or len(_essais["*"]) >= ESSAIS_MAX_TOTAL:
                return self.envoyer(429, trop, "text/html; charset=utf-8")
            if not mdp_correct(mdp):
                _essais[ip].append(time.time())
                _essais["*"].append(time.time())
                time.sleep(1)                       # dans le verrou : les essais suivants attendent aussi
                log("connexion refusée depuis", ip)
                return self.envoyer(401, PAGE_CONNEXION.replace("__ERREUR__", "Mot de passe incorrect"), "text/html; charset=utf-8")
            _essais.pop(ip, None)
        sur = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        self.send_response(303)
        self.send_header("Location", "./")
        self.send_header("Set-Cookie", f"decouverte_session={jeton_session()}; Max-Age={SESSION_J * 86400}; Path=/; HttpOnly; SameSite=Lax{sur}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p not in self.PUBLIC and not self.autorise():
            return self.refuser(p)
        if p == "/connexion":
            return self.envoyer(303, "", entetes=(("Location", "./"),))
        if p == "/manifest.webmanifest":
            return self.envoyer(200, MANIFESTE, "application/manifest+json; charset=utf-8")
        if p == "/sw.js":
            return self.envoyer(200, SERVICE_WORKER, "text/javascript; charset=utf-8")
        if p in ("/icone-180.png", "/icone-192.png", "/icone-512.png"):
            return self.envoyer(200, icone_png(int(p[7:10])), "image/png", entetes=(("Cache-Control", "public, max-age=604800"),))
        if p in ("/", "/index.html"):
            return self.envoyer(200, PAGE.replace("__I18N__", page_langue()), "text/html; charset=utf-8")
        if p == "/api/reco":
            cartes, demandes = cartes_avec_statut()
            return self.envoyer(200, json.dumps({"etat": etat, "cartes": cartes, "demandes": demandes, "periode": PERIODE}, ensure_ascii=False))
        if p == "/api/en-cours":                         # lu par le script de nuit des courses
            with verrou_db, db() as c:
                rows = [dict(r) for r in c.execute("SELECT lidarr_artiste_id, lidarr_album_id, artiste, album, statut FROM demandes "
                                                   "WHERE statut IN ('en préparation', 'demandé', 'en téléchargement')")]
            return self.envoyer(200, json.dumps(rows, ensure_ascii=False))
        if p == "/api/demandes":                         # toutes les demandes, tous statuts (script des courses)
            with verrou_db, db() as c:
                rows = [dict(r) for r in c.execute("SELECT mbid, artiste, album, statut FROM demandes")]
            return self.envoyer(200, json.dumps(rows, ensure_ascii=False))
        if p == "/api/souhaits/artistes":
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q") or [""])[0].strip()
            if len(q) < 2:
                return self.envoyer(400, "recherche trop courte", "text/plain; charset=utf-8")
            return self.envoyer(200, json.dumps(chercher_artistes(q[:80]), ensure_ascii=False))
        if p == "/api/reglages":
            return self.envoyer(200, json.dumps(etat_reglages(), ensure_ascii=False))
        if p == "/api/series":
            if not series_actives():
                return self.envoyer(404, "Onglet Séries non configuré", "text/plain; charset=utf-8")
            if not os.path.exists(SERIES_FICHIER):
                if series.etat["en_cours"]:
                    return self.envoyer(503, "Premier calcul des propositions en cours (quelques minutes)…", "text/plain; charset=utf-8")
                return self.envoyer(404, "Aucune proposition pour l'instant" + (f" (erreur : {series.etat['erreur']})" if series.etat["erreur"] else "")
                                    + ". Utilise « Recharger ».", "text/plain; charset=utf-8")
            try:
                return self.envoyer(200, json.dumps(series_propositions(), ensure_ascii=False))
            except Exception as e:
                log("séries : lecture", e)
                return self.envoyer(502, "Sonarr ne répond pas, réessaie dans une minute", "text/plain; charset=utf-8")
        if p == "/api/films":
            if not films_actifs():
                return self.envoyer(404, "Onglet Films non configuré (Radarr, dans les réglages)", "text/plain; charset=utf-8")
            if not os.path.exists(FILMS_FICHIER):
                if films.etat["en_cours"]:
                    return self.envoyer(503, "Premier calcul des propositions en cours (cela peut prendre une heure la première fois) : "
                                        + (films.etat["progression"] or "démarrage"), "text/plain; charset=utf-8")
                return self.envoyer(404, "Aucune proposition pour l'instant" + (f" (erreur : {films.etat['erreur']})" if films.etat["erreur"] else "")
                                    + ". Utilise « Recharger » ou attends le prochain calcul.", "text/plain; charset=utf-8")
            try:
                return self.envoyer(200, json.dumps(films_propositions(), ensure_ascii=False))
            except Exception as e:
                log("films : lecture", e)
                return self.envoyer(502, "Radarr ne répond pas, réessaie dans une minute", "text/plain; charset=utf-8")
        if p == "/api/souhaits/morceaux":
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q") or [""])[0].strip()
            if len(q) < 2:
                return self.envoyer(400, "recherche trop courte", "text/plain; charset=utf-8")
            try:
                return self.envoyer(200, json.dumps(chercher_morceaux(q[:80]), ensure_ascii=False))
            except Exception as e:
                log("souhaits : recherche de morceaux", q, e)
                return self.envoyer(502, "MusicBrainz ne répond pas, réessaie dans une minute", "text/plain; charset=utf-8")
        if p == "/api/souhaits/albums":
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q") or [""])[0].strip()
            if len(q) < 2:
                return self.envoyer(400, "recherche trop courte", "text/plain; charset=utf-8")
            try:
                return self.envoyer(200, json.dumps(chercher_albums(q[:80]), ensure_ascii=False))
            except Exception as e:
                log("souhaits : recherche d'albums", q, e)
                return self.envoyer(502, "MusicBrainz ne répond pas, réessayez", "text/plain; charset=utf-8")
        if p == "/api/souhaits/discographie":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            m = (qs.get("mbid") or [""])[0]
            if not MBID.fullmatch(m):
                return self.envoyer(400, "identifiant invalide", "text/plain; charset=utf-8")
            try:
                return self.envoyer(200, json.dumps(discographie(m, (qs.get("tout") or ["0"])[0] == "1"), ensure_ascii=False))
            except Exception as e:
                log("souhaits : discographie", m, e)
                return self.envoyer(502, "MusicBrainz ne répond pas, réessayez", "text/plain; charset=utf-8")
        if p == "/api/souhaits/liste":
            return self.envoyer(200, json.dumps(ma_liste(), ensure_ascii=False))
        if p == "/sante":
            return self.envoyer(200, '{"ok": true}')
        self.envoyer(404, '{"erreur": "introuvable"}')

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if not self.meme_origine():
            log("requête refusée : envoyée par un autre site", self.headers.get("Origin") or self.headers.get("Sec-Fetch-Site"))
            return self.envoyer(403, "requête refusée : elle vient d'un autre site", "text/plain; charset=utf-8")
        if p == "/connexion":
            return self.connexion()
        if not self.autorise():
            return self.refuser(p)
        if p == "/deconnexion":
            return self.envoyer(200, '{"ok": true}', entetes=(("Set-Cookie", "decouverte_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax"),))
        n = int(self.headers.get("Content-Length") or 0)
        try:
            corps = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.envoyer(400, "requête invalide", "text/plain; charset=utf-8")
        if p == "/api/rafraichir":
            threading.Thread(target=calculer, daemon=True).start()
            return self.envoyer(200, '{"ok": true}')
        if p == "/api/reglages":
            avant = manquants()
            err = enregistrer_reglages(corps.get("valeurs") or {}, corps.get("effacer") or [])
            if err:
                return self.envoyer(400, json.dumps({"ok": False, "message": err}, ensure_ascii=False))
            log("réglages enregistrés")
            if avant and not manquants() and not etat["en_cours"]:      # vient d'être complété : premier calcul
                threading.Thread(target=calculer, daemon=True).start()
            return self.envoyer(200, json.dumps({"ok": True, **etat_reglages()}, ensure_ascii=False))
        if p == "/api/reglages/cle-api":           # génère une nouvelle clé API (affichée une seule fois)
            cle = secrets.token_urlsafe(24)
            with verrou_db, db() as c:
                c.execute("INSERT OR REPLACE INTO reglages VALUES ('cle_api', ?)", (cle,))
            appliquer_reglages()
            return self.envoyer(200, json.dumps({"ok": True, "cle": cle}))
        if p == "/api/notifications/tester":
            if not canaux_notif():
                return self.envoyer(200, json.dumps({"ok": False, "message": "Aucun canal enregistré"}, ensure_ascii=False))
            r = _envoyer_notif("Découverte", T("Notification de test ✓", "Test notification ✓"))
            return self.envoyer(200, json.dumps({"ok": all(v == "ok" for v in r.values()),
                                                  "message": " · ".join(f"{k} : {'✓' if v == 'ok' else '✕ ' + v}" for k, v in r.items())}, ensure_ascii=False))
        if p == "/api/reglages/tester":
            r = tester_service(str(corps.get("service", "")), corps.get("url"), str(corps.get("cle") or "").strip())
            return self.envoyer(200, json.dumps(r, ensure_ascii=False))
        if p.startswith("/api/series/"):
            if not series_actives():
                return self.envoyer(400, json.dumps({"ok": False, "message": "Onglet Séries non configuré"}, ensure_ascii=False))
            if p == "/api/series/recharger":
                en_fond(series.recalculer, os.path.exists(SERIES_FICHIER))
                return self.envoyer(200, json.dumps({"ok": True, "message": "Recalcul demandé : nouvelles propositions dans quelques minutes"}, ensure_ascii=False))
            try:
                t = int(corps.get("tmdb", 0))
            except (TypeError, ValueError):
                t = 0
            if p == "/api/series/refuser":
                series.ecarter(t)
                return self.envoyer(200, json.dumps({"ok": True, "message": "D'accord, on ne la proposera plus"}, ensure_ascii=False))
            if p == "/api/series/demander":
                try:
                    code, msg = demander_serie(t)
                except Exception as e:
                    log("séries : demande", e)
                    code, msg = 502, "Sonarr n'a pas accepté la demande, réessaie dans une minute"
                return self.envoyer(code, json.dumps({"ok": code == 200, "message": msg}, ensure_ascii=False))
        if p == "/api/films/recharger":
            if not films_actifs():
                return self.envoyer(400, json.dumps({"ok": False, "message": "Onglet Films non configuré"}, ensure_ascii=False))
            en_fond(films.recalculer, os.path.exists(FILMS_FICHIER))
            log("films : rechargement demandé")
            return self.envoyer(200, json.dumps({"ok": True, "message": "Recalcul demandé : nouvelles propositions dans quelques minutes"}, ensure_ascii=False))
        if p == "/api/films/tout":
            cat = corps.get("categorie")
            try:
                n = demander_films(str(cat) if cat else None)
            except Exception as e:
                log("films : tout demander", e)
                return self.envoyer(502, json.dumps({"ok": False, "message": "Radarr ne répond pas, réessaie dans une minute"}, ensure_ascii=False))
            return self.envoyer(200, json.dumps({"ok": True, "n": n, "message": f"{n} film(s) mis en file d'attente"}, ensure_ascii=False))
        if p == "/api/films/demander":
            try:
                code, msg = demander_film(int(corps.get("tmdb", 0)))
            except Exception as e:
                log("films : demande", e)
                code, msg = 502, "Radarr n'a pas accepté la demande, réessaie dans une minute"
            return self.envoyer(code, json.dumps({"ok": code == 200, "message": msg}, ensure_ascii=False))
        if p == "/api/souhaits/demander":
            am, m = str(corps.get("artiste_mbid", "")), str(corps.get("mbid", ""))
            if not (MBID.fullmatch(am) and MBID.fullmatch(m)):
                return self.envoyer(400, "identifiant invalide", "text/plain; charset=utf-8")
            disco = discographie(am, True)             # l'album doit vraiment appartenir à cet artiste (cache)
            alb = next((a for a in disco["albums"] if a["mbid"] == m), None)
            if not alb:
                return self.envoyer(404, "album inconnu pour cet artiste", "text/plain; charset=utf-8")
            if alb["statut"] == "possede":
                return self.envoyer(409, "vous avez déjà cet album", "text/plain; charset=utf-8")
            if alb["statut"] in EN_COURS + ("disponible",):
                return self.envoyer(409, "déjà demandé", "text/plain; charset=utf-8")
            carte = {"mbid": m, "artiste": disco["artiste"], "titre": alb["titre"], "artiste_mbid": am, "origine": "souhaits",
                     "annee": alb["annee"], "type": alb["type"]}
            if not alb["studio"]:
                carte["profil_meta"] = PROFIL_META_TOUT
            demander(carte)
            return self.envoyer(200, '{"ok": true}')
        if p == "/api/souhaits/retirer":
            m = str(corps.get("mbid", ""))
            if not MBID.fullmatch(m):
                return self.envoyer(400, "identifiant invalide", "text/plain; charset=utf-8")
            code, msg = retirer(m, bool(corps.get("arreter")))
            return self.envoyer(code, msg, "text/plain; charset=utf-8")
        mbid = str(corps.get("mbid", ""))
        if not re.fullmatch(r"[0-9a-f-]{36}", mbid):
            return self.envoyer(400, "identifiant invalide", "text/plain; charset=utf-8")
        cartes, demandes = cartes_avec_statut()
        carte = next((x for x in cartes + demandes if x["mbid"] == mbid), None)
        if not carte:
            return self.envoyer(404, "album inconnu", "text/plain; charset=utf-8")
        if p == "/api/refuser":
            with verrou_db, db() as c:
                c.execute("INSERT OR REPLACE INTO refus VALUES (?, ?, ?, ?)", (mbid, carte["artiste"], carte["titre"], time.time()))
            return self.envoyer(200, '{"ok": true}')
        if p == "/api/demander":
            if carte.get("statut") in ("en préparation", "demandé", "en téléchargement", "disponible"):
                return self.envoyer(409, "déjà demandé", "text/plain; charset=utf-8")
            if not carte.get("artiste_mbid"):
                return self.envoyer(400, "artiste MusicBrainz inconnu", "text/plain; charset=utf-8")
            demander(carte)
            return self.envoyer(200, '{"ok": true}')
        self.envoyer(404, "introuvable", "text/plain; charset=utf-8")


def main():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    init_db()
    migrer_db()
    if "--reinitialiser-acces" in sys.argv:           # secours : mot de passe oublié ou proxy mal réglé
        with verrou_db, db() as c:
            c.execute("DELETE FROM reglages WHERE cle IN ('mot_de_passe', 'auth_entete')")
        print("Accès réinitialisé : plus de mot de passe ni d'en-tête de proxy. Redémarre le conteneur.")
        return
    appliquer_reglages()
    if manquants():
        log("à régler dans la page « Réglages » : " + ", ".join(manquants()))
        if "--calculer" in sys.argv or "--selection" in sys.argv:
            sys.exit("réglages incomplets")
    if "--calculer" in sys.argv or "--selection" in sys.argv:
        if "--selection" in sys.argv:
            sel = selection_du_jour()
            print(f"sélection du jour : {len(sel)} albums")
            for x in sel[:15]:
                print(f"  {x['score']:5.2f} | {x['artiste'][:25]:<25} | {x['titre'][:40]}")
            return          # test : calcul seul, sans serveur ni demande
        calculer()
        with verrou_db, db() as c:
            r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        cartes = json.loads(r["json"]) if r else []
        print(f"{len(cartes)} albums recommandés | erreur : {etat['erreur'] or 'aucune'}")
        for x in cartes[:30]:
            print(f"  {x['score']:5.2f} | {x['artiste'][:25]:<25} | {x['titre'][:40]:<40} | {x['annee'] or '----'} | parce que : {', '.join(x['parce_que'][:3])}")
        return
    with verrou_db, db() as c:
        r = c.execute("SELECT ts FROM reco WHERE id = 1").fetchone()
    vide = r is None
    if r:
        etat["calcul"] = time.strftime("%d/%m à %H:%M", time.localtime(r["ts"]))
    if os.environ.get("SANS_TACHES"):          # test : serveur seul, ni calcul ni suivi (aucune action dans Lidarr)
        log("mode test : tâches de fond désactivées")
    else:
        if vide and not manquants():
            threading.Thread(target=calculer, daemon=True).start()
        else:                                   # notes MusicBrainz des albums déjà proposés (cache 30 j)
            with verrou_db, db() as c:
                r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
            threading.Thread(target=rechauffer_notes, args=(json.loads(r["json"]) if r else [],), daemon=True).start()
        threading.Thread(target=boucle, daemon=True).start()
    log(f"Découverte {VERSION} sur le port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Gestion).serve_forever()


try:                                    # scripts annexes qui importent ce module : mêmes réglages que l'application
    if os.path.exists(DB):
        appliquer_reglages()
except Exception:
    pass

if __name__ == "__main__":
    main()
