"""Page web : installation sur l'écran d'accueil, langue, et traduction anglaise complète."""
import gzip
import re
import urllib.parse
import unittest

import outils
import faux_services
import langues

# mots qui ne se traduisent pas (noms propres, techniques) ou textes qui ne sont jamais affichés tels quels
NE_PAS_TRADUIRE = {"Découverte", "Français", "Jellyfin / Emby", "Lidarr", "Prowlarr", "Plex", "Radarr", "Sonarr", "TMDB", "Normal",
                   "Romance", "Thriller", "Western", "Animation", "Action", "Notifications", "Suggestions", "Indexeurs A"}
# codes internes (statuts enregistrés dans la base, jamais affichés tels quels)
INTERNES = {"en préparation", "en téléchargement", "demandé", "disponible", "introuvable", "mauvais album"}
# morceaux d'une phrase construite par la page : la phrase entière est traduite par un motif de langues.py
MORCEAUX = {"Aucun album trouvé pour «", "de l'album", "du morceau", "première saison", "toutes les saisons", "premier épisode", "nouveaux épisodes"}
FRANCAIS = re.compile(r"[éèêàçùœ«»]|\b(le|la|les|des|du|de|un|une|et|ou|pour|tes|ton|ta|dans|avec|sur|pas|est|aucun|aucune|"
                      r"encore|quand|tu|te|je|il|elle|ne|qui|que)\b", re.I)


def traduire(texte):
    """Même logique que le script de la page (langues.script) : texte entier, puis morceaux de phrase."""
    t = texte
    if t.strip() in langues.EN_EXACT:
        return langues.EN_EXACT[t.strip()]
    for motif, rempl in langues.EN_MOTIFS:
        t = re.sub(motif, re.sub(r"\$(\d)", r"\\\1", rempl), t)
    return t


def textes_fixes(page):
    """Textes affichés sans variable : texte HTML entre balises, chaînes JavaScript complètes sans ${…}."""
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.S)
    trouves = set()
    for m in re.finditer(r">([^<>`${}]+)<", page):
        trouves.add(m.group(1))
    js = "".join(re.findall(r"<script>(.*?)</script>", page, flags=re.S))
    for m in re.finditer(r'"((?:[^"\\\n$`<>]|\\.)*)"', js):
        trouves.add(m.group(1).replace("\\n", "\n"))
    return {t for t in trouves if len(t.strip()) > 2 and FRANCAIS.search(t) and not re.search(r"[=;{}()\[\]]|=>|^[\w.-]+$", t)}


class TestPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, base = faux_services.demarrer()
        cls.app = outils.App(MUSICBRAINZ_API=base + "/musicbrainz/ws/2/", DEEZER_API=base + "/deezer/")

    @classmethod
    def tearDownClass(cls):
        cls.app.arreter()
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_installation_ecran_accueil(self):
        m = self.app.get("/manifest.webmanifest")
        self.assertEqual(m.code, 200)
        self.assertEqual(m.json()["display"], "standalone")
        self.assertEqual(self.app.get("/sw.js").code, 200)
        for t in (180, 192, 512):
            r = self.app.get(f"/icone-{t}.png")
            self.assertEqual(r.corps[:8], b"\x89PNG\r\n\x1a\n")

    def test_langue_automatique(self):
        page = self.app.get("/").texte
        self.assertNotIn("__I18N__", page)
        self.assertIn("navigator.language", page)          # rien d'enregistré : langue du navigateur

    def test_traduction_complete(self):
        """Chaque texte français fixe de la page doit avoir sa traduction anglaise (dictionnaire de langues.py)."""
        page = self.app.get("/").texte
        page = page[page.index("</script>", page.index("window.tr=")) :]   # sans le dictionnaire lui-même
        manquants = sorted(t.strip() for t in textes_fixes(page)
                           if t.strip() not in NE_PAS_TRADUIRE | INTERNES | MORCEAUX and traduire(t) == t and traduire(t.strip()) == t.strip())
        self.assertEqual(manquants, [], "textes sans traduction anglaise : ajoute-les à app/langues.py")

    def test_compression(self):
        normal = self.app.get("/")
        r = self.app.get("/", entetes={"Accept-Encoding": "gzip"})
        self.assertEqual(r.entetes.get("Content-Encoding"), "gzip")
        self.assertEqual(gzip.decompress(r.corps), normal.corps)
        self.assertLess(len(r.corps), len(normal.corps) / 3)

    def test_aucune_adresse_ne_plante(self):
        """Chaque adresse GET répond (pas d'erreur 500 ni de connexion coupée), même sans aucun service réglé."""
        import app as serveur     # seulement pour lire la table des adresses
        for chemin in serveur.Gestion.GET:
            with self.subTest(chemin=chemin):
                self.assertIn(self.app.get(chemin + "?q=abc&mbid=x").code, (200, 303, 400, 404, 502, 503))
        self.assertEqual(self.app.get("/nulle-part").code, 404)
        self.assertEqual(self.app.post("/api/nulle-part", {}).code, 404)
        self.assertEqual(self.app.post("/api/reglages", brut=b"[1, 2]", entetes={"Content-Type": "application/json"}).code, 400)

    def test_liste_de_souhaits(self):
        """Recherches (artiste, album, morceau) et discographie, contre le faux MusicBrainz."""
        art = self.app.get("/api/souhaits/artistes?q=aurore").json()
        self.assertEqual([a["nom"] for a in art], ["Aurore Bleue"])
        self.assertEqual(art[0]["pays"], "FR")
        albums = self.app.get("/api/souhaits/albums?q=" + urllib.parse.quote("lumière froide")).json()
        self.assertEqual(albums[0]["titre"], "Lumière froide")
        morceaux = self.app.get("/api/souhaits/morceaux?q=" + urllib.parse.quote("lumière")).json()
        self.assertTrue(morceaux)
        disco = self.app.get("/api/souhaits/discographie?mbid=" + art[0]["mbid"]).json()
        self.assertEqual(disco["artiste"], "Aurore Bleue")
        self.assertEqual({a["titre"] for a in disco["albums"] if a["studio"]}, {"Lumière froide", "Nuits blanches"})
        self.assertEqual(self.app.get("/api/souhaits/discographie?mbid=pas-un-id").code, 400)

    def test_pas_de_motif_invalide(self):
        for motif, _ in langues.EN_MOTIFS:
            re.compile(motif)


class TestPageAnglais(unittest.TestCase):
    def test_langue_reglee(self):
        app = outils.App(LANGUE="en")
        try:
            page = app.get("/").texte
            self.assertIn("window.LANGUE='en'", page)
            self.assertIn('"Wishlist"', page)
        finally:
            app.arreter()


if __name__ == "__main__":
    unittest.main()
