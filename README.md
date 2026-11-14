# Cine — what to watch in Singapore cinemas

A movie recommendation app for the Singapore cinema slate. It pulls what's showing
this week, lets you rate films, and ranks the rest with a "why this?" reason built
from the genres, directors and cast you already enjoy.

## How the data works

The app reads from **TMDB** (`/movie/now_playing`, region `SG`) — a free, official API
rather than a scrape of any cinema chain's site. GV doesn't expose its schedule, and its
`robots.txt` disallows AI agents, so scraping it isn't an option. TMDB carries the same
Singapore releases, plus posters, ratings, genres and credits.

The slate is **cached in the app's own database**, so page loads never hammer the API. It
refreshes three ways:

- **Daily, in the background** (`backend/scheduler.py`) — every 24 hours, with a 30-minute
  backoff after a failure. Across multiple replicas the job is claimed cooperatively
  through the database, so exactly one pod does the work. Check it with
  `GET /api/schedule`.
- **On boot**, if the cache is stale (not on every restart).
- **On demand** — `POST /api/sync`, or the "Refresh slate" button.

Films that leave cinemas are flagged rather than deleted, so your ratings keep shaping
your taste profile after they're gone.

### What each film carries

Beyond the now-showing basics (title, synopsis, poster, runtime, genres, director, cast):

| Field | Source | Notes |
|---|---|---|
| `tagline` | TMDB | e.g. "The end is the beginning." |
| `keywords` | TMDB | Thematic tags, also used in recommendations |
| `certification` | TMDB release dates | Singapore rating — **PG13 / NC16 / M18 / R21** |
| `trailer_url` | TMDB videos | Official trailer, YouTube |
| `full_cast` | TMDB credits | Up to 20 names, beyond the 5 used for scoring |
| `reviews` | TMDB reviews | Licensed via the API; up to 3 per film |
| `rt_critic_score` | **OMDb** | Rotten Tomatoes Tomatometer |
| `rt_audience_score` | **OMDb** | Rotten Tomatoes audience score |

Rotten Tomatoes' own pages are **not** scraped: their review text loads behind a login
and is Fandango's copyrighted content, so it is deliberately not collected. OMDb is the
licensed route to the RT scores, and it's optional — without `OMDB_API_KEY` those two
fields are `null` and everything else is unaffected.

**Without an API key** the app runs on a small built-in demo catalogue of 10 films, so it
is usable immediately. Add the key and it switches to the live slate.

## Setup

1. Get a free TMDB API token: themoviedb.org → Settings → API → request a key. Use the
   **API Read Access Token** (the long JWT), not the short v3 key.
2. Set it as `TMDB_API_KEY` — in the portal under Settings → Secrets, or locally in the
   environment.

## Running locally

OceanBase speaks the MySQL wire protocol, so a local MySQL is a faithful stand-in:

```bash
docker compose up -d db
docker compose run --rm migrate

cd backend
DATABASE_URL="mysql://root:root@localhost:3306/app" \
TMDB_API_KEY="your-token" \
  uvicorn main:app --reload

cd frontend
npm install && npm run dev      # proxies /api -> :8000
```

Without `DATABASE_URL` the backend still runs, but in read-only demo mode — the
catalogue and recommendations work and rating is disabled with a clear error.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | readiness probe |
| GET | `/api/movies` | the current slate, with your ratings folded in |
| GET | `/api/movies/{id}` | one film |
| GET | `/api/recommendations` | ranked picks with explanations |
| POST | `/api/ratings` | `{movie_id, score}` — score 0–10 |
| DELETE | `/api/ratings/{id}` | clear a rating |
| POST | `/api/sync` | pull the live slate into the cache, now |
| GET | `/api/me` | signed-in identity, when Google SSO is on |
| GET | `/api/schedule` | when the slate last refreshed, and when it is next due |

## How recommendations work

Content-based filtering, no training data required:

- Each rating contributes `score - 5`, so a 10 adds +5 and a 0 subtracts 5.
- Those weights accumulate against the film's **genres**, **directors** (×1.5) and
  **cast**.
- Each unseen film is scored against that profile, with a small popularity nudge so
  ties resolve sensibly and the first visit isn't empty.
- The strongest positive contributors become the "why this?" line.

With no ratings at all it falls back to popularity, so the app is useful on first visit.

## Deploying

This is a Substrait project — `/substrait:deploy`. See `CLAUDE.md` for the platform
contract. `tests/run_fake_mysql.py` is local tooling only and is not part of the app.