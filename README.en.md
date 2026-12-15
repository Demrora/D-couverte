# Découverte

*[Version française](README.md)*

**Découverte recommends new albums, movies and TV shows based on what you actually listen to and watch**, then has
your *arr stack download them in one tap. Think of a streaming service's “For you” page, but for your own Plex or
Jellyfin library.

### How it works

1. **It looks at your usage**: the artists you play most in Plex or Jellyfin, the movies and shows you have watched.
2. **It finds what you are missing**: similar artists and their best albums, the rest of the movie series you started,
   movies and shows close to your favourites, well-rated recent releases. Anything you already own, or declined, is
   left out.
3. **You choose** on your phone: “Request” (or “Not interested” for an album or a show).
4. **Your tools do the rest**: the album goes to Lidarr, the movie to Radarr, the show to Sonarr, which search your
   indexers and hand it to your download client. It then shows up in Plex or Jellyfin, and Découverte lets you know
   (optional notification).

Suggestions are recalculated every night (music) or every week (movies, shows): the more you use your library, the
more they fit you. Découverte never downloads anything itself: it always goes through your *arr apps, with your quality
settings.

Who is it for? Anyone with a homelab running the *arr stack and Plex or Jellyfin.
Everything is set up from the **Settings** page (⚙): no file to edit.

- **Python standard library only**: no dependencies, a small Docker image (amd64 and arm64).
- One SQLite database, a container using less than 512 MB of memory.
- In **English** or **French** (browser language, or chosen in the settings).
- Can be **installed on your phone's home screen** like an app (Safari: Share → “Add to Home Screen”).

<!-- Screenshots: put the images in docs/ then uncomment
![Discover](docs/musique.png) ![Wishlist](docs/souhaits.png) ![Movies](docs/films.png) ![TV shows](docs/series.png)
-->

## Tabs

| Tab | What it does |
|---|---|
| **Découverte** | Albums suggested from what you actually listen to in Plex or Jellyfin |
| **Wishlist** | Search by artist, album or track title, then request the album |
| **Movies** *(optional)* | Suggestions to grow your movie library (adjustable goal), through Radarr |
| **TV shows** *(optional)* | Shows similar to the ones you watch, added to Sonarr in one tap |

The Movies and TV shows tabs only appear once they are set up. Each part is independent: you can use only movies or
shows, without Lidarr.

## How albums are picked

Every night (and on demand with the ↻ button):

1. **Your most-played artists**: play history from Plex, or Jellyfin / Emby, over 3 months (adjustable).
2. **Similar artists**: public Deezer API (free, no key).
3. **Popular albums** by those artists, identified in **MusicBrainz** (studio albums only).
4. **Exclusions**: albums you already own, declined or already requested, plus an optional list of your own
   (`ALBUMS_EXCLUS` variable, CSV file: see [`app/exemples/albums-exclus.exemple.csv`](app/exemples/albums-exclus.exemple.csv)).
5. **Quality check** (“Lossless only” setting): only albums available in FLAC/ALAC on your indexers (Prowlarr search)
   are kept. With “Any quality”, Lidarr decides according to its profile.
6. **New releases**: albums less than a year old by your artists, shown first.
7. **★ /10 score**: weighted average of open critic ratings (see below).

A reserve of 180 albums feeds a daily selection of 60. An album ignored for 7 days is paused for 21 days;
at most 2 albums per artist.

### Requesting an album

Lidarr tends to monitor more than you ask for. Découverte therefore follows a careful sequence: artist added without
monitoring → targeted refresh → automatically monitored albums unticked → **only** the requested album monitored →
search. If nothing is found, a **fallback search** queries Prowlarr (quality, artist, album and blocklist filters;
preferred indexers first, ignored indexers skipped) and hands the best release to Lidarr.
The album is only marked “available” once it is **complete**.

## Movies

The Movies tab appears when **Radarr** and a **TMDB key** (free, the same one as for TV shows) are set up. Suggestions are recalculated **every Monday** (and with the “Refresh”
button) by `app/films.py`, inside the container: no cron job or script to install.

- Adjustable **goal** (1,000 movies by default), counted on the movie libraries you choose.
- **Sources**: missing movies from collections you started, recommendations based on the movies you own (weighted by
  what was watched), and your personal lists.
- **Sections**: sagas to complete, your favourite actors, directors you like, great classics, well-rated recent
  releases, in the spirit of your movies, plus your own themed sections.
