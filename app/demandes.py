"""Demandes d'albums à Lidarr, suivi des téléchargements, liste de souhaits."""
import os, re, threading, time
import urllib.error, urllib.parse, urllib.request

import config as C
from config import MUSIQUE
from base import cle, db, log, verrou_db, verrou_lidarr
from services import lidarr, mb
from notifications import T, notifier
from secours import recherche_secours, suite_suspecte


def verifier_prise(d, hist=None):
    """Si la version prise pour cette demande est un autre tome -> « mauvais album » (téléchargement laissé)."""
    hist = hist if hist is not None else lidarr("history?pageSize=200&sortKey=date&sortDirection=descending")["records"]
    debut = (d.get("debut") or "")[:19]
    for h in hist:
        if h["eventType"] == "grabbed" and h.get("albumId") == d["lidarr_album_id"] and h["date"] >= debut \
                and suite_suspecte(d["album"], h["sourceTitle"]):
            maj_demande(d["mbid"], statut="mauvais album", detail=f"version prise = autre tome : {h['sourceTitle'][:70]} (laissée dans qBittorrent)")
            log("MAUVAIS ALBUM", d["artiste"], d["album"], "->", h["sourceTitle"])
            demonitorer(d)
            return True
    return False


# ------------------------------------------------------------------ demandes vers Lidarr
COLONNES_MODIFIABLES = {"artiste_mbid", "lidarr_artiste_id", "lidarr_album_id", "statut", "detail", "ts", "maj", "retire"}


def maj_demande(mbid: str, **champs) -> None:
    """Met à jour une demande. Seuls les noms de colonnes de la liste ci-dessus peuvent entrer dans la requête ;
    les valeurs passent toujours en paramètres (?)."""
    inconnus = set(champs) - COLONNES_MODIFIABLES
    if inconnus:
        raise ValueError(f"colonnes inconnues : {sorted(inconnus)}")
    champs["maj"] = time.time()
    affectations = ", ".join(f"{k} = ?" for k in champs)
    with verrou_db, db() as c:
        avant = c.execute("SELECT statut, artiste, album FROM demandes WHERE mbid = ?", (mbid,)).fetchone()
        c.execute("UPDATE demandes SET " + affectations + " WHERE mbid = ?", (*champs.values(), mbid))
    st = champs.get("statut")
    if avant and st != avant["statut"]:
        if st == "disponible":
            notifier("album", T("🎵 Album disponible", "🎵 Album available"), f"{avant['artiste']} — {avant['album']}")
        elif st == "introuvable":
            notifier("introuvable", T("Album introuvable", "Album not found"), f"{avant['artiste']} — {avant['album']}")


def demander(carte):
    mbid = carte["mbid"]
    with verrou_db, db() as c:
        c.execute("INSERT OR REPLACE INTO demandes (mbid, artiste, album, artiste_mbid, lidarr_artiste_id, lidarr_album_id, "
                  "statut, detail, ts, maj, origine, annee, type, retire) VALUES (?, ?, ?, ?, NULL, NULL, 'en préparation', '', ?, ?, ?, ?, ?, 0)",
                  (mbid, carte["artiste"], carte["titre"], carte["artiste_mbid"], time.time(), time.time(),
                   carte.get("origine", "decouverte"), carte.get("annee", ""), carte.get("type", "")))
    threading.Thread(target=_demander, args=(carte,), daemon=True).start()


def attendre_lidarr(artiste_id):
    """F1 : attend la fin des commandes Lidarr en cours sur cet artiste (ajout, rafraîchissement, analyse)."""
    for _ in range(90):
        actives = [c for c in lidarr("command") if c.get("status") in ("queued", "started")
                   and (c.get("body", {}).get("artistId") == artiste_id or artiste_id in (c.get("body", {}).get("artistIds") or []))]
        if not actives:
            break
        time.sleep(5)
    time.sleep(10)


def nettoyer_piege(artiste_id, garder):
    """F2 : décoche les albums cochés par le piège chez un artiste NON surveillé (sans danger : rien n'est cherché)."""
    if lidarr(f"artist/{artiste_id}")["monitored"]:
        return []
    cibles = [x for x in lidarr(f"album?artistId={artiste_id}") if x["monitored"] and x["id"] not in garder]
    if cibles:
        lidarr("album/monitor", "PUT", {"albumIds": [x["id"] for x in cibles], "monitored": False})
        log("piège décoché :", len(cibles), "album(s) chez l'artiste", artiste_id)
    return [x["title"] for x in cibles]


