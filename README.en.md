# Découverte

*[Version française](README.md)*

A self-hosted web app (a single page, designed for phones) that **suggests music, movies and TV shows to add to a Plex
or Jellyfin library**, then **has them downloaded automatically** by Lidarr (music), Radarr (movies) and Sonarr (shows).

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
4. **Exclusions**: albums you already own, declined or already requested.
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

The Movies tab appears when Radarr is set up. Suggestions are recalculated **every Monday** (and with the “Refresh”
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

Movie data comes from the public metadata API used by Radarr (`api.radarr.video`), with a 60-day cache and a pause
between requests. The first calculation can take an hour.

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
Optional: **Prowlarr** (quality check, fallback search), **Radarr** (Movies tab), **Sonarr** + TMDB key (TV shows tab).

1. Add the service from [`app/compose-extrait.yaml`](app/compose-extrait.yaml) to your `docker-compose.yaml`
   (image `ghcr.io/demrora/d-couverte:latest`) and adapt the host paths on the left.
2. `docker compose up -d decouverte`, then open `http://<your-server>:8689`.
3. *Without Docker*: a recent Python 3 is enough (tested with 3.13) — `DB=./decouverte.db python3 app/app.py`.
4. The **Settings** page opens by itself on first launch:
   - choose **Plex** or **Jellyfin**, enter the address and key, then “Test the connection”;
   - enter the **Lidarr** address and key, “Test the connection”: the profile and folder menus fill in;
   - choose the **quality**: “Lossless only” or “Any quality”;
   - optional: **Prowlarr** (then mark indexers as “Preferred” or “Ignored”);
   - optional: **Radarr** for the Movies tab, **Sonarr** and the **TMDB** key for the TV shows tab;
   - optional: **notifications** and **password**;
   - enter a **contact for MusicBrainz** (required by their service), then **Save**.
5. The first calculation starts (a few minutes). It then runs every night.

Settings are stored in the SQLite database (`/data`). Keys are never shown again by the page, and a key is never sent to
a new address unless it is typed again. The variables in [`app/env.exemple`](app/env.exemple) can still be used as
starting values (`LANGUE=en` for English).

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

### Where to find the keys

| Service | Where |
|---|---|
| Plex | “X-Plex-Token” of the owner account ([Plex help](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)) |
| Jellyfin | Dashboard → API Keys → “+” |
| Lidarr, Prowlarr, Radarr, Sonarr | Settings → General → API Key |
| TMDB | themoviedb.org → Settings → API (“API key” or “read access token”) |

## Repository layout

```
app/app.py            server, web page, album suggestions, settings, access, notifications
app/films.py          Movies tab: suggestions and download queue
app/series.py         TV shows tab: suggestions (TMDB) and adding to Sonarr
app/notes_albums.py   album score (Wikidata, Pitchfork)
app/langues.py        English translation of the page
app/exemples/         example personal lists
app/env.exemple       optional variables (starting values for the settings)
app/compose-extrait.yaml   Docker Compose service
docs/                 screenshots
Dockerfile            Docker image (published by .github/workflows/image.yml)
```

The code and its comments are in French. Everything is standard Python: nothing to install.

## Licence

[MIT](LICENSE)
