"""Lecture paginée de Jellyfin (ou Emby) : une grosse bibliothèque est lue par pages, jamais d'un seul coup."""
from collections.abc import Callable, Iterator

PAR_PAGE = 500


def elements(get: Callable[[str], dict | None], chemin: str, par_page: int = PAR_PAGE) -> Iterator[dict]:
    """Tous les éléments d'une requête /Items, page par page. `get` fait l'appel HTTP et renvoie le JSON (ou None)."""
    debut = 0
    while True:
        r = get(f"{chemin}&StartIndex={debut}&Limit={par_page}") or {}
        lot = r.get("Items") or []
        yield from lot
        debut += len(lot)
        if len(lot) < par_page or debut >= int(r.get("TotalRecordCount") or 0):
            return