def _demander(carte):
    mbid = carte["mbid"]
    trouve = lambda aid: next((x for x in lidarr(f"album?artistId={aid}") if x["foreignAlbumId"] == mbid), None)
    try:
        with verrou_lidarr:
            artistes = {a["foreignArtistId"]: a for a in lidarr("artist")}
            art = artistes.get(carte["artiste_mbid"])
            if not art:
                look = lidarr("artist/lookup?term=" + urllib.parse.quote("lidarr:" + carte["artiste_mbid"]))
                if not look:
                    raise RuntimeError("artiste introuvable dans Lidarr")
                a = look[0]
                a.update({"qualityProfileId": C.PROFIL_QUALITE, "metadataProfileId": carte.get("profil_meta", C.PROFIL_META), "rootFolderPath": C.RACINE,
                          "monitored": False, "monitorNewItems": "none",
                          "addOptions": {"monitor": "none", "searchForMissingAlbums": False}})
                art = lidarr("artist", "POST", a)
                log("artiste ajouté", art["artistName"], art["id"])
                time.sleep(5)
                attendre_lidarr(art["id"])                    # F1 : laisser Lidarr finir l'ajout
            alb = trouve(art["id"])
            if not alb:                                       # F3 : rafraîchissement ciblé, artiste NON surveillé
                if lidarr(f"artist/{art['id']}")["monitored"]:
                    raise RuntimeError("album inconnu de Lidarr et artiste occupé (autre demande en cours) : réessayez plus tard")
                maj_demande(mbid, detail="mise à jour de la discographie dans Lidarr…")
                if carte.get("profil_meta") and art.get("metadataProfileId") != carte["profil_meta"]:
                    a = lidarr(f"artist/{art['id']}")             # EP / live / compilation : profil élargi pour CET artiste
                    a["metadataProfileId"] = carte["profil_meta"]
                    lidarr(f"artist/{art['id']}", "PUT", a)
                lidarr("command", "POST", {"name": "RefreshArtist", "artistId": art["id"]})
                time.sleep(5)
                attendre_lidarr(art["id"])
                alb = trouve(art["id"])
            if not alb:
                raise RuntimeError("album inconnu de Lidarr, même après mise à jour de l'artiste")
            maj_demande(mbid, lidarr_artiste_id=art["id"], lidarr_album_id=alb["id"])
            with verrou_db, db() as c:
                autorises = {r["lidarr_album_id"] for r in c.execute(
                    "SELECT lidarr_album_id FROM demandes WHERE lidarr_artiste_id = ? AND mbid != ? AND statut IN ('en préparation', 'demandé', 'en téléchargement')",
                    (art["id"], mbid))}
            nettoyer_piege(art["id"], autorises)                  # F2
            autres = [x["title"] for x in lidarr(f"album?artistId={art['id']}") if x["monitored"] and x["id"] not in autorises | {alb["id"]}]
            if autres:
                raise RuntimeError("d'autres albums de cet artiste sont surveillés (courses de nuit ?) : " + ", ".join(autres[:5]))
            for essai in range(2):
                a = lidarr(f"artist/{art['id']}")
                a["monitored"] = True; a["monitorNewItems"] = "none"
                lidarr(f"artist/{art['id']}", "PUT", a)
                lidarr("album/monitor", "PUT", {"albumIds": [alb["id"]], "monitored": True})
                time.sleep(20)                                     # contrôle différé
                if lidarr(f"album/{alb['id']}")["monitored"] and lidarr(f"artist/{art['id']}")["monitored"]:
                    break
                log("Lidarr a décoché l'album ou l'artiste après coup, nouvelle tentative", carte["titre"])
                attendre_lidarr(art["id"])
            else:
                raise RuntimeError("l'album ne reste pas surveillé dans Lidarr")
            surv = {x["id"] for x in lidarr(f"album?artistId={art['id']}") if x["monitored"]}
            if surv - autorises - {alb["id"]} or lidarr(f"artist/{art['id']}")["monitorNewItems"] != "none":
                lidarr("album/monitor", "PUT", {"albumIds": list(surv - autorises), "monitored": False})
                raise RuntimeError("contrôle avant recherche échoué : d'autres albums se sont retrouvés surveillés (annulé)")
            debut = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
            cmd = lidarr("command", "POST", {"name": "AlbumSearch", "albumIds": [alb["id"]]})
        maj_demande(mbid, statut="demandé", detail=debut)
        log("demande lancée", carte["artiste"], carte["titre"])
        for _ in range(24):                                       # vérifier ce qui a été pris (autre tome ?)
            time.sleep(5)
            if lidarr(f"command/{cmd['id']}")["status"] in ("completed", "failed", "aborted"):
                break
        d = {"mbid": mbid, "artiste": carte["artiste"], "album": carte["titre"], "debut": debut,
             "lidarr_album_id": alb["id"], "lidarr_artiste_id": art["id"]}
        if not verifier_prise(d) and C.PROWLARR_KEY:                 # rien de pris ? recherche de secours (titre simplifié)
            hist = lidarr("history?pageSize=100&sortKey=date&sortDirection=descending")["records"]
            if not any(h["eventType"] == "grabbed" and h.get("albumId") == alb["id"] and h["date"] >= debut for h in hist):
                if recherche_secours(carte["artiste"], carte["titre"], C.PROWLARR, C.PROWLARR_KEY,
                                     lambda p, x: lidarr(p, "POST", x), lambda m: log(m), lambda p: lidarr(p)):
                    time.sleep(15)
                    verifier_prise(d)
    except Exception as e:
        maj_demande(mbid, statut="erreur", detail=str(e)[:300])
        log("ERREUR demande", carte["artiste"], carte["titre"], e)


