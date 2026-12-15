"""Faux monde musical pour les tests : historique d'écoute Plex, Deezer, MusicBrainz et un Lidarr qui garde son état.

Les artistes écoutés sont « Aurore Bleue » et « Bruit Blanc ». Deezer leur trouve deux artistes similaires,
« Ciel Gris » et « Dune Rouge ». « Dune Rouge » est déjà dans Lidarr, avec l'album « Désert » complet."""
import datetime
import re
import threading

RECENT = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()


def _mbid(n):
    return f"c0000000-0000-4000-8000-{n:012d}"


# artiste -> identifiant Deezer, identifiant MusicBrainz, albums (titre, type Deezer, fans, date, type MusicBrainz, secondaires)
CATALOGUE = {
    "Aurore Bleue": (1, _mbid(1), [("Aube nouvelle", "album", 400, RECENT, "Album", [])]),
    "Bruit Blanc": (2, _mbid(2), [("Ancien bruit", "album", 50, "2010-01-01", "Album", [])]),
    "Ciel Gris": (3, _mbid(3), [("Premier ciel", "album", 900, "2015-05-01", "Album", []),
                                ("Second ciel", "album", 500, "2018-05-01", "Album", []),
                                ("Ciel en direct", "album", 800, "2019-05-01", "Album", ["Live"]),
                                ("Petit ciel", "single", 950, "2020-05-01", "Single", [])]),
    "Dune Rouge": (4, _mbid(4), [("Désert", "album", 700, "2012-01-01", "Album", []),
                                 ("Dunes", "album", 300, "2016-01-01", "Album", [])]),
}
SIMILAIRES = {1: ["Ciel Gris", "Bruit Blanc", "Dune Rouge"], 2: ["Ciel Gris"]}
ECOUTES = {"Aurore Bleue": 12, "Bruit Blanc": 5}


def groupes():
    """Albums MusicBrainz (release-groups) du catalogue, numérotés à la suite."""
    n, res = 100, []
    for nom, (_, art_mbid, albums) in CATALOGUE.items():
        for titre, _, _, date, prim, sec in albums:
            n += 1
            res.append({"id": _mbid(n), "title": titre, "primary-type": prim, "secondary-types": sec, "first-release-date": date,
                        "artist-credit": [{"name": nom, "joinphrase": "", "artist": {"id": art_mbid, "name": nom}}],
                        "_artiste": nom})
    return res


GROUPES = groupes()


def groupe(titre):
    return next(g for g in GROUPES if g["title"] == titre)


# ------------------------------------------------------------------ Plex, Deezer, MusicBrainz (lecture seule)
def plex_historique():
    tracks = [{"type": "track", "grandparentTitle": nom} for nom, n in ECOUTES.items() for _ in range(n)]
    tracks.append({"type": "movie", "grandparentTitle": "Pas une musique"})
    return {"MediaContainer": {"Metadata": tracks}}


def deezer(p, q):
    if p == "search/artist":
        nom = (q.get("q") or [""])[0]
        return {"data": [{"id": CATALOGUE[nom][0], "name": nom}] if nom in CATALOGUE else []}
    m = re.fullmatch(r"artist/(\d+)/(related|albums)", p)
    if not m:
        return {"data": []}
    ident = int(m[1])
    if m[2] == "related":
        return {"data": [{"id": CATALOGUE[n][0], "name": n} for n in SIMILAIRES.get(ident, [])]}
    nom = next(n for n, v in CATALOGUE.items() if v[0] == ident)
    return {"data": [{"title": t, "record_type": rt, "fans": fans, "release_date": date} for t, rt, fans, date, _, _ in CATALOGUE[nom][2]]}


def musicbrainz_groupe(requete):
    """Recherche exacte « releasegroup:"titre" AND artist:"nom" » (celle du calcul des suggestions)."""
    m = re.search(r'releasegroup:"([^"]*)" AND artist:"([^"]*)"', requete)
    if not m:
        return None
    return {"release-groups": [{k: v for k, v in g.items() if k != "_artiste"} for g in GROUPES
                               if g["title"] == m[1] and g["_artiste"] == m[2]]}


