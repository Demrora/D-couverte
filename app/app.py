#!/usr/bin/env python3
"""Découverte : serveur web (point d'entrée). Suggestions d'albums -> Lidarr, de films -> Radarr, de séries -> Sonarr.
Python standard uniquement (aucune dépendance). Données : /data/decouverte.db (SQLite).

Organisation : chaque adresse (/api/...) a sa petite fonction dans la classe Gestion ; les tables GET et POST en bas de
la classe font le lien. Le travail lui-même est dans les modules voisins (musique, demandes, video, reglages...)."""
import gzip, json, os, re, secrets, sqlite3, sys, threading, time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # modules voisins, même lancé d'ailleurs
import films, series      # modules voisins (même dossier)
import config as C
from config import DB, FILMS_FICHIER, PORT, REG, SERIES_FICHIER, VERSION
from base import db, etat, init_db, log, migrer_db, probleme_dossier, verrou_db
from reglages import (appliquer_reglages, enregistrer_reglages, etat_reglages, films_actifs, manquants, series_actives, tester_service)
from acces import SESSION_J, essayer_mot_de_passe, jeton_session, requete_autorisee
from notifications import T, _envoyer_notif, canaux_notif
from page import MANIFESTE, PAGE, PAGE_CONNEXION, SERVICE_WORKER, icone_png, page_langue
from musique import calculer, cartes_avec_statut, rechauffer_notes, selection_du_jour
from demandes import (EN_COURS, MBID, chercher_albums, chercher_artistes, chercher_morceaux, demander, discographie, ma_liste, retirer)
from video import demander_film, demander_films, demander_serie, films_propositions, series_propositions
from taches import boucle, en_fond

TEXTE, HTML = "text/plain; charset=utf-8", "text/html; charset=utf-8"
COMPRESSIBLES = ("text/", "application/json", "application/manifest+json")
EN_COURS_SQL = "('en préparation', 'demandé', 'en téléchargement')"
ATTENTE_SONARR = "Sonarr n'a pas accepté la demande, réessaie dans une minute"
ATTENTE_RADARR = "Radarr n'a pas accepté la demande, réessaie dans une minute"
RECALCUL = "Recalcul demandé : nouvelles propositions dans quelques minutes"


