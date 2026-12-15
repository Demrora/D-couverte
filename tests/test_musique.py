"""Musique : calcul des suggestions d'albums, puis demande à Lidarr et suivi, contre de faux Plex, Deezer, MusicBrainz et Lidarr.

Règles de Lidarr vérifiées : un nouvel artiste est ajouté sans surveillance ni recherche ; seul l'album demandé est
surveillé puis cherché ; rien n'est lancé si un autre album de l'artiste est surveillé ; tout est dé-surveillé à l'arrivée."""
import json
import os
import tempfile
import time
import unittest

import outils  # noqa: F401  (chemins)
import faux_services as F
import faux_musique as M
import base
import config as C
import demandes
import musique

REGLAGES = dict(SERVEUR="plex", MB_CONTACT="test@exemple.invalid", PROFIL_QUALITE=6, PROFIL_META=1, PROFIL_META_TOUT=1,
                RACINE="/music", QUALITE="toutes", PROWLARR="", PROWLARR_KEY="", JOURS_ECOUTES=90, RESERVE=180, AFFICHES=60)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        F.ETAT.reinitialiser()
        self.dossier = tempfile.TemporaryDirectory()
        d = self.dossier.name
        self.sauve = {k: getattr(C, k) for k in [*REGLAGES, "PLEX_URL", "PLEX_TOKEN", "LIDARR", "LIDARR_KEY", "MUSICBRAINZ_API", "DEEZER_API"]}
        self.sauve_mod = (base.DB, base.ECHELLE_PAUSES, musique.MUSIQUE, musique.ALBUMS_EXCLUS, demandes.MUSIQUE)
        for k, v in REGLAGES.items():
            setattr(C, k, v)
        C.PLEX_URL, C.PLEX_TOKEN = self.base + "/plex", F.CLE
        C.LIDARR, C.LIDARR_KEY = self.base + "/lidarr", F.CLE
        C.MUSICBRAINZ_API, C.DEEZER_API = self.base + "/musicbrainz/ws/2/", self.base + "/deezer/"
        base.DB, base.ECHELLE_PAUSES = os.path.join(d, "t.db"), 0
        musique.MUSIQUE = demandes.MUSIQUE = os.path.join(d, "musique")
        musique.ALBUMS_EXCLUS = os.path.join(d, "albums-exclus.csv")
        musique._exclus.update(mtime=None, ids=set(), noms=set())
        os.makedirs(os.path.join(musique.MUSIQUE, "Ciel Gris", "Second ciel (2018)"))    # déjà sur le disque
        base.init_db()
        base.migrer_db()
        base.etat.update(en_cours=False, erreur="", progression="")

    def tearDown(self):
        for k, v in self.sauve.items():
            setattr(C, k, v)
        base.DB, base.ECHELLE_PAUSES, musique.MUSIQUE, musique.ALBUMS_EXCLUS, demandes.MUSIQUE = self.sauve_mod
        self.dossier.cleanup()

    def reserve(self):
        musique.calculer()
        self.assertEqual(base.etat["erreur"], "")
        with base.db() as c:
            r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        return {x["titre"]: x for x in (json.loads(r["json"]) if r else [])}