def musicbrainz_note(mbid):
    return {"id": mbid, "rating": {"value": 4.5, "votes-count": 4}}


# ------------------------------------------------------------------ Lidarr (avec état)
class Lidarr:
    def __init__(self):
        self.verrou = threading.Lock()
        self.reinitialiser()

    def reinitialiser(self):
        self.artistes, self.albums, self.commandes = {}, {}, []
        self.file, self.historique = [], []
        self.prochain = 1
        self.ajouter_artiste("Dune Rouge", surveille=False)
        desert = next(a for a in self.albums.values() if a["title"] == "Désert")
        desert["statistics"] = {"trackFileCount": 9, "trackCount": 9}

    def _id(self):
        self.prochain += 1
        return self.prochain

    def ajouter_artiste(self, nom, surveille=False):
        art = {"id": self._id(), "artistName": nom, "foreignArtistId": CATALOGUE[nom][1], "monitored": surveille,
               "monitorNewItems": "none", "metadataProfileId": 1, "qualityProfileId": 6}
        self.artistes[art["id"]] = art
        for g in GROUPES:
            if g["_artiste"] == nom and g["primary-type"] == "Album" and not g["secondary-types"]:
                alb = {"id": self._id(), "artistId": art["id"], "title": g["title"], "foreignAlbumId": g["id"], "monitored": False,
                       "statistics": {"trackFileCount": 0, "trackCount": 10}}
                self.albums[alb["id"]] = alb
        return art

    def surveilles(self):
        return sorted(a["title"] for a in self.albums.values() if a["monitored"])

    def recherches(self):
        return [c for c in self.commandes if c["name"] == "AlbumSearch"]

    def get(self, p, q):
        with self.verrou:
            if p == "artist":
                return list(self.artistes.values())
            if p == "artist/lookup":
                terme = (q.get("term") or [""])[0].removeprefix("lidarr:")
                return [{"artistName": n, "foreignArtistId": v[1]} for n, v in CATALOGUE.items() if v[1] == terme]
            if m := re.fullmatch(r"artist/(\d+)", p):
                return self.artistes.get(int(m[1]))
            if p == "album":
                aid = int((q.get("artistId") or ["0"])[0])
                return [a for a in self.albums.values() if a["artistId"] == aid]
            if m := re.fullmatch(r"album/(\d+)", p):
                return self.albums.get(int(m[1]))
            if p == "command":
                return []                              # aucune commande en cours : Lidarr a fini
            if m := re.fullmatch(r"command/(\d+)", p):
                return {"id": int(m[1]), "status": "completed"}
            if p == "queue":
                return {"records": list(self.file)}
            if p == "history":
                return {"records": list(self.historique)}
        return None

    def post(self, p, d):
        with self.verrou:
            if p == "artist":
                nom = next(n for n, v in CATALOGUE.items() if v[1] == d["foreignArtistId"])
                art = self.ajouter_artiste(nom, surveille=d.get("monitored", False))
                art.update({k: d[k] for k in ("monitorNewItems", "metadataProfileId", "qualityProfileId") if k in d})
                art["ajout"] = d
                return art
            if p == "command":
                c = {"id": self._id(), **d}
                self.commandes.append(c)
                return c
        return None

    def put(self, p, d):
        with self.verrou:
            if p == "album/monitor":
                for i in d["albumIds"]:
                    self.albums[i]["monitored"] = d["monitored"]
                return d
            if m := re.fullmatch(r"artist/(\d+)", p):
                self.artistes[int(m[1])].update({k: d[k] for k in ("monitored", "monitorNewItems", "metadataProfileId")})
                return self.artistes[int(m[1])]
        return None


LIDARR = Lidarr()
