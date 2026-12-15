"""Page « Réglages » : liste des réglages, lecture, enregistrement, test de connexion aux services."""
import os, re
import urllib.error, urllib.parse, urllib.request
from collections.abc import Iterable

import films, series      # modules voisins (même dossier)
import config as C
from config import DATA, FILMS_FICHIER, REG, SERIES_FICHIER, VERSION
from base import db, http_json, verrou_db
from acces import acces_protege, empreinte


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
    "tmdb_cle": ("TMDB_API_KEY", "", True),                        # clé gratuite themoviedb.org (onglets Films et Séries)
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


def _entier(v, defaut=0):
    v = str(v or "").strip()
    return int(v) if v.isdigit() else defaut


def _liste(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def lire_reglages() -> dict:
    with verrou_db, db() as c:
        en_base = {r["cle"]: r["valeur"] for r in c.execute("SELECT cle, valeur FROM reglages")}
    return {k: en_base[k] if k in en_base else os.environ.get(env, defaut) for k, (env, defaut, _) in REGLAGES.items()}


def appliquer_reglages(v: dict | None = None) -> None:
    v = v or lire_reglages()
    REG.clear(); REG.update(v)
    url = lambda k: str(v[k] or "").strip().rstrip("/")
    C.SERVEUR = "jellyfin" if v["serveur"] == "jellyfin" else "plex"
    C.PLEX_URL, C.PLEX_TOKEN = url("plex_url"), v["plex_token"]
    C.JELLYFIN_URL, C.JELLYFIN_KEY, C.JELLYFIN_USER = url("jellyfin_url"), v["jellyfin_cle"], str(v["jellyfin_utilisateur"] or "").strip()
    C.MB_CONTACT = str(v["mb_contact"] or "").strip()
    C.UA = f"Decouverte/{VERSION} ( {C.MB_CONTACT} )"
    C.LIDARR, C.LIDARR_KEY = url("lidarr_url"), v["lidarr_cle"]
    C.PROWLARR, C.PROWLARR_KEY = url("prowlarr_url"), v["prowlarr_cle"]
    C.RADARR, C.RADARR_KEY = url("radarr_url"), v["radarr_cle"]
    C.RACINE = str(v["racine"] or "").strip()
    C.PROFIL_QUALITE, C.PROFIL_META = _entier(v["profil_qualite"]), _entier(v["profil_meta"])
    C.PROFIL_META_TOUT = _entier(v["profil_meta_tout"]) or C.PROFIL_META        # facultatif : EP, live, compilations…
    C.PROFIL_FILMS = _entier(v["profil_films"])
    C.QUALITE = "toutes" if v["qualite"] == "toutes" else "sans_perte"
    C.PERIODE = v["periode"] if v["periode"] in PERIODES else "3month"
    C.JOURS_ECOUTES = PERIODES[C.PERIODE]
    C.RESERVE, C.AFFICHES = _entier(v["reserve"], 180) or 180, _entier(v["affiches"], 60) or 60
    C.HEURE_RECALCUL_UTC = min(_entier(v["heure_recalcul_utc"], 2), 23)
    C.INDEXEURS_EXCLUS, C.INDEXEURS_PREFERES = _liste(v["indexeurs_exclus"]), _liste(v["indexeurs_preferes"])
    C.FILMS_OBJECTIF, C.FILMS_BIBS = _entier(v["films_objectif"], 1000) or 1000, _liste(v["films_bibliotheques"])
    C.FILMS_DOSSIER, C.FILMS_DOSSIER_ANIM = str(v["films_dossier"] or "").strip(), str(v["films_dossier_animation"] or "").strip()
    C.SONARR, C.SONARR_KEY = url("sonarr_url"), v["sonarr_cle"]
    C.PROFIL_SERIES, C.SERIES_DOSSIER = _entier(v["profil_series"]), str(v["series_dossier"] or "").strip()
    series.CFG.clear()
    series.CFG.update(data=DATA, fichier=SERIES_FICHIER, ua=C.UA, serveur=C.SERVEUR, plex_url=C.PLEX_URL, plex_token=C.PLEX_TOKEN,
                      jellyfin_url=C.JELLYFIN_URL, jellyfin_cle=C.JELLYFIN_KEY, jellyfin_utilisateur=C.JELLYFIN_USER,
                      sonarr_url=C.SONARR, sonarr_cle=C.SONARR_KEY, tmdb_cle=str(v["tmdb_cle"] or "").strip(),
                      nombre=min(_entier(v["series_nombre"], 40) or 40, 200), langue="en-US" if v["langue"] == "en" else "fr-FR")
    films.CFG.clear()
    films.CFG.update(data=DATA, fichier=FILMS_FICHIER, ua=C.UA, langue="en" if v["langue"] == "en" else "fr", tmdb_cle=str(v["tmdb_cle"] or "").strip(), serveur=C.SERVEUR, plex_url=C.PLEX_URL, plex_token=C.PLEX_TOKEN,
                     jellyfin_url=C.JELLYFIN_URL, jellyfin_cle=C.JELLYFIN_KEY, jellyfin_utilisateur=C.JELLYFIN_USER,
                     radarr_url=C.RADARR, radarr_cle=C.RADARR_KEY, objectif=C.FILMS_OBJECTIF, bibliotheques=C.FILMS_BIBS,
                     max_actifs=_entier(v["films_max_actifs"], 6), max_par_passage=_entier(v["films_max_passage"], 4),
                     min_libre_go=_entier(v["films_min_libre_go"], 25), chemin_disque=str(v["films_chemin_disque"] or "").strip(),
                     chemin_nas=str(v["films_chemin_nas"] or "").strip())


def serveur_regle() -> bool:
    return bool(C.JELLYFIN_URL and C.JELLYFIN_KEY) if C.SERVEUR == "jellyfin" else bool(C.PLEX_URL and C.PLEX_TOKEN)


def manquants() -> list[str]:
    """Ce qu'il faut encore régler avant de pouvoir calculer et demander des albums."""
    m = []
    if C.SERVEUR == "jellyfin":
        if not (C.JELLYFIN_URL and C.JELLYFIN_KEY):
            m.append("Jellyfin")
    elif not (C.PLEX_URL and C.PLEX_TOKEN):
        m.append("Plex")
    if not C.MB_CONTACT:
        m.append("contact MusicBrainz")
    if not (C.LIDARR and C.LIDARR_KEY):
        m.append("Lidarr")
    elif not (C.PROFIL_QUALITE and C.PROFIL_META and C.RACINE):
        m.append("profils et dossier Lidarr")
    return m


def series_actives() -> bool:
    return serveur_regle() and bool(C.SONARR and C.SONARR_KEY and C.PROFIL_SERIES and C.SERIES_DOSSIER and REG.get("tmdb_cle"))


def films_actifs() -> bool:
    return serveur_regle() and bool(REG.get("tmdb_cle")) and bool(C.RADARR and C.RADARR_KEY and C.PROFIL_FILMS and C.FILMS_DOSSIER)


def nom_serveur() -> str:
    return "Jellyfin" if C.SERVEUR == "jellyfin" else "Plex"


def etat_reglages() -> dict:
    valeurs = {k: ("" if REGLAGES[k][2] else REG.get(k, "")) for k in REGLAGES}
    valeurs["acces_protege"] = acces_protege()
    definis = {k: bool(REG.get(k)) for k in REGLAGES if REGLAGES[k][2]}
    m = manquants()
    return {"valeurs": valeurs, "definis": definis, "manque": m, "complet": not m, "films": films_actifs(), "series": series_actives(), "version": VERSION}


def enregistrer_reglages(nouveaux: dict, effacer: Iterable[str] = ()) -> str | None:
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


def tester_service(service: str, url: str | None, cle: str) -> dict:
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
