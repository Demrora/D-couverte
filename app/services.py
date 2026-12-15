"""Appels aux services de musique : Deezer (popularité), MusicBrainz (catalogue), Lidarr."""
import time
import urllib.error, urllib.parse, urllib.request
from typing import Any

import config as C
from base import cache_get, cache_set, cle, dernier_mb, http_json, verrou_mb


def deezer(chemin: str, ttl: float = 7 * 86400) -> Any:
    url = C.DEEZER_API + chemin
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


def deezer_id(nom: str) -> int | None:
    r = deezer("search/artist?limit=5&q=" + urllib.parse.quote(nom), ttl=30 * 86400)
    for a in r.get("data", []):
        if cle(a.get("name")) == cle(nom):
            return a["id"]
    return None


FANS = {}                     # (id Deezer de l'artiste, cle(titre)) -> fans Deezer de l'album (popularité, affichée dans la fiche)


def deezer_albums(id_: int) -> list[str]:
    """Albums studio d'un artiste, du plus populaire (fans Deezer) au moins populaire."""
    al = [a for a in deezer(f"artist/{id_}/albums?limit=100").get("data", []) if a.get("record_type") == "album"]
    for a in al:
        FANS[(id_, cle(a["title"]))] = a.get("fans")
    return [a["title"] for a in sorted(al, key=lambda a: -(a.get("fans") or 0))][:8]


def mb_url(chemin: str) -> str:
    return C.MUSICBRAINZ_API + chemin + ("&" if "?" in chemin else "?") + "fmt=json"


def mb(chemin: str, ttl: float = 30 * 86400) -> dict:
    url = mb_url(chemin)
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


def lidarr(chemin: str, methode: str = "GET", donnees: Any = None) -> Any:
    return http_json(f"{C.LIDARR}/api/v1/{chemin}", {"X-Api-Key": C.LIDARR_KEY}, methode, donnees, timeout=300)
