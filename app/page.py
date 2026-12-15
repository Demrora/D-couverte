"""Page web : fichiers du dossier web/, traduction, connexion, installation sur l'écran d'accueil."""
import json, os

import langues      # modules voisins (même dossier)
from config import REG


def page_langue() -> str:
    """Script de traduction : langue réglée, ou celle du navigateur tant que rien n'est enregistré."""
    lg = REG.get("langue") or ""
    if lg == "fr":
        return "<script>window.tr=s=>s;window.LANGUE='fr'</script>"
    return langues.script("en", "true" if lg == "en" else "!(navigator.language||'').toLowerCase().startsWith('fr')")


# ------------------------------------------------------------------ installation sur l'écran d'accueil (PWA)
_icones = {}


def icone_png(taille: int) -> bytes:
    """Icône de l'app (dégradé violet -> rose, anneau blanc), dessinée en Python standard et gardée en mémoire."""
    if taille in _icones:
        return _icones[taille]
    import struct, zlib
    c, r_ext, r_int, r_pt = taille / 2, taille * 0.32, taille * 0.24, taille * 0.075
    lignes = bytearray()
    for y in range(taille):
        lignes.append(0)
        for x in range(taille):
            t = (x + y) / (2 * taille)
            fond = (round(124 + (255 - 124) * t), round(92 + (92 - 92) * t), round(255 + (138 - 255) * t))
            d = ((x + .5 - c) ** 2 + (y + .5 - c) ** 2) ** .5
            blanc = max(0.0, min(1.0, min(r_ext - d, d - r_int) + .5), min(1.0, max(0.0, r_pt - d + .5)))
            lignes += bytes(round(f + (255 - f) * blanc) for f in fond)
    morceau = lambda typ, data: struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xffffffff)
    _icones[taille] = (b"\x89PNG\r\n\x1a\n" + morceau(b"IHDR", struct.pack(">IIBBBBB", taille, taille, 8, 2, 0, 0, 0))
                       + morceau(b"IDAT", zlib.compress(bytes(lignes), 9)) + morceau(b"IEND", b""))
    return _icones[taille]


MANIFESTE = json.dumps({"name": "Découverte", "short_name": "Découverte", "start_url": "./", "scope": "./", "display": "standalone",
                        "background_color": "#000000", "theme_color": "#0d0f14", "lang": "fr",
                        "icons": [{"src": "icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                                  {"src": "icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}, ensure_ascii=False)
# Service worker minimal : rend l'app installable ; aucune mise en cache (les données doivent toujours être fraîches).
SERVICE_WORKER = "self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('activate',e=>self.clients.claim());" \
                 "self.addEventListener('fetch',()=>{});"


# ------------------------------------------------------------------ fichiers de la page (dossier web/)
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _lire(nom):
    with open(os.path.join(WEB, nom), encoding="utf-8") as f:
        return f.read()


def assembler() -> str:
    """Page complète en un seul envoi : style.css et app.js sont recopiés dans index.html (une seule requête, et la page
    reste derrière le mot de passe). Les fichiers séparés ne servent qu'à rendre le code lisible et modifiable."""
    page = _lire("index.html")
    page = page.replace('<link rel="stylesheet" href="style.css">', "<style>\n" + _lire("style.css") + "</style>", 1)
    return page.replace('<script src="app.js"></script>', "<script>\n" + _lire("app.js") + "</script>", 1)


PAGE = assembler()
PAGE_CONNEXION = _lire("connexion.html")
