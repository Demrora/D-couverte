"""Faux services pour les tests : Plex, Jellyfin, Lidarr, Prowlarr, Radarr, Sonarr, TMDB, notes IMDb, ntfy et Discord.

Un seul petit serveur HTTP local, lancé dans un fil d'exécution. Chaque service a son préfixe d'adresse, par ex.
http://127.0.0.1:PORT/radarr pour Radarr. Clé acceptée partout : CLE. Rien ne sort de la machine."""
import gzip
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import faux_musique as M

CLE = "cle-ok"
TMDB_CLE = "tmdb-ok"


def _film(t, titre, an, note, votes, genres=("Drama",), coll=None, recos=(), dirs=(), cast=(), duree=110):
    """Fiche de film au format TMDB (movie/{id} avec append_to_response)."""
    return {"id": t, "imdb_id": f"tt{t:07d}", "title": titre, "release_date": f"{an}-03-01", "runtime": duree,
            "genres": [{"name": g} for g in genres], "overview": "English overview", "poster_path": f"/p{t}.jpg",
            "vote_average": note, "vote_count": votes // 10,
            "belongs_to_collection": {"id": coll, "name": "Test Saga"} if coll else None,
            "credits": {"cast": [{"id": c, "name": f"Acteur{c}"} for c in cast] + [{"id": 999, "name": "Figurant"}] * 5,
                        "crew": [{"id": d, "name": f"Réal{d}", "job": "Director"} for d in dirs] + [{"id": 5, "name": "Y", "job": "Writer"}]},
            "recommendations": {"results": [{"id": r} for r in recos]},
            "release_dates": {"results": [{"iso_3166_1": "FR", "release_dates": [{"type": 4, "release_date": f"{an}-06-01T00:00:00.000Z"}]}]},
            "translations": {"translations": [{"iso_639_1": "fr", "data": {"title": titre + " (FR)", "overview": "Résumé FR"}},
                                              {"iso_639_1": "de", "data": {"title": "x", "overview": ""}}]}}


# note IMDb réelle (pour le fichier de notes) : (note, votes)
FILMS = {1: (_film(1, "Possédé Un", 2001, 7.5, 90000, coll=100, recos=(10, 11), dirs=(50,), cast=(70,)), (7.5, 90000)),
         2: (_film(2, "Possédé Deux", 2003, 7.2, 80000, coll=100, recos=(10,), dirs=(50,), cast=(70,)), (7.2, 80000)),
         3: (_film(3, "Saga Trois", 2005, 7.4, 60000, coll=100), (7.4, 60000)),
         10: (_film(10, "Recommandé", 2010, 7.8, 50000), (7.8, 50000)),
         11: (_film(11, "Animé", 2012, 8.0, 90000, genres=("Animation",)), (8.0, 90000)),
         12: (_film(12, "Du même réalisateur", 2015, 7.0, 30000, dirs=(50,)), (7.0, 30000)),
         20: (_film(20, "Grand Classique", 1972, 9.2, 2000000), (9.2, 2000000)),
         30: (_film(30, "Franchise Film", 2019, 7.3, 9000), None)}       # absent des notes IMDb : repli sur TMDB

SERIES = {i: {"id": i, "name": f"Série {i}", "original_name": f"Show {i}", "first_air_date": f"20{i % 20:02d}-01-01",
              "vote_average": 7 + i % 3 / 2, "vote_count": 500 + i, "poster_path": f"/s{i}.jpg", "overview": f"Résumé {i}"}
          for i in range(100, 140)}
RECO_SERIES = {1: list(range(100, 115)), 2: list(range(105, 125)), 3: list(range(120, 140))}


MB_ARTISTE = {"id": "a0000000-0000-4000-8000-000000000001", "name": "Aurore Bleue", "country": "FR",
              "life-span": {"begin": "2004"}, "disambiguation": "groupe de test"}
MB_ALBUMS = [
    {"id": "b0000000-0000-4000-8000-000000000001", "title": "Lumière froide", "primary-type": "Album", "secondary-types": [],
     "first-release-date": "2012-03-01", "count": 3},
    {"id": "b0000000-0000-4000-8000-000000000002", "title": "Nuits blanches", "primary-type": "Album", "secondary-types": [],
     "first-release-date": "2016-10-07", "count": 1},
    {"id": "b0000000-0000-4000-8000-000000000003", "title": "En concert", "primary-type": "Album", "secondary-types": ["Live"],
     "first-release-date": "2018-01-01", "count": 1},
]


