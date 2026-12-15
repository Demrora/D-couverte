"""Notifications : ntfy et Discord (bouton de test), texte dans la langue réglée."""
import unittest

import outils
import faux_services as F


class TestNotifications(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        F.ETAT.reinitialiser()

    def test_aucun_canal(self):
        app = outils.App()
        try:
            r = app.post("/api/notifications/tester").json()
            self.assertFalse(r["ok"])
        finally:
            app.arreter()

    def test_ntfy_et_discord(self):
        app = outils.App(NOTIF_NTFY=self.base + "/ntfy/mon-sujet", NOTIF_NTFY_JETON="jeton", NOTIF_DISCORD=self.base + "/discord/webhook")
        try:
            r = app.post("/api/notifications/tester").json()
            self.assertTrue(r["ok"], r)
            ntfy = next(n for n in F.ETAT.notifs if n["service"] == "/ntfy/")
            self.assertEqual(ntfy["corps"]["topic"], "mon-sujet")
            self.assertEqual(ntfy["auth"], "Bearer jeton")
            self.assertIn("Notification de test", ntfy["corps"]["message"])
            discord = next(n for n in F.ETAT.notifs if n["service"] == "/discord/webhook")
            self.assertIn("Découverte", discord["corps"]["content"])
        finally:
            app.arreter()

    def test_en_anglais(self):
        app = outils.App(LANGUE="en", NOTIF_NTFY=self.base + "/ntfy/mon-sujet")
        try:
            app.post("/api/notifications/tester")
            self.assertEqual(F.ETAT.notifs[0]["corps"]["message"], "Test notification ✓")
        finally:
            app.arreter()

    def test_canal_en_panne(self):
        app = outils.App(NOTIF_DISCORD="http://127.0.0.1:9/rien")
        try:
            r = app.post("/api/notifications/tester").json()
            self.assertFalse(r["ok"])
            self.assertIn("Discord", r["message"])
        finally:
            app.arreter()


if __name__ == "__main__":
    unittest.main()
