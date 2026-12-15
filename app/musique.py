"""Musique : écoutes (Plex / Jellyfin), Deezer, MusicBrainz, Lidarr, calcul des suggestions d'albums."""
import datetime, json, os, random, re, time, traceback
import urllib.error, urllib.parse, urllib.request
from collections import defaultdict

from fichiers import lire_json
import config as C
from config import ALBUMS_EXCLUS, ALBUMS_PAR_ARTISTE, MUSIQUE, NB_SIMILAIRES, NB_TOP, NOTES_FICHIER, PAUSE_J, ROTATION_J
from base import cache_get, cache_set, cle, db, etat, http_json, log, pause, verrou_db
from services import FANS, deezer, deezer_albums, deezer_id, lidarr, mb, mb_url
from reglages import manquants, nom_serveur
from secours import versions_lossless


def top_artistes(n):
    return jellyfin_top_artistes(n) if C.SERVEUR == "jellyfin" else plex_top_artistes(n)


def jellyfin_top_artistes(n):
    """Artistes les plus écoutés dans Jellyfin (ou Emby) sur la période : morceaux lus depuis la date de début, pondérés
    par leur nombre de lectures. Jellyfin ne garde que la DERNIÈRE date de lecture de chaque morceau : c'est une approximation."""
    from collections import Counter
    h = {"Authorization": f'MediaBrowser Token="{C.JELLYFIN_KEY}"', "X-Emby-Token": C.JELLYFIN_KEY}
    depuis = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - C.JOURS_ECOUTES * 86400))
    users = http_json(f"{C.JELLYFIN_URL}/Users", h, timeout=60) or []
    if C.JELLYFIN_USER:
        users = [u for u in users if u.get("Name", "").casefold() == C.JELLYFIN_USER.casefold()]
    c = Counter()
    for u in users:
        for page in range(40):                          # 40 x 500 morceaux au plus par utilisateur
            d = http_json(f"{C.JELLYFIN_URL}/Items?userId={u['Id']}&IncludeItemTypes=Audio&Recursive=true&Filters=IsPlayed"
                          f"&SortBy=DatePlayed&SortOrder=Descending&EnableUserData=true&EnableImages=false"
                          f"&StartIndex={page * 500}&Limit=500", h, timeout=180) or {}
            items, fini = d.get("Items", []), False
            for x in items:
                ud = x.get("UserData") or {}
                if str(ud.get("LastPlayedDate") or "")[:19] < depuis:
                    fini = True; break
                nom = (x.get("AlbumArtist") or (x.get("Artists") or [""])[0] or "").strip()
                if nom and cle(nom) not in ("variousartists", "various", "va", "artistesdivers"):
                    c[nom] += min(int(ud.get("PlayCount") or 1), 20)
            if fini or len(items) < 500:
                break
    return [nom for nom, _ in c.most_common(n)]


def plex_top_artistes(n):
    """Artistes les plus écoutés dans Plex (historique de lecture, titres de musique seulement) sur la période."""
    from collections import Counter
    depuis = int(time.time() - C.JOURS_ECOUTES * 86400)
    d = http_json(f"{C.PLEX_URL}/status/sessions/history/all?viewedAt>={depuis}&X-Plex-Container-Size=50000",
                  headers={"X-Plex-Token": C.PLEX_TOKEN}, timeout=180) or {}
    c = Counter()
    for x in (d.get("MediaContainer") or {}).get("Metadata", []):
        if x.get("type") != "track": continue
        nom = (x.get("grandparentTitle") or "").split(";")[0].strip()
        if nom and cle(nom) not in ("variousartists", "various", "va", "artistesdivers"):
            c[nom] += 1
    return [nom for nom, _ in c.most_common(n)]


