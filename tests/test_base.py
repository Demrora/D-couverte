"""Base SQLite : ménage du cache, colonnes des demandes."""
import os
import tempfile
import time
import unittest

import outils  # noqa: F401  (ajoute app/ aux chemins d'import)
import base
import demandes
import jellyfin


class TestBase(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.ancien = base.DB
        base.DB = os.path.join(self.dossier.name, "t.db")
        base.init_db()
        base.migrer_db()

    def tearDown(self):
        base.DB = self.ancien
        self.dossier.cleanup()

    def test_menage_du_cache(self):
        vieux = time.time() - 90 * 86400
        with base.db() as c:
            c.executemany("INSERT INTO cache VALUES (?, '1', ?)", [
                ("mb:https://exemple/vieux", vieux), ("notif:film:1", vieux), ("serie-demandee:42", vieux),
                ("mb:https://exemple/recent", time.time())])
        self.assertEqual(base.purger_cache(), 1)
        with base.db() as c:
            restes = {r[0] for r in c.execute("SELECT cle FROM cache")}
        self.assertEqual(restes, {"notif:film:1", "serie-demandee:42", "mb:https://exemple/recent"})

    def test_dossier_des_donnees(self):
        self.assertIsNone(base.probleme_dossier(os.path.join(self.dossier.name, "nouveau")))     # créé au besoin
        fichier = os.path.join(self.dossier.name, "fichier")
        open(fichier, "w").close()
        message = base.probleme_dossier(os.path.join(fichier, "data"))                          # impossible à créer
        self.assertIn("chown", message)
        self.assertIn("user:", message)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root peut écrire partout")
    def test_dossier_en_lecture_seule(self):
        lecture = os.path.join(self.dossier.name, "lecture-seule")
        os.mkdir(lecture, 0o555)                       # comme un dossier créé par Docker en root
        try:
            self.assertIn("PermissionError", base.probleme_dossier(lecture))
        finally:
            os.chmod(lecture, 0o755)

    def test_colonnes_des_demandes(self):
        with base.db() as c:
            c.execute("INSERT INTO demandes (mbid, statut) VALUES ('m1', 'demandé')")
        demandes.maj_demande("m1", detail="42 %")
        with base.db() as c:
            self.assertEqual(c.execute("SELECT detail FROM demandes").fetchone()[0], "42 %")
        with self.assertRaises(ValueError):
            demandes.maj_demande("m1", **{"statut = 'x', detail": "piège"})


class TestJellyfin(unittest.TestCase):
    def test_lecture_par_pages(self):
        tous = [{"Id": i} for i in range(1203)]
        appels = []

        def get(chemin):
            appels.append(chemin)
            q = dict(x.split("=") for x in chemin.split("?")[1].split("&"))
            debut, n = int(q["StartIndex"]), int(q["Limit"])
            return {"Items": tous[debut:debut + n], "TotalRecordCount": len(tous)}

        self.assertEqual(list(jellyfin.elements(get, "/Items?Recursive=true")), tous)
        self.assertEqual(len(appels), 3)
        self.assertEqual(list(jellyfin.elements(lambda c: None, "/Items?x=1")), [])     # serveur muet : rien, sans boucler


if __name__ == "__main__":
    unittest.main()
