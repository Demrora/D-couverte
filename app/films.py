"""Onglet « Films » de Découverte : calcul des propositions et file d'attente des téléchargements (distributeur).
Python standard uniquement. Tourne DANS le conteneur de Découverte : app.py remplit CFG puis lance recalculer()
(chaque lundi, et avec le bouton « Recharger ») et distribuer() (toutes les 15 minutes).

Sources :
  - les films du serveur multimédia (Plex ou Jellyfin) et ce qui a été vu ;
  - les fiches de films de l'API publique de métadonnées de Radarr (api.radarr.video), gardées en cache, allégées ;
  - les listes personnelles de l'utilisateur (/data/films/listes.json, voir LISTES_VIDES).
Écrit /data/films-propositions.json, lu par app.py."""
import collections, datetime, glob, json, os, shutil, subprocess, threading, time, urllib.error, urllib.parse, urllib.request

CFG = {}            # rempli par app.py (config_films) : adresses, clés, objectif, dossiers…
etat = {"en_cours": False, "progression": "", "erreur": "", "dernier": ""}
_verrou = threading.Lock()
API = os.environ.get("FILMS_API", "https://api.radarr.video/v1/")   # modifiable pour les tests
ETIQUETTE = "attente-decouverte"
TTL_FICHE = 60 * 86400                       # une fiche de film est relue au bout de 60 jours (notes IMDb)
MARGE = 10
LIMITES = {"Tes grands acteurs": 40, "Réalisateurs que tu aimes": 30, "Grands classiques": 30, "Sorties récentes bien notées": 25}
RUBRIQUES = list(LIMITES)
LISTES_VIDES = {
    "_aide": "Listes personnelles de l'onglet Films. Modifiables à la main ; prises en compte au prochain calcul. "
             "franchises : {mot cherché : raison affichée} ; thematiques : {rubrique : [[titre anglais, année, raison], …]} ; "
             "ajouts : [[id TMDB, rubrique, raison], …] (proposés sans condition de note) ; exclus : [titre anglais, …] ; "
             "sagas_ignorees : [début du nom anglais d'une saga, …].",
    "franchises": {}, "thematiques": {}, "ajouts": [], "exclus": [], "sagas_ignorees": [],
}


def log(*a):
    print(time.strftime("%F %T"), "films :", *a, flush=True)


def _dossier(*p):
    return os.path.join(CFG.get("data", "/data"), "films", *p)


def _json(url, headers=None, methode="GET", donnees=None, timeout=60):
    req = urllib.request.Request(url, method=methode, data=json.dumps(donnees).encode() if donnees is not None else None,
                                 headers={"User-Agent": CFG.get("ua", "Decouverte"), "Accept": "application/json", **(headers or {})})
    if donnees is not None:
        req.add_header("Content-Type", "application/json")
    b = urllib.request.urlopen(req, timeout=timeout).read()
    return json.loads(b) if b else None


def radarr(chemin, methode="GET", donnees=None):
    return _json(f"{CFG['radarr_url']}/api/v3/{chemin}", {"X-Api-Key": CFG["radarr_cle"]}, methode, donnees, timeout=120)


# ------------------------------------------------------------------ fiches de films (api.radarr.video), allégées
def _api(chemin):
    for essai in range(4):
        try:
            x = _json(API + chemin, timeout=30)
            time.sleep(0.25)                    # ménager le service
            return x
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            time.sleep(5 * (essai + 1))
        except Exception:
            time.sleep(5 * (essai + 1))
    return None


def _traductions(m):
    langue = CFG.get("langue", "fr")
    return [{"Language": t.get("Language"), "Title": t.get("Title"), "Overview": t.get("Overview")}
            for t in (m.get("Translations") or []) if str(t.get("Language", "")).startswith(langue)]


def _note(m):
    r = (m.get("MovieRatings") or {}).get("Imdb") or {}
    return {"Imdb": {"Value": r.get("Value"), "Count": r.get("Count")}}