def demonitorer(d):
    lidarr("album/monitor", "PUT", {"albumIds": [d["lidarr_album_id"]], "monitored": False})
    with verrou_db, db() as c:
        autres = c.execute("SELECT COUNT(*) FROM demandes WHERE lidarr_artiste_id = ? AND mbid != ? AND statut IN ('demandé', 'en téléchargement')",
                           (d["lidarr_artiste_id"], d["mbid"])).fetchone()[0]
    # l'artiste n'est dé-surveillé que si plus AUCUN album n'est surveillé chez lui (ex. courses de nuit en cours)
    encore = any(x["monitored"] for x in lidarr(f"album?artistId={d['lidarr_artiste_id']}"))
    if not autres and not encore:
        a = lidarr(f"artist/{d['lidarr_artiste_id']}")
        a["monitored"] = False; a["monitorNewItems"] = "none"
        lidarr(f"artist/{d['lidarr_artiste_id']}", "PUT", a)


def suivre():
    """Statut des demandes : demandé -> en téléchargement -> disponible (ou introuvable)."""
    with verrou_db, db() as c:
        ds = [dict(r) for r in c.execute("SELECT * FROM demandes WHERE statut IN ('demandé', 'en téléchargement')")]
    if not ds:
        return
    file = {r["albumId"]: r for r in lidarr("queue?pageSize=500")["records"]}
    hist = lidarr("history?pageSize=500&sortKey=date&sortDirection=descending")["records"]
    for d in ds:
        try:
            if d["statut"] == "demandé" and verifier_prise({**d, "debut": d["detail"]}, hist):
                continue
            alb = lidarr(f"album/{d['lidarr_album_id']}")
            st = alb.get("statistics", {})
            avec, total = st.get("trackFileCount", 0), st.get("trackCount", 0)
            prises = [h for h in hist if h.get("albumId") == d["lidarr_album_id"] and h["eventType"] == "grabbed" and h["date"] >= d["detail"][:19]]
            # Disponible = album COMPLET, ou au moins un téléchargement arrivé depuis la demande.
            # Des pistes déjà là avant la demande (album « à compléter ») ne suffisent pas (défaut corrigé le 2026-12-03).
            if avec > 0 and d["lidarr_album_id"] not in file and (avec >= total or prises or d["statut"] == "en téléchargement"):
                maj_demande(d["mbid"], statut="disponible", detail=f"{avec}/{total} pistes")
                demonitorer(d)
            elif d["lidarr_album_id"] in file:
                q = file[d["lidarr_album_id"]]
                pct = 100 - round(100 * q.get("sizeleft", 0) / q["size"]) if q.get("size") else 0
                maj_demande(d["mbid"], statut="en téléchargement", detail=f"{pct} %")
            else:
                if not prises and time.time() - d["maj"] > 600 and d["statut"] == "demandé":
                    maj_demande(d["mbid"], statut="introuvable", detail=(f"toujours {avec}/{total} pistes : " if avec else "") + "aucune version lossless trouvée sur les indexeurs")
                    demonitorer(d)
                elif d["statut"] == "en téléchargement":    # téléchargement retiré (bloqué / liste noire) sans aucun fichier
                    maj_demande(d["mbid"], statut="introuvable", detail="téléchargement retiré (bloqué), aucune autre version")
                    demonitorer(d)
        except Exception as e:
            log("suivi", d["artiste"], d["album"], e)