class TestCalcul(Base):
    def test_suggestions(self):
        r = self.reserve()
        self.assertEqual(set(r), {"Aube nouvelle", "Premier ciel", "Dunes"})
        # « Désert » : déjà dans Lidarr ; « Second ciel » : déjà sur le disque ; live et single : jamais proposés
        self.assertTrue(r["Aube nouvelle"]["nouveaute"])                          # sorti il y a un mois
        self.assertEqual(r["Premier ciel"]["parce_que"], ["Aurore Bleue", "Bruit Blanc"])
        self.assertGreater(r["Premier ciel"]["score"], r["Dunes"]["score"])      # similaire aux deux artistes écoutés
        self.assertEqual(r["Premier ciel"]["fans"], 900)
        self.assertEqual(r["Premier ciel"]["artiste_mbid"], M.CATALOGUE["Ciel Gris"][1])

    def test_liste_d_exclusion(self):
        with open(musique.ALBUMS_EXCLUS, "w", encoding="utf-8") as f:
            f.write(f"mb_album_id;artiste;album\n;Dune Rouge;Dunes\n{M.groupe('Premier ciel')['id']};;\n")
        self.assertEqual(set(self.reserve()), {"Aube nouvelle"})

    def test_selection_et_notes(self):
        self.reserve()
        cartes, demandes_ = musique.cartes_avec_statut()
        self.assertEqual({c["titre"] for c in cartes}, {"Aube nouvelle", "Premier ciel", "Dunes"})
        self.assertEqual(demandes_, [])
        notes = next(c for c in cartes if c["titre"] == "Dunes")["notes"]
        self.assertIn("MusicBrainz (membres)", [n["source"] for n in notes])      # note 4,5/5 relevée pendant le calcul

    def test_sans_ecoutes(self):
        M.ECOUTES.clear()
        try:
            musique.calculer()
            self.assertIn("aucune écoute", base.etat["erreur"])
        finally:
            M.ECOUTES.update({"Aurore Bleue": 12, "Bruit Blanc": 5})


class TestDemande(Base):
    def demander(self, titre):
        carte = self.reserve()[titre]
        demandes.demander(carte)
        for _ in range(100):
            with base.db() as c:
                d = dict(c.execute("SELECT * FROM demandes WHERE mbid = ?", (carte["mbid"],)).fetchone())
            if d["statut"] != "en préparation":
                return d
            time.sleep(0.05)
        self.fail("la demande n'a pas abouti")

    def test_nouvel_artiste(self):
        d = self.demander("Premier ciel")
        self.assertEqual(d["statut"], "demandé", d["detail"])
        L = M.LIDARR
        art = next(a for a in L.artistes.values() if a["artistName"] == "Ciel Gris")
        self.assertFalse(art["ajout"]["monitored"])                               # ajouté sans surveillance…
        self.assertFalse(art["ajout"]["addOptions"]["searchForMissingAlbums"])    # … ni recherche
        self.assertEqual(L.surveilles(), ["Premier ciel"])                        # seul l'album demandé est surveillé
        self.assertEqual([c["albumIds"] for c in L.recherches()], [[d["lidarr_album_id"]]])
        self.assertTrue(art["monitored"])
        self.assertEqual(art["monitorNewItems"], "none")

        # arrivée de l'album complet : « disponible », puis tout est dé-surveillé
        L.albums[d["lidarr_album_id"]]["statistics"] = {"trackFileCount": 10, "trackCount": 10}
        demandes.suivre()
        with base.db() as c:
            self.assertEqual(c.execute("SELECT statut FROM demandes").fetchone()[0], "disponible")
        self.assertEqual(L.surveilles(), [])
        self.assertFalse(art["monitored"])
        cartes, dem = musique.cartes_avec_statut()
        self.assertEqual([(x["titre"], x["statut"]) for x in dem], [("Premier ciel", "disponible")])

    def test_telechargement_en_cours(self):
        d = self.demander("Premier ciel")
        M.LIDARR.file.append({"albumId": d["lidarr_album_id"], "size": 1000, "sizeleft": 250})
        demandes.suivre()
        with base.db() as c:
            self.assertEqual(tuple(c.execute("SELECT statut, detail FROM demandes").fetchone()), ("en téléchargement", "75 %"))

    def test_autre_album_surveille_par_un_autre_outil(self):
        L = M.LIDARR
        art = next(a for a in L.artistes.values() if a["artistName"] == "Dune Rouge")
        art["monitored"] = True
        next(a for a in L.albums.values() if a["title"] == "Désert")["monitored"] = True
        d = self.demander("Dunes")
        self.assertEqual(d["statut"], "erreur")
        self.assertIn("Désert", d["detail"])
        self.assertEqual(L.recherches(), [])                                     # rien n'a été cherché
        self.assertEqual(L.surveilles(), ["Désert"])                              # rien n'a été touché


if __name__ == "__main__":
    unittest.main()
