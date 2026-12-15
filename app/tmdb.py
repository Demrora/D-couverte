"""Découverte — accès à l'API officielle de TMDB (themoviedb.org), commun aux onglets Films et Séries.

Clé gratuite : compte sur themoviedb.org → Paramètres → API. La « clé d'API » (courte) et le « jeton d'accès en
lecture » (long) conviennent tous les deux."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("TMDB_API", "https://api.themoviedb.org/3/")   # modifiable pour les tests
IMAGES = "https://image.tmdb.org/t/p/"


def appel(chemin: str, cle: str, ua: str = "Decouverte", **params) -> dict:
    """Un appel GET à TMDB ; lève urllib.error.HTTPError si TMDB refuse (clé fausse, fiche inconnue…)."""
    h = {"User-Agent": ua, "Accept": "application/json"}
    if len(cle) > 40:
        h["Authorization"] = f"Bearer {cle}"
    else:
        params["api_key"] = cle
    req = urllib.request.Request(f"{API}{chemin}?{urllib.parse.urlencode(params)}", headers=h)
    return json.loads(urllib.request.urlopen(req, timeout=30).read() or b"null")


def appel_patient(chemin: str, cle: str, ua: str = "Decouverte", **params):
    """Comme appel(), avec quelques nouveaux essais si TMDB est indisponible ou limite le débit.
    Renvoie {} pour une fiche inconnue (404), None si TMDB ne répond pas."""
    for essai in range(4):
        try:
            return appel(chemin, cle, ua, **params)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if e.code in (401, 403):
                raise
            time.sleep(5 * (essai + 1))     # 429 (trop de requêtes) ou erreur passagère
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(5 * (essai + 1))
    return None
