"""Recherche de secours chez les indexeurs (Prowlarr) : quelles versions sont gardées, et ce qui est proposé à Lidarr."""
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import outils  # noqa: F401  (ajoute app/ aux chemins d'import)
import base
import config as C
import musique
import secours

MO = 1024 * 1024


def version(titre, indexeur="Indexeur A", sources=5, taille=300 * MO, guid=None):
    return {"title": titre, "indexer": indexeur, "seeders": sources, "size": taille, "guid": guid or titre,
            "downloadUrl": "http://exemple/" + urllib.parse.quote(titre), "publishDate": "2026-01-01T00:00:00Z"}


# Ce que le faux Prowlarr répond, pour « Aurore Bleue Horizon » comme pour « Horizon » seul
VERSIONS = [
    version("Aurore Bleue - Horizon (2024) [FLAC 24bit]", guid="bonne"),
    version("Aurore.Bleue.Horizon.2024.FLAC-NOTAG", indexeur="Indexeur Préféré", sources=2, guid="preferee"),
    version("Aurore Bleue - Horizon (2024) [MP3 320]", guid="mp3"),
    version("Aurore Bleue - Horizon (2021) [FLAC]", sources=0, guid="morte"),
    version("Aurore Bleue - Horizon (2022) [FLAC]", taille=10 * MO, guid="petite"),
    version("Aurore Bleue - Horizon 2 (2025) [FLAC]", guid="autre-tome"),
    version("Aurore Bleue - Horizon Live a Paris [FLAC]", guid="live"),
    version("Bruit Blanc - Horizon [FLAC]", guid="autre-artiste"),
    version("Aurore Bleue - Horizon (2023) [FLAC]", indexeur="Indexeur Exclu", guid="exclu"),
]


class FauxProwlarr(BaseHTTPRequestHandler):
    requetes = []
    reponse = VERSIONS

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        FauxProwlarr.requetes.append((u.path, urllib.parse.parse_qs(u.query).get("query", [""])[0], self.headers.get("X-Api-Key")))
        corps = json.dumps(FauxProwlarr.reponse).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *a):
        pass


class TestTome(unittest.TestCase):
    def test_autre_tome(self):
        self.assertTrue(secours.suite_suspecte("JVLIVS", "JVLIVS III"))
        self.assertTrue(secours.suite_suspecte("Horizon Vol. 2", "Horizon Vol. 3 [FLAC]"))
        self.assertTrue(secours.suite_suspecte("Horizon Part II", "Horizon Part 1"))

    def test_meme_album(self):
        self.assertFalse(secours.suite_suspecte("JVLIVS II", "JVLIVS II (Deluxe)"))
        self.assertFalse(secours.suite_suspecte("Horizon", "Horizon 24 bit 96 khz"))     # mentions techniques, pas un tome
        self.assertFalse(secours.suite_suspecte("Horizon", "Horizon (2024)"))

    def test_noms(self):
        self.assertEqual(secours.simplifier("Angèle – Nonante‐cinq"), "Angele - Nonante-cinq")
        self.assertEqual(secours.nom_pour_lidarr(version("Aurore.Bleue.Horizon.2024.FLAC.24bit-NOTAG"), "Aurore Bleue", "Horizon"),
                         "Aurore Bleue - Horizon (2024) [FLAC 24bit]")


class AvecProwlarr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxProwlarr)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.serveur.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def setUp(self):
        FauxProwlarr.requetes, FauxProwlarr.reponse = [], VERSIONS
        self.reglages = (C.QUALITE, C.INDEXEURS_EXCLUS, C.INDEXEURS_PREFERES)
        C.QUALITE, C.INDEXEURS_EXCLUS, C.INDEXEURS_PREFERES = "sans_perte", ["Indexeur Exclu"], ["Indexeur Préféré"]
        self.journal = []

    def tearDown(self):
        C.QUALITE, C.INDEXEURS_EXCLUS, C.INDEXEURS_PREFERES = self.reglages

    def versions(self, **k):
        return [r["guid"] for r in secours.versions_lossless("Aurore Bleue", "Horizon", self.url, "cle-prowlarr", self.journal.append, **k)]


class TestVersions(AvecProwlarr):
    def test_tri_des_versions(self):
        # gardées : les deux FLAC propres ; l'indexeur préféré passe d'abord, même avec moins de sources
        self.assertEqual(self.versions(), ["preferee", "bonne"])
        self.assertEqual(FauxProwlarr.requetes, [("/api/v1/search", "Aurore Bleue Horizon", "cle-prowlarr")])   # « Horizon » seul : trop court

    def test_qualite_normale(self):
        C.QUALITE = "normale"
        gardees = self.versions()
        self.assertIn("mp3", gardees)
        for refusee in ("morte", "petite", "autre-tome", "live", "autre-artiste", "exclu"):
            self.assertNotIn(refusee, gardees)

    def test_prowlarr_absent(self):
        self.assertEqual(secours.versions_lossless("Aurore Bleue", "Horizon", "http://127.0.0.1:9", "x", self.journal.append), [])
        self.assertTrue(any("recherche Prowlarr impossible" in j for j in self.journal))


