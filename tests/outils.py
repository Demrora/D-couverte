"""Outils communs aux tests : lancer Découverte dans un dossier temporaire et lui parler en HTTP."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(RACINE, "app")
sys.path.insert(0, APP)                 # pour importer films, series, langues… directement
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Reponse:
    def __init__(self, code, corps, entetes):
        self.code, self.corps, self.entetes = code, corps, entetes

    def json(self):
        return json.loads(self.corps)

    @property
    def texte(self):
        return self.corps.decode("utf-8", "replace")


class App:
    """Découverte lancée dans un processus à part, avec ses propres réglages (variables d'environnement)."""

    def __init__(self, **env):
        self.dossier = tempfile.mkdtemp(prefix="decouverte-test-")
        self.port = port_libre()
        self.base = f"http://127.0.0.1:{self.port}"
        e = {k: v for k, v in os.environ.items() if not k.startswith(("PLEX", "JELLYFIN", "LIDARR", "RADARR", "SONARR", "TMDB", "NOTIF"))}
        e.update(DB=os.path.join(self.dossier, "t.db"), PORT=str(self.port), SANS_TACHES="1", PYTHONUNBUFFERED="1",
                 MUSICBRAINZ_API="http://127.0.0.1:9/", DEEZER_API="http://127.0.0.1:9/")    # jamais Internet
        e.update({k: str(v) for k, v in env.items()})
        self.journal = open(os.path.join(self.dossier, "journal.txt"), "w")
        self.proc = subprocess.Popen([sys.executable, os.path.join(APP, "app.py")], env=e, stdout=self.journal, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                if self.get("/sante").code == 200:
                    return
            except OSError:
                pass
            time.sleep(0.1)
        self.arreter()
        raise RuntimeError("Découverte ne démarre pas :\n" + open(self.journal.name).read())

    def requete(self, methode, chemin, donnees=None, entetes=None, brut=None):
        h = dict(entetes or {})
        corps = brut
        if donnees is not None:
            corps = json.dumps(donnees).encode()
            h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + chemin, data=corps, method=methode, headers=h)
        ouvreur = urllib.request.build_opener(PasDeRedirection)
        try:
            r = ouvreur.open(req, timeout=30)
            return Reponse(r.status, r.read(), r.headers)
        except urllib.error.HTTPError as e:
            return Reponse(e.code, e.read(), e.headers)

    def get(self, chemin, **k):
        return self.requete("GET", chemin, **k)

    def post(self, chemin, donnees=None, **k):
        return self.requete("POST", chemin, donnees if donnees is not None else ({} if "brut" not in k else None), **k)

    def journal_texte(self):
        self.journal.flush()
        return open(self.journal.name, encoding="utf-8").read()

    def arreter(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.journal.close()


class PasDeRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
