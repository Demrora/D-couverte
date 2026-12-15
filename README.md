# Découverte

*[English version](README.en.md)*

**Découverte recommande de nouveaux albums, films et séries d'après ce que vous écoutez et regardez vraiment**, puis
les fait télécharger par votre suite *arr en un geste. Une sorte de « Pour vous » de plateforme de streaming, mais pour
votre propre bibliothèque Plex ou Jellyfin.

### Comment ça marche

1. **Elle regarde votre utilisation** : les artistes que vous écoutez le plus dans Plex ou Jellyfin, les films et les
   séries que vous avez vus.
2. **Elle cherche ce qui vous manque** : artistes similaires et leurs meilleurs albums, suites de sagas commencées,
   films et séries proches de vos préférés, sorties récentes bien notées. Tout ce que vous avez déjà, ou avez refusé,
   est écarté.
3. **Vous choisissez** sur votre téléphone : « Demander » (ou « Pas intéressé » pour un album ou une série).
4. **Vos outils font le reste** : l'album part dans Lidarr, le film dans Radarr, la série dans Sonarr, qui le
   cherchent chez vos indexeurs et le confient à votre client de téléchargement. Il arrive ensuite dans Plex ou
   Jellyfin, et Découverte vous prévient (notification facultative).

Les propositions sont recalculées chaque nuit (musique) ou chaque semaine (films, séries) : plus vous utilisez votre
bibliothèque, plus elles vous ressemblent. Découverte ne télécharge rien elle-même : elle passe toujours par vos *arr,
avec vos réglages de qualité.

Pour qui ? Toute personne qui a un homelab avec la suite *arr et Plex ou Jellyfin.
Tout se règle depuis la page **Réglages** (⚙) : aucun fichier à modifier.

- **Python standard uniquement** : aucune dépendance, une image Docker légère (amd64 et arm64).
- Une base SQLite, un conteneur de moins de 512 Mo de mémoire.
- En **français** ou en **anglais** (langue du navigateur, ou à choisir dans les réglages).
- S'**installe sur l'écran d'accueil** du téléphone comme une application (Safari : Partager → « Sur l'écran d'accueil »).

<!-- Captures d'écran : déposer les images dans docs/ puis décommenter
![Découverte](docs/musique.png) ![Liste de souhaits](docs/souhaits.png) ![Films](docs/films.png) ![Séries](docs/series.png)
-->

## Les onglets

| Onglet | Rôle |
|---|---|
| **Découverte** | Albums proposés d'après ce que vous écoutez réellement dans Plex ou Jellyfin |
| **Liste de souhaits** | Recherche par artiste, album ou titre de morceau, puis demande de l'album |
| **Films** *(facultatif)* | Propositions pour faire grandir la bibliothèque de films (objectif réglable), via Radarr |
| **Séries** *(facultatif)* | Séries proches de celles que vous regardez, ajoutées à Sonarr en un geste |

Les onglets Films et Séries n'apparaissent que lorsqu'ils sont réglés. Chaque partie est indépendante : on peut utiliser
seulement les films ou les séries, sans Lidarr.

## Comment sont choisis les albums

Chaque nuit (et à la demande avec le bouton ↻) :

1. **Vos artistes les plus écoutés** : historique de lecture Plex, ou Jellyfin / Emby, sur 3 mois (réglable).
2. **Artistes similaires** : API publique Deezer (gratuite, sans clé).
3. **Albums populaires** de ces artistes, identifiés dans **MusicBrainz** (albums studio uniquement).
4. **Exclusions** : albums déjà possédés, refusés ou déjà demandés, et ceux d'une liste facultative à vous
   (variable `ALBUMS_EXCLUS`, fichier CSV : voir [`app/exemples/albums-exclus.exemple.csv`](app/exemples/albums-exclus.exemple.csv)).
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

L'onglet Films apparaît quand **Radarr** et une **clé TMDB** (gratuite, la même que pour les séries) sont réglés. Les propositions sont recalculées **chaque lundi** (et avec le bouton
« Recharger ») par `app/films.py`, dans le conteneur lui-même : ni cron ni script à installer.