def _alleger(m):
    """Ne garde que ce qui sert : une fiche complète pèse 50 Ko, l'allégée 2 Ko (le conteneur n'a que 256 Mo)."""
    if not m:
        return {}
    cred, col = m.get("Credits") or {}, m.get("Collection") or {}
    return {**{k: m.get(k) for k in ("TmdbId", "ImdbId", "Title", "Year", "Genres", "Runtime", "Studio", "Overview",
                                     "InCinema", "Premier", "DigitalRelease", "PhysicalRelease")},
            "MovieRatings": _note(m), "Translations": _traductions(m),
            "Collection": {"TmdbId": col.get("TmdbId"), "Name": col.get("Name")} if col.get("TmdbId") else None,
            "Recommendations": [{"TmdbId": r if isinstance(r, int) else r.get("TmdbId")} for r in (m.get("Recommendations") or [])[:20]],
            "Credits": {"Cast": [{"TmdbId": c.get("TmdbId"), "Name": c.get("Name")} for c in (cred.get("Cast") or [])[:3]],
                        "Crew": [{"TmdbId": c.get("TmdbId"), "Name": c.get("Name"), "Job": "Director"}
                                 for c in (cred.get("Crew") or []) if c.get("Job") == "Director"]},
            "Images": [{"CoverType": "Poster", "Url": i.get("Url")} for i in (m.get("Images") or []) if i.get("CoverType") == "Poster"][:1]}


