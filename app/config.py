"""Constantes et réglages courants. Les réglages sont relus par reglages.appliquer_reglages() ;
les autres modules les lisent toujours sous la forme C.NOM (import config as C) pour voir la valeur à jour."""
import os


VERSION = "3.3"
# Réglages modifiables dans la page « Réglages » (⚙) : voir REGLAGES et appliquer_reglages() plus bas.
# Les valeurs ci-dessous ne sont que provisoires, avant la lecture de la base.
SERVEUR, PLEX_URL, PLEX_TOKEN, JELLYFIN_URL, JELLYFIN_KEY, JELLYFIN_USER, MB_CONTACT = "plex", "", "", "", "", "", ""
LIDARR = LIDARR_KEY = PROWLARR = PROWLARR_KEY = RADARR = RADARR_KEY = RACINE = ""
PROFIL_QUALITE = PROFIL_META = PROFIL_META_TOUT = PROFIL_FILMS = 0
QUALITE, PERIODE, JOURS_ECOUTES, RESERVE, AFFICHES, HEURE_RECALCUL_UTC = "sans_perte", "3month", 90, 180, 60, 2
INDEXEURS_EXCLUS, INDEXEURS_PREFERES = [], []
FILMS_OBJECTIF, FILMS_BIBS, FILMS_DOSSIER, FILMS_DOSSIER_ANIM = 1000, [], "", ""
SONARR = SONARR_KEY = SERIES_DOSSIER = ""
PROFIL_SERIES = 0
# Réglages d'installation (chemins vus DANS le conteneur) : variables d'environnement seulement
MUSIQUE = os.environ.get("MUSIQUE_LOCALE", "/musique")          # bibliothèque musicale montée en lecture seule (facultatif)
DB = os.environ.get("DB", "/data/decouverte.db")
DATA = os.path.dirname(DB) or "."
FILMS_FICHIER = os.path.join(DATA, "films-propositions.json")     # calculé par films.py
SERIES_FICHIER = os.path.join(DATA, "series-propositions.json")   # calculé par series.py
NOTES_FICHIER = os.path.join(DATA, "notes-albums.json")           # calculé par notes_albums.py
# Albums à ne jamais proposer (fichier CSV facultatif, voir app/exemples/albums-exclus.exemple.csv).
# COURSES et /courses/suivi-courses.csv : ancien nom et ancien chemin, encore reconnus pour les installations existantes.
ALBUMS_EXCLUS = (os.environ.get("ALBUMS_EXCLUS") or os.environ.get("COURSES")
                 or ("/courses/suivi-courses.csv" if os.path.exists("/courses/suivi-courses.csv") else "/data/albums-exclus.csv"))
# Services publics (adresses réglables pour les tests ou un miroir)
MUSICBRAINZ_API = os.environ.get("MUSICBRAINZ_API", "https://musicbrainz.org/ws/2/")
DEEZER_API = os.environ.get("DEEZER_API", "https://api.deezer.com/")
PORT = int(os.environ.get("PORT", "8689"))
NB_TOP, NB_SIMILAIRES, ALBUMS_PAR_ARTISTE = 40, 15, 3
ROTATION_J, PAUSE_J = 7, 21                                         # affiché 7 j sans réaction -> pause 21 j
UA = f"Decouverte/{VERSION}"


REG = {}
