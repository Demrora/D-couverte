"""Vérifications d'une version d'album (« autre tome ») et recherche de secours chez les indexeurs (Prowlarr)."""
import json, re, unicodedata
import urllib.error, urllib.parse, urllib.request

import config as C


# ------------------------------------------------------------------ « autre tome » (JVLIVS / JVLIVS III…)
ROMAINS = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
MOTS_TOME = {"vol", "volume", "part", "partie", "tome", "chapter", "chapitre", "pt"}
TECHNIQUES = {"bit", "bits", "khz", "hz", "cd", "cds", "kbps", "lp", "flac", "mp3"}


def mots(t):
    t = unicodedata.normalize("NFKD", (t or "").casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return [m for m in re.split(r"[^a-z0-9]+", t) if m]


def numero(jetons):
    j = list(jetons[:2])
    if j and j[0] in MOTS_TOME:
        j = j[1:]
    if not j:
        return None
    if len(j) > 1 and j[1] in TECHNIQUES:                   # « 24 bit », « 96 khz », « 2 cd » : pas un numéro de tome
        return None
    if j[0] in ROMAINS:
        return ROMAINS[j[0]]
    return int(j[0]) if re.fullmatch(r"\d{1,2}", j[0]) else None


def suite_suspecte(titre_voulu: str, titre_pris: str) -> bool:
    """Vrai si la version prise est un AUTRE tome que l'album voulu (même règle que le script des courses)."""
    v, p = mots(titre_voulu), mots(titre_pris)
    tome_v, base = None, v
    for k in (2, 1):
        if len(v) > k and numero(v[-k:]) is not None and (k == 1 or v[-2] in MOTS_TOME):
            tome_v, base = numero(v[-k:]), v[:-k]
            break
    if not base:
        return False
    pos = [i for i in range(len(p) - len(base) + 1) if p[i:i + len(base)] == base]
    return bool(pos) and numero(p[pos[-1] + len(base):]) != tome_v


# ------------------------------------------------------------------ recherche de secours (titre simplifié via Prowlarr)
TYPO = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "’": "'", "‘": "'", "´": "'", "`": "'", "“": '"', "”": '"',
                      "Ÿ": "Y", "ÿ": "y", "·": " ", "•": " ", "…": " ", "№": "No"})


def simplifier(s: str) -> str:
    """« Angèle – Nonante‐cinq » -> « Angele - Nonante-cinq » (sans accents ni typographie spéciale)."""
    s = unicodedata.normalize("NFKD", (s or "").translate(TYPO))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^A-Za-z0-9' -]", " ", s).split())


