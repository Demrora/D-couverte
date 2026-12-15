"""Liens avec Radarr (films) et Sonarr (séries) : propositions affichées, demandes, file d'attente des films."""
import json, os, time
from typing import Any

import films, series      # modules voisins (même dossier)
from fichiers import lire_json
import config as C
from config import DATA, FILMS_FICHIER, REG, SERIES_FICHIER
from base import cache_get, cache_set, db, http_json, log, verrou_db
from reglages import _liste
from notifications import T, canaux_notif, deja_notifie, notifier


# ------------------------------------------------------------------ séries (Sonarr)
def series_propositions() -> dict:
    doc = lire_json(SERIES_FICHIER)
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


def demander_serie(tmdb_id: int) -> tuple[int, str]:
    doc = lire_json(SERIES_FICHIER)
    x = next((s for s in doc["series"] if s["tmdb"] == tmdb_id), None)
    if not x:
        return 404, "série absente des propositions"
    if any(m["tvdbId"] == x["tvdb"] for m in series.sonarr("series") or []):
        return 409, "déjà dans Sonarr"
    m = (series.sonarr(f"series/lookup?term=tvdb:{x['tvdb']}") or [None])[0]
    if not m:
        return 404, "Sonarr ne trouve pas cette série"
    surv = REG.get("series_surveiller") if REG.get("series_surveiller") in ("firstSeason", "all", "pilot", "future") else "firstSeason"
    m.update({"qualityProfileId": C.PROFIL_SERIES, "rootFolderPath": C.SERIES_DOSSIER, "monitored": True, "seasonFolder": True,
              "addOptions": {"monitor": surv, "searchForMissingEpisodes": True}})
    try:                                        # Sonarr v3 demande aussi un profil de langue (supprimé dans la v4)
        lp = series.sonarr("languageprofile")
        if lp:
            m["languageProfileId"] = lp[0]["id"]
    except (OSError, ValueError, KeyError, IndexError):  # Sonarr v4 : plus de profils de langue
        pass
    series.sonarr("series", "POST", m)
    cache_set(f"serie-demandee:{x['tvdb']}", x["titre"])
    log("séries : ajoutée à Sonarr", x["titre"], f"({x.get('annee')})", surv)
    return 200, "ajoutée à Sonarr"


def notifier_series_arrivees() -> None:
    if "serie" not in _liste(REG.get("notif_evenements")) or not canaux_notif():
        return
    with verrou_db, db() as c:
        dem = {int(r["cle"].split(":")[1]): json.loads(r["valeur"]) for r in c.execute("SELECT cle, valeur FROM cache WHERE cle LIKE 'serie-demandee:%'")}
    if not dem:
        return
    for m in series.sonarr("series") or []:
        if m["tvdbId"] in dem and (m.get("statistics") or {}).get("episodeFileCount") and not deja_notifie(f"serie:{m['tvdbId']}"):
            notifier("serie", T("📺 Série arrivée", "📺 Show arrived"), dem[m["tvdbId"]] + T(" : les premiers épisodes sont là", ": the first episodes are here"))


def notifier_films_arrives() -> None:
    """Films proposés par Découverte et arrivés dans Radarr depuis le dernier passage. Au premier passage, rien n'est
    envoyé : les films déjà présents sont seulement notés."""
    if not os.path.exists(FILMS_FICHIER) or "film" not in _liste(REG.get("notif_evenements")) or not canaux_notif():
        return
    premier = cache_get("notif:films-init", 10 ** 9) is None
    props = {f["tmdb"]: f for f in lire_json(FILMS_FICHIER)["films"]}
    for m in radarr("movie") or []:
        f = props.get(m["tmdbId"])
        if f and m.get("hasFile") and not deja_notifie(f"film:{m['tmdbId']}") and not premier:
            notifier("film", T("🎬 Film arrivé", "🎬 Movie arrived"), f"{f.get('titre_fr') or f['titre']} ({f.get('annee') or ''})")
    cache_set("notif:films-init", 1)


def radarr(chemin: str, methode: str = "GET", donnees: Any = None) -> Any:
    return http_json(f"{C.RADARR}/api/v3/{chemin}", {"X-Api-Key": C.RADARR_KEY}, methode, donnees, timeout=120)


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


def films_propositions() -> dict:
    doc = lire_json(FILMS_FICHIER)
    radarr_films, en_file = etat_radarr()
    tag = etiquette_attente()
    attente = sorted((m for m in radarr_films.values() if tag in (m.get("tags") or []) and not m.get("hasFile")), key=lambda m: m.get("added", ""))
    rang = {m["tmdbId"]: i + 1 for i, m in enumerate(attente)}
    doc["en_attente"] = len(attente)
    # facultatif : films rangés ailleurs par un script de l'utilisateur (tmdb -> libellé)
    en_serie = lire_json(os.path.join(DATA, "films-en-serie.json"), {})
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


def demander_film(tmdb: int, rafraichir: bool = True) -> tuple[int, str]:
    doc = lire_json(FILMS_FICHIER)
    f = next((x for x in doc["films"] if x["tmdb"] == tmdb), None)
    if not f:
        return 404, "film absent des propositions"
    radarr_films, _ = etat_radarr(force=rafraichir)
    if tmdb in radarr_films:
        return 409, "déjà demandé"
    m = radarr(f"movie/lookup/tmdb?tmdbId={tmdb}")
    dossier = C.FILMS_DOSSIER_ANIM if C.FILMS_DOSSIER_ANIM and "Animation" in (f.get("genres") or []) else C.FILMS_DOSSIER
    f["dossier"] = dossier or f.get("dossier")
    m.update({"qualityProfileId": C.PROFIL_FILMS, "rootFolderPath": f["dossier"], "monitored": True, "tags": [etiquette_attente()],
              "minimumAvailability": "released", "addOptions": {"searchForMovie": False, "monitor": "movieOnly"}})
    radarr("movie", "POST", m)                 # pas de recherche ici : le distributeur (films.distribuer) la lance à son tour
    if rafraichir:
        etat_radarr(force=True)
    log("films : mis en file d'attente", f["titre"], f"({f['annee']})", "->", f["dossier"])
    return 200, "en file d'attente"


def demander_films(categorie: str | None = None) -> int:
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
