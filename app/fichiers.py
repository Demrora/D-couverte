"""Lecture et écriture des petits fichiers JSON de Découverte (fichiers toujours refermés, écriture atomique)."""
import json
import os
from typing import Any


def lire_json(chemin: str, defaut: Any = None) -> Any:
    """Contenu du fichier JSON, ou `defaut` s'il n'existe pas ou est illisible."""
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defaut


def ecrire_json(chemin: str, donnees: Any, **options) -> None:
    """Écrit dans un fichier temporaire puis le met en place : jamais de fichier à moitié écrit en cas de coupure."""
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, **options)
    os.replace(tmp, chemin)