# ------------------------------------------------------------------ liste de souhaits
MBID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
EN_COURS = ("en préparation", "demandé", "en téléchargement")


def chercher_artistes(q):
    """Recherche d'artistes : Lidarr (mêmes identifiants) + une requête MusicBrainz pour pays et années ; MusicBrainz seul en secours."""
    res, ordre = {}, []
    try:
        dans = {a["foreignArtistId"]: a["id"] for a in lidarr("artist")}
        for a in lidarr("artist/lookup?term=" + urllib.parse.quote(q))[:15]:
            m = a.get("foreignArtistId")
            if not m or m in res:
                continue
            ordre.append(m)
            res[m] = {"mbid": m, "nom": a.get("artistName", ""), "description": a.get("disambiguation") or "",
                      "resume": (a.get("overview") or "")[:220], "type": a.get("artistType") or "",
                      "dans_lidarr": m in dans, "pays": "", "annees": ""}
    except Exception as e:
        log("souhaits : recherche Lidarr impossible, MusicBrainz seul :", e)
    try:
        for a in mb("artist?limit=15&query=" + urllib.parse.quote(q), ttl=86400).get("artists", []):
            m = a["id"]
            vie = a.get("life-span") or {}
            debut, fin = (vie.get("begin") or "")[:4], (vie.get("end") or "")[:4]
            annees = f"{debut}–{fin}" if debut and fin else (f"depuis {debut}" if debut and not vie.get("ended") else debut)
            info = {"pays": a.get("country") or (a.get("area") or {}).get("name", ""), "annees": annees}
            if m in res:
                res[m].update(info)
                if not res[m]["description"]:
                    res[m]["description"] = a.get("disambiguation") or ""
            elif len(ordre) < 15 and int(a.get("score", 0)) >= 60:
                ordre.append(m)
                res[m] = {"mbid": m, "nom": a.get("name", ""), "description": a.get("disambiguation") or "", "resume": "",
                          "type": a.get("type") or "", "dans_lidarr": False, **info}
    except Exception as e:
        log("souhaits : recherche MusicBrainz impossible :", e)
    return [res[m] for m in ordre]


TYPES_TOUT = {"Live", "Compilation", "Soundtrack", "Remix", "Mixtape/Street", "DJ-mix"}


def discographie(artiste_mbid, tout=False):
    """Albums (release-groups) d'un artiste depuis MusicBrainz, avec leur statut (possédé, demandé, disponible)."""
    groupes, offset = [], 0
    while True:
        r = mb(f"release-group?artist={artiste_mbid}&release-group-status=website-default&limit=100&offset={offset}", ttl=7 * 86400)   # disques officiels seulement (pas de bootlegs)
        groupes += r.get("release-groups", [])
        offset += 100
        if offset >= int(r.get("release-group-count", 0)) or offset >= 500:
            break
    nom = ""
    try:
        nom = mb(f"artist/{artiste_mbid}", ttl=30 * 86400).get("name", "")
    except (OSError, ValueError) as e:              # nom facultatif : la discographie s'affiche quand même
        log("souhaits : nom de l'artiste", artiste_mbid, e)
    # ce que je possède déjà : albums Lidarr avec fichiers + dossiers de Musique-FLAC au nom de l'artiste
    possedes_mbid, possedes_noms = set(), set()
    try:
        art = next((a for a in lidarr("artist") if a["foreignArtistId"] == artiste_mbid), None)
        if art:
            nom = nom or art["artistName"]
            for a in lidarr(f"album?artistId={art['id']}"):
                if a.get("statistics", {}).get("trackFileCount", 0) > 0:
                    possedes_mbid.add(a["foreignAlbumId"]); possedes_noms.add(cle(a["title"]))
    except Exception as e:
        log("souhaits : Lidarr indisponible pour les statuts :", e)
    if os.path.isdir(MUSIQUE) and nom:
        for d in os.listdir(MUSIQUE):
            if cle(d) == cle(nom) and os.path.isdir(os.path.join(MUSIQUE, d)):
                possedes_noms |= {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))}
    with verrou_db, db() as c:
        dem = {r["mbid"]: dict(r) for r in c.execute("SELECT mbid, statut, detail FROM demandes")}
    albums = []
    for g in groupes:
        prim, sec = g.get("primary-type"), g.get("secondary-types") or []
        if tout:
            if prim not in ("Album", "EP") or (set(sec) - TYPES_TOUT):
                continue
        elif prim != "Album" or sec:
            continue
        etiquette = " · ".join(sec) if sec else prim
        d = dem.get(g["id"])
        statut = "possede" if (g["id"] in possedes_mbid or cle(g["title"]) in possedes_noms) else (d["statut"] if d else "")
        albums.append({"mbid": g["id"], "titre": g["title"], "annee": (g.get("first-release-date") or "")[:4],
                       "type": etiquette, "studio": prim == "Album" and not sec, "statut": statut,
                       "detail": d["detail"] if d and d["statut"] not in ("demandé",) else ""})
    albums.sort(key=lambda a: (bool(a["annee"]), a["annee"]), reverse=True)     # plus récents d'abord, sans date à la fin
    return {"artiste": nom, "mbid": artiste_mbid, "albums": albums}