def plat(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", simplifier(s).casefold())


TECH_SECOURS = {"mp3", "aac", "kbps", "320", "v0", "vbr", "cbr", "flac", "alac", "lossless", "bit", "bits", "khz", "hz", "web", "webrip", "cd", "cdrip", "eac", "hi", "res", "hires", "deluxe",
                "edition", "remaster", "remastered", "bonus", "track", "tracks", "version", "expanded", "explicit", "album", "vinyl", "rip",
                "the", "and", "et", "de", "le", "la", "les", "feat", "ft", "ost", "original", "soundtrack", "mp4", "24bits", "16bits", "notag"}


def reste_mots(titre, artiste, album):
    """Mots du nom de la version qui ne sont ni l'artiste, ni l'album, ni l'année, ni une mention technique, ni le groupe final."""
    mots_t = re.findall(r"[a-z0-9]+", simplifier(titre).casefold())
    if mots_t and "-" in titre.rsplit(" ", 1)[-1] + titre[-15:]:
        mots_t = mots_t[:-1]                                  # nom du groupe de diffusion en fin de titre (« -NOTAG »)
    connus = set(re.findall(r"[a-z0-9]+", simplifier(artiste).casefold())) | set(re.findall(r"[a-z0-9]+", simplifier(album).casefold()))
    return [m for m in mots_t if m not in connus and m not in TECH_SECOURS and not re.fullmatch(r"(19|20)\d\d|\d{1,3}|\d+(bit|khz)", m)]


def nom_pour_lidarr(r, artiste, album):
    """Lidarr ne sait pas lire « Artiste.Album.2023.FLAC… » : on présente « Artiste - Album (2023) [FLAC 24bit] ». Le lien ne change pas."""
    t = r["title"]
    annee = re.search(r"(?<!\d)(19|20)\d\d(?!\d)", t)
    qualite = " ".join(dict.fromkeys(m.upper() if m.lower() in ("flac", "alac") else m for m in re.findall(r"(?i)flac|alac|24.?bit|16.?bit|mp3|aac|320|v0", t)))
    qualite = qualite or ("FLAC" if C.QUALITE == "sans_perte" else "")
    return f"{simplifier(artiste) or artiste} - {simplifier(album) or album}" + (f" ({annee.group(0)})" if annee else "") + (f" [{qualite}]" if qualite else "")


def versions_lossless(artiste, album, prowlarr_url, prowlarr_cle, journal, requetes_max=2, sans_perte=None):
    """Versions de l'album (sans perte seulement si le réglage « qualité » le demande) chez les indexeurs (Prowlarr), meilleures d'abord (indexeurs préférés, puis sources). Indexeurs exclus ignorés."""
    vus, resultats = set(), []
    sa, sal = simplifier(artiste) or artiste, simplifier(album) or album
    for q in (f"{sa} {sal}".strip(), sal if len(plat(album)) >= 8 else None)[:requetes_max]:
        if not q:
            continue
        url = f"{prowlarr_url}/api/v1/search?type=search&limit=100&query=" + urllib.parse.quote(q)
        try:
            req = urllib.request.Request(url, headers={"X-Api-Key": prowlarr_cle, "Accept": "application/json"})
            for r in json.load(urllib.request.urlopen(req, timeout=120)):
                if r.get("guid") not in vus:
                    vus.add(r.get("guid")); resultats.append(r)
        except Exception as e:
            journal(f"secours : recherche Prowlarr impossible ({type(e).__name__})")
    pa, pal = plat(artiste) or re.sub(r"\W", "", artiste.casefold()), plat(album) or re.sub(r"\W", "", album.casefold())
    plat_titre = lambda t: plat(t) or re.sub(r"\W", "", t.casefold())
    # artiste principal (avant « & », « feat. », « , »…) : son nom doit TOUJOURS figurer dans la version (faille « Black Sheep » du 2026-10-29)
    _princ = re.split(r"\s*(?:&|,|\bfeat\.?|\bft\.?|\band\b|\bet\b|\bx\b|\bwith\b)\s*", artiste, flags=re.I)[0] or artiste
    pa_princ = (plat(_princ) or re.sub(r"\W", "", _princ.casefold()))[:12] or pa[:12]
    if sans_perte is None:
        sans_perte = C.QUALITE == "sans_perte"
    def bon(r):
        t, tp = r.get("title", ""), plat_titre(r.get("title", ""))
        qualite_ok = (re.search(r"flac|alac|lossless|24.?bit", t, re.I) and not re.search(r"\bmp3\b|320\s?kbps|\baac\b", t, re.I)) if sans_perte else True
        return (pal in tp and pa_princ in tp and qualite_ok and int(r.get("seeders") or 0) >= 1
                and int(r.get("size") or 0) > (40 if sans_perte else 20) * 1024 * 1024 and not suite_suspecte(album, t) and (r.get("downloadUrl") or r.get("magnetUrl"))
                and not reste_mots(t, artiste, album))                    # rien d'autre que artiste/album/année/technique
    candidats = [r for r in resultats if bon(r) and not str(r.get("indexer", "")).startswith(tuple(C.INDEXEURS_EXCLUS) or ("\0",))]
    return sorted(candidats, key=lambda r: (str(r.get("indexer", "")).startswith(tuple(C.INDEXEURS_PREFERES) or ("\0",)), int(r.get("seeders") or 0)), reverse=True)


def recherche_secours(artiste, album, prowlarr_url, prowlarr_cle, lidarr_post, journal, lidarr_get=None):
    """Cherche l'album sur les indexeurs (Prowlarr) avec un titre simplifié, puis PROPOSE à Lidarr les meilleures versions
    lossless (release/push). Lidarr refait tous ses contrôles avant d'accepter. Renvoie le titre accepté, ou None."""
    plat_titre = lambda t: plat(t) or re.sub(r"\W", "", t.casefold())
    candidats = versions_lossless(artiste, album, prowlarr_url, prowlarr_cle, journal)
    if candidats and lidarr_get:                 # liste noire : Lidarr compare les NOMS, or on présente un nom simplifié
        try:
            bloques = {plat_titre(b.get("sourceTitle", "")) for b in lidarr_get("blocklist?pageSize=2000")["records"]}
        except Exception as e:
            journal(f"secours : liste noire illisible ({type(e).__name__}) : aucune proposition, par prudence")
            return None
        ecartes = [r for r in candidats if plat_titre(r["title"]) in bloques or plat_titre(nom_pour_lidarr(r, artiste, album)) in bloques]
        if ecartes:
            journal(f"secours : {len(ecartes)} version(s) écartée(s) car sur liste noire : " + ", ".join(r["title"][:50] for r in ecartes[:3]))
        candidats = [r for r in candidats if r not in ecartes]
        if not candidats:
            journal(f"secours : seules des versions sur liste noire pour « {simplifier(artiste)} – {simplifier(album)} »")
            return None
    for r in candidats[:3]:
        proposition = {"title": nom_pour_lidarr(r, artiste, album), "downloadUrl": r.get("downloadUrl") or r.get("magnetUrl"), "protocol": "torrent",
                       "publishDate": r.get("publishDate"), "indexer": r.get("indexer"), "size": r.get("size"), "guid": r.get("guid")}
        try:
            decisions = lidarr_post("release/push", proposition) or []
        except Exception as e:
            journal(f"secours : proposition refusée par Lidarr ({type(e).__name__}: {str(e)[:80]})")
            continue
        decisions = decisions if isinstance(decisions, list) else [decisions]
        if any(not d.get("rejected") for d in decisions):
            journal(f"secours : version proposée et acceptée par Lidarr : {r['title'][:80]} ({r.get('indexer')}) présentée comme « {proposition['title']} »")
            return r["title"]
        journal(f"secours : refusée par Lidarr : {r['title'][:60]} -> {[x for d in decisions for x in d.get('rejections', [])][:2]}")
    if not candidats:
        journal(f"secours : aucune version lossless trouvée pour « {simplifier(artiste)} – {simplifier(album)} »")
    return None