- **Objectif** réglable (1 000 films par défaut), compté sur les bibliothèques de films que vous choisissez.
- **Sources** : films manquants des sagas commencées, recommandations à partir des films possédés (pondérées par ce qui
  a été vu), et vos listes personnelles.
- **Rubriques** : Sagas à compléter, Tes grands acteurs, Réalisateurs que tu aimes, Grands classiques,
  Sorties récentes bien notées, Dans la lignée de tes films, plus vos rubriques à thème.
- **Filtres** : note IMDb ≥ 7, au moins 5 000 votes, au moins 60 minutes, film déjà sorti.
- **« Recharger »** remplace les propositions ; celles qui n'ont pas été demandées sont écartées pendant 6 mois.
- **File d'attente** : un film demandé est ajouté à Radarr **sans recherche**. Toutes les 15 minutes, Découverte lance
  quelques recherches seulement s'il reste de la place (nombre de téléchargements simultanés, espace disque libre,
  NAS qui répond : tout est réglable). Un téléchargement bloqué depuis 24 h ne compte pas ; à partir de 3 bloqués,
  la file se met en pause.

Les fiches de films viennent de l'**API officielle de TMDB** (cache de 60 jours, courte pause entre deux requêtes).
Les **notes IMDb** viennent du [jeu de données officiel d'IMDb](https://developer.imdb.com/non-commercial-datasets/)
(`title.ratings.tsv.gz`), téléchargé une fois par semaine ; ces données sont réservées à un **usage personnel et non
commercial**. Si ce fichier est inaccessible, la note TMDB sert à la place (la fiche indique alors « TMDB »).
Le premier calcul peut prendre une heure.

### Listes personnelles

Le fichier `films/listes.json` du dossier de données (`/data`) est créé vide au premier calcul. On peut y ajouter des
franchises suivies, des rubriques à thème, des films ajoutés ou exclus à la main : voir
[`app/exemples/listes.exemple.json`](app/exemples/listes.exemple.json).

## Séries

L'onglet Séries apparaît quand **Sonarr** et une **clé TMDB** (gratuite : compte sur themoviedb.org → Paramètres → API)
sont réglés. Les propositions sont recalculées **chaque mardi** (et avec le bouton « Recharger ») par `app/series.py` :

- point de départ : les séries de votre bibliothèque, les plus regardées d'abord ;
- recommandations de l'API officielle de TMDB, regroupées par « Parce que tu regardes… » ;
- exclusions : séries déjà possédées, déjà dans Sonarr, ou marquées « Pas intéressé » ;
- **« Recharger »** remplace les propositions ; celles qui n'ont pas été demandées sont écartées pendant 6 mois.

Une série demandée est ajoutée à Sonarr tout de suite. Par défaut, **seule la première saison** est téléchargée
(réglable : toutes les saisons, premier épisode, nouveaux épisodes).

## Notifications

Facultatif : un message sur **ntfy**, **Discord** ou **Telegram** quand un album demandé est disponible (ou introuvable),
quand un film proposé arrive, ou quand une série demandée a ses premiers épisodes. Bouton « Envoyer un test » dans les
réglages.

## Indice composite des albums (★ /10)

| Source | Licence / accès | Utilisation |
|---|---|---|
| Wikidata (propriété P444) | CC0 | notes critiques publiées (AllMusic, Pitchfork, Rolling Stone…) |
| Jeu de données Hugging Face `mattismegevand/pitchfork` | MIT | critiques Pitchfork 1999-2023 |
| MusicBrainz | API publique | note des membres, pondérée par le nombre de votes |
| Deezer | API publique | nombre de fans (affiché comme popularité, hors indice) |

Aucune étoile n'est affichée si les sources sont insuffisantes. Les sites dont les conditions d'utilisation interdisent
la lecture automatique ne sont **pas** utilisés, et ce dépôt ne contient aucun « scraper ».

Les notes sont mises à jour **chaque dimanche** par `app/notes_albums.py`, dans le conteneur. Pour ajouter les critiques
Pitchfork (facultatif) : télécharger `reviews.csv` du jeu de données sur Hugging Face et le déposer dans
`/data/notes-albums/pitchfork.csv`.

## Installation

Prérequis : Docker Compose, **Plex ou Jellyfin** (Emby fonctionne aussi en général), et au moins un service :
**Lidarr** (musique), **Radarr** (films) ou **Sonarr** (séries).
Facultatif : **Prowlarr** (vérification de la qualité, recherche de secours), **Radarr** + clé TMDB (onglet Films),
**Sonarr** + clé TMDB (onglet Séries).

1. Ajouter le service de [`app/compose-extrait.yaml`](app/compose-extrait.yaml) à votre `docker-compose.yaml`
   (image `ghcr.io/demrora/d-couverte:latest`) et adapter les chemins de gauche.
2. `docker compose up -d decouverte`, puis ouvrir `http://<votre-serveur>:8689`.
   Le conteneur tourne avec l'utilisateur `1000:1000` (ligne `user:` du compose) et doit pouvoir écrire dans le dossier
   monté sur `/data`. Si ce dossier n'existait pas, Docker l'a créé en root : Découverte s'arrête alors avec un message
   qui donne la commande à lancer (`sudo chown -R 1000:1000 ./config/decouverte`). Vous pouvez aussi mettre dans
   `user:` le propriétaire de vos dossiers (souvent le même que pour vos autres conteneurs).
3. *Sans Docker* : un Python 3 récent suffit (testé avec 3.13) — `DB=./decouverte.db python3 app/app.py`.
4. La page **Réglages** s'ouvre toute seule au premier lancement :
   - choisir **Plex** ou **Jellyfin**, saisir l'adresse et la clé, puis « Tester la connexion » ;
   - saisir l'adresse et la clé de **Lidarr**, « Tester la connexion » : les menus des profils et du dossier se remplissent ;
   - choisir la **qualité** : « Sans perte uniquement » ou « Toutes qualités » ;
   - facultatif : **Prowlarr** (puis marquer des indexeurs comme « Préféré » ou « Ignoré ») ;
   - facultatif : la clé **TMDB** (gratuite), nécessaire aux onglets Films et Séries ;
   - facultatif : **Radarr** pour l'onglet Films (profil, dossier, objectif, bibliothèques, file d'attente) ;
   - facultatif : **Sonarr** pour l'onglet Séries ;
   - facultatif : **notifications** et **mot de passe** ;
   - saisir un **contact pour MusicBrainz** (exigé par leur service), puis **Enregistrer**.
