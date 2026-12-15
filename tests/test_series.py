"""Onglet Séries : propositions TMDB d'après les séries possédées, ajout à Sonarr, « Recharger », notification."""
import os
import shutil
import tempfile
import unittest

import outils
import faux_services as F
import series
import tmdb
from fichiers import lire_json


class TestCalcul(unittest.TestCase):
    """Le module series seul (sans le serveur web)."""

    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()
        tmdb.API = cls.base + "/tmdb/3/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        F.ETAT.reinitialiser()
        self.data = tempfile.mkdtemp()
        series.CFG.clear()
        series.CFG.update(data=self.data, fichier=os.path.join(self.data, "series.json"), serveur="plex", plex_url=self.base + "/plex",
                          plex_token=F.CLE, sonarr_url=self.base + "/sonarr", sonarr_cle=F.CLE, tmdb_cle=F.TMDB_CLE, nombre=40)

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def calculer(self, recharger=False):
        series.recalculer(recharger)
        self.assertEqual(series.etat["erreur"], "")
        return lire_json(series.CFG["fichier"])

    def test_propositions(self):
        doc = self.calculer()
        ids = {s["tmdb"] for s in doc["series"]}
        self.assertEqual(doc["possedees"], 3)
        self.assertEqual(len(ids), 38)                  # 40 recommandées - 101 (déjà dans Sonarr) - 102 (sans identifiant TVDB)
        self.assertFalse(ids & {1, 2, 3, 101, 102})
        top = doc["series"][0]
        self.assertEqual(top["parce_que"][:2], ["Un", "Deux"])   # la plus regardée compte le plus
        self.assertTrue(top["affiche"].startswith("https://image.tmdb.org/t/p/w342/"))

    def test_recharger_ecarte_6_mois(self):
        avant = {s["tmdb"] for s in self.calculer()["series"]}
        apres = {s["tmdb"] for s in self.calculer(recharger=True)["series"]}
        self.assertFalse(avant & apres)

    def test_jellyfin(self):
        series.CFG.update(serveur="jellyfin", jellyfin_url=self.base + "/jellyfin", jellyfin_cle=F.CLE)
        mes = {s["titre"]: s for s in series.possedees()}
        self.assertEqual(mes["Un"]["vus"], 7)
        self.assertEqual(mes["Deux"]["tvdb"], 5002)


class TestApp(unittest.TestCase):
    """Les séries dans l'application : demande à Sonarr, refus, statuts, notification d'arrivée."""

    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()
        cls.app = outils.App(TMDB_API=cls.base + "/tmdb/3/", PLEX_URL=cls.base + "/plex", PLEX_TOKEN=F.CLE,
                             SONARR_URL=cls.base + "/sonarr", SONARR_API_KEY=F.CLE, TMDB_API_KEY=F.TMDB_CLE,
                             PROFIL_SERIES=4, SERIES_DOSSIER="/tv", NOTIF_NTFY=cls.base + "/ntfy/sujet")

    @classmethod
    def tearDownClass(cls):
        cls.app.arreter()
        cls.srv.shutdown()
        cls.srv.server_close()

    def attendre_calcul(self):
        import time
        self.app.post("/api/series/recharger")
        for _ in range(50):
            r = self.app.get("/api/series")
            if r.code == 200 and not r.json()["recharge"]:
                return r.json()
            time.sleep(0.1)
        self.fail("calcul des séries trop long")

    def test_parcours(self):
        F.ETAT.reinitialiser()
        self.assertTrue(self.app.get("/api/reglages").json()["series"])     # onglet actif sans la musique
        doc = self.attendre_calcul()
        t = doc["series"][0]["tmdb"]
        r = self.app.post("/api/series/demander", {"tmdb": t})
        self.assertEqual(r.code, 200, r.texte)
        ajout = F.ETAT.sonarr["ajouts"][0]
        self.assertEqual((ajout["qualityProfileId"], ajout["rootFolderPath"]), (4, "/tv"))
        self.assertEqual(ajout["addOptions"], {"monitor": "firstSeason", "searchForMissingEpisodes": True})
        self.assertEqual(self.app.post("/api/series/demander", {"tmdb": t}).code, 409)       # déjà dans Sonarr
        self.assertEqual(self.app.post("/api/series/demander", {"tmdb": "abc"}).code, 404)
        statuts = {s["tmdb"]: s["statut"] for s in self.app.get("/api/series").json()["series"]}
        self.assertEqual(statuts[t], "demandé")
        t2 = doc["series"][1]["tmdb"]
        self.assertEqual(self.app.post("/api/series/refuser", {"tmdb": t2}).code, 200)
        self.assertNotIn(t2, {s["tmdb"] for s in self.app.get("/api/series").json()["series"]})


if __name__ == "__main__":
    unittest.main()