def chercher_albums(q):
    """Recherche d'albums par titre (et nom d'artiste) dans MusicBrainz, avec le même statut que la discographie."""
    termes = re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', " ", q).strip()
    requete = f"(artist:({termes}) AND releasegroup:({termes})) OR releasegroup:({termes})"
    r = mb("release-group?limit=100&query=" + urllib.parse.quote(requete), ttl=86400)
    with verrou_db, db() as c:
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT mbid, statut, detail FROM demandes")}
    dossiers = {}
    if os.path.isdir(MUSIQUE):
        dossiers = {cle(d): d for d in os.listdir(MUSIQUE)}
    possedes_par_artiste = {}
    albums = []
    for g in r.get("release-groups", []):
        prim, sec = g.get("primary-type"), g.get("secondary-types") or []
        if prim not in ("Album", "EP") or (set(sec) - TYPES_TOUT) or int(g.get("score", 0)) < 50:
            continue
        credit = (g.get("artist-credit") or [{}])[0]
        art = credit.get("artist") or {}
        if not art.get("id"):
            continue
        nom = art.get("name", "")
        if nom not in possedes_par_artiste:
            d = dossiers.get(cle(nom))
            possedes_par_artiste[nom] = {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))} if d else set()
        dd = dem.get(g["id"])
        statut = "possede" if cle(g["title"]) in possedes_par_artiste[nom] else (dd["statut"] if dd else "")
        albums.append({"mbid": g["id"], "titre": g["title"], "artiste": nom, "artiste_mbid": art["id"],
                       "annee": (g.get("first-release-date") or "")[:4], "type": " · ".join(sec) if sec else prim,
                       "studio": prim == "Album" and not sec, "statut": statut,
                       "detail": dd["detail"] if dd and dd["statut"] not in ("demandé",) else "", "_editions": int(g.get("count", 0) or 0)})
    # tri : l'artiste nommé dans la recherche d'abord, « Various Artists » en dernier, puis l'ordre de MusicBrainz
    mots_q = set(cle(q).split())
    def rang(a):
        mots_a, mots_t = set(cle(a["artiste"]).split()), set(cle(a["titre"]).split())
        artiste_nomme = bool(mots_a) and mots_a <= mots_q
        reste = mots_q - mots_a if artiste_nomme else mots_q          # ce qui reste de la recherche = le titre cherché
        titre_exact = bool(mots_t) and mots_t == reste
        return (0 if titre_exact else 1, 0 if artiste_nomme else 1, 1 if a["artiste"] == "Various Artists" else 0,
                0 if a["studio"] else 1, -a["_editions"])
    albums.sort(key=rang)
    for a in albums:
        a.pop("_editions", None)
    return albums[:25]