- **Filters**: IMDb rating ≥ 7, at least 5,000 votes, at least 60 minutes, already released.
- **“Refresh”** replaces the suggestions; those that were not requested are set aside for 6 months.
- **Download queue**: a requested movie is added to Radarr **without searching**. Every 15 minutes, Découverte starts a
  few searches only if there is room (simultaneous downloads, free disk space, NAS responding: all adjustable).
  A download stuck for 24 h does not count; from 3 stuck downloads, the queue pauses.

Movie data comes from the **official TMDB API** (60-day cache, short pause between requests).
**IMDb ratings** come from the [official IMDb dataset](https://developer.imdb.com/non-commercial-datasets/)
(`title.ratings.tsv.gz`), downloaded once a week; this data is for **personal, non-commercial use** only. If that file
cannot be reached, the TMDB rating is used instead (the movie sheet then says “TMDB”).
The first calculation can take an hour.

### Personal lists

The file `films/listes.json` in the data folder (`/data`) is created empty on the first calculation. You can add
followed franchises, themed sections, and movies added or excluded by hand: see
[`app/exemples/listes.exemple.json`](app/exemples/listes.exemple.json).

## TV shows

The TV shows tab appears when **Sonarr** and a **TMDB key** (free: create an account on themoviedb.org → Settings →
API) are set up. Suggestions are recalculated **every Tuesday** (and with the “Refresh” button) by `app/series.py`:

- starting point: the shows in your library, most watched first;
- recommendations from the official TMDB API, grouped as “Because you watch…”;
- exclusions: shows you already own, already in Sonarr, or marked “Not interested”;
- **“Refresh”** replaces the suggestions; those that were not requested are set aside for 6 months.

A requested show is added to Sonarr right away. By default **only the first season** is downloaded (adjustable: all
seasons, first episode, new episodes).

## Notifications

Optional: a message on **ntfy**, **Discord** or **Telegram** when a requested album is available (or cannot be found),
when a suggested movie arrives, or when a requested show has its first episodes. “Send a test” button in the settings.

## Album score (★ /10)

| Source | Licence / access | Use |
|---|---|---|
| Wikidata (property P444) | CC0 | published critic ratings (AllMusic, Pitchfork, Rolling Stone…) |
| Hugging Face dataset `mattismegevand/pitchfork` | MIT | Pitchfork reviews 1999-2023 |
| MusicBrainz | public API | member rating, weighted by number of votes |
| Deezer | public API | number of fans (shown as popularity, not in the score) |

No star is shown when there are not enough sources. Sites whose terms of use forbid automated reading are **not** used,
and this repository contains no scraper.

Ratings are updated **every Sunday** by `app/notes_albums.py`, inside the container. To add Pitchfork reviews
(optional): download `reviews.csv` from the Hugging Face dataset and put it in `/data/notes-albums/pitchfork.csv`.

## Installation

Requirements: Docker Compose, **Plex or Jellyfin** (Emby usually works too), and at least one service: **Lidarr**
(music), **Radarr** (movies) or **Sonarr** (TV shows).
Optional: **Prowlarr** (quality check, fallback search), **Radarr** + TMDB key (Movies tab), **Sonarr** +
TMDB key (TV shows tab).

1. Add the service from [`app/compose-extrait.yaml`](app/compose-extrait.yaml) to your `docker-compose.yaml`
   (image `ghcr.io/demrora/d-couverte:latest`) and adapt the host paths on the left.
2. `docker compose up -d decouverte`, then open `http://<your-server>:8689`.
   The container runs as user `1000:1000` (the `user:` line of the compose file) and must be able to write to the folder
   mounted on `/data`. If that folder did not exist, Docker created it as root: Découverte then stops with a message
   giving the command to run (`sudo chown -R 1000:1000 ./config/decouverte`). You can also put the owner of your folders
   in `user:` (often the same as for your other containers).
3. *Without Docker*: a recent Python 3 is enough (tested with 3.13) — `DB=./decouverte.db python3 app/app.py`.
4. The **Settings** page opens by itself on first launch:
   - choose **Plex** or **Jellyfin**, enter the address and key, then “Test the connection”;
   - enter the **Lidarr** address and key, “Test the connection”: the profile and folder menus fill in;
   - choose the **quality**: “Lossless only” or “Any quality”;
   - optional: **Prowlarr** (then mark indexers as “Preferred” or “Ignored”);
   - optional: the free **TMDB** key, needed by the Movies and TV shows tabs;
   - optional: **Radarr** for the Movies tab, **Sonarr** for the TV shows tab;
   - optional: **notifications** and **password**;
   - enter a **contact for MusicBrainz** (required by their service), then **Save**.
5. The first calculation starts (a few minutes). It then runs every night.

Settings are stored in the SQLite database (`/data`). Keys are never shown again by the page, and a key is never sent to
a new address unless it is typed again. The variables in [`app/env.exemple`](app/env.exemple) can still be used as
starting values (`LANGUE=en` for English).

### Updating

```bash
docker compose pull decouverte
```

```bash
docker compose up -d decouverte
```

Settings, requests and caches stay in `/data`: nothing is lost. Before updating, a copy of that folder is enough as a
backup (for example `cp -a ./config/decouverte ./config/decouverte.backup`). Read the [changelog](CHANGELOG.md): since
3.2, the Movies and TV shows tabs need a free **TMDB key** in the Settings.

The `latest` tag follows the newest version. To choose when you change versions, set a precise one in the compose file,
for example `ghcr.io/demrora/d-couverte:3.4`, and change that number when you decide to.

### Access and security

Without a password, anyone who can reach the page can use Découverte: keep it on your local network, or set up
protection in **Settings → Access**:

- a **password** (at least 8 characters, stored only as a PBKDF2 hash; 90-day session, at most 10 failed attempts per
  address and 30 in total per 10 minutes, one attempt at a time);
- or **login through a proxy** (Authelia, Authentik…): name of the forwarded header, e.g. `Remote-User`. Only use this
  if the page can **only** be reached through that proxy;
- an **API key** for your scripts: `X-Api-Key` header.

Actions sent by another site open in the browser are always refused.

Forgot the password:

```bash
docker exec decouverte python3 /app/app.py --reinitialiser-acces
```

then `docker restart decouverte`.

To test without downloading anything: variable `SANS_TACHES=1`.

### API for your scripts

With the `X-Api-Key` header (when protected access is set up), read-only:

| Address | Content |
|---|---|
| `GET /api/en-cours` | requested albums not arrived yet (artist, album, status, Lidarr ids) |
| `GET /api/demandes` | every album request, any status (MusicBrainz id, artist, album, status) |
| `GET /sante` | `{"ok": true}` when the app is up (always public) |

### Where to find the keys

| Service | Where |
|---|---|
| Plex | “X-Plex-Token” of the owner account ([Plex help](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)) |
| Jellyfin | Dashboard → API Keys → “+” |
| Lidarr, Prowlarr, Radarr, Sonarr | Settings → General → API Key |
| TMDB | themoviedb.org → Settings → API (“API key” or “read access token”) |

## Repository layout

```
app/app.py            web server: one small function per address (/api/...), GET and POST tables
app/config.py         constants and current settings (read everywhere as C.NAME)
app/reglages.py       Settings page: list of settings, saving, service tests
app/acces.py          password, sessions, attempt limit
app/base.py           SQLite database, cache, HTTP calls, log
app/musique.py        listening history (Plex / Jellyfin) and album suggestions
app/services.py       calls to Deezer, MusicBrainz and Lidarr
app/demandes.py       album requests to Lidarr, tracking, wishlist
app/secours.py        album release checks, fallback search (Prowlarr)
app/video.py          Radarr and Sonarr glue (requests, queue, arrivals)
app/films.py          Movies tab: suggestions (TMDB + IMDb ratings), download queue
app/series.py         TV shows tab: suggestions (TMDB)
app/tmdb.py           TMDB API calls
app/jellyfin.py       paged reading of Jellyfin
app/notes_albums.py   album score (Wikidata, Pitchfork)
app/notifications.py  notifications (ntfy, Discord, Telegram)
app/taches.py         background tasks (nightly calculations, download tracking, clean-up)
app/page.py           builds the web page; home-screen install
app/langues.py        English translation of the page
app/fichiers.py       reading and writing JSON files
app/web/              the page: index.html, style.css, app.js, connexion.html
app/exemples/         example personal lists
app/env.exemple       optional variables (starting values for the settings)
app/compose-extrait.yaml   Docker Compose service
tests/                automated tests, with fake services (see CONTRIBUTING.md)
docs/                 screenshots
Dockerfile            Docker image (published by .github/workflows/image.yml once tests pass)
```

The code and its comments are in French. Everything is standard Python: nothing to install. Tests: `python3 -m unittest discover -s tests`.

## Licence

[MIT](LICENSE)