# ------------------------------------------------------------------ ce que je possède
def possede():
    """(artistes, albums) déjà présents : Lidarr (albums avec fichiers ou en cours) + dossiers de MUSIQUE_LOCALE."""
    albums_mbid, noms = set(), set()
    artistes = [(a["id"], a["artistName"]) for a in lidarr("artist")]
    for i, (aid, nom) in enumerate(artistes, 1):          # artiste par artiste : la liste complète dépasse 256 Mo
        if i % 100 == 0:
            etat["progression"] = f"albums déjà possédés ({i}/{len(artistes)} artistes)"
        for a in lidarr(f"album?artistId={aid}"):
            avec = a.get("statistics", {}).get("trackFileCount", 0) > 0
            if avec or a.get("monitored"):
                albums_mbid.add(a["foreignAlbumId"])
            if avec:
                noms.add((cle(nom), cle(a["title"])))
    if os.path.isdir(MUSIQUE):
        for art in os.listdir(MUSIQUE):
            p = os.path.join(MUSIQUE, art)
            if os.path.isdir(p) and not art.startswith("@"):
                for alb in os.listdir(p):
                    if not alb.startswith("@"):
                        noms.add((cle(art), cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", alb))))
    return albums_mbid, noms


# ------------------------------------------------------------------ albums à ne jamais proposer (fichier CSV facultatif)
_exclus = {"mtime": None, "ids": set(), "noms": set()}


def albums_exclus() -> tuple[set, set]:
    """Albums du fichier ALBUMS_EXCLUS (CSV, séparateur « ; ») : identifiants MusicBrainz (colonne mb_album_id) et
    couples (artiste, album) normalisés (colonnes artiste/album, ou mb_artiste/mb_album). Relu quand il change."""
    import csv
    try:
        m = os.path.getmtime(ALBUMS_EXCLUS)
    except OSError:
        return _exclus["ids"], _exclus["noms"]
    if m != _exclus["mtime"]:
        ids, noms = set(), set()
        with open(ALBUMS_EXCLUS, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f, delimiter=";"):
                if r.get("mb_album_id"):
                    ids.add(r["mb_album_id"])
                for art, alb in ((r.get("mb_artiste"), r.get("mb_album")), (r.get("artiste"), r.get("album"))):
                    if art and alb:
                        noms.add((cle(art), cle(alb)))
        _exclus.update(mtime=m, ids=ids, noms=noms)
        log(f"albums exclus relus : {len(ids)} identifiants, {len(noms)} noms")
    return _exclus["ids"], _exclus["noms"]


def est_exclu(x: dict) -> bool:
    ids, noms = albums_exclus()
    return x["mbid"] in ids or (cle(x["artiste"]), cle(x["titre"])) in noms


# ------------------------------------------------------------------ MusicBrainz : release-group studio
def release_group(artiste, titre, mbid_lastfm):
    """Retourne {mbid, titre, annee, artiste_mbid, artiste} pour un album studio, ou None."""
    rg = None
    if mbid_lastfm:
        r = mb(f"release/{mbid_lastfm}?inc=release-groups+artist-credits")
        if r and r.get("release-group"):
            rg = r["release-group"]; rg.setdefault("artist-credit", r.get("artist-credit", []))
        if not rg:
            r = mb(f"release-group/{mbid_lastfm}?inc=artist-credits")
            if r and r.get("id"):
                rg = r
    if not rg:
        q = f'releasegroup:"{titre.replace(chr(34), "")}" AND artist:"{artiste.replace(chr(34), "")}"'
        r = mb("release-group?limit=10&query=" + urllib.parse.quote(q))
        for x in (r or {}).get("release-groups", []):
            noms = " ".join(c.get("name", "") + c.get("joinphrase", "") for c in x.get("artist-credit", []))
            if cle(x.get("title")) == cle(titre) and cle(artiste) in cle(noms):
                rg = x; break
    if not rg:
        return None
    if rg.get("primary-type") != "Album" or rg.get("secondary-types"):
        return None                                   # pas de compilation, live, single, bootleg…
    credit = rg.get("artist-credit") or [{}]
    art = credit[0].get("artist", {})
    return {"mbid": rg["id"], "titre": rg.get("title", titre), "annee": (rg.get("first-release-date") or "")[:4],
            "artiste_mbid": art.get("id", ""), "artiste": art.get("name", artiste)}


# ------------------------------------------------------------------ disponibilité FLAC (2026-12-14)
def dispo_flac(artiste, album):
    """Vrai si au moins une version lossless (>= 1 source) existe chez les indexeurs. Une recherche Prowlarr, en cache
    (14 j si trouvée, 7 j sinon)."""
    k = "flac:" + cle(artiste) + "|" + cle(album)
    v = cache_get(k, 14 * 86400)
    if v is not None and (v.get("ok") or time.time() - v.get("t", 0) < 7 * 86400):
        return v.get("ok")
    if C.QUALITE != "sans_perte" or not C.PROWLARR_KEY:
        return True
    try:
        ok = bool(versions_lossless(artiste, album, C.PROWLARR, C.PROWLARR_KEY, lambda *a: None, requetes_max=1))
    except Exception as e:
        log("dispo flac", artiste, album, e); return False
    cache_set(k, {"ok": ok, "t": time.time()})
    pause(2)                                    # ménager les indexeurs
    return ok


# ------------------------------------------------------------------ indice composite des albums (2026-12-14)
_notes = {"t": 0, "d": {"wd": {}, "pf": {}}}


def notes_fichier():
    try:
        t_ = os.path.getmtime(NOTES_FICHIER)
        if t_ != _notes["t"]:
            _notes.update(t=t_, d=lire_json(NOTES_FICHIER, {}))
    except OSError:                                 # pas encore calculé : pas de notes
        pass
    return _notes["d"]


def note_mb(mbid, reseau=False):
    """Note des membres MusicBrainz (sur 5) et nombre de votes ; sans réseau = cache seulement."""
    if not mbid:
        return None, 0
    url = f"release-group/{mbid}?inc=ratings"
    v = mb(url) if reseau else cache_get("mb:" + mb_url(url), 30 * 86400)
    r = (v or {}).get("rating") or {}
    return r.get("value"), r.get("votes-count") or 0


def indice(c):
    """Indice composite sur 10 (moyenne des critiques ; MusicBrainz pèse selon ses votes, 0,7 max) + détail pour la fiche."""
    d = notes_fichier(); det = []; somme = poids = 0.0
    for src, (n, brut) in (d.get("wd", {}).get(c.get("mbid")) or {}).items():
        det.append({"source": src, "note": n, "brut": brut}); somme += n; poids += 1
    p = d.get("pf", {}).get(cle(c.get("artiste")) + "|" + cle(c.get("titre")))
    if p and not any(x["source"] == "Pitchfork" for x in det):
        det.append({"source": "Pitchfork", "note": p[0], "brut": f"{p[0]}/10" + (f" ({p[2]})" if p[2] else "")}); somme += p[0]; poids += 1
    v, n = note_mb(c.get("mbid"))
    if v and n >= 2:
        w = min(n, 10) / 10 * 0.7
        det.append({"source": "MusicBrainz (membres)", "note": round(v * 2, 1), "brut": f"{v}/5 ({n} votes)"}); somme += v * 2 * w; poids += w
    if c.get("fans"):
        det.append({"source": "Deezer (popularité)", "note": None, "brut": f"{c['fans']:,} fans".replace(",", " ")})
    return (round(somme / poids, 1) if poids >= 0.7 else None), det


def rechauffer_notes(cartes):
    for i, c in enumerate(cartes, 1):
        try:
            note_mb(c.get("mbid"), reseau=True)
        except Exception as e:
            log("note musicbrainz", c.get("titre"), e)


NOUVEAUTES_MAX, NOUVEAUTES_JOURS = 30, 365


def nouveautes(mes, albums_mbid, noms, refus, demandes, vus):
    """Albums studio sortis depuis moins d'un an par les artistes que l'utilisateur écoute (Plex ou Jellyfin), disponibles en FLAC si demandé."""
    auj = datetime.date.today().isoformat()
    limite = (datetime.date.today() - datetime.timedelta(days=NOUVEAUTES_JOURS)).isoformat()
    cartes = []
    for i, a in enumerate(mes, 1):
        if len(cartes) >= NOUVEAUTES_MAX:
            break
        etat["progression"] = f"nouveautés de {a} ({i}/{len(mes)}) — {len(cartes)} trouvées"
        try:
            id_ = deezer_id(a)
            al = deezer(f"artist/{id_}/albums?limit=50", ttl=86400).get("data", []) if id_ else []
        except Exception as e:
            log("nouveautés deezer", a, e); continue
        for x in al:
            if x.get("record_type") != "album" or not (limite <= (x.get("release_date") or "") <= auj):
                continue
            try:
                rg = release_group(a, x["title"], "")
            except Exception as e:
                log("nouveautés musicbrainz", a, x["title"], e); continue
            if not rg or rg["mbid"] in vus or rg["mbid"] in albums_mbid or rg["mbid"] in refus \
                    or (cle(rg["artiste"]), cle(rg["titre"])) in noms or (cle(a), cle(rg["titre"])) in noms or est_exclu(rg):
                continue
            if not dispo_flac(rg["artiste"], rg["titre"]):
                continue
            vus.add(rg["mbid"])
            cartes.append({**rg, "score": 10.0, "parce_que": [a], "nouveaute": True, "flac": C.QUALITE == "sans_perte", "demande": rg["mbid"] in demandes, "fans": x.get("fans")})
    return cartes


# ------------------------------------------------------------------ calcul des recommandations
def calculer():
    if etat["en_cours"]:
        return
    if manquants():
        etat["erreur"] = "réglages incomplets : " + ", ".join(manquants())
        return
    etat.update(en_cours=True, erreur="", progression=f"lecture de vos écoutes {nom_serveur()}")
    try:
        mes = top_artistes(NB_TOP)
        if not mes:
            raise RuntimeError(f"aucune écoute trouvée dans {nom_serveur()} sur la période")
        mes_cles = {cle(n) for n in mes}
        score, parce_que, ids = defaultdict(float), defaultdict(list), {}
        for i, a in enumerate(mes, 1):
            etat["progression"] = f"artistes similaires {i}/{len(mes)}"
            try:
                id_ = deezer_id(a)
                sim = deezer(f"artist/{id_}/related?limit={NB_SIMILAIRES}").get("data", []) if id_ else []
            except Exception as e:
                log("similaires", a, e); continue
            for rang, s in enumerate(sim):
                if cle(s["name"]) in mes_cles:
                    continue
                score[s["name"]] += 1 - rang / max(len(sim), 1)          # le premier similaire compte le plus
                parce_que[s["name"]].append(a)
                ids[s["name"]] = s["id"]
        classes = sorted(score, key=lambda n: -score[n])
        etat["progression"] = "albums déjà possédés"
        albums_mbid, noms = possede()
        with verrou_db, db() as c:
            refus = {r["mbid"] for r in c.execute("SELECT mbid FROM refus")}
            demandes = {r["mbid"] for r in c.execute("SELECT mbid FROM demandes")}
        cartes = nouveautes(mes, albums_mbid, noms, refus, demandes, set())
        nb_nouv = len(cartes)
        for n, nom in enumerate(classes, 1):
            if len(cartes) >= C.RESERVE + nb_nouv:
                break
            etat["progression"] = f"albums de {nom} ({n}/{len(classes)}) — {len(cartes)} trouvés"
            try:
                tops = deezer_albums(ids[nom])
            except Exception as e:
                log("albums deezer", nom, e); continue
            pris = 0
            for titre in tops:
                if pris >= ALBUMS_PAR_ARTISTE:
                    break
                try:
                    rg = release_group(nom, titre, "")
                except Exception as e:
                    log("musicbrainz", nom, titre, e); continue
                if not rg or rg["mbid"] in {c["mbid"] for c in cartes}:
                    continue
                if rg["mbid"] in albums_mbid or rg["mbid"] in refus or (cle(rg["artiste"]), cle(rg["titre"])) in noms \
                        or (cle(nom), cle(rg["titre"])) in noms or est_exclu(rg):
                    continue
                if not dispo_flac(rg["artiste"], rg["titre"]):      # 2026-12-14 : on ne propose que ce qui existe en FLAC
                    continue
                pris += 1
                cartes.append({**rg, "score": round(score[nom], 3), "parce_que": parce_que[nom][:4],
                               "demande": rg["mbid"] in demandes, "flac": C.QUALITE == "sans_perte", "fans": FANS.get((ids[nom], cle(titre)))})
        etat["progression"] = "notes MusicBrainz des albums"
        rechauffer_notes(cartes)
        with verrou_db, db() as c:
            c.execute("INSERT OR REPLACE INTO reco VALUES (1, ?, ?)", (json.dumps(cartes), time.time()))
            c.execute("DELETE FROM selection")              # nouvelle réserve -> nouvelle sélection du jour
        etat["calcul"] = time.strftime("%Y-%m-%dT%H:%M")
        log(f"recommandations : {len(cartes)} albums")
    except Exception as e:
        etat["erreur"] = f"{type(e).__name__}: {e}"
        log("ERREUR calcul", traceback.format_exc())
    finally:
        etat.update(en_cours=False, progression="")


# ------------------------------------------------------------------ sélection du jour (rotation)
def selection_du_jour():
    """AFFICHES albums tirés dans la réserve : on garde ceux affichés depuis moins de ROTATION_J jours,
    on met en pause PAUSE_J jours ceux affichés depuis plus longtemps sans réaction, on complète au hasard
    (pondéré par le score, graine = date du jour)."""
    jour = datetime.date.today().isoformat()
    with verrou_db, db() as c:
        r = c.execute("SELECT json FROM selection WHERE jour = ?", (jour,)).fetchone()
        if r:
            return json.loads(r["json"])
        reco = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        reserve = json.loads(reco["json"]) if reco else []
        refus = {x["mbid"] for x in c.execute("SELECT mbid FROM refus")}
        dem = {x["mbid"] for x in c.execute("SELECT mbid FROM demandes")}
        vues = {x["mbid"]: dict(x) for x in c.execute("SELECT * FROM vues")}
        now = time.time()
        garder, libres = [], []
        for x in reserve:
            if x["mbid"] in refus or x["mbid"] in dem or est_exclu(x):
                continue
            v = vues.get(x["mbid"])
            if v and v["pause_jusqua"] and v["pause_jusqua"] > now:
                continue
            if v and v["premiere"] and now - v["premiere"] < ROTATION_J * 86400:
                garder.append(x)
            elif v and v["premiere"] and not (v["pause_jusqua"] and v["pause_jusqua"] <= now):
                c.execute("UPDATE vues SET pause_jusqua = ?, premiere = NULL WHERE mbid = ?", (now + PAUSE_J * 86400, x["mbid"]))
            else:
                libres.append(x)
        hasard = random.Random(jour)
        libres.sort(key=lambda x: -hasard.random() ** (1 / max(x.get("score", 0.01), 0.01)))
        choix = garder[:C.AFFICHES]
        par_artiste = defaultdict(int)
        for x in choix:
            par_artiste[x["artiste"]] += 1
        for x in libres:
            if len(choix) >= C.AFFICHES:
                break
            if par_artiste[x["artiste"]] < 2:            # pas plus de 2 albums du même artiste à la fois
                choix.append(x); par_artiste[x["artiste"]] += 1
        for x in choix:
            v = vues.get(x["mbid"])
            if not v or not v["premiere"]:
                c.execute("INSERT OR REPLACE INTO vues VALUES (?, ?, ?, NULL)", (x["mbid"], now, now))
            else:
                c.execute("UPDATE vues SET derniere = ? WHERE mbid = ?", (now, x["mbid"]))
        choix.sort(key=lambda x: -x.get("score", 0))
        c.execute("DELETE FROM selection")
        c.execute("INSERT INTO selection VALUES (?, ?)", (jour, json.dumps(choix)))
    return choix


# ------------------------------------------------------------------ pages
def cartes_avec_statut():
    sel = selection_du_jour()
    with verrou_db, db() as c:
        r = c.execute("SELECT json FROM reco WHERE id = 1").fetchone()
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT * FROM demandes")}
        refus = {x["mbid"] for x in c.execute("SELECT mbid FROM refus")}
    reserve = {x["mbid"]: x for x in (json.loads(r["json"]) if r else [])}
    cartes = [x for x in sel if x["mbid"] not in refus and not est_exclu(x)]
    for x in cartes:
        d = dem.get(x["mbid"])
        x["statut"] = d["statut"] if d else ""
        x["detail"] = d["detail"] if d and d["statut"] != "demandé" else ""
    # les demandes passées qui ne sont plus dans les recommandations restent visibles en haut
    demandes = []
    for d in sorted(dem.values(), key=lambda d: -d["ts"]):
        if (d.get("origine") or "decouverte") != "decouverte":
            continue
        base = reserve.get(d["mbid"], {"mbid": d["mbid"], "artiste": d["artiste"], "titre": d["album"], "annee": "", "parce_que": []})
        demandes.append({**base, "statut": d["statut"], "detail": d["detail"] if d["statut"] != "demandé" else "", "quand": d["ts"]})
    for x in cartes + demandes:
        x["note"], x["notes"] = indice(x)
    return [x for x in cartes if not x["statut"]], demandes
