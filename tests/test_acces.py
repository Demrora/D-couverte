"""Accès : mot de passe, session, clé API, proxy d'authentification, protection contre les autres sites, limite d'essais."""
import contextlib
import os
import sqlite3
import subprocess
import sys
import unittest
import urllib.parse

import outils


def formulaire(mdp):
    return urllib.parse.urlencode({"mdp": mdp}).encode()


class TestAcces(unittest.TestCase):
    def setUp(self):
        self.app = outils.App()

    def tearDown(self):
        self.app.arreter()

    def connexion(self, mdp, **entetes):
        return self.app.post("/connexion", brut=formulaire(mdp), entetes={"Content-Type": "application/x-www-form-urlencoded", **entetes})

    def test_sans_mot_de_passe_acces_libre(self):
        self.assertEqual(self.app.get("/api/reglages").code, 200)

    def test_mot_de_passe(self):
        app = self.app
        self.assertEqual(app.post("/api/reglages", {"valeurs": {"mot_de_passe": "court"}}).code, 400)     # moins de 8 caractères
        self.assertEqual(app.post("/api/reglages", {"valeurs": {"mot_de_passe": "bon-mot-de-passe"}}).code, 200)
        with contextlib.closing(sqlite3.connect(os.path.join(app.dossier, "t.db"))) as cx:
            stocke = cx.execute("SELECT valeur FROM reglages WHERE cle = 'mot_de_passe'").fetchone()[0]
        self.assertTrue(stocke.startswith("pbkdf2$"))                                    # jamais en clair
        self.assertEqual(app.get("/api/reglages").code, 401)
        self.assertIn("mdp", app.get("/").texte)                                         # formulaire de connexion
        self.assertEqual(app.get("/sante").code, 200)                                    # toujours public
        self.assertEqual(self.connexion("faux").code, 401)
        r = self.connexion("bon-mot-de-passe")
        self.assertEqual(r.code, 303)
        cookie = r.entetes["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", r.entetes["Set-Cookie"])
        self.assertEqual(app.get("/api/reglages", entetes={"Cookie": cookie}).code, 200)
        self.assertEqual(app.get("/api/reglages", entetes={"Cookie": cookie[:-3] + "abc"}).code, 401)   # cookie falsifié
        # changer le mot de passe invalide les anciennes sessions
        app.post("/api/reglages", {"valeurs": {"mot_de_passe": "nouveau-mot-de-passe"}}, entetes={"Cookie": cookie})
        self.assertEqual(app.get("/api/reglages", entetes={"Cookie": cookie}).code, 401)

    def test_cle_api(self):
        app = self.app
        cle = app.post("/api/reglages/cle-api").json()["cle"]
        app.post("/api/reglages", {"valeurs": {"mot_de_passe": "bon-mot-de-passe"}})
        self.assertEqual(app.get("/api/demandes", entetes={"X-Api-Key": cle}).code, 200)
        self.assertEqual(app.get("/api/demandes", entetes={"X-Api-Key": "fausse"}).code, 401)

    def test_proxy_authentification(self):
        app = self.app
        app.post("/api/reglages", {"valeurs": {"auth_entete": "Remote-User"}})
        self.assertEqual(app.get("/api/reglages").code, 401)
        self.assertEqual(app.get("/api/reglages", entetes={"Remote-User": "hamza"}).code, 200)

    def test_autre_site_refuse(self):
        app = self.app
        pirate = {"valeurs": {"notif_discord": "http://pirate.example/x"}}
        self.assertEqual(app.post("/api/reglages", pirate, entetes={"Origin": "http://pirate.example"}).code, 403)
        self.assertEqual(app.post("/api/reglages", pirate, entetes={"Sec-Fetch-Site": "cross-site"}).code, 403)
        self.assertEqual(app.post("/api/reglages", {"valeurs": {}}, entetes={"Origin": app.base}).code, 200)
        self.assertEqual(app.post("/api/reglages", {"valeurs": {}}, entetes={"Host": "decouverte", "X-Forwarded-Host": "musique.exemple.fr",
                                                                        "Origin": "https://musique.exemple.fr"}).code, 200)
        self.assertFalse(app.get("/api/reglages").json()["definis"]["notif_discord"])

    def test_limite_essais(self):
        self.app.post("/api/reglages", {"valeurs": {"mot_de_passe": "bon-mot-de-passe"}})
        for i in range(10):     # adresses falsifiées : seule la dernière (ajoutée par le proxy local) compte
            self.assertEqual(self.connexion("faux", **{"X-Forwarded-For": f"9.9.9.{i}, 1.2.3.4"}).code, 401)
        self.assertEqual(self.connexion("bon-mot-de-passe", **{"X-Forwarded-For": "1.2.3.4"}).code, 429)

    def test_reinitialiser_acces(self):
        self.app.post("/api/reglages", {"valeurs": {"mot_de_passe": "bon-mot-de-passe"}})
        self.app.arreter()
        env = {**os.environ, "DB": os.path.join(self.app.dossier, "t.db")}
        subprocess.run([sys.executable, os.path.join(outils.APP, "app.py"), "--reinitialiser-acces"], env=env, check=True, capture_output=True)
        self.app = outils.App(DB=os.path.join(self.app.dossier, "t.db"))
        self.assertEqual(self.app.get("/api/reglages").code, 200)


class TestMotDePasseVariable(unittest.TestCase):
    def test_variable_mot_de_passe(self):
        app = outils.App(MOT_DE_PASSE="mot-de-passe-variable")
        try:
            r = app.post("/connexion", brut=formulaire("mot-de-passe-variable"), entetes={"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(r.code, 303)
        finally:
            app.arreter()


if __name__ == "__main__":
    unittest.main()