5. Le premier calcul démarre (quelques minutes). Il est ensuite refait chaque nuit.

Les réglages sont enregistrés dans la base SQLite (`/data`). Les clés ne sont jamais réaffichées par la page, et une clé
n'est jamais envoyée à une nouvelle adresse sans être ressaisie. Les variables de [`app/env.exemple`](app/env.exemple)
restent possibles comme valeurs de départ.

### Mettre à jour

```bash
docker compose pull decouverte
```

```bash
docker compose up -d decouverte
```

Les réglages, les demandes et les caches restent dans `/data` : rien n'est perdu. Avant une mise à jour, une copie de ce
dossier suffit comme sauvegarde (par exemple `cp -a ./config/decouverte ./config/decouverte.sauvegarde`). Lisez le
[journal des versions](CHANGELOG.md) : depuis la 3.2, les onglets Films et Séries demandent une **clé TMDB** (gratuite)
dans les Réglages.

L'étiquette `latest` suit la dernière version. Pour choisir quand vous changez de version, indiquez-en une précise dans
le compose, par exemple `ghcr.io/demrora/d-couverte:3.4`, et changez ce numéro quand vous le décidez.

### Accès et sécurité

Sans mot de passe, Découverte est ouverte à toute personne qui peut joindre la page : gardez-la sur votre réseau local,
ou réglez une protection dans **Réglages → Accès** :