class Etat:
    """État modifiable des faux services (remis à zéro par reinitialiser())."""
    def __init__(self):
        self.reinitialiser()

    def reinitialiser(self):
        self.radarr = {"movies": [{"id": 1, "tmdbId": 2, "hasFile": True, "tags": [], "title": "Possédé Deux"}], "tags": [], "cmds": []}
        self.sonarr = {"series": [{"id": 1, "tvdbId": 9001, "title": "Déjà là", "statistics": {"episodeFileCount": 3}}], "ajouts": []}
        self.notifs = []
        self.imdb_disponible = True
        M.LIDARR.reinitialiser()


ETAT = Etat()


def _notes_imdb_gz():
    lignes = ["tconst\taverageRating\tnumVotes"]
    for t, (_, n) in FILMS.items():
        if n:
            lignes.append(f"tt{t:07d}\t{n[0]}\t{n[1]}")
    lignes.append("tt9999999\t5.0\t12")                # moins de 100 votes : ignoré
    return gzip.compress(("\n".join(lignes) + "\n").encode())


class Gestion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def rep(self, d, code=200, type_="application/json"):
        b = d if isinstance(d, bytes) else json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def corps(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"null")

    def cle_ok(self):
        tok = self.headers.get("X-Api-Key") or self.headers.get("X-Plex-Token") or self.headers.get("X-Emby-Token")
        return tok == CLE

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        if p.startswith("/tmdb/3/"):
            return self.tmdb(p[8:], q)
        if p.startswith("/musicbrainz/ws/2/"):
            return self.musicbrainz(p[18:], q)
        if p.startswith("/deezer/"):
            return self.rep(M.deezer(p[8:], q))
        if p == "/imdb/title.ratings.tsv.gz":
            return self.rep(_notes_imdb_gz(), type_="application/gzip") if ETAT.imdb_disponible else self.rep({}, 503)
        if not self.cle_ok():
            return self.rep({}, 401)
        for prefixe, f in (("/plex", self.plex), ("/jellyfin", self.jellyfin), ("/lidarr", self.lidarr), ("/prowlarr", self.prowlarr),
                           ("/radarr", self.radarr), ("/sonarr", self.sonarr)):
            if p.startswith(prefixe + "/"):
                return f(p[len(prefixe):], q)
        self.rep({}, 404)

    def musicbrainz(self, p, q):
        """Catalogue minimal : un artiste (Aurore Bleue), ses albums, et un morceau."""
        requete = (q.get("query") or [""])[0].lower()
        if p == "artist":
            return self.rep({"artists": [MB_ARTISTE | {"score": 100}] if "aurore" in requete else []})
        if p.startswith("artist/"):
            return self.rep(MB_ARTISTE) if p[7:] == MB_ARTISTE["id"] else self.rep({}, 404)
        if p == "release-group" and "artist" in q:
            groupes = MB_ALBUMS if q["artist"][0] == MB_ARTISTE["id"] else []
            return self.rep({"release-groups": groupes, "release-group-count": len(groupes)})
        if p == "release-group" and M.musicbrainz_groupe((q.get("query") or [""])[0]) is not None:
            return self.rep(M.musicbrainz_groupe((q.get("query") or [""])[0]))
        if p.startswith("release-group/") and (q.get("inc") or [""])[0] == "ratings":
            return self.rep(M.musicbrainz_note(p[14:]))
        if p == "release-group":
            trouves = [g | {"score": 100, "artist-credit": [{"artist": MB_ARTISTE}]} for g in MB_ALBUMS
                       if any(m in requete for m in g["title"].lower().split()) or "aurore" in requete]
            return self.rep({"release-groups": trouves})
        if p == "recording":
            if "lumière" not in requete and "lumiere" not in requete:
                return self.rep({"recordings": []})
            return self.rep({"recordings": [{"id": "r1", "title": "Lumière", "score": 100, "artist-credit": [{"artist": MB_ARTISTE}],
                                             "releases": [{"id": "rel1", "release-group": MB_ALBUMS[0], "artist-credit": [{"artist": MB_ARTISTE}]}]}]})
        self.rep({}, 404)

    def tmdb(self, p, q):
        if q.get("api_key") != [TMDB_CLE] and self.headers.get("Authorization") != "Bearer " + "x" * 50:
            return self.rep({"status_message": "Invalid API key"}, 401)
        m = re.fullmatch(r"movie/(\d+)", p)
        if m:
            t = int(m[1])
            return self.rep(FILMS[t][0]) if t in FILMS else self.rep({}, 404)
        if p == "collection/100":
            return self.rep({"id": 100, "name": "Test Saga", "parts": [{"id": t} for t in (1, 2, 3)]})
        if p == "collection/100/translations":
            return self.rep({"translations": [{"iso_639_1": "fr", "data": {"title": "La Saga Test"}}]})
        if p == "search/movie":
            return self.rep({"results": [{"id": 30, "title": "Franchise Film", "release_date": "2019-03-01"}]})
        if p in ("movie/popular", "trending/movie/week"):
            return self.rep({"results": [{"id": 20}] if q.get("page") == ["1"] else []})
        if p in ("genre/tv/list", "genre/movie/list"):
            return self.rep({"genres": [{"id": 18, "name": "Drame"}]})
        m = re.fullmatch(r"tv/(\d+)/recommendations", p)
        if m:
            return self.rep({"results": [SERIES[i] for i in RECO_SERIES.get(int(m[1]), [])]})
        m = re.fullmatch(r"tv/(\d+)", p)
        if m and int(m[1]) in SERIES:
            i = int(m[1])
            return self.rep({**SERIES[i], "genres": [{"name": "Drame"}], "number_of_seasons": 1 + i % 4,
                             "status": "Returning Series" if i % 2 else "Ended",
                             "external_ids": {"tvdb_id": 9001 if i == 101 else (None if i == 102 else 8000 + i)}})
        self.rep({}, 404)

    def plex(self, p, q):
        if p == "/status/sessions/history/all":
            return self.rep(M.plex_historique())
        if p == "/library/sections":
            return self.rep({"MediaContainer": {"Directory": [{"type": "artist", "title": "Musique", "key": "1"},
                                                              {"type": "movie", "title": "Film", "key": "2"},
                                                              {"type": "movie", "title": "Animation", "key": "3"},
                                                              {"type": "show", "title": "Séries", "key": "7"}]}})
        if p == "/library/sections/2/all":
            return self.rep({"MediaContainer": {"totalSize": 1, "Metadata": [
                {"title": "Possédé Un", "year": 2001, "viewCount": 2, "Guid": [{"id": "imdb://tt0000001"}, {"id": "tmdb://1"}]}]}})
        if p == "/library/sections/3/all":
            return self.rep({"MediaContainer": {"totalSize": 1, "Metadata": [{"title": "Sans id", "year": 2001, "Guid": []}]}})
        if p == "/library/sections/7/all":
            return self.rep({"MediaContainer": {"totalSize": 3, "Metadata": [
                {"title": "Un", "viewedLeafCount": 30, "Guid": [{"id": "tmdb://1"}, {"id": "tvdb://5001"}]},
                {"title": "Deux", "viewedLeafCount": 2, "Guid": [{"id": "tmdb://2"}, {"id": "tvdb://5002"}]},
                {"title": "Trois", "viewedLeafCount": 0, "Guid": [{"id": "tmdb://3"}]}]}})
        self.rep({}, 404)

    def jellyfin(self, p, q):
        if p == "/System/Info":
            return self.rep({"ProductName": "Jellyfin Server", "Version": "10.10.3"})
        if p == "/Users":
            return self.rep([{"Name": "Alice", "Id": "u1", "Policy": {"IsAdministrator": True}}, {"Name": "Bob", "Id": "u2", "Policy": {}}])
        if p == "/Library/VirtualFolders":
            return self.rep([{"Name": "Films JF", "ItemId": "lib1", "CollectionType": "movies"},
                             {"Name": "Musique", "ItemId": "lib2", "CollectionType": "music"}])
        if p == "/Items":
            debut = int((q.get("StartIndex") or ["0"])[0])
            if q.get("IncludeItemTypes") == ["Movie"]:
                if q.get("Filters") == ["IsPlayed"]:
                    items = [{"Id": "m1", "UserData": {"PlayCount": 3}}] if q["userId"] == ["u2"] else []
                else:
                    items = [{"Id": "m1", "Name": "Possédé Un", "ProductionYear": 2001, "ProviderIds": {"Tmdb": "1"}}]
            elif q.get("IncludeItemTypes") == ["Series"]:
                items = [{"Id": "s1", "Name": "Un", "ProviderIds": {"Tmdb": "1", "Tvdb": "5001"}},
                         {"Id": "s2", "Name": "Deux", "ProviderIds": {"Tmdb": "2", "Tvdb": "5002"}}]
            elif q.get("IncludeItemTypes") == ["Episode"]:
                items = [{"Id": f"e{i}", "SeriesId": "s1"} for i in range(7)] if q.get("userId") == ["u1"] else []
            else:
                items = []
            limite = int((q.get("Limit") or ["100000"])[0])
            return self.rep({"Items": items[debut:debut + limite], "TotalRecordCount": len(items)})
        self.rep({}, 404)

    def lidarr(self, p, q):
        if p == "/api/v1/system/status":
            return self.rep({"version": "2.0"})
        if p == "/api/v1/qualityprofile":
            return self.rep([{"id": 6, "name": "Lossless"}])
        if p == "/api/v1/metadataprofile":
            return self.rep([{"id": 1, "name": "Studio"}])
        if p == "/api/v1/rootfolder":
            return self.rep([{"path": "/music"}])
        r = M.LIDARR.get(p[8:], q)
        return self.rep(r) if r is not None else self.rep({}, 404)

    def prowlarr(self, p, q):
        if p == "/api/v1/indexer":
            return self.rep([{"name": "Indexeur A", "enable": True}, {"name": "Indexeur B", "enable": True}])
        self.rep({}, 404)

    def radarr(self, p, q):
        R = ETAT.radarr
        if p == "/api/v3/system/status":
            return self.rep({"version": "5.0"})
        if p == "/api/v3/qualityprofile":
            return self.rep([{"id": 4, "name": "HD-1080p"}])
        if p == "/api/v3/rootfolder":
            return self.rep([{"path": "/movies"}, {"path": "/animation"}])
        if p == "/api/v3/movie":
            return self.rep(R["movies"])
        m = re.fullmatch(r"/api/v3/movie/(\d+)", p)
        if m:
            return self.rep(next(x for x in R["movies"] if x["id"] == int(m[1])))
        if p == "/api/v3/movie/lookup/tmdb":
            t = int(q["tmdbId"][0])
            return self.rep({"tmdbId": t, "title": FILMS[t][0]["title"]})
        if p == "/api/v3/tag":
            return self.rep(R["tags"])
        if p == "/api/v3/queue":
            return self.rep({"records": []})
        self.rep({}, 404)

    def sonarr(self, p, q):
        S = ETAT.sonarr
        if p == "/api/v3/system/status":
            return self.rep({"version": "4.0.0"})
        if p == "/api/v3/qualityprofile":
            return self.rep([{"id": 4, "name": "HD-1080p"}])
        if p == "/api/v3/rootfolder":
            return self.rep([{"path": "/tv"}])
        if p == "/api/v3/series":
            return self.rep(S["series"])
        if p == "/api/v3/queue":
            return self.rep({"records": []})
        if p == "/api/v3/languageprofile":
            return self.rep({}, 404)
        if p == "/api/v3/series/lookup":
            return self.rep([{"title": "Lookup", "tvdbId": int(q["term"][0].split(":")[1]), "images": []}])
        self.rep({}, 404)

    # ------------------------------------------------------------------ POST / PUT
    def do_POST(self):
        p = urlparse(self.path).path
        d = self.corps()
        if p in ("/ntfy/", "/discord/webhook"):
            ETAT.notifs.append({"service": p, "corps": d, "auth": self.headers.get("Authorization")})
            return self.rep({}, 204 if "discord" in p else 200)
        if not self.cle_ok():
            return self.rep({}, 401)
        if p.startswith("/lidarr/api/v1/"):
            r = M.LIDARR.post(p[15:], d)
            return self.rep(r) if r is not None else self.rep({}, 404)
        R, S = ETAT.radarr, ETAT.sonarr
        if p == "/radarr/api/v3/tag":
            t = {"id": 7, "label": d["label"]}
            R["tags"].append(t)
            return self.rep(t)
        if p == "/radarr/api/v3/movie":
            d.update(id=len(R["movies"]) + 10, hasFile=False, added=f"2026-12-14T10:00:0{len(R['movies'])}Z")
            R["movies"].append(d)
            return self.rep(d)
        if p == "/radarr/api/v3/command":
            R["cmds"].append(d)
            return self.rep({"id": 1})
        if p == "/sonarr/api/v3/series":
            S["ajouts"].append(d)
            S["series"].append({"id": len(S["series"]) + 1, "tvdbId": d["tvdbId"], "statistics": {"episodeFileCount": 0}})
            return self.rep(d, 201)
        self.rep({}, 404)

    def do_PUT(self):
        p = urlparse(self.path).path
        d = self.corps()
        if p.startswith("/lidarr/api/v1/") and self.cle_ok():
            r = M.LIDARR.put(p[15:], d)
            return self.rep(r) if r is not None else self.rep({}, 404)
        m = re.fullmatch(r"/radarr/api/v3/movie/(\d+)", p)
        if m and self.cle_ok():
            R = ETAT.radarr
            for i, x in enumerate(R["movies"]):
                if x["id"] == int(m[1]):
                    R["movies"][i] = d
            return self.rep(d)
        self.rep({}, 404)


def demarrer():
    """Lance les faux services sur un port libre ; renvoie (serveur, adresse de base)."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Gestion)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":                          # pour essayer à la main : python3 tests/faux_services.py
    s, base = demarrer()
    print("faux services sur", base)
    threading.Event().wait()

