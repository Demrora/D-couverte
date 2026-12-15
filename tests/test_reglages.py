"""Page Réglages : enregistrement, clés jamais renvoyées, test des services, onglets selon ce qui est réglé."""
import unittest

import outils
import faux_services as F


class TestReglages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.app = outils.App(TMDB_API=self.base + "/tmdb/3/")

    def tearDown(self):
        self.app.arreter()

    def enregistrer(self, **v):
        return self.app.post("/api/reglages", {"valeurs": v})

    def test_premier_lancement(self):
        r = self.app.get("/api/reglages").json()
        self.assertFalse(r["complet"])
        self.assertIn("Lidarr", r["manque"])
        self.assertFalse(r["films"] or r["series"])

    def test_cles_jamais_renvoyees(self):
        self.enregistrer(plex_url=self.base + "/plex", plex_token=F.CLE)
        r = self.app.get("/api/reglages").json()
        self.assertEqual(r["valeurs"]["plex_token"], "")
        self.assertTrue(r["definis"]["plex_token"])
        self.assertNotIn(F.CLE, self.app.get("/api/reglages").texte)

    def test_nouvelle_adresse_demande_la_cle(self):
        self.enregistrer(radarr_url=self.base + "/radarr", radarr_cle=F.CLE)
        r = self.enregistrer(radarr_url="http://ailleurs.example:7878")          # clé non ressaisie
        self.assertEqual(r.code, 400)
        t = self.app.post("/api/reglages/tester", {"service": "radarr", "url": "http://ailleurs.example:7878"}).json()
        self.assertFalse(t["ok"])
        self.assertIn("clé", t["message"])

    def test_tester_les_services(self):
        b = self.base
        for service, attendu in (("plex", "bibs_films"), ("jellyfin", "utilisateurs"), ("lidarr", "metas"),
                                 ("prowlarr", "indexeurs"), ("radarr", "dossiers"), ("sonarr", "profils")):
            r = self.app.post("/api/reglages/tester", {"service": service, "url": f"{b}/{service}", "cle": F.CLE}).json()
            self.assertTrue(r["ok"], (service, r))
            self.assertIn(attendu, r)
        mauvais = self.app.post("/api/reglages/tester", {"service": "radarr", "url": f"{b}/radarr", "cle": "fausse"}).json()
        self.assertEqual(mauvais["message"], "Clé refusée")
        self.assertTrue(self.app.post("/api/reglages/tester", {"service": "tmdb", "cle": F.TMDB_CLE}).json()["ok"])
        self.assertFalse(self.app.post("/api/reglages/tester", {"service": "tmdb", "cle": "fausse"}).json()["ok"])
        self.assertFalse(self.app.post("/api/reglages/tester", {"service": "radarr", "url": "pas-une-adresse", "cle": "x"}).json()["ok"])

    def test_onglets(self):
        b = self.base
        self.enregistrer(plex_url=b + "/plex", plex_token=F.CLE, radarr_url=b + "/radarr", radarr_cle=F.CLE, profil_films="4", films_dossier="/movies")
        self.assertFalse(self.app.get("/api/reglages").json()["films"])          # il manque la clé TMDB
        r = self.enregistrer(tmdb_cle=F.TMDB_CLE).json()
        self.assertTrue(r["films"])
        self.assertFalse(r["series"])
        r = self.enregistrer(sonarr_url=b + "/sonarr", sonarr_cle=F.CLE, profil_series="4", series_dossier="/tv").json()
        self.assertTrue(r["series"])
        self.assertFalse(r["complet"])                                          # musique pas réglée : ce n'est pas bloquant


if __name__ == "__main__":
    unittest.main()
