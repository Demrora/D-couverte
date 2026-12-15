"""Messages envoyés par le serveur à la page (erreurs, statuts, progression, réponses aux actions) : chacun doit avoir
sa traduction anglaise dans app/langues.py, comme les textes de la page elle-même (voir test_page.py)."""
import ast
import glob
import os
import re
import unittest

import outils  # noqa: I001 (ajoute app/ au chemin, avant langues)
import langues
import test_page

# Où un texte part vers la page : appels, mots-clés et clés de dictionnaire qui portent un message
APPELS = {"texte": 1, "resultat": 1, "RuntimeError": 0}           # fonction -> position de l'argument message
MOTS_CLES = {"detail"}                                              # maj_demande(..., detail="…")
CLES = {"message", "erreur", "progression", "detail"}               # {"message": "…"} et etat["erreur"] = "…"
# Déjà bilingues : affichés sans la page, donc sans son script de traduction
BILINGUES = ("Login required",)
def formes(n):
    """Formes possibles du texte affiché : [(exemple, motif)]. Une partie variable devient « 1 » dans l'exemple
    et « .+ » dans le motif ; « a if b else c » et « a + b » donnent toutes les combinaisons."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return [(n.value, re.escape(n.value))]
    if isinstance(n, ast.JoinedStr):
        return [("".join(v.value if isinstance(v, ast.Constant) else "1" for v in n.values),
                 "".join(re.escape(v.value) if isinstance(v, ast.Constant) else ".*" for v in n.values))]
    if isinstance(n, ast.IfExp):
        return formes(n.body) + formes(n.orelse)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return [(a + c, b + d) for a, b in formes(n.left) for c, d in formes(n.right)]
    return [("1", ".*")]                       # valeur calculée ailleurs (nom, nombre, erreur…)


def messages():
    """(fichier, ligne, texte) pour chaque message du serveur destiné à la page."""
    for f in sorted(glob.glob(os.path.join(outils.APP, "*.py"))):
        with open(f, encoding="utf-8") as fichier:
            arbre = ast.parse(fichier.read())
        for n in ast.walk(arbre):
            candidats = []
            if isinstance(n, ast.Call):
                nom = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
                if nom in APPELS and len(n.args) > APPELS[nom]:
                    candidats.append(n.args[APPELS[nom]])
                candidats += [k.value for k in n.keywords if k.arg in MOTS_CLES]
            elif isinstance(n, ast.Dict):
                candidats += [v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant) and k.value in CLES]
            elif isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript):
                k = n.targets[0].slice
                if isinstance(k, ast.Constant) and k.value in CLES:
                    candidats.append(n.value)
            elif isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple) and len(n.value.elts) == 2 \
                    and isinstance(n.value.elts[0], ast.Constant) and isinstance(n.value.elts[0].value, int):
                candidats.append(n.value.elts[1])                    # return 409, "déjà demandé"
            for c in candidats:
                for exemple, motif in formes(c):
                    if re.search(r"[A-Za-zÀ-ÿ]{2}", exemple):       # au moins un mot (pas seulement une valeur)
                        yield os.path.basename(f), c.lineno, exemple, motif


class TestMessagesDuServeur(unittest.TestCase):
    def test_trouve_les_messages(self):
        textes = [t for _, _, t, _ in messages()]
        self.assertGreater(len(textes), 40)
        self.assertIn("déjà demandé", textes)

    def test_traduits(self):
        manquants = []
        for f, ligne, t, motif in messages():
            if any(re.fullmatch(motif, k) for k in langues.EN_EXACT) or any(b in t for b in BILINGUES):
                continue                                                    # couvert par une traduction exacte
            en = test_page.traduire(t)
            if test_page.FRANCAIS.search(en.replace("Découverte", "")):
                manquants.append(f"{f}:{ligne}  {t!r}  ->  {en!r}")
        self.assertEqual(manquants, [], "\n" + "\n".join(manquants))


if __name__ == "__main__":
    unittest.main()