class FauxLidarr:
    def __init__(self, refuser=(), liste_noire=(), liste_noire_illisible=False):
        self.refuser, self.liste_noire, self.illisible, self.propositions = set(refuser), list(liste_noire), liste_noire_illisible, []

    def get(self, chemin):
        if self.illisible:
            raise OSError("liste noire illisible")
        return {"records": [{"sourceTitle": t} for t in self.liste_noire]}

    def post(self, chemin, corps):
        self.propositions.append((chemin, corps))
        if corps["guid"] in self.refuser:
            return [{"rejected": True, "rejections": ["déjà dans la liste noire"]}]
        return [{"rejected": False}]


class TestSecours(AvecProwlarr):
    def secours(self, lidarr):
        return secours.recherche_secours("Aurore Bleue", "Horizon", self.url, "cle", lidarr.post, self.journal.append, lidarr.get)

    def test_proposition_acceptee(self):
        lidarr = FauxLidarr()
        self.assertEqual(self.secours(lidarr), "Aurore.Bleue.Horizon.2024.FLAC-NOTAG")
        self.assertEqual(len(lidarr.propositions), 1)
        chemin, corps = lidarr.propositions[0]
        self.assertEqual(chemin, "release/push")
        self.assertEqual(corps["title"], "Aurore Bleue - Horizon (2024) [FLAC]")            # nom lisible par Lidarr
        self.assertEqual(corps["guid"], "preferee")

    def test_refus_puis_version_suivante(self):
        lidarr = FauxLidarr(refuser={"preferee"})
        self.assertEqual(self.secours(lidarr), "Aurore Bleue - Horizon (2024) [FLAC 24bit]")
        self.assertEqual([c["guid"] for _, c in lidarr.propositions], ["preferee", "bonne"])

    def test_liste_noire(self):
        lidarr = FauxLidarr(liste_noire=["Aurore Bleue - Horizon (2024) [FLAC]"])    # même nom que la version présentée
        self.assertEqual(self.secours(lidarr), "Aurore Bleue - Horizon (2024) [FLAC 24bit]")
        self.assertEqual([c["guid"] for _, c in lidarr.propositions], ["bonne"])

    def test_tout_sur_liste_noire(self):
        lidarr = FauxLidarr(liste_noire=["Aurore Bleue - Horizon (2024) [FLAC]", "Aurore Bleue - Horizon (2024) [FLAC 24bit]"])
        self.assertIsNone(self.secours(lidarr))
        self.assertEqual(lidarr.propositions, [])

    def test_liste_noire_illisible(self):
        lidarr = FauxLidarr(liste_noire_illisible=True)
        self.assertIsNone(self.secours(lidarr))                                          # par prudence : rien n'est proposé
        self.assertEqual(lidarr.propositions, [])

    def test_rien_trouve(self):
        FauxProwlarr.reponse = []
        lidarr = FauxLidarr()
        self.assertIsNone(self.secours(lidarr))
        self.assertEqual(lidarr.propositions, [])
        self.assertTrue(any("aucune version lossless" in j for j in self.journal))


class TestDispoFlac(AvecProwlarr):
    """Pastille « FLAC » des cartes : une recherche, puis le cache."""
    def setUp(self):
        super().setUp()
        self.dossier = tempfile.TemporaryDirectory()
        self.anciens = (base.DB, base.ECHELLE_PAUSES, C.PROWLARR, C.PROWLARR_KEY)
        base.DB, base.ECHELLE_PAUSES = os.path.join(self.dossier.name, "t.db"), 0
        C.PROWLARR, C.PROWLARR_KEY = self.url, "cle"
        base.init_db()
        base.migrer_db()

    def tearDown(self):
        base.DB, base.ECHELLE_PAUSES, C.PROWLARR, C.PROWLARR_KEY = self.anciens
        self.dossier.cleanup()
        super().tearDown()

    def test_trouve_puis_cache(self):
        self.assertTrue(musique.dispo_flac("Aurore Bleue", "Horizon"))
        self.assertTrue(musique.dispo_flac("Aurore Bleue", "Horizon"))
        self.assertEqual(len(FauxProwlarr.requetes), 1)                                  # la 2e réponse vient du cache

    def test_introuvable(self):
        FauxProwlarr.reponse = []
        self.assertFalse(musique.dispo_flac("Aurore Bleue", "Horizon"))

    def test_sans_reglage(self):
        C.QUALITE = "normale"
        self.assertTrue(musique.dispo_flac("Aurore Bleue", "Horizon"))
        self.assertEqual(FauxProwlarr.requetes, [])                                      # pas de recherche si la qualité n'est pas « sans perte »


if __name__ == "__main__":
    unittest.main()