class Gestion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # ------------------------------------------------------------------ réponses
    def envoyer(self, code, corps, type_="application/json; charset=utf-8", entetes=()):
        b = corps.encode() if isinstance(corps, str) else corps
        compresser = (len(b) > 1400 and type_.startswith(COMPRESSIBLES)
                      and "gzip" in (self.headers.get("Accept-Encoding") or ""))
        if compresser:
            b = gzip.compress(b, 6)
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(b)))
        if compresser:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        if not any(k == "Cache-Control" for k, _ in entetes):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in entetes:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def json(self, donnees, code=200):
        return self.envoyer(code, json.dumps(donnees, ensure_ascii=False))

    def texte(self, code, message):
        return self.envoyer(code, message, TEXTE)

    def resultat(self, code, message):
        """Réponse des actions : {ok, message}, avec le code HTTP de l'action."""
        return self.json({"ok": code == 200, "message": message}, code)

    def parametre(self, nom, defaut=""):
        return (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(nom) or [defaut])[0]

    # ------------------------------------------------------------------ accès
    PUBLIC = ("/sante", "/connexion", "/manifest.webmanifest", "/sw.js", "/icone-180.png", "/icone-192.png", "/icone-512.png")

    def cookie(self, nom):
        for morceau in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = morceau.strip().partition("=")
            if k == nom:
                return v
        return ""

    def autorise(self):
        return requete_autorisee(self.headers, self.cookie("decouverte_session"))

    def refuser(self, p):
        if p.startswith("/api/"):
            return self.envoyer(401, '{"erreur": "connexion requise"}')
        if not REG.get("mot_de_passe"):              # protection par proxy seulement, en-tête absent
            return self.texte(401, "Connexion requise : passe par ton proxy d'authentification.\nLogin required: go through your authentication proxy.")
        return self.envoyer(200, PAGE_CONNEXION.replace("__ERREUR__", ""), HTML)

    def adresse(self):
        """Adresse du visiteur. X-Forwarded-For n'est cru que s'il vient d'un proxy du réseau local, et on n'en garde que
        la DERNIÈRE adresse : celle qu'a ajoutée ce proxy (les précédentes peuvent être inventées par le visiteur)."""
        ip = self.client_address[0]
        fwd = self.headers.get("X-Forwarded-For")
        if fwd and re.match(r"(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|::1$|fd|fc)", ip):
            return fwd.split(",")[-1].strip() or ip
        return ip

    def meme_origine(self):
        """Protection contre les requêtes envoyées par un AUTRE site ouvert dans le navigateur (CSRF) : un navigateur
        indique toujours l'origine d'une requête POST ; les scripts (curl, Python) n'en envoient pas."""
        if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return False
        origine = self.headers.get("Origin")
        if not origine:
            return True
        hotes = {self.headers.get("Host", ""), *(h.strip() for h in (self.headers.get("X-Forwarded-Host") or "").split(","))} - {""}
        return urllib.parse.urlparse(origine).netloc in hotes

    def connexion(self, _corps=None):
        n = int(self.headers.get("Content-Length") or 0)
        mdp = (urllib.parse.parse_qs(self.rfile.read(min(n, 4096)).decode(errors="replace")).get("mdp") or [""])[0]
        r = essayer_mot_de_passe(self.adresse(), mdp)
        if r == "trop":
            return self.envoyer(429, PAGE_CONNEXION.replace("__ERREUR__", "Trop d'essais : réessaie dans quelques minutes"), HTML)
        if r == "faux":
            return self.envoyer(401, PAGE_CONNEXION.replace("__ERREUR__", "Mot de passe incorrect"), HTML)
        sur = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        self.send_response(303)
        self.send_header("Location", "./")
        self.send_header("Set-Cookie", f"decouverte_session={jeton_session()}; Max-Age={SESSION_J * 86400}; Path=/; HttpOnly; SameSite=Lax{sur}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------------ GET : page et fichiers
    def g_page(self):
        return self.envoyer(200, PAGE.replace("__I18N__", page_langue()), HTML)

    def g_connexion(self):
        return self.envoyer(303, "", entetes=(("Location", "./"),))

    def g_manifeste(self):
        return self.envoyer(200, MANIFESTE, "application/manifest+json; charset=utf-8")

    def g_service_worker(self):
        return self.envoyer(200, SERVICE_WORKER, "text/javascript; charset=utf-8")

    def g_icone(self):
        taille = int(urllib.parse.urlparse(self.path).path[7:10])
        return self.envoyer(200, icone_png(taille), "image/png", entetes=(("Cache-Control", "public, max-age=604800"),))

    def g_sante(self):
        return self.envoyer(200, '{"ok": true}')

    # ------------------------------------------------------------------ GET : musique
    def g_reco(self):
        cartes, demandes = cartes_avec_statut()
        return self.json({"etat": etat, "cartes": cartes, "demandes": demandes, "periode": C.PERIODE})

    def g_en_cours(self):                       # demandes en cours (pour des scripts extérieurs)
        with verrou_db, db() as c:
            rows = [dict(r) for r in c.execute("SELECT lidarr_artiste_id, lidarr_album_id, artiste, album, statut FROM demandes "
                                               "WHERE statut IN " + EN_COURS_SQL)]
        return self.json(rows)

    def g_demandes(self):                       # toutes les demandes, tous statuts (pour des scripts extérieurs)
        with verrou_db, db() as c:
            rows = [dict(r) for r in c.execute("SELECT mbid, artiste, album, statut FROM demandes")]
        return self.json(rows)

    def _recherche(self, fonction, journal, erreur):
        q = self.parametre("q").strip()
        if len(q) < 2:
            return self.texte(400, "recherche trop courte")
        try:
            return self.json(fonction(q[:80]))
        except Exception as e:
            log(journal, q, e)
            return self.texte(502, erreur)

    def g_artistes(self):
        q = self.parametre("q").strip()
        if len(q) < 2:
            return self.texte(400, "recherche trop courte")
        return self.json(chercher_artistes(q[:80]))

    def g_morceaux(self):
        return self._recherche(chercher_morceaux, "souhaits : recherche de morceaux", "MusicBrainz ne répond pas, réessaie dans une minute")

    def g_albums(self):
        return self._recherche(chercher_albums, "souhaits : recherche d'albums", "MusicBrainz ne répond pas, réessayez")

    def g_discographie(self):
        m = self.parametre("mbid")
        if not MBID.fullmatch(m):
            return self.texte(400, "identifiant invalide")
        try:
            return self.json(discographie(m, self.parametre("tout", "0") == "1"))
        except Exception as e:
            log("souhaits : discographie", m, e)
            return self.texte(502, "MusicBrainz ne répond pas, réessayez")

    def g_liste(self):
        return self.json(ma_liste())

    # ------------------------------------------------------------------ GET : réglages, films, séries
    def g_reglages(self):
        return self.json(etat_reglages())

    def _propositions(self, actif, fichier, module, lire, nom, service, premier, absent):
        """Propositions de films ou de séries : messages d'attente tant que le premier calcul n'est pas fini."""
        if not actif():
            return self.texte(404, f"Onglet {nom} non configuré{absent}")
        if not os.path.exists(fichier):
            if module.etat["en_cours"]:
                return self.texte(503, premier)
            erreur = f" (erreur : {module.etat['erreur']})" if module.etat["erreur"] else ""
            suite = "Utilise « Recharger »." if module is series else "Utilise « Recharger » ou attends le prochain calcul."
            return self.texte(404, f"Aucune proposition pour l'instant{erreur}. {suite}")
        try:
            return self.json(lire())
        except Exception as e:
            log(f"{nom.lower()} : lecture", e)
            return self.texte(502, f"{service} ne répond pas, réessaie dans une minute")

    def g_series(self):
        return self._propositions(series_actives, SERIES_FICHIER, series, series_propositions, "Séries", "Sonarr",
                                  "Premier calcul des propositions en cours (quelques minutes)…", "")

    def g_films(self):
        premier = ("Premier calcul des propositions en cours (cela peut prendre une heure la première fois) : "
                   + (films.etat["progression"] or "démarrage"))
        return self._propositions(films_actifs, FILMS_FICHIER, films, films_propositions, "Films", "Radarr", premier,
                                  " (Radarr, dans les réglages)")

    # ------------------------------------------------------------------ POST : réglages et notifications
    def p_deconnexion(self, _corps):
        return self.envoyer(200, '{"ok": true}', entetes=(("Set-Cookie", "decouverte_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax"),))

    def p_rafraichir(self, _corps):
        threading.Thread(target=calculer, daemon=True).start()
        return self.envoyer(200, '{"ok": true}')

    def p_reglages(self, corps):
        avant = manquants()
        err = enregistrer_reglages(corps.get("valeurs") or {}, corps.get("effacer") or [])
        if err:
            return self.json({"ok": False, "message": err}, 400)
        log("réglages enregistrés")
        if avant and not manquants() and not etat["en_cours"]:      # vient d'être complété : premier calcul
            threading.Thread(target=calculer, daemon=True).start()
        return self.json({"ok": True, **etat_reglages()})

    def p_cle_api(self, _corps):                # génère une nouvelle clé API (affichée une seule fois)
        cle = secrets.token_urlsafe(24)
        with verrou_db, db() as c:
            c.execute("INSERT OR REPLACE INTO reglages VALUES ('cle_api', ?)", (cle,))
        appliquer_reglages()
        return self.json({"ok": True, "cle": cle})

    def p_tester_notif(self, _corps):
        if not canaux_notif():
            return self.json({"ok": False, "message": "Aucun canal enregistré"})
        r = _envoyer_notif("Découverte", T("Notification de test ✓", "Test notification ✓"))
        return self.json({"ok": all(v == "ok" for v in r.values()),
                          "message": " · ".join(f"{k} : {'✓' if v == 'ok' else '✕ ' + v}" for k, v in r.items())})

    def p_tester_service(self, corps):
        return self.json(tester_service(str(corps.get("service", "")), corps.get("url"), str(corps.get("cle") or "").strip()))

    # ------------------------------------------------------------------ POST : séries
    def _serie(self, corps):
        if not series_actives():
            return None, self.json({"ok": False, "message": "Onglet Séries non configuré"}, 400)
        try:
            return int(corps.get("tmdb", 0)), None
        except (TypeError, ValueError):
            return 0, None

    def p_series_recharger(self, _corps):
        if not series_actives():
            return self.json({"ok": False, "message": "Onglet Séries non configuré"}, 400)
        en_fond(series.recalculer, os.path.exists(SERIES_FICHIER))
        return self.json({"ok": True, "message": RECALCUL})

    def p_series_refuser(self, corps):
        t, refus = self._serie(corps)
        if refus:
            return refus
        series.ecarter(t)
        return self.json({"ok": True, "message": "D'accord, on ne la proposera plus"})

    def p_series_demander(self, corps):
        t, refus = self._serie(corps)
        if refus:
            return refus
        try:
            code, msg = demander_serie(t)
        except Exception as e:
            log("séries : demande", e)
            code, msg = 502, ATTENTE_SONARR
        return self.resultat(code, msg)

    # ------------------------------------------------------------------ POST : films
    def p_films_recharger(self, _corps):
        if not films_actifs():
            return self.json({"ok": False, "message": "Onglet Films non configuré"}, 400)
        en_fond(films.recalculer, os.path.exists(FILMS_FICHIER))
        log("films : rechargement demandé")
        return self.json({"ok": True, "message": RECALCUL})

    def p_films_tout(self, corps):
        cat = corps.get("categorie")
        try:
            n = demander_films(str(cat) if cat else None)
        except Exception as e:
            log("films : tout demander", e)
            return self.json({"ok": False, "message": "Radarr ne répond pas, réessaie dans une minute"}, 502)
        return self.json({"ok": True, "n": n, "message": f"{n} film(s) mis en file d'attente"})

    def p_films_demander(self, corps):
        try:
            code, msg = demander_film(int(corps.get("tmdb", 0)))
        except Exception as e:
            log("films : demande", e)
            code, msg = 502, ATTENTE_RADARR
        return self.resultat(code, msg)

    # ------------------------------------------------------------------ POST : musique
    def p_souhait_demander(self, corps):
        am, m = str(corps.get("artiste_mbid", "")), str(corps.get("mbid", ""))
        if not (MBID.fullmatch(am) and MBID.fullmatch(m)):
            return self.texte(400, "identifiant invalide")
        disco = discographie(am, True)             # l'album doit vraiment appartenir à cet artiste (cache)
        alb = next((a for a in disco["albums"] if a["mbid"] == m), None)
        if not alb:
            return self.texte(404, "album inconnu pour cet artiste")
        if alb["statut"] == "possede":
            return self.texte(409, "vous avez déjà cet album")
        if alb["statut"] in EN_COURS + ("disponible",):
            return self.texte(409, "déjà demandé")
        carte = {"mbid": m, "artiste": disco["artiste"], "titre": alb["titre"], "artiste_mbid": am, "origine": "souhaits",
                 "annee": alb["annee"], "type": alb["type"]}
        if not alb["studio"]:
            carte["profil_meta"] = C.PROFIL_META_TOUT
        demander(carte)
        return self.envoyer(200, '{"ok": true}')

    def p_souhait_retirer(self, corps):
        m = str(corps.get("mbid", ""))
        if not MBID.fullmatch(m):
            return self.texte(400, "identifiant invalide")
        code, msg = retirer(m, bool(corps.get("arreter")))
        return self.texte(code, msg)

    def _carte(self, corps):
        """Album proposé (ou déjà demandé) désigné par la requête, ou une réponse d'erreur."""
        mbid = str(corps.get("mbid", ""))
        if not re.fullmatch(r"[0-9a-f-]{36}", mbid):
            return None, self.texte(400, "identifiant invalide")
        cartes, demandes = cartes_avec_statut()
        carte = next((x for x in cartes + demandes if x["mbid"] == mbid), None)
        return (carte, None) if carte else (None, self.texte(404, "album inconnu"))

    def p_refuser(self, corps):
        carte, erreur = self._carte(corps)
        if erreur:
            return erreur
        with verrou_db, db() as c:
            c.execute("INSERT OR REPLACE INTO refus VALUES (?, ?, ?, ?)", (carte["mbid"], carte["artiste"], carte["titre"], time.time()))
        return self.envoyer(200, '{"ok": true}')

    def p_demander(self, corps):
        carte, erreur = self._carte(corps)
        if erreur:
            return erreur
        if carte.get("statut") in EN_COURS + ("disponible",):
            return self.texte(409, "déjà demandé")
        if not carte.get("artiste_mbid"):
            return self.texte(400, "artiste MusicBrainz inconnu")
        demander(carte)
        return self.envoyer(200, '{"ok": true}')

    # ------------------------------------------------------------------ tables des adresses
    GET = {
        "/": g_page, "/index.html": g_page, "/connexion": g_connexion, "/sante": g_sante,
        "/manifest.webmanifest": g_manifeste, "/sw.js": g_service_worker,
        "/icone-180.png": g_icone, "/icone-192.png": g_icone, "/icone-512.png": g_icone,
        "/api/reco": g_reco, "/api/en-cours": g_en_cours, "/api/demandes": g_demandes, "/api/reglages": g_reglages,
        "/api/films": g_films, "/api/series": g_series,
        "/api/souhaits/artistes": g_artistes, "/api/souhaits/albums": g_albums, "/api/souhaits/morceaux": g_morceaux,
        "/api/souhaits/discographie": g_discographie, "/api/souhaits/liste": g_liste,
    }
    POST = {
        "/deconnexion": p_deconnexion, "/api/rafraichir": p_rafraichir,
        "/api/reglages": p_reglages, "/api/reglages/cle-api": p_cle_api, "/api/reglages/tester": p_tester_service,
        "/api/notifications/tester": p_tester_notif,
        "/api/series/recharger": p_series_recharger, "/api/series/refuser": p_series_refuser, "/api/series/demander": p_series_demander,
        "/api/films/recharger": p_films_recharger, "/api/films/tout": p_films_tout, "/api/films/demander": p_films_demander,
        "/api/souhaits/demander": p_souhait_demander, "/api/souhaits/retirer": p_souhait_retirer,
        "/api/refuser": p_refuser, "/api/demander": p_demander,
    }

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p not in self.PUBLIC and not self.autorise():
            return self.refuser(p)
        action = self.GET.get(p)
        return action(self) if action else self.envoyer(404, '{"erreur": "introuvable"}')

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if not self.meme_origine():
            log("requête refusée : envoyée par un autre site", self.headers.get("Origin") or self.headers.get("Sec-Fetch-Site"))
            return self.texte(403, "requête refusée : elle vient d'un autre site")
        if p == "/connexion":
            return self.connexion()
        if not self.autorise():
            return self.refuser(p)
        action = self.POST.get(p)
        if not action:
            return self.texte(404, "introuvable")
        if p == "/deconnexion":
            return action(self, {})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            corps = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.texte(400, "requête invalide")
        if not isinstance(corps, dict):
            return self.texte(400, "requête invalide")
        return action(self, corps)


def main():
    probleme = probleme_dossier(os.path.dirname(DB) or ".")
    if probleme:                                      # message clair plutôt qu'une erreur SQLite incompréhensible
        print(probleme, file=sys.stderr, flush=True)
        sys.exit(1)
    init_db()
    migrer_db()
    if "--reinitialiser-acces" in sys.argv:           # secours : mot de passe oublié ou proxy mal réglé
        with verrou_db, db() as c:
            c.execute("DELETE FROM reglages WHERE cle IN ('mot_de_passe', 'auth_entete')")
        print("Accès réinitialisé : plus de mot de passe ni d'en-tête de proxy. Redémarre le conteneur.")
        return
    appliquer_reglages()
    if manquants():
        log("à régler dans la page « Réglages » : " + ", ".join(manquants()))
        if "--calculer" in sys.argv or "--selection" in sys.argv:
            sys.exit("réglages incomplets")
    if "--calculer" in sys.argv or "--selection" in sys.argv:
        if "--selection" in sys.argv:
            sel = selection_du_jour()
            print(f"sélection du jour : {len(sel)} albums")
            for x in sel[:15]:
                print(f"  {x['score']:5.2f} | {x['artiste'][:25]:<25} | {x['titre'][:40]}")
            return          # test : calcul seul, sans serveur ni demande
        calculer()
        with verrou_db, db() as c:
            r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        cartes = json.loads(r["json"]) if r else []
        print(f"{len(cartes)} albums recommandés | erreur : {etat['erreur'] or 'aucune'}")
        for x in cartes[:30]:
            print(f"  {x['score']:5.2f} | {x['artiste'][:25]:<25} | {x['titre'][:40]:<40} | {x['annee'] or '----'} | parce que : {', '.join(x['parce_que'][:3])}")
        return
    with verrou_db, db() as c:
        r = c.execute("SELECT ts FROM reco WHERE id = 1").fetchone()
    vide = r is None
    if r:
        etat["calcul"] = time.strftime("%Y-%m-%dT%H:%M", time.localtime(r["ts"]))
    if os.environ.get("SANS_TACHES"):          # test : serveur seul, ni calcul ni suivi (aucune action dans Lidarr)
        log("mode test : tâches de fond désactivées")
    else:
        if vide and not manquants():
            threading.Thread(target=calculer, daemon=True).start()
        else:                                   # notes MusicBrainz des albums déjà proposés (cache 30 j)
            with verrou_db, db() as c:
                r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
            threading.Thread(target=rechauffer_notes, args=(json.loads(r["json"]) if r else [],), daemon=True).start()
        threading.Thread(target=boucle, daemon=True).start()
    log(f"Découverte {VERSION} sur le port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Gestion).serve_forever()


try:                                    # scripts annexes qui importent ce module : mêmes réglages que l'application
    if os.path.exists(DB):
        appliquer_reglages()
except (OSError, sqlite3.Error) as e:
    log("réglages illisibles au chargement :", e)


if __name__ == "__main__":
    main()