def _cache(nom, chemin, alleger):
    f = _dossier("cache", nom)
    if os.path.exists(f) and time.time() - os.path.getmtime(f) < TTL_FICHE:
        try:
            return json.load(open(f, encoding="utf-8"))
        except Exception:
            pass
    x = _api(chemin)
    if x is None:                               # service injoignable : ancienne fiche si on l'a
        try:
            return json.load(open(f, encoding="utf-8"))
        except Exception:
            return None
    x = alleger(x)
    json.dump(x, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    return x


def _suffixe():
    """Les fiches gardent seulement les traductions de la langue réglée : un cache par langue."""
    lg = CFG.get("langue", "fr")
    return "" if lg == "fr" else f"-{lg}"


def film(tid):
    return _cache(f"{tid}{_suffixe()}.json", f"movie/{tid}", _alleger)


def collection(cid):
    def alleger(c):
        return {"Name": c.get("Name"), "Translations": _traductions(c),
                "Parts": [{**{k: x.get(k) for k in ("TmdbId", "Title", "Year", "InCinema", "Premier", "DigitalRelease", "Runtime")},
                           "MovieRatings": _note(x), "Translations": _traductions(x)} for x in (c.get("Parts") or [])]}
    return _cache(f"col-{cid}{_suffixe()}.json", f"movie/collection/{cid}", alleger)


def chercher(terme):
    return _cache("recherche-" + urllib.parse.quote(terme, safe="")[:150] + ".json", "search?q=" + urllib.parse.quote(terme) + "&year=",
                  lambda r: [{"TmdbId": x.get("TmdbId"), "Title": x.get("Title"), "Year": x.get("Year")} for x in (r or [])[:20]]) or []


def _titre_fr(m):
    return next((t["Title"] for t in (m.get("Translations") or []) if t.get("Title")), None)


def _imdb(m):
    r = (m.get("MovieRatings") or {}).get("Imdb") or {}
    return r.get("Value") or 0, r.get("Count") or 0


def _sorti(m, auj):
    dates = [m.get(k) for k in ("DigitalRelease", "PhysicalRelease") if m.get(k)]
    return any(d[:10] <= auj for d in dates) or (m.get("Year") or 9999) <= int(auj[:4]) - 1


# ------------------------------------------------------------------ bibliothèque du serveur multimédia
def bibliotheque():
    """Films du serveur : [{section, titre, annee, tmdb, vus}] (toutes les bibliothèques de films)."""
    return _jellyfin_films() if CFG.get("serveur") == "jellyfin" else _plex_films()


def _plex_films():
    get = lambda p: _json(CFG["plex_url"] + p, {"X-Plex-Token": CFG["plex_token"]}, timeout=120)["MediaContainer"]
    films = []
    for s in get("/library/sections").get("Directory", []):
        if s.get("type") != "movie":
            continue
        debut = 0
        while True:
            mc = get(f"/library/sections/{s['key']}/all?type=1&includeGuids=1&X-Plex-Container-Start={debut}&X-Plex-Container-Size=500")
            lot = mc.get("Metadata", [])
            for m in lot:
                tid = next((g["id"].split("://")[1] for g in m.get("Guid", []) if g["id"].startswith("tmdb://")), "")
                films.append({"section": s["title"], "titre": m.get("title"), "annee": m.get("year"),
                              "tmdb": int(tid) if tid.isdigit() else None, "vus": m.get("viewCount", 0)})
            debut += 500
            if not lot or debut >= mc.get("totalSize", 0):
                break
    return films


def _jellyfin_films():
    cle = CFG["jellyfin_cle"]
    get = lambda p: _json(CFG["jellyfin_url"] + p, {"Authorization": f'MediaBrowser Token="{cle}"', "X-Emby-Token": cle}, timeout=180)
    tous = get("/Users") or []
    admin = next((u for u in tous if (u.get("Policy") or {}).get("IsAdministrator")), tous[0] if tous else None)
    if not admin:
        return []
    choisi = (CFG.get("jellyfin_utilisateur") or "").casefold()
    users = [u for u in tous if not choisi or u.get("Name", "").casefold() == choisi]
    films = []
    for b in get("/Library/VirtualFolders") or []:
        if b.get("CollectionType") != "movies":
            continue
        vus = collections.Counter()
        for u in users:
            for x in (get(f"/Items?userId={u['Id']}&ParentId={b['ItemId']}&Recursive=true&IncludeItemTypes=Movie&Filters=IsPlayed"
                          f"&EnableImages=false&EnableUserData=true") or {}).get("Items", []):
                vus[x["Id"]] += max(1, int((x.get("UserData") or {}).get("PlayCount") or 1))
        for x in (get(f"/Items?userId={admin['Id']}&ParentId={b['ItemId']}&Recursive=true&IncludeItemTypes=Movie"
                      f"&Fields=ProviderIds&EnableImages=false") or {}).get("Items", []):
            t = str((x.get("ProviderIds") or {}).get("Tmdb") or "")
            films.append({"section": b.get("Name"), "titre": x.get("Name"), "annee": x.get("ProductionYear"),
                          "tmdb": int(t) if t.isdigit() else None, "vus": vus[x["Id"]]})
    return films


def en_serie():
    """Films rangés ailleurs par un script de l'utilisateur (fichier facultatif /data/films-en-serie.json) = possédés."""
    try:
        return {int(k) for k in json.load(open(os.path.join(CFG.get("data", "/data"), "films-en-serie.json"), encoding="utf-8"))}
    except Exception:
        return set()


def listes():
    """Listes personnelles (/data/films/listes.json), créées vides au premier calcul."""
    f = _dossier("listes.json")
    if not os.path.exists(f):
        json.dump(LISTES_VIDES, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        l = json.load(open(f, encoding="utf-8"))
    except Exception as e:
        log("listes.json illisible, ignoré :", e)
        l = {}
    return {k: l.get(k) or v for k, v in LISTES_VIDES.items()}


# ------------------------------------------------------------------ classement automatique
def proposer(poss, vus_par_tmdb, franchises, auj):
    score, raisons = collections.Counter(), collections.defaultdict(set)
    for t in poss:                                          # 1) sagas incomplètes, d'autant plus que la saga est vue
        c = ((film(t) or {}).get("Collection") or {}).get("TmdbId")
        if not c:
            continue
        col = collection(c) or {}
        parts = col.get("Parts") or []
        eus = [x for x in parts if x["TmdbId"] in poss]
        vus = sum(1 for x in eus if vus_par_tmdb.get(x["TmdbId"]))
        for x in parts:
            if x["TmdbId"] not in poss:
                score[x["TmdbId"]] += 6 + 2 * min(vus, 3)
                raisons[x["TmdbId"]].add(f"complète la saga « {col.get('Name')} » ({len(eus)}/{len(parts)} possédés)")
    for t in poss:                                          # 2) recommandations, pondérées par ce qui a été vu
        m = film(t) or {}
        poids = 1.0 + (1.0 if vus_par_tmdb.get(t) else 0) + 0.5 * min(vus_par_tmdb.get(t, 0), 4)
        for r in (m.get("Recommendations") or [])[:20]:
            if r.get("TmdbId") and r["TmdbId"] not in poss:
                score[r["TmdbId"]] += poids
                raisons[r["TmdbId"]].add(f"proche de « {m.get('Title')} »")
    for terme, raison in franchises.items():                # 3) franchises suivies (listes.json)
        for x in chercher(terme)[:12]:
            if x.get("TmdbId") and x["TmdbId"] not in poss:
                score[x["TmdbId"]] += 5
                raisons[x["TmdbId"]].add(f"lié à {raison}")
    cands = []
    for n, (t, s) in enumerate(score.most_common(3000)):    # 4) note IMDb >= 7, film sorti, >= 60 min
        if n % 100 == 0:
            etat["progression"] = f"classement des candidats ({n}/{min(len(score), 3000)})"
        m = film(t) or {}
        if not m:
            continue
        note, votes = _imdb(m)
        anime = "Animation" in (m.get("Genres") or [])
        if anime and not any(r.startswith("lié à") for r in raisons[t]):
            continue
        if not note or note < 7.0 or votes < (800 if anime else 5000) or not _sorti(m, auj) or (m.get("Runtime") or 0) < 60:
            continue
        cands.append({"tmdb": t, "imdb_id": m.get("ImdbId"), "titre": m.get("Title"), "annee": m.get("Year"), "imdb": note, "votes": votes,
                      "genres": m.get("Genres") or [], "saga": (m.get("Collection") or {}).get("Name") or "", "score": round(s, 1),
                      "raisons": sorted(raisons[t])[:3]})
    cands.sort(key=lambda c: (-(c["score"] + 2 * (c["imdb"] - 7)), -c["votes"]))
    return cands


def sagas_manquantes(poss, radarr_attente, ecartes, ignorees, auj):
    """Films sortis qui manquent dans les sagas commencées (>= 45 min, IMDb >= 5,5)."""
    groupes = collections.defaultdict(set)
    for t in poss:
        c = ((film(t) or {}).get("Collection") or {}).get("TmdbId")
        if c:
            groupes[c].add(t)
    res = []
    for cid, mes in groupes.items():
        col = collection(cid) or {}
        nom = col.get("Name") or ""
        if any(nom.startswith(p) for p in ignorees):
            continue
        for x in col.get("Parts") or []:
            t = x["TmdbId"]
            sortie = (x.get("InCinema") or x.get("Premier") or x.get("DigitalRelease") or "")[:10]
            note = ((x.get("MovieRatings") or {}).get("Imdb") or {}).get("Value") or 0
            if t in poss or t in radarr_attente or t in ecartes or not sortie or sortie > auj or (x.get("Runtime") or 0) < 45 or note < 5.5:
                continue
            m = film(t) or {}
            res.append({"categorie": "Sagas à compléter", "tmdb": t, "imdb_id": m.get("ImdbId"), "titre": m.get("Title") or x.get("Title"),
                        "annee": x.get("Year"), "imdb": note, "votes": _imdb(m)[1],
                        "raison": f"complète « {_titre_fr(col) or nom} » (tu en as {len(mes)})"})
    return res


def rubriques(vus_par_tmdb, exclus, auj):
    """Tes grands acteurs, Réalisateurs que tu aimes, Grands classiques, Sorties récentes bien notées (fiches en cache)."""
    def ok(m):
        g = m.get("Genres") or []
        return m.get("TmdbId") and "Animation" not in g and "Documentary" not in g and (m.get("Runtime") or 0) >= 60 and _sorti(m, auj)

    def fiche(m, raison):
        n, v = _imdb(m)
        return {"tmdb": m["TmdbId"], "imdb_id": m.get("ImdbId"), "titre": m.get("Title"), "annee": m.get("Year"), "imdb": n, "votes": v, "raison": raison}

    toutes = {}
    for fn in glob.glob(_dossier("cache", "*.json")):
        if not os.path.basename(fn)[0].isdigit():
            continue
        try:
            m = json.load(open(fn, encoding="utf-8"))
        except Exception:
            continue
        if m and m.get("TmdbId"):
            toutes[m["TmdbId"]] = m
    for liste in ("popular", "trending"):                   # tendances du moment (une fois par jour)
        f = _dossier("cache", f"liste-{liste}-{auj}.json")
        if not os.path.exists(f):
            try:
                ids = [x["TmdbId"] for x in _json(API + "list/tmdb/" + liste, timeout=30) or []]
            except Exception:
                ids = []
            json.dump(ids, open(f, "w"))
        for t in json.load(open(f)):
            m = film(t)
            if m:
                toutes[t] = m
    poss, vu, a_poss, a_vu, noms = (collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter(), {})
    for t, nvu in vus_par_tmdb.items():
        m = toutes.get(t) or film(t) or {}
        for c in (m.get("Credits") or {}).get("Crew") or []:
            poss[c["TmdbId"]] += 1; vu[c["TmdbId"]] += 1 if nvu else 0; noms[c["TmdbId"]] = c["Name"]
        for c in ((m.get("Credits") or {}).get("Cast") or [])[:3]:
            a_poss[c["TmdbId"]] += 1; a_vu[c["TmdbId"]] += 1 if nvu else 0; noms[("a", c["TmdbId"])] = c["Name"]
    aimes = {d for d in poss if poss[d] >= 2 and vu[d] >= 1}         # réalisateurs : >= 2 films possédés dont >= 1 vu
    acteurs = {a for a in a_poss if a_poss[a] >= 4}                   # acteurs : 3 premiers rôles dans >= 4 films possédés
    cands = []
    for t, m in toutes.items():
        if t in exclus or t in vus_par_tmdb or not ok(m):
            continue
        n, v = _imdb(m)
        cast = ((m.get("Credits") or {}).get("Cast") or [])[:3]
        ds = [c["TmdbId"] for c in (m.get("Credits") or {}).get("Crew") or [] if c["TmdbId"] in aimes]
        if ds and n >= 6.8 and v >= 10000:
            d = max(ds, key=lambda d: (vu[d], poss[d]))
            cands.append(("Réalisateurs que tu aimes", vu[d] * 2 + poss[d] + n, d, fiche(m, f"de {noms[d]} (tu as {poss[d]} de ses films, {vu[d]} vus)")))
        elif n >= 6.5 and v >= 20000 and any(c["TmdbId"] in acteurs for c in cast):
            a = max((c["TmdbId"] for c in cast if c["TmdbId"] in acteurs), key=lambda a: (a_poss[a], a_vu[a]))
            cands.append(("Tes grands acteurs", a_poss[a] + a_vu[a] + n, ("a", a), fiche(m, f"avec {noms[('a', a)]} (tu as {a_poss[a]} de ses films)")))
        elif n >= 8.0 and v >= 150000:
            cands.append(("Grands classiques", n * 10 + min(v, 2_000_000) / 200000, None, fiche(m, f"classique : IMDb {n} ({v // 1000} 000 votes)")))
        elif (m.get("Year") or 0) >= int(auj[:4]) - 2 and n >= 7.0 and v >= 20000:
            cands.append(("Sorties récentes bien notées", n * 10 + min(v, 500000) / 50000, None, fiche(m, f"sorti en {m.get('Year')} : IMDb {n}")))
    res, par_personne = collections.defaultdict(list), collections.Counter()
    for cat, _, qui, f in sorted(cands, key=lambda x: -x[1]):
        if qui and par_personne[qui] >= 4:                  # 4 films au plus par personne (variété)
            continue
        if len(res[cat]) < LIMITES[cat]:
            res[cat].append(f)
            par_personne[qui] += 1 if qui else 0
    return res


# ------------------------------------------------------------------ calcul complet
def recalculer(recharger=False):
    """Recalcule les propositions. recharger=True (bouton « Recharger ») : les films proposés et non demandés sont écartés 6 mois."""
    if not _verrou.acquire(blocking=False):
        return
    try:
        etat.update(en_cours=True, erreur="", progression="lecture de la bibliothèque")
        n = _recalculer(recharger)
        etat["dernier"] = time.strftime("%d/%m à %H:%M")
        log(f"{n} films proposés")
    except Exception as e:
        etat["erreur"] = f"{type(e).__name__} : {e}"[:200]
        log("calcul impossible :", etat["erreur"])
    finally:
        etat.update(en_cours=False, progression="")
        _verrou.release()


def _recalculer(recharger):
    os.makedirs(_dossier("cache"), exist_ok=True)
    auj, aujourdhui = datetime.date.today().isoformat(), datetime.date.today()
    biblio = bibliotheque()
    vus_tous = {f["tmdb"]: f["vus"] for f in biblio if f["tmdb"]}
    bibs = set(CFG.get("bibliotheques") or []) or {f["section"] for f in biblio}
    nb = sum(1 for f in biblio if f["section"] in bibs)      # l'objectif ne compte que les bibliothèques choisies
    vus_bibs = {f["tmdb"]: f["vus"] for f in biblio if f["tmdb"] and f["section"] in bibs}
    rad = radarr("movie") or []
    radarr_attente = {m["tmdbId"] for m in rad if not m.get("hasFile")}
    poss = set(vus_tous) | en_serie() | {m["tmdbId"] for m in rad if m.get("hasFile")}
    L = listes()
    for i, t in enumerate(sorted(poss)):
        if i % 50 == 0:
            etat["progression"] = f"fiches des films possédés ({i}/{len(poss)})"
        film(t)

    fichier = CFG["fichier"]
    ancien = {f["tmdb"]: f for f in json.load(open(fichier, encoding="utf-8"))["films"]} if os.path.exists(fichier) else {}
    garder = [f for t, f in ancien.items() if t in radarr_attente and t not in poss]      # demandés, pas encore arrivés
    f_deja = _dossier("deja-proposes.json")
    deja = json.load(open(f_deja)) if os.path.exists(f_deja) else {}
    if recharger:
        for t in ancien:
            if t not in radarr_attente and t not in poss:
                deja[str(t)] = auj
    deja = {t: d for t, d in deja.items() if (aujourdhui - datetime.date.fromisoformat(d)).days < 183}
    json.dump(deja, open(f_deja, "w"), indent=1)
    ecartes = {int(t) for t in deja}
    voulu = max(20, CFG.get("objectif", 1000) - nb - len(garder)) + MARGE

    etat["progression"] = "sagas à compléter"
    final, vus = list(garder), {f["tmdb"] for f in garder}

    def ajouter(x):
        if x["tmdb"] not in vus and x["tmdb"] not in poss and x["tmdb"] not in ecartes:
            vus.add(x["tmdb"]); final.append(x)

    for x in sagas_manquantes(poss, radarr_attente, ecartes, L["sagas_ignorees"], auj):
        ajouter(x)
    for tid, cat, raison in L["ajouts"]:                    # ajouts manuels : sans condition de note
        m = film(tid) or {}
        n, v = _imdb(m)
        ajouter({"categorie": cat, "tmdb": tid, "imdb_id": m.get("ImdbId"), "titre": m.get("Title"), "annee": m.get("Year"), "imdb": n, "votes": v, "raison": raison})
    nb_hors_quota = len(final) - len(garder)
    etat["progression"] = "rubriques thématiques"
    for cat, items in L["thematiques"].items():
        for titre, annee, raison in items:
            res = chercher(titre)
            tid = next((x["TmdbId"] for x in res if x.get("Title") == titre and x.get("Year") == annee), None) \
                or next((x["TmdbId"] for x in res if str(x.get("Title", "")).startswith(titre) and x.get("Year") == annee), None) \
                or next((x["TmdbId"] for x in res if x.get("Title") == titre), None)
            m = (film(tid) or {}) if tid else {}
            n, v = _imdb(m)
            if tid and n >= 7:
                ajouter({"categorie": cat, "tmdb": tid, "imdb_id": m.get("ImdbId"), "titre": m.get("Title"), "annee": m.get("Year"), "imdb": n, "votes": v, "raison": raison})
    etat["progression"] = "rubriques (acteurs, réalisateurs, classiques)"
    for cat, items in rubriques(vus_bibs, poss | vus | ecartes, auj).items():
        for x in items:
            ajouter({"categorie": cat, **x})
    exclus = set(L["exclus"])
    for c in proposer(poss, vus_tous, L["franchises"], auj):
        if len(final) >= voulu + len(garder) + nb_hors_quota:
            break
        if c["titre"] in exclus or "Documentary" in c["genres"]:
            continue
        cat = "Sagas à compléter" if any(x.startswith("complète") for x in c["raisons"]) else "Dans la lignée de tes films"
        if cat == "Sagas à compléter" and any(c["saga"].startswith(p) for p in L["sagas_ignorees"]):
            continue
        raison = next((x for x in c["raisons"] if x.startswith("complète")), "; ".join(c["raisons"][:2]))
        ajouter({"categorie": cat, "tmdb": c["tmdb"], "imdb_id": c["imdb_id"], "titre": c["titre"], "annee": c["annee"],
                 "imdb": c["imdb"], "votes": c["votes"], "raison": raison})

    etat["progression"] = "titres et affiches"
    sortie = []
    for s in final:                                         # titre et résumé en français, affiche, durée, genres
        m = film(s["tmdb"]) or {}
        fr = next(iter(m.get("Translations") or []), {})
        poster = next((i["Url"] for i in (m.get("Images") or []) if i.get("Url")), "")
        sortie.append({**s, "titre_fr": fr.get("Title") or s["titre"], "resume": (fr.get("Overview") or m.get("Overview") or "")[:600],
                       "affiche": poster.replace("/original/", "/w342/"), "duree": m.get("Runtime"), "genres": m.get("Genres") or []})
    cats = list(dict.fromkeys(f["categorie"] for f in sortie))
    ordre = [c for c in L["thematiques"] if c in cats] + [c for c in ["Sagas à compléter"] + [a[1] for a in L["ajouts"]] + RUBRIQUES
                                                          + ["Dans la lignée de tes films"] + cats if c in cats]
    doc = {"calcul": auj, "possedes": nb, "objectif": CFG.get("objectif", 1000), "bibliotheques": sorted(bibs),
           "ordre": list(dict.fromkeys(ordre)), "films": sortie}
    json.dump(doc, open(fichier + ".tmp", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(fichier + ".tmp", fichier)
    return len(sortie)


# ------------------------------------------------------------------ distributeur (file d'attente des téléchargements)
def _chemin_repond(chemin):
    try:
        return subprocess.run(["stat", chemin], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def distribuer():
    """Lance petit à petit les recherches des films en file d'attente (étiquette « attente-decouverte » dans Radarr),
    dans l'ordre des demandes, seulement s'il reste de la place : nombre de téléchargements actifs, espace disque, NAS."""
    tag = next((t["id"] for t in radarr("tag") or [] if t["label"] == ETIQUETTE), None)
    if tag is None:
        return
    attente = sorted((m for m in radarr("movie") or [] if tag in (m.get("tags") or []) and not m.get("hasFile")), key=lambda m: m.get("added", ""))
    if not attente:
        return
    chemin_disque, chemin_nas = CFG.get("chemin_disque"), CFG.get("chemin_nas")
    if chemin_nas and not _chemin_repond(chemin_nas):
        log(f"file d'attente bloquée : {chemin_nas} ne répond pas | {len(attente)} en attente"); return
    if chemin_disque and os.path.isdir(chemin_disque):
        libre = shutil.disk_usage(chemin_disque).free / 1e9
        if libre < CFG.get("min_libre_go", 25):
            log(f"file d'attente bloquée : {libre:.0f} Go libres (minimum {CFG.get('min_libre_go', 25)}) | {len(attente)} en attente"); return

    def bloque(r):                                          # aucun progrès depuis plus de 24 h : ne compte pas
        try:
            age = time.time() - time.mktime(time.strptime(r.get("added", "")[:19], "%Y-%m-%dT%H:%M:%S"))
        except Exception:
            return False
        return age > 24 * 3600 and (r.get("sizeleft") or 0) >= 0.99 * (r.get("size") or 1)

    file = (radarr("queue?pageSize=500") or {}).get("records", [])
    encours = [r for r in file if r.get("status") != "completed" and r.get("trackedDownloadState") not in ("importPending", "imported")]
    actifs = len({r.get("downloadId") or r["id"] for r in encours if not bloque(r)})
    bloques = len({r.get("downloadId") or r["id"] for r in encours if bloque(r)})
    if bloques >= 3:
        log(f"file d'attente en pause : {bloques} téléchargements bloqués depuis plus de 24 h | {len(attente)} en attente"); return
    places = min(CFG.get("max_par_passage", 4), CFG.get("max_actifs", 6) - actifs)
    for m in attente[:max(places, 0)]:
        radarr("command", "POST", {"name": "MoviesSearch", "movieIds": [m["id"]]})
        m = radarr(f"movie/{m['id']}")
        m["tags"] = [t for t in m.get("tags") or [] if t != tag]
        radarr(f"movie/{m['id']}?moveFiles=false", "PUT", m)
        log(f"recherche lancée : {m['title']} ({m.get('year')}) | {actifs} actifs avant")
