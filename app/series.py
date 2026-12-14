"""Découverte — onglet Séries : propositions de séries à partir de celles que tu as déjà (Plex ou Jellyfin).

Les recommandations viennent de TMDB (clé gratuite, réglée dans la page) ; les séries choisies sont ajoutées à Sonarr.
Rien n'est « scrapé » : uniquement l'API officielle de TMDB, de Plex/Jellyfin et de Sonarr."""
import collections, json, os, threading, time, urllib.parse, urllib.request

CFG = {}            # rempli par app.py : adresses, clés, fichier de sortie…
etat = {"en_cours": False, "erreur": ""}
API = os.environ.get("TMDB_API", "https://api.themoviedb.org/3/")   # modifiable pour les tests
TTL = 30 * 86400                                # une fiche TMDB est relue au bout de 30 jours
GRAINES = 40                                    # séries possédées utilisées comme point de départ
ECART_J = 183                                   # « Recharger » : les séries non demandées sont écartées 6 mois
_verrou = threading.Lock()


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "séries :", *a, flush=True)


def _json(url, headers=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": CFG.get("ua", "Decouverte"), "Accept": "application/json", **(headers or {})})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read() or b"null")


def tmdb(chemin, cle=None, **params):
    """Appel à TMDB. Accepte la « clé d'API » (courte) ou le « jeton d'accès en lecture » (long)."""
    cle = cle or CFG.get("tmdb_cle", "")
    h = {}
    if len(cle) > 40:
        h["Authorization"] = f"Bearer {cle}"
    else:
        params["api_key"] = cle
    params.setdefault("language", CFG.get("langue", "fr-FR"))
    return _json(f"{API}{chemin}?{urllib.parse.urlencode(params)}", h, timeout=30)


def _cache(nom, chemin, **params):
    d = os.path.join(CFG["data"], "series-cache")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, nom)
    if os.path.exists(f) and time.time() - os.path.getmtime(f) < TTL:
        try:
            return json.load(open(f, encoding="utf-8"))
        except Exception:
            pass
    try:
        x = tmdb(chemin, **params)
    except Exception as e:
        log("TMDB", chemin, type(e).__name__)
        try:
            return json.load(open(f, encoding="utf-8"))
        except Exception:
            return None
    json.dump(x, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    return x


def sonarr(chemin, methode="GET", donnees=None):
    req = urllib.request.Request(f"{CFG['sonarr_url']}/api/v3/{chemin}", method=methode,
                                 headers={"X-Api-Key": CFG["sonarr_cle"], "Accept": "application/json", "Content-Type": "application/json"},
                                 data=json.dumps(donnees).encode() if donnees is not None else None)
    b = urllib.request.urlopen(req, timeout=60).read()
    return json.loads(b) if b else None


# ------------------------------------------------------------------ séries possédées
def possedees():
    return _jellyfin() if CFG.get("serveur") == "jellyfin" else _plex()


def _id(v):
    v = str(v or "")
    return int(v) if v.isdigit() else None


def _plex():
    get = lambda p: _json(CFG["plex_url"] + p, {"X-Plex-Token": CFG["plex_token"]}, timeout=120)["MediaContainer"]
    res = []
    for s in get("/library/sections").get("Directory", []):
        if s.get("type") != "show":
            continue
        for m in get(f"/library/sections/{s['key']}/all?type=2&includeGuids=1").get("Metadata", []):
            g = {x["id"].split("://")[0]: x["id"].split("://")[1] for x in m.get("Guid", []) if "://" in x["id"]}
            res.append({"titre": m.get("title"), "tmdb": _id(g.get("tmdb")), "tvdb": _id(g.get("tvdb")),
                        "vus": m.get("viewedLeafCount", 0)})
    return res


def _jellyfin():
    cle = CFG["jellyfin_cle"]
    get = lambda p: _json(CFG["jellyfin_url"] + p, {"Authorization": f'MediaBrowser Token="{cle}"', "X-Emby-Token": cle}, timeout=180)
    tous = get("/Users") or []
    admin = next((u for u in tous if (u.get("Policy") or {}).get("IsAdministrator")), tous[0] if tous else None)
    if not admin:
        return []
    choisi = (CFG.get("jellyfin_utilisateur") or "").casefold()
    vus = collections.Counter()
    for u in tous:
        if choisi and u.get("Name", "").casefold() != choisi:
            continue
        for x in (get(f"/Items?userId={u['Id']}&Recursive=true&IncludeItemTypes=Episode&Filters=IsPlayed"
                      f"&Fields=SeriesId&EnableImages=false") or {}).get("Items", []):
            vus[x.get("SeriesId")] += 1
    res = []
    for x in (get(f"/Items?userId={admin['Id']}&Recursive=true&IncludeItemTypes=Series&Fields=ProviderIds&EnableImages=false") or {}).get("Items", []):
        p = x.get("ProviderIds") or {}
        res.append({"titre": x.get("Name"), "tmdb": _id(p.get("Tmdb")), "tvdb": _id(p.get("Tvdb")), "vus": vus[x["Id"]]})
    return res


# ------------------------------------------------------------------ calcul des propositions
def ecartees():
    try:
        return set(json.load(open(os.path.join(CFG["data"], "series-ecartees.json"), encoding="utf-8")))
    except Exception:
        return set()


def ecarter(tmdb_id):
    with _verrou:
        e = ecartees() | {int(tmdb_id)}
        json.dump(sorted(e), open(os.path.join(CFG["data"], "series-ecartees.json"), "w"))


def recalculer(recharger=False):
    """recharger : bouton « Recharger » ; les séries proposées et non demandées sont écartées pendant ECART_J jours."""
    if etat["en_cours"]:
        return
    etat.update(en_cours=True, erreur="")
    try:
        _recalculer(recharger)
    except Exception as e:
        etat["erreur"] = f"{type(e).__name__} : {e}"[:200]
        log("calcul impossible", etat["erreur"])
    finally:
        etat["en_cours"] = False


def _recalculer(recharger=False):
    t0 = time.time()
    mes = possedees()
    a_moi = {s["tmdb"] for s in mes if s["tmdb"]}
    tvdb_a_moi = {s["tvdb"] for s in mes if s["tvdb"]} | {s["tvdbId"] for s in sonarr("series") or []}
    f_deja = os.path.join(CFG["data"], "series-deja-proposees.json")
    try:
        deja = {int(k): v for k, v in json.load(open(f_deja, encoding="utf-8")).items()}
    except Exception:
        deja = {}
    if recharger:
        try:
            for x in json.load(open(CFG["fichier"], encoding="utf-8"))["series"]:
                if x["tvdb"] not in tvdb_a_moi:
                    deja[x["tmdb"]] = time.time()
        except Exception:
            pass
    deja = {k: v for k, v in deja.items() if time.time() - v < ECART_J * 86400}
    json.dump(deja, open(f_deja, "w", encoding="utf-8"))
    exclues = a_moi | ecartees() | set(deja)
    # graines : les séries les plus regardées d'abord
    graines = sorted((s for s in mes if s["tmdb"]), key=lambda s: -(s["vus"] or 0))[:GRAINES]
    score, infos, raisons = collections.Counter(), {}, collections.defaultdict(list)
    for g in graines:
        poids = 1 + min(g["vus"] or 0, 50) / 25          # une série très regardée compte jusqu'à 3 fois plus
        for rang, r in enumerate((_cache(f"reco-{g['tmdb']}.json", f"tv/{g['tmdb']}/recommendations") or {}).get("results", [])[:20]):
            if r["id"] in exclues or (r.get("vote_count") or 0) < 30:
                continue
            score[r["id"]] += poids * (1 - rang / 40)
            infos[r["id"]] = r
            raisons[r["id"]].append(g["titre"])
    series = []
    for tid, s in score.most_common(CFG.get("nombre", 40) * 2):
        d = _cache(f"tv-{tid}.json", f"tv/{tid}", append_to_response="external_ids") or {}
        tvdb_id = (d.get("external_ids") or {}).get("tvdb_id")
        if not tvdb_id or tvdb_id in tvdb_a_moi:
            continue
        r = infos[tid]
        series.append({"tmdb": tid, "tvdb": tvdb_id, "titre": d.get("name") or r.get("name"),
                       "titre_original": d.get("original_name") or r.get("original_name"),
                       "annee": int((d.get("first_air_date") or r.get("first_air_date") or "0")[:4] or 0) or None,
                       "note": round(d.get("vote_average") or r.get("vote_average") or 0, 1), "votes": d.get("vote_count") or r.get("vote_count"),
                       "affiche": f"https://image.tmdb.org/t/p/w342{r['poster_path']}" if r.get("poster_path") else "",
                       "resume": d.get("overview") or r.get("overview") or "", "genres": [x["name"] for x in d.get("genres", [])],
                       "saisons": d.get("number_of_seasons"), "en_cours": d.get("status") in ("Returning Series", "In Production"),
                       "parce_que": raisons[tid][:3], "score": round(s, 2)})
        if len(series) >= CFG.get("nombre", 40):
            break
    try:                                        # les séries déjà proposées et ajoutées à Sonarr restent dans « Mes demandes »
        avant = json.load(open(CFG["fichier"], encoding="utf-8"))["series"]
    except Exception:
        avant = []
    dans_sonarr = tvdb_a_moi - {s["tvdb"] for s in mes if s["tvdb"]}
    series += [x for x in avant if x["tvdb"] in dans_sonarr and x["tmdb"] not in {y["tmdb"] for y in series}]
    doc = {"calcul": time.strftime("%d/%m/%Y"), "possedees": len(mes), "series": series}
    tmp = CFG["fichier"] + ".tmp"
    json.dump(doc, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, CFG["fichier"])
    log(f"{len(series)} propositions à partir de {len(graines)} séries ({time.time() - t0:.0f} s)")
