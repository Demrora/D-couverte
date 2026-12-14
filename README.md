# Découverte

Application web auto-hébergée (une seule page, pensée pour iPhone) qui **propose de la musique et des films à ajouter
à une bibliothèque Plex ou Jellyfin**, puis les **fait télécharger automatiquement** par Lidarr (musique) et Radarr (films).

Pour qui ? Toute personne qui a un homelab avec la suite *arr (Lidarr, Prowlarr, Radarr) et Plex ou Jellyfin.
Tout se règle depuis la page **Réglages** (⚙) : aucun fichier à modifier.

- **Python standard uniquement** : aucune dépendance à installer.
- Un seul fichier pour l'application (`app/app.py`), une base SQLite, un conteneur de 256 Mo.

<!-- Captures d'écran : déposer les images dans docs/ puis décommenter
![Découverte](docs/musique.png) ![Liste de souhaits](docs/souhaits.png) ![Films](docs/films.png)
-->

## Les trois onglets

| Onglet | Rôle |
|---|---|
| **Découverte** | Albums proposés d'après ce que vous écoutez réellement dans Plex ou Jellyfin |
| **Liste de souhaits** | Recherche par artiste, album ou titre de morceau, puis demande de l'album |
| **Films** | Propositions pour faire grandir la bibliothèque de films (objectif réglable) |

## Comment sont choisis les albums

Chaque nuit (et à la demande avec le bouton ↻) :

1. **Vos artistes les plus écoutés** : historique de lecture Plex, ou Jellyfin / Emby, sur 3 mois (réglable).
2. **Artistes similaires** : API publique Deezer (gratuite, sans clé).
3. **Albums populaires** de ces artistes, identifiés dans **MusicBrainz** (albums studio uniquement).
4. **Exclusions** : albums déjà possédés, refusés ou déjà demandés.
5. **Vérification de la qualité** (réglage « Sans perte uniquement ») : seuls les albums trouvables en FLAC/ALAC
   chez vos indexeurs (recherche Prowlarr) sont gardés. Avec « Toutes qualités », Lidarr décide selon son profil.
6. **Nouveautés** : albums de moins d'un an de vos artistes, affichés en tête.
7. **Indice ★ /10** : moyenne pondérée de notes critiques ouvertes (voir plus bas).

Une réserve de 180 albums alimente une sélection de 60 par jour. Un album ignoré 7 jours est mis en pause 21 jours ;
au plus 2 albums par artiste.

### Demande d'un album

Lidarr a tendance à surveiller plus que ce qu'on lui demande. Découverte suit donc une séquence prudente :
artiste ajouté sans surveillance → rafraîchissement ciblé → décochage des albums cochés automatiquement →
surveillance du **seul** album demandé → recherche. Si rien n'est trouvé, une **recherche de secours** interroge
Prowlarr (filtres qualité, artiste, album, liste noire ; indexeurs préférés en premier, indexeurs ignorés écartés)
et propose la meilleure version à Lidarr.
L'album n'est marqué « disponible » que lorsqu'il est **complet**.

## Films

Les propositions sont calculées par les scripts du dossier `films/` (lancés par cron) ; l'application lit
seulement le fichier `films-propositions.json` qu'ils produisent.

- Sources : sagas incomplètes, recommandations à partir des films possédés, franchises suivies.
- Rubriques : grands acteurs, réalisateurs préférés, grands classiques, sorties récentes bien notées.
- Filtres : note IMDb ≥ 7, au moins 5 000 votes, au moins 60 minutes, film déjà sorti.
- Un film demandé est ajouté à Radarr **sans recherche** ; `distribuer.py` lance ensuite les recherches petit à petit
  (nombre de téléchargements actifs limité, espace disque et NAS vérifiés).

## Indice composite des albums (★ /10)

| Source | Licence / accès | Utilisation |
|---|---|---|
| Wikidata (propriété P444) | CC0 | notes critiques publiées (AllMusic, Pitchfork, Rolling Stone…) |
| Jeu de données Hugging Face `mattismegevand/pitchfork` | MIT | critiques Pitchfork 1999-2023 |
| MusicBrainz | API publique | note des membres, pondérée par le nombre de votes |
| Deezer | API publique | nombre de fans (affiché comme popularité, hors indice) |

Aucune étoile n'est affichée si les sources sont insuffisantes. Les sites dont les conditions d'utilisation interdisent
la lecture automatique ne sont **pas** utilisés, et ce dépôt ne contient aucun « scraper ».

Pour reconstruire les notes : télécharger `reviews.csv` du jeu de données Pitchfork dans
`notes-albums/brut/pitchfork-hf.csv`, puis lancer `notes-albums/wikidata.py` et `notes-albums/construire.py`.

## Installation

Prérequis : Docker Compose, **Lidarr**, et **Plex ou Jellyfin** (Emby fonctionne aussi en général).
Facultatif : **Prowlarr** (vérification de la qualité, recherche de secours), **Radarr** (onglet Films).

1. Copier `app/app.py` sur la machine qui fait tourner Docker (par exemple dans `./decouverte/app.py`).
2. Ajouter le service de [`app/compose-extrait.yaml`](app/compose-extrait.yaml) à votre `docker-compose.yaml`
   et adapter les chemins de gauche.
3. `docker compose up -d decouverte`, puis ouvrir `http://<votre-serveur>:8689`.
4. La page **Réglages** s'ouvre toute seule au premier lancement :
   - choisir **Plex** ou **Jellyfin**, saisir l'adresse et la clé, puis « Tester la connexion » ;
   - saisir l'adresse et la clé de **Lidarr**, « Tester la connexion » : les menus des profils et du dossier se remplissent ;
   - choisir la **qualité** : « Sans perte uniquement » ou « Toutes qualités » ;
   - facultatif : **Prowlarr** (puis marquer des indexeurs comme « Préféré » ou « Ignoré ») et **Radarr** ;
   - saisir un **contact pour MusicBrainz** (exigé par leur service), puis **Enregistrer**.
5. Le premier calcul démarre (quelques minutes). Il est ensuite refait chaque nuit.

Les réglages sont enregistrés dans la base SQLite (`/data`). Les clés ne sont jamais réaffichées par la page, et une clé
n'est jamais envoyée à une nouvelle adresse sans être ressaisie. Les variables de [`app/env.exemple`](app/env.exemple)
restent possibles comme valeurs de départ.

> **Sécurité** : Découverte n'a pas de mot de passe. Gardez-la sur votre réseau local, ou placez-la derrière un VPN ou
> un proxy avec authentification.

Pour tester sans rien télécharger : variable `SANS_TACHES=1`.

### Où trouver les clés

| Service | Où |
|---|---|
| Plex | jeton « X-Plex-Token » du compte propriétaire ([aide Plex](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)) |
| Jellyfin | Tableau de bord → Clés API → « + » |
| Lidarr, Prowlarr, Radarr | Settings → General → API Key |

## Structure du dépôt

```
app/           l'application (serveur + page) et sa configuration d'exemple
docs/          captures d'écran
```

À venir : `films/` (calcul des propositions de films), `notes-albums/` (indice des albums), `cron/` (tâches planifiées).

## Licence

[MIT](LICENSE)
