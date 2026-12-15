# Contribuer

Merci de l'intérêt ! *English is welcome too: issues and pull requests can be written in English.*

## Principes du projet
- **Python standard uniquement** : aucune dépendance à installer, ni pour l'application ni pour les tests.
- **Seulement des API officielles ou des jeux de données publiés pour ça** (Plex, Jellyfin, *arr, TMDB, IMDb,
  MusicBrainz, Deezer, Wikidata…). Pas d'aspiration de pages web (« scraping »).
- **Pas de logo ni de nom de marque d'un autre service dans l'interface.**
- La page doit rester utilisable **sur téléphone**.
- Le code et ses commentaires sont en français ; les noms techniques suivent ceux des API.

## Lancer en local
```bash
DB=./decouverte.db python3 app/app.py
```
Puis ouvrir http://localhost:8689 (variable `PORT` pour changer le port).

## Tests
```bash
python3 -m unittest discover -s tests -v
```
Les tests démarrent l'application dans un sous-processus, contre de faux services (`tests/faux_services.py`, et `tests/faux_musique.py` pour Deezer, MusicBrainz et Lidarr). Ils
n'ont besoin ni d'Internet ni de Docker, et prennent une trentaine de secondes. Ils tournent aussi sur GitHub à chaque
envoi et à chaque demande de fusion.

Si vous ajoutez un texte à la page, ou un message du serveur affiché dans la page, ajoutez sa traduction dans
`app/langues.py` : `tests/test_page.py` et `tests/test_traductions.py` le vérifient.

## Proposer une modification
1. Une modification = un sujet. Décrivez le problème et comment vous l'avez vérifié.
2. Ajoutez ou adaptez un test quand c'est possible.
3. Ajoutez une ligne dans `CHANGELOG.md` (section de la prochaine version).
