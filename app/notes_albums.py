"""Indice composite des albums : notes de critiques LIBRES réunies dans /data/notes-albums.json, lu par app.py.
Python standard uniquement ; tourne dans le conteneur de Découverte (chaque dimanche, lancé par app.py).
Sources :
  - Wikidata (licence CC0) : notes de critiques (P444) des albums qui ont un identifiant MusicBrainz (P436) ;
  - facultatif : critiques Pitchfork 1999-2023, jeu de données Hugging Face « mattismegevand/pitchfork » (licence MIT) :
    déposer son fichier reviews.csv dans /data/notes-albums/pitchfork.csv.
Les notes MusicBrainz (membres) et la popularité Deezer sont lues par Découverte elle-même. Toutes les notes sont sur 10.
Aucun site dont les conditions interdisent la lecture automatique n'est utilisé."""
import csv, datetime, json, os, re, time, unicodedata, urllib.error, urllib.parse, urllib.request

from fichiers import ecrire_json, lire_json

REQUETE = '''SELECT ?rg ?score ?par ?parLabel WHERE { ?a wdt:P436 ?rg ; p:P444 ?st . ?st ps:P444 ?score .
OPTIONAL { ?st pq:P447 ?par . ?par rdfs:label ?parLabel . FILTER(lang(?parLabel) = "en") } }'''
MUSIQUE = {"AllMusic": 5, "Metacritic": 100, "Album of the Year": 100, "AnyDecentMusic?": 10, "Pitchfork": 10, "Rolling Stone": 5,
           "Robert Christgau": None, "The Guardian": 5, "NME": 10, "Q": 5, "Uncut": 10, "Mojo": 5, "Spin": 10, "Slant Magazine": 5,
           "The A.V. Club": None, "Entertainment Weekly": None, "Consequence": None, "Clash": 10, "Exclaim!": 10, "PopMatters": 10}


def log(*a):
    print(time.strftime("%F %T"), "notes des albums :", *a, flush=True)


def cle(s):                      # même normalisation que cle() de app.py
    s = unicodedata.normalize("NFKD", (s or "").casefold().replace("&", " and "))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s*[\[(][^\])]*(deluxe|edition|remaster|explicit|expanded|anniversary|version|bonus)[^\])]*[\])]", "", s)
    s = re.sub(r"^the\s+", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def sur10(brut, source):
    s = brut.replace(",", ".").strip()
    if "★" in s or "☆" in s:
        return 10 * s.count("★") / max(s.count("★") + s.count("☆"), 5)
    m = re.fullmatch(r"([\d.]+)\s*/\s*([\d.]+)", s)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return 10 * a / b if b and a <= b else None
    m = re.fullmatch(r"([\d.]+)\s*%", s)
    if m:
        return float(m.group(1)) / 10
    if re.fullmatch(r"[\d.]+", s) and MUSIQUE.get(source):
        a, b = float(s), MUSIQUE[source]
        return 10 * a / b if a <= b else None
    return None


def wikidata(ua, essais=8):
    """Une seule requête SPARQL ; le service limite parfois à une requête par minute : nouvel essai toutes les 90 s."""
    for essai in range(essais):
        try:
            r = urllib.request.Request("https://query.wikidata.org/sparql", data=urllib.parse.urlencode({"query": REQUETE, "format": "json"}).encode(),
                                       headers={"User-Agent": ua, "Accept": "application/sparql-results+json"})
            b = json.load(urllib.request.urlopen(r, timeout=300))["results"]["bindings"]
            break
        except Exception as e:
            log(f"Wikidata, essai {essai + 1} : {getattr(e, 'code', '') or type(e).__name__}")
            time.sleep(90)
    else:
        return None
    out = {}
    for x in b:
        out.setdefault(x["rg"]["value"], []).append([x["score"]["value"], x.get("parLabel", {}).get("value", "")])
    return out


def mettre_a_jour(data, ua):
    brut = os.path.join(data, "notes-albums")
    os.makedirs(brut, exist_ok=True)
    f_wd = os.path.join(brut, "wikidata.json")
    w = wikidata(ua)
    if w:
        ecrire_json(f_wd, w)
    elif not os.path.exists(f_wd):
        log("Wikidata indisponible, réessai la semaine prochaine"); return
    wd = {}
    for rg, notes in lire_json(f_wd, {}).items():
        for valeur, source in notes:
            if source not in MUSIQUE:                    # notes de films, de jeux, source inconnue : écartées
                continue
            n = sur10(valeur, source)
            if n is not None and 0 <= n <= 10:
                wd.setdefault(rg, {})[source] = [round(n, 1), valeur]
    pf, f_pf = {}, os.path.join(brut, "pitchfork.csv")
    if os.path.exists(f_pf):
        csv.field_size_limit(10 ** 9)
        with open(f_pf, encoding="utf-8", errors="replace") as fichier:
            for r in csv.DictReader(fichier):
                try:
                    n = float(r["rating"])
                except (KeyError, TypeError, ValueError):   # ligne sans note
                    continue
                for art in re.split(r"\s*/\s*", r.get("artist") or ""):
                    k = cle(art) + "|" + cle(r.get("album"))
                    if cle(art) and cle(r.get("album")) and k not in pf:
                        pf[k] = [n, (r.get("reviewer") or "").strip(), (r.get("reviewed") or "")[-4:]]
    sortie = os.path.join(data, "notes-albums.json")
    ecrire_json(sortie, {"maj": datetime.date.today().isoformat(), "wd": wd, "pf": pf})     # écriture atomique
    log(f"Wikidata : {len(wd)} albums notés ; Pitchfork : {len(pf)} albums")