def chercher_morceaux(q):
    """Recherche par titre de morceau (et artiste) : renvoie les albums qui contiennent ce morceau (MusicBrainz recordings)."""
    termes = re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', " ", q).strip()
    requete = f"(artist:({termes}) AND recording:({termes})) OR recording:({termes})"
    r = mb("recording?limit=100&query=" + urllib.parse.quote(requete), ttl=86400)
    with verrou_db, db() as c:
        dem = {x["mbid"]: dict(x) for x in c.execute("SELECT mbid, statut, detail FROM demandes")}
    dossiers = {cle(d): d for d in os.listdir(MUSIQUE)} if os.path.isdir(MUSIQUE) else {}
    possedes_par_artiste, groupes = {}, {}
    for rec in r.get("recordings", []):
        if int(rec.get("score", 0)) < 60:
            continue
        for rel in rec.get("releases", []):
            g = rel.get("release-group") or {}
            prim, sec = g.get("primary-type"), g.get("secondary-types") or []
            if not g.get("id") or prim not in ("Album", "EP", "Single") or (set(sec) - TYPES_TOUT):
                continue
            credit = (rel.get("artist-credit") or rec.get("artist-credit") or [{}])[0]
            art = credit.get("artist") or {}
            if not art.get("id"):
                continue
            annee = (rel.get("date") or "")[:4]
            x = groupes.get(g["id"])
            if x:
                x["_editions"] += 1
                if annee and (not x["annee"] or annee < x["annee"]):
                    x["annee"] = annee
                continue
            nom = art.get("name", "")
            groupes[g["id"]] = {"mbid": g["id"], "titre": g.get("title", ""), "artiste": nom, "artiste_mbid": art["id"],
                                "annee": annee, "type": " · ".join(sec) if sec else prim, "studio": prim == "Album" and not sec,
                                "morceau": rec.get("title", ""), "_prim": prim, "_score": int(rec.get("score", 0)), "_editions": 1}
    albums = list(groupes.values())
    if any(a["_prim"] != "Single" for a in albums):              # les singles seulement si le morceau n'est sur aucun album/EP
        albums = [a for a in albums if a["_prim"] != "Single"]
    for a in albums:
        nom = a["artiste"]
        if nom not in possedes_par_artiste:
            d = dossiers.get(cle(nom))
            possedes_par_artiste[nom] = {cle(re.sub(r"\s*\((19|20)\d\d\)\s*$", "", x)) for x in os.listdir(os.path.join(MUSIQUE, d))} if d else set()
        dd = dem.get(a["mbid"])
        a["statut"] = "possede" if cle(a["titre"]) in possedes_par_artiste[nom] else (dd["statut"] if dd else "")
        a["detail"] = dd["detail"] if dd and dd["statut"] not in ("demandé",) else ""
    mots_q = set(cle(q).split())
    def rang(a):
        mots_a = set(cle(a["artiste"]).split())
        artiste_nomme = bool(mots_a) and mots_a <= mots_q
        ordre_type = {"Album": 0, "EP": 1, "Single": 2}.get(a["_prim"], 3)
        return (0 if artiste_nomme else 1, 1 if a["artiste"] == "Various Artists" else 0, 0 if a["studio"] else 1,
                ordre_type, -a["_score"], a["annee"] or "9999", -a["_editions"])
    albums.sort(key=rang)
    for a in albums:
        for k in ("_prim", "_score", "_editions"):
            a.pop(k, None)
    return albums[:25]


def ma_liste():
    with verrou_db, db() as c:
        rows = [dict(r) for r in c.execute("SELECT mbid, artiste, album, annee, type, statut, detail, ts FROM demandes "
                                           "WHERE origine = 'souhaits' AND COALESCE(retire, 0) = 0 ORDER BY ts DESC")]
    for r in rows:
        r["titre"] = r.pop("album")
        if r["statut"] == "demandé":
            r["detail"] = ""
    return rows


def retirer(mbid, arreter):
    with verrou_db, db() as c:
        r = c.execute("SELECT * FROM demandes WHERE mbid = ? AND origine = 'souhaits'", (mbid,)).fetchone()
    if not r:
        return 404, "album absent de la liste"
    d = dict(r)
    if d["statut"] == "en préparation":
        return 409, "envoi à Lidarr en cours : réessayez dans une minute"
    if arreter and d["statut"] in ("demandé", "en téléchargement") and d["lidarr_album_id"]:
        demonitorer(d)                      # décoche l'album (et l'artiste s'il n'a plus rien de surveillé) — aucun fichier supprimé
        maj_demande(mbid, statut="retiré", retire=1, detail="surveillance arrêtée")
        return 200, "retiré, surveillance arrêtée"
    maj_demande(mbid, retire=1)             # masqué ; le suivi continue jusqu'à l'arrivée de l'album
    return 200, "retiré de la liste"
