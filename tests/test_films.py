"""Onglet Films : propositions calculées depuis TMDB et les notes IMDb, demande et file d'attente dans Radarr."""
import glob
import os
import shutil
import tempfile
import unittest

import outils  # noqa: F401  (chemins)
import faux_services as F
import films
import tmdb
from fichiers import ecrire_json, lire_json


class TestFilms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = F.demarrer()
        tmdb.API = cls.base + "/tmdb/3/"
        films.NOTES_IMDB = cls.base + "/imdb/title.ratings.tsv.gz"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        F.ETAT.reinitialiser()
        self.data = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.data, "films"))
        films._notes.update(cx=None)
        films.CFG.clear()
        films.CFG.update(data=self.data, fichier=os.path.join(self.data, "films-propositions.json"), serveur="plex",
                         plex_url=self.base + "/plex", plex_token=F.CLE, radarr_url=self.base + "/radarr", radarr_cle=F.CLE,
                         tmdb_cle=F.TMDB_CLE, objectif=10, bibliotheques=["Film"], langue="fr")
        ecrire_json(os.path.join(self.data, "films", "listes.json"),
                    {"franchises": {"Franchise": "une franchise suivie"},
                     "thematiques": {"Ma rubrique": [["Franchise Film", 2019, "choisi à la main"]]},
                     "ajouts": [[12, "Mes ajouts", "ajouté à la main"]], "exclus": [], "sagas_ignorees": []})

    def tearDown(self):
        if films._notes["cx"]:
            films._notes["cx"].close()
            films._notes["cx"] = None
        shutil.rmtree(self.data, ignore_errors=True)

    def calculer(self):
        films.recalculer()
        self.assertEqual(films.etat["erreur"], "")
        return lire_json(films.CFG["fichier"])

    def test_propositions_plex(self):
        doc = self.calculer()
        par_id = {f["tmdb"]: f for f in doc["films"]}
        self.assertEqual(doc["possedes"], 1)                    # seule la bibliothèque « Film » compte
        # saga commencée (1 et 2 possédés) : le 3e film est proposé, avec le nom traduit de la saga
        self.assertEqual(par_id[3]["categorie"], "Sagas à compléter")
        self.assertIn("La Saga Test", par_id[3]["raison"])
        # recommandation, titre traduit, affiche TMDB réduite
        self.assertEqual(par_id[10]["titre_fr"], "Recommandé (FR)")
        self.assertEqual(par_id[10]["affiche"], "https://image.tmdb.org/t/p/w342/p10.jpg")
        self.assertEqual(par_id[10]["imdb"], 7.8)              # note IMDb officielle
        self.assertNotIn(11, par_id)                            # animation non liée à une franchise : écartée
        self.assertNotIn(2, par_id)                             # déjà dans Radarr avec fichier = possédé
        self.assertEqual(par_id[20]["categorie"], "Grands classiques")
        self.assertEqual(par_id[12]["categorie"], "Mes ajouts")
        self.assertEqual(par_id[30]["categorie"], "Ma rubrique")

    def test_repli_note_tmdb(self):
        doc = self.calculer()
        f30 = next(f for f in doc["films"] if f["tmdb"] == 30)  # absent des notes IMDb
        self.assertEqual(f30.get("source"), "TMDB")
        self.assertEqual(f30["votes"], 900)                     # nombre réel de votes TMDB à l'affichage
        self.assertEqual(films.note_imdb("tt0000010"), (7.8, 50000))
        self.assertIsNone(films.note_imdb("tt9999999"))         # moins de 100 votes : non gardé

    def test_sans_notes_imdb(self):
        F.ETAT.imdb_disponible = False
        doc = self.calculer()                                   # le calcul marche quand même (notes TMDB)
        self.assertTrue(doc["films"])
        self.assertTrue(all(f.get("source") == "TMDB" for f in doc["films"] if f["categorie"] != "Mes ajouts"))

    def test_fiches_allegees(self):
        self.calculer()
        tailles = [os.path.getsize(f) for f in glob.glob(os.path.join(self.data, "films", "cache-tmdb", "[0-9]*.json"))]
        self.assertTrue(tailles)
        self.assertLess(max(tailles), 3000)

    def test_jellyfin(self):
        films.CFG.update(serveur="jellyfin", jellyfin_url=self.base + "/jellyfin", jellyfin_cle=F.CLE, bibliotheques=[])
        bib = films.bibliotheque()
        self.assertEqual(bib, [{"section": "Films JF", "titre": "Possédé Un", "annee": 2001, "tmdb": 1, "vus": 3}])
        self.assertTrue(self.calculer()["films"])

    def test_recharger_ecarte_6_mois(self):
        avant = {f["tmdb"] for f in self.calculer()["films"]}
        films.recalculer(recharger=True)
        apres = {f["tmdb"] for f in lire_json(films.CFG["fichier"])["films"]}
        self.assertFalse(avant & apres)

    def test_file_attente(self):
        self.calculer()
        R = F.ETAT.radarr
        R["tags"].append({"id": 7, "label": films.ETIQUETTE})
        R["movies"].append({"id": 20, "tmdbId": 10, "title": "Recommandé", "hasFile": False, "tags": [7], "added": "2026-01-01T00:00:00Z"})
        films.distribuer()
        self.assertEqual(R["cmds"], [{"name": "MoviesSearch", "movieIds": [20]}])
        self.assertEqual(next(m for m in R["movies"] if m["id"] == 20)["tags"], [])   # étiquette retirée

    def test_anglais(self):
        films.CFG["langue"] = "en"
        doc = self.calculer()
        f10 = next(f for f in doc["films"] if f["tmdb"] == 10)
        self.assertEqual(f10["titre_fr"], "Recommandé")         # pas de traduction « en » : titre d'origine
        self.assertEqual(f10["resume"], "English overview")


if __name__ == "__main__":
    unittest.main()