- **mot de passe** (au moins 8 caractères, enregistré seulement sous forme d'empreinte PBKDF2 ; session de 90 jours,
  10 essais ratés par adresse et 30 en tout par 10 minutes au plus, un essai à la fois) ;
- ou **connexion par un proxy** (Authelia, Authentik…) : nom de l'en-tête transmis, par ex. `Remote-User`. À n'utiliser
  que si la page n'est joignable **que** par ce proxy ;
- **clé API** pour vos scripts : en-tête `X-Api-Key`.

Les actions envoyées par un autre site ouvert dans le navigateur sont toujours refusées.

Mot de passe oublié :

```bash
docker exec decouverte python3 /app/app.py --reinitialiser-acces
```

puis `docker restart decouverte`.

Pour tester sans rien télécharger : variable `SANS_TACHES=1`.

### API pour vos scripts

Avec l'en-tête `X-Api-Key` (si un accès protégé est réglé), en lecture :

| Adresse | Contenu |
|---|---|
| `GET /api/en-cours` | albums demandés pas encore arrivés (artiste, album, statut, identifiants Lidarr) |
| `GET /api/demandes` | toutes les demandes d'albums, tous statuts (identifiant MusicBrainz, artiste, album, statut) |
| `GET /sante` | `{"ok": true}` si l'application répond (toujours public) |

### Où trouver les clés

| Service | Où |
|---|---|
| Plex | jeton « X-Plex-Token » du compte propriétaire ([aide Plex](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)) |
| Jellyfin | Tableau de bord → Clés API → « + » |
| Lidarr, Prowlarr, Radarr, Sonarr | Settings → General → API Key |
| TMDB | themoviedb.org → Paramètres → API (« clé d'API » ou « jeton d'accès en lecture ») |

## Structure du dépôt

```
app/app.py            serveur web : une petite fonction par adresse (/api/...), tables GET et POST
app/config.py         constantes et réglages en cours (lus partout sous la forme C.NOM)
app/reglages.py       page Réglages : liste des réglages, enregistrement, test des services
app/acces.py          mot de passe, sessions, limite d'essais
app/base.py           base SQLite, cache, appels HTTP, journal
app/musique.py        écoutes (Plex / Jellyfin) et calcul des suggestions d'albums
app/services.py       appels à Deezer, MusicBrainz et Lidarr
app/demandes.py       demandes d'albums à Lidarr, suivi, liste de souhaits
app/secours.py        vérification d'une version d'album, recherche de secours (Prowlarr)
app/video.py          liens avec Radarr et Sonarr (demandes, file d'attente, arrivées)
app/films.py          onglet Films : calcul des propositions (TMDB + notes IMDb), file d'attente
app/series.py         onglet Séries : propositions (TMDB)
app/tmdb.py           appels à l'API de TMDB
app/jellyfin.py       lecture de Jellyfin page par page
app/notes_albums.py   indice composite des albums (Wikidata, Pitchfork)
app/notifications.py  notifications (ntfy, Discord, Telegram)
app/taches.py         tâches de fond (calculs de nuit, suivi des téléchargements, ménage)
app/page.py           assemble la page web ; installation sur l'écran d'accueil
app/langues.py        traduction anglaise de la page
app/fichiers.py       lecture et écriture des fichiers JSON
app/web/              la page : index.html, style.css, app.js, connexion.html
app/exemples/         exemple de listes personnelles
app/env.exemple       variables facultatives (valeurs de départ des réglages)
app/compose-extrait.yaml   service Docker Compose
tests/                tests automatiques, avec de faux services (voir CONTRIBUTING.md)
docs/                 captures d'écran
Dockerfile            image Docker (publiée par .github/workflows/image.yml après les tests)
```

Tout est en Python standard : aucune dépendance à installer. Tests : `python3 -m unittest discover -s tests`.

## Licence

[MIT](LICENSE)
