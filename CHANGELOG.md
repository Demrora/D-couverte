# Journal des versions

Format inspiré de [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/). Les numéros suivent `MAJEUR.MINEUR`.
*English: see the commit messages, or ask your favourite translator — every entry is short.*

## 3.4 — 2026-12

### Corrigé
- Version anglaise : un statut suivi d'un détail (« Introuvable · aucune version lossless… ») et l'erreur affichée
  sous les suggestions restaient en français, comme « En file d'attente · 3e » (films) et « Plex répond · aucune
  bibliothèque de musique trouvée ».
- Une trentaine de messages du serveur (progression du calcul, détails des demandes, erreurs) n'avaient pas de
  traduction anglaise : ils en ont une.

### Ajouté
- Au démarrage, si Découverte ne peut pas écrire dans `/data` (dossier créé en root par Docker), il s'arrête avec un
  message clair qui donne la commande à lancer, au lieu d'une erreur SQLite.
- README : section **Mettre à jour** (commandes, sauvegarde de `/data`, clé TMDB depuis la 3.2, choisir une version
  précise de l'image) et explication de la ligne `user:` du compose.
- Image Docker : une version publiée (étiquette `v3.4`) donne aussi l'image `ghcr.io/demrora/d-couverte:3.4`.
- **Tests** : chaque message du serveur affiché dans la page doit avoir sa traduction anglaise ; recherche de secours
  chez les indexeurs (versions gardées ou écartées, indexeurs préférés et ignorés, liste noire de Lidarr, refus de
  Lidarr) ; pastille « FLAC » ; dossier `/data` non accessible. 66 tests en tout.

### Sécurité
- **Dependabot** propose chaque mois les mises à jour des actions GitHub et de l'image de base Python.
- Actions Docker mises à jour (fin de Node.js 20 sur GitHub).

## 3.3 — 2026-12

### Changé
- La « liste de courses » propre à une installation devient une **liste d'albums à ne jamais proposer**, documentée :
  variable `ALBUMS_EXCLUS`, fichier CSV (voir `app/exemples/albums-exclus.exemple.csv`). L'ancien nom `COURSES` et
  l'ancien chemin restent reconnus.
- `GET /api/en-cours` et `GET /api/demandes` sont documentés comme API pour vos scripts (README).
- Dates affichées partout de la même façon, dans la langue de la page (« 15 déc. 2026 » / « 15 Dec 2026 »).
- Plus de mentions d'outils personnels dans les messages (« qBittorrent », « courses de nuit »…) ; deux messages
  de suivi traduits en anglais.

### Ajouté
- **Tests de la partie musique** : calcul des suggestions (historique d'écoute, artistes similaires, exclusions) et
  demandes à Lidarr. Ils vérifient les règles de sécurité : un nouvel artiste est ajouté sans surveillance ni
  recherche, seul l'album demandé est surveillé puis cherché, rien n'est lancé si un autre album de l'artiste est
  surveillé, et tout est dé-surveillé à l'arrivée. 47 tests en tout.

### Sécurité
- Actions GitHub `checkout` et `setup-python` mises à jour (fin de Node.js 20 sur GitHub).

## 3.2 — 2026-12

### ⚠️ À faire en mettant à jour
- L'onglet **Films** demande maintenant une **clé TMDB** (gratuite, la même que pour les séries) :
  Réglages → bloc « TMDB ». Sans elle, l'onglet Films disparaît jusqu'à ce qu'elle soit saisie.

### Changé
- Fiches de films : **API officielle de TMDB** au lieu de l'API interne de Radarr (`api.radarr.video`), qui n'est pas
  une API publique. Le cache est 10 fois plus léger.
- Notes IMDb : **jeu de données officiel d'IMDb** (`title.ratings.tsv.gz`, usage personnel), téléchargé chaque
  semaine. S'il est inaccessible, la note TMDB sert à la place et la fiche l'indique.
- La clé TMDB a son propre bloc dans les Réglages (films et séries).
- Lecture et écriture des fichiers JSON regroupées (`app/fichiers.py`) : écriture atomique, fichier abîmé ignoré
  proprement au lieu de faire échouer un calcul.

### Code
- `app.py` (2 700 lignes) découpé en modules par thème ; la page web est dans `app/web/` (HTML, CSS, JavaScript
  séparés et lisibles) au lieu d'une grande chaîne Python. Le serveur a une petite fonction par adresse.
- Plus de requête SQL assemblée avec des noms venus de l'extérieur (liste fixe de colonnes) ; connexions SQLite
  toujours fermées ; erreurs attendues nommées au lieu de « toute erreur » quand elles étaient ignorées sans trace.
- Annotations de types sur les fonctions publiques.

### Ajouté
- Page compressée (gzip) : environ 4 fois moins de données à charger sur téléphone.
- Ménage hebdomadaire du cache dans la base (les réponses de plus de 45 jours sont effacées).
- Jellyfin lu par pages de 500 (films, séries, épisodes vus) : les grosses bibliothèques ne saturent plus rien.
- Adresses de MusicBrainz et Deezer réglables (`MUSICBRAINZ_API`, `DEEZER_API`), comme `TMDB_API`.
- **Tests automatiques** (`tests/`, 40 tests, Python standard) avec de faux Plex, Jellyfin, Lidarr, Prowlarr, Radarr,
  Sonarr, TMDB, MusicBrainz, ntfy et Discord : rien ne sort sur Internet. Ils tournent sur GitHub à chaque envoi.
- Un test vérifie que chaque texte de la page a sa traduction anglaise.
- `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, modèles de signalement GitHub.

### Corrigé
- Notifications **ntfy** vers un serveur installé dans un sous-dossier (`https://exemple.fr/ntfy/sujet`) : erreur 401.
- Infobulle « Déjà demandé » non traduite en anglais.

### Sécurité
- Actions GitHub épinglées par leur identifiant exact (SHA) ; l'image n'est construite que si les tests passent.

## 3.1 — 2026-12-14

### Sécurité
- Formulaires protégés contre les requêtes venant d'un autre site (CSRF).
- Limite d'essais de mot de passe impossible à contourner avec l'en-tête `X-Forwarded-For` ; essais simultanés ralentis.

### Changé
- Les onglets Films et Séries fonctionnent sans Lidarr (sans la musique).
- « Recharger » les séries écarte les anciennes propositions pendant 6 mois, comme pour les films.

## 3.0 — 2026-12-14

### Ajouté
- Image Docker multi-architecture publiée sur `ghcr.io`.
- Mot de passe facultatif, clé d'API, connexion derrière un proxy d'authentification.
- Onglet **Séries** (Sonarr + TMDB).
- Notifications (ntfy, Discord, Telegram).
- Application installable sur l'écran d'accueil du téléphone.
- Version anglaise de la page.

## 2.9 — 2026-12-14
- Onglet Films et notes des albums calculés dans l'application (plus de script à installer).

## 2.8 — 2026-12-14
- Page Réglages, prise en charge de Jellyfin, choix de la qualité.

## 2.7 — 2026-12-14
- Première version publiée.
