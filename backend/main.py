"""Cine — what to watch in Singapore cinemas this week.

Contract: listens on 8000, serves GET /health, API under /api.
Database: OceanBase (MySQL wire) via asyncmy; DATABASE_URL injected by the platform.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

import catalog
import chat as chat_engine
import db
import recommend as rec
import scheduler

log = logging.getLogger("cine")
logging.basicConfig(level=logging.INFO)

POSTER_BASE = "https://image.tmdb.org/t/p/w500"
BACKDROP_BASE = "https://image.tmdb.org/t/p/w1280"


# --------------------------------------------------------------------------- models


class ReviewOut(BaseModel):
    author: str
    rating: float | None
    excerpt: str
    url: str | None


class MovieOut(BaseModel):
    id: int
    title: str
    overview: str | None
    poster_url: str | None
    backdrop_url: str | None
    release_date: str | None
    runtime: int | None
    vote_average: float | None
    popularity: float | None
    genres: list[str]
    directors: list[str]
    cast: list[str]
    source: str
    your_rating: int | None = None
    # Enrichment
    tagline: str | None = None
    keywords: list[str] = []
    certification: str | None = None
    trailer_url: str | None = None
    full_cast: list[str] = []
    reviews: list[ReviewOut] = []
    rt_critic_score: int | None = None
    rt_audience_score: int | None = None
    last_seen: str | None = None
    departed_at: str | None = None


class CatalogueOut(BaseModel):
    movies: list[MovieOut]
    source: str
    region: str
    synced_at: str | None


class RecommendationOut(BaseModel):
    movie: MovieOut
    score: float
    reasons: list[str]


class RecommendationsOut(BaseModel):
    recommendations: list[RecommendationOut]
    based_on_ratings: int
    note: str | None = None


class RatingIn(BaseModel):
    movie_id: int
    score: int  # 0-10


class RatingResult(BaseModel):
    ok: bool
    movie_id: int
    score: int


class SyncResult(BaseModel):
    ok: bool
    count: int
    source: str
    note: str | None = None


class Health(BaseModel):
    status: str


class Me(BaseModel):
    email: str | None
    user: str | None


# --------------------------------------------------------------------------- lifecycle


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    if db.available():
        try:
            # Goes through the scheduler so a near-simultaneous rollout of several
            # replicas doesn't have each of them pull the whole slate at once.
            await scheduler.refresh_once()
        except Exception:  # a bad key or TMDB outage must not stop the app booting
            log.warning("initial catalogue refresh failed", exc_info=True)

    task = asyncio.create_task(scheduler.loop())
    yield
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass
    await db.disconnect()


app = FastAPI(title="Cine — Singapore cinema picks", lifespan=lifespan)


# --------------------------------------------------------------------------- helpers


USER_COOKIE = "cine_uid"


def user_key(request: Request, response: Response | None = None) -> str:
    """Identity under Google SSO, or a stable per-browser anonymous id.

    The platform's auth proxy injects X-Forwarded-Email on gated requests while SSO is
    enabled. When it is absent (SSO off, public paths, local dev) we need a *stable*
    identifier, so the browser gets a random cookie.

    Do NOT key on request.client.host here: that is the ingress pod's address, and the
    app is served by several of them, so the same visitor became several different
    users depending on which pod handled the request. The symptom was ratings vanishing
    and `based_on_ratings` flickering between requests.
    """
    email = request.headers.get("x-forwarded-email")
    if email:
        return email.lower()

    existing = request.cookies.get(USER_COOKIE)
    if existing:
        return f"anon:{existing}"

    fresh = secrets.token_urlsafe(18)
    if response is not None:
        # A year, Lax: it is only a taste profile, not a credential, and Lax keeps it
        # working across ordinary top-level navigations without inviting CSRF.
        response.set_cookie(
            USER_COOKIE, fresh, max_age=365 * 24 * 3600,
            httponly=True, samesite="lax", path="/",
        )
    return f"anon:{fresh}"


def poster_url(path: str | None) -> str | None:
    return f"{POSTER_BASE}{path}" if path else None


def backdrop_url(path: str | None) -> str | None:
    return f"{BACKDROP_BASE}{path}" if path else None


def to_out(movie: catalog.Movie, your_rating: int | None = None) -> MovieOut:
    return MovieOut(
        id=movie.id,
        title=movie.title,
        overview=movie.overview,
        poster_url=poster_url(movie.poster_path),
        backdrop_url=backdrop_url(movie.backdrop_path),
        release_date=movie.release_date,
        runtime=movie.runtime,
        vote_average=float(movie.vote_average) if movie.vote_average is not None else None,
        popularity=float(movie.popularity) if movie.popularity is not None else None,
        genres=movie.genres,
        directors=movie.directors,
        cast=movie.cast,
        source=movie.source,
        your_rating=your_rating,
        tagline=movie.tagline,
        keywords=movie.keywords,
        certification=movie.certification,
        trailer_url=(
            f"https://www.youtube.com/watch?v={movie.trailer_key}"
            if movie.trailer_key else None
        ),
        full_cast=movie.full_cast,
        reviews=[ReviewOut(**review.__dict__) for review in movie.reviews],
        rt_critic_score=movie.rt_critic_score,
        rt_audience_score=movie.rt_audience_score,
        last_seen=movie.last_seen,
        departed_at=movie.departed_at,
    )


MOVIE_COLUMNS = (
    "id, title, overview, poster_path, backdrop_path, release_date, runtime, "
    "vote_average, popularity, source, tagline, certification, trailer_key, "
    "imdb_id, rt_critic_score, rt_audience_score, cached_at, first_seen, departed_at"
)


def _row_to_movie(row) -> catalog.Movie:
    return catalog.Movie(
        id=row[0], title=row[1], overview=row[2], poster_path=row[3],
        backdrop_path=row[4], release_date=_as_date(row[5]), runtime=row[6],
        vote_average=float(row[7]) if row[7] is not None else None,
        popularity=float(row[8]) if row[8] is not None else None,
        genres=[], directors=[], cast=[], source=row[9],
        tagline=row[10],
        certification=row[11],
        trailer_key=row[12],
        imdb_id=row[13],
        rt_critic_score=int(row[14]) if row[14] is not None else None,
        rt_audience_score=int(row[15]) if row[15] is not None else None,
        # For a departed film this is the last sync that still listed it, i.e. a
        # usable "last seen showing" date. For a current film it is just the last
        # refresh time, so only surface it for departed ones.
        last_seen=_as_datetime(row[16]),
        first_seen=_as_datetime(row[17]),
        departed_at=_as_datetime(row[18]),
    )


async def _attach_people(movies: dict[int, catalog.Movie], where: str, args: tuple) -> None:
    """Fill in genres, directors and cast for films already in `movies`."""
    for movie_id, genre in await db.fetch_all(
        f"SELECT movie_id, genre FROM movie_genres WHERE {where}", args
    ):
        if movie_id in movies:
            movies[movie_id].genres.append(genre)

    for movie_id, role, person in await db.fetch_all(
        f"SELECT movie_id, role, person_name FROM movie_people WHERE {where} ORDER BY position",
        args,
    ):
        if movie_id in movies:
            if role == "director":
                movies[movie_id].directors.append(person)
            elif role == "cast":
                movies[movie_id].cast.append(person)

    for movie_id, keyword in await db.fetch_all(
        f"SELECT movie_id, keyword FROM movie_keywords WHERE {where}", args
    ):
        if movie_id in movies:
            movies[movie_id].keywords.append(keyword)

    for movie_id, person in await db.fetch_all(
        f"SELECT movie_id, person_name FROM movie_full_cast WHERE {where} ORDER BY position",
        args,
    ):
        if movie_id in movies:
            movies[movie_id].full_cast.append(person)

    for movie_id, author, rating, excerpt, url in await db.fetch_all(
        f"SELECT movie_id, author, rating, excerpt, url FROM movie_reviews "
        f"WHERE {where} ORDER BY position",
        args,
    ):
        if movie_id in movies:
            movies[movie_id].reviews.append(
                catalog.Review(
                    author=author,
                    rating=float(rating) if rating is not None else None,
                    excerpt=excerpt,
                    url=url,
                )
            )


async def load_catalogue() -> dict[int, catalog.Movie]:
    """Read the current slate. Falls back to the demo catalogue without a database."""
    if not db.available():
        return {m.id: m for m in catalog.demo_catalogue()}

    rows = await db.fetch_all(
        f"SELECT {MOVIE_COLUMNS} FROM movies WHERE now_showing = 1 ORDER BY popularity DESC"
    )
    if not rows:
        return {}

    movies = {row[0]: _row_to_movie(row) for row in rows}
    await _attach_people(movies, "1 = 1", ())
    return movies


async def load_departed() -> list[catalog.Movie]:
    """Films that have left the slate, most recently seen first.

    They are kept (flagged `now_showing = 0`) rather than deleted, so this is a
    genuine history of what was showing — bounded by how long the cache has run.
    """
    if not db.available():
        return []

    rows = await db.fetch_all(
        f"SELECT {MOVIE_COLUMNS} FROM movies WHERE now_showing = 0 "
        # departed_at is the real transition; cached_at is the fallback for rows
        # that left before this column existed.
        "ORDER BY COALESCE(departed_at, cached_at) DESC, title ASC"
    )
    if not rows:
        return []

    movies = {row[0]: _row_to_movie(row) for row in rows}
    ids = tuple(movies.keys())
    placeholders = ", ".join(["%s"] * len(ids))
    await _attach_people(movies, f"movie_id IN ({placeholders})", ids)
    return [movies[i] for i in ids]


async def load_rated_history(ratings: dict[int, int]) -> dict[int, catalog.Movie]:
    """Every film the user rated, including those that have left cinemas.

    Films that dropped out of the slate are not recommended and not browsable, but
    their genres/people still shape the taste profile — otherwise a user's history
    silently resets as the slate turns over, exactly when recommendations should be
    getting better.
    """
    if not db.available() or not ratings:
        return {}

    ids = tuple(ratings.keys())
    placeholders = ", ".join(["%s"] * len(ids))
    rows = await db.fetch_all(
        f"SELECT {MOVIE_COLUMNS} FROM movies WHERE id IN ({placeholders})", ids
    )
    movies = {row[0]: _row_to_movie(row) for row in rows}
    await _attach_people(movies, f"movie_id IN ({placeholders})", ids)
    return movies


def _as_datetime(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat(timespec="seconds")
    return str(value)


def _as_date(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


async def user_ratings(key: str) -> dict[int, int]:
    if not db.available():
        return {}
    rows = await db.fetch_all("SELECT movie_id, score FROM ratings WHERE user_key = %s", (key,))
    return {row[0]: int(row[1]) for row in rows}


async def synced_at() -> str | None:
    if not db.available():
        return None
    row = await db.fetch_one(
        "SELECT meta_value FROM app_metadata WHERE meta_key = %s", ("catalogue_synced_at",)
    )
    return row[0] if row else None


async def _record_guard_event(reason: str, received: int) -> None:
    """Persist that the departure scan was skipped, so it is visible after the fact.

    A blocked refresh is a data-quality signal: it means TMDB returned something
    implausible. Without this it exists only in container logs that roll over.
    """
    if not db.available():
        return
    try:
        value = f"{datetime.utcnow().isoformat(timespec='seconds')}|{received}|{reason}"
        await db.execute(
            "INSERT INTO app_metadata (meta_key, meta_value) VALUES (%s, %s) "
            "ON DUPLICATE KEY UPDATE meta_value = %s, updated_at = NOW()",
            ("refresh_guard_tripped", value, value),
        )
    except Exception:
        log.warning("could not record guard event", exc_info=True)


async def _pull_looks_truncated(incoming: int) -> tuple[bool, str]:
    """Decide whether a pull is too short to trust as the whole slate.

    Compares against how many films we currently believe are showing, so the rule
    adapts as the catalogue grows or shrinks across the year. Two edge cases are
    deliberately permissive:

      * No prior slate (first ever run, or after a reset) — nothing to compare to,
        so accept the pull. A bad first pull is recoverable; refusing to start is not.
      * A pull of at least MIN_PULL_RATIO — normal turnover, proceed.

    Returns (skip_departures, reason).
    """
    if not db.available():
        return False, "no database"

    try:
        row = await db.fetch_one("SELECT COUNT(*) FROM movies WHERE now_showing = 1")
        current = int(row[0]) if row else 0
    except Exception:
        # If we cannot read the current count, do not block the refresh on it.
        log.warning("refresh guard: could not read current slate size", exc_info=True)
        return False, "unknown"

    if current == 0:
        return False, "no prior slate to compare"

    threshold = current * MIN_PULL_RATIO
    if incoming < threshold:
        return (
            True,
            f"pull has {incoming} films but {current} are showing "
            f"(below the {MIN_PULL_RATIO:.0%} floor); skipping the departure scan",
        )
    return False, ""


# A TMDB response this much smaller than the current slate is treated as truncated
# rather than as real departures. Without this, one partial response marks every
# omitted film as "left cinemas" — the worst data-loss path in the app.
MIN_PULL_RATIO = 0.5


async def refresh_catalogue() -> int:
    """Pull the live slate into the cache tables.

    Films that have left cinemas are flagged `now_showing = 0` rather than deleted, so
    the ratings pointing at them keep shaping the user's taste profile.
    """
    movies = await catalog.fetch_now_playing()
    if not movies:
        return 0
    if not db.available():
        return len(movies)

    # Guard against a truncated TMDB response. Upserting the films we received is
    # still safe and useful; what must be skipped is the *departure scan*, because
    # that is what turns "absent from this response" into "left cinemas".
    skip_departures, reason = await _pull_looks_truncated(len(movies))
    if skip_departures:
        log.warning(
            "refresh: keeping existing slate flags — %s (received %d films)",
            reason, len(movies),
        )
        await _record_guard_event(reason, len(movies))

    for movie in movies:
        await db.execute(
            "INSERT INTO movies (id, title, overview, poster_path, backdrop_path, release_date, "
            "runtime, vote_average, popularity, source, tagline, certification, trailer_key, "
            "imdb_id, rt_critic_score, rt_audience_score, now_showing, cached_at, first_seen) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, NOW(), NOW()) "
            "ON DUPLICATE KEY UPDATE title = %s, overview = %s, "
            "poster_path = %s, backdrop_path = %s, "
            "release_date = %s, runtime = %s, "
            "vote_average = %s, popularity = %s, "
            "source = %s, tagline = %s, certification = %s, trailer_key = %s, "
            "imdb_id = %s, rt_critic_score = %s, rt_audience_score = %s, "
            "now_showing = 1, departed_at = NULL, cached_at = NOW()",
            (
                movie.id, movie.title, movie.overview, movie.poster_path,
                movie.backdrop_path, movie.release_date, movie.runtime,
                movie.vote_average, movie.popularity, movie.source,
                movie.tagline, movie.certification, movie.trailer_key,
                movie.imdb_id, movie.rt_critic_score, movie.rt_audience_score,
                movie.title, movie.overview, movie.poster_path,
                movie.backdrop_path, movie.release_date, movie.runtime,
                movie.vote_average, movie.popularity, movie.source,
                movie.tagline, movie.certification, movie.trailer_key,
                movie.imdb_id, movie.rt_critic_score, movie.rt_audience_score,
            ),
        )
        for table in ("movie_genres", "movie_people", "movie_keywords",
                      "movie_full_cast", "movie_reviews"):
            await db.execute(f"DELETE FROM {table} WHERE movie_id = %s", (movie.id,))

        for genre in movie.genres:
            await db.execute(
                "INSERT IGNORE INTO movie_genres (movie_id, genre) VALUES (%s, %s)",
                (movie.id, genre),
            )
        for position, director in enumerate(movie.directors):
            await db.execute(
                "INSERT IGNORE INTO movie_people (movie_id, role, position, person_name) "
                "VALUES (%s, %s, %s, %s)",
                (movie.id, "director", position, director),
            )
        for position, actor in enumerate(movie.cast):
            await db.execute(
                "INSERT IGNORE INTO movie_people (movie_id, role, position, person_name) "
                "VALUES (%s, %s, %s, %s)",
                (movie.id, "cast", position, actor),
            )
        for keyword in movie.keywords:
            # 190 chars because the index is utf8mb4 — 190*4 bytes stays under the
            # 767-byte key limit on older MySQL-compatible engines.
            await db.execute(
                "INSERT IGNORE INTO movie_keywords (movie_id, keyword) VALUES (%s, %s)",
                (movie.id, keyword[:190]),
            )
        for position, person in enumerate(movie.full_cast):
            await db.execute(
                "INSERT IGNORE INTO movie_full_cast (movie_id, position, person_name) "
                "VALUES (%s, %s, %s)",
                (movie.id, position, person),
            )
        for position, review in enumerate(movie.reviews):
            await db.execute(
                "INSERT IGNORE INTO movie_reviews "
                "(movie_id, position, author, rating, excerpt, url) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (movie.id, position, review.author[:255], review.rating,
                 review.excerpt[:512], review.url),
            )

    # Anything not in this pull has left the cinemas. `departed_at` is stamped here,
    # at the moment of transition, because this is the only place the exact moment is
    # knowable. The `now_showing = 1` guard is load-bearing: without it every later
    # refresh would re-stamp films that left long ago and destroy the history.
    #
    # Skipped entirely when the pull looks truncated: an omitted film is not evidence
    # that it stopped showing.
    if not skip_departures:
        keep = tuple(movie.id for movie in movies)
        placeholders = ", ".join(["%s"] * len(keep))
        await db.execute(
            f"UPDATE movies SET now_showing = 0, departed_at = NOW() "
            f"WHERE id NOT IN ({placeholders}) AND now_showing = 1",
            keep,
        )

    await db.execute(
        "INSERT INTO app_metadata (meta_key, meta_value) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE meta_value = %s, updated_at = NOW()",
        ("catalogue_synced_at", datetime.utcnow().isoformat(timespec="seconds"),
         datetime.utcnow().isoformat(timespec="seconds")),
    )
    return len(movies)


# --------------------------------------------------------------------------- routes


@app.get("/health", response_model=Health)
def health():
    return {"status": "ok"}


@app.get("/api/me", response_model=Me)
def me(request: Request):
    return {
        "email": request.headers.get("x-forwarded-email"),
        "user": request.headers.get("x-forwarded-user"),
    }


@app.get("/api/movies", response_model=CatalogueOut)
async def list_movies(request: Request, response: Response):
    movies = await load_catalogue()
    ratings = await user_ratings(user_key(request, response))
    ordered = sorted(movies.values(), key=lambda m: m.popularity or 0, reverse=True)
    sources = {m.source for m in ordered}
    return CatalogueOut(
        movies=[to_out(m, ratings.get(m.id)) for m in ordered],
        source=sources.pop() if len(sources) == 1 else "mixed",
        region=catalog.REGION,
        synced_at=await synced_at(),
    )


class PastOut(BaseModel):
    movies: list[MovieOut]
    count: int
    note: str | None = None


@app.get("/api/movies/past", response_model=PastOut)
async def past_showings(request: Request, response: Response):
    """Films that have left the slate.

    Bounded by how long the cache has been running — a film that left before this
    database existed was never recorded, so the list grows over time.
    """
    departed = await load_departed()
    ratings = await user_ratings(user_key(request, response))
    note = None
    if not departed:
        note = (
            "No films have left the slate yet since this catalogue started "
            "recording — check back after a few daily refreshes."
        )
    return PastOut(
        movies=[to_out(m, ratings.get(m.id)) for m in departed],
        count=len(departed),
        note=note,
    )


@app.get("/api/movies/{movie_id}", response_model=MovieOut)
async def get_movie(movie_id: int, request: Request, response: Response):
    movies = await load_catalogue()
    movie = movies.get(movie_id)
    if movie is None:
        raise HTTPException(status_code=404, detail="movie not in the current slate")
    ratings = await user_ratings(user_key(request, response))
    return to_out(movie, ratings.get(movie_id))


@app.get("/api/recommendations", response_model=RecommendationsOut)
async def recommendations(request: Request, response: Response, limit: int = 20):
    movies = await load_catalogue()
    if not movies:
        return RecommendationsOut(
            recommendations=[], based_on_ratings=0,
            note="The catalogue is empty — try POST /api/sync or configure TMDB_API_KEY.",
        )
    ratings = await user_ratings(user_key(request, response))
    # Ratings on films that have left cinemas still count towards the taste profile.
    history = await load_rated_history(ratings)
    for movie_id, movie in history.items():
        movies.setdefault(movie_id, movie)
    ranked = rec.recommend(list(movies.values()), ratings, limit=max(1, min(limit, 50)))
    return RecommendationsOut(
        recommendations=[
            RecommendationOut(movie=to_out(s.movie, ratings.get(s.movie.id)),
                              score=s.score, reasons=s.reasons)
            for s in ranked
        ],
        based_on_ratings=len(ratings),
        note=None if ratings else "No ratings yet — showing what's popular right now.",
    )


@app.post("/api/ratings", response_model=RatingResult)
async def rate(payload: RatingIn, request: Request, response: Response):
    if not 0 <= payload.score <= 10:
        raise HTTPException(status_code=422, detail="score must be between 0 and 10")
    if not db.available():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not set — ratings need the database")
    await db.execute(
        "INSERT INTO ratings (user_key, movie_id, score) VALUES (%s, %s, %s) "
        "ON DUPLICATE KEY UPDATE score = %s, updated_at = NOW()",
        (user_key(request, response), payload.movie_id, payload.score, payload.score),
    )
    return RatingResult(ok=True, movie_id=payload.movie_id, score=payload.score)


@app.delete("/api/ratings/{movie_id}", response_model=RatingResult)
async def unrate(movie_id: int, request: Request, response: Response):
    if not db.available():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not set — ratings need the database")
    await db.execute(
        "DELETE FROM ratings WHERE user_key = %s AND movie_id = %s",
        (user_key(request, response), movie_id),
    )
    return RatingResult(ok=True, movie_id=movie_id, score=0)


@app.post("/api/sync", response_model=SyncResult)
async def sync():
    """Manual refresh. Runs regardless of the daily schedule's due check."""
    try:
        result = await scheduler.refresh_once(force=True)
    except catalog.TmdbError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if "failed" in str(result.get("reason", "")):
        raise HTTPException(status_code=502, detail=str(result["reason"]))

    movies = await load_catalogue()
    sources = {m.source for m in movies.values()}
    source = sources.pop() if len(sources) == 1 else "mixed"
    note = None
    if source == "demo":
        note = "TMDB_API_KEY is not set — serving the built-in demo catalogue."
    return SyncResult(ok=True, count=result.get("count", 0), source=source, note=note)


class ScheduleOut(BaseModel):
    enabled: bool
    last_success: str | None
    last_attempt: str | None
    next_due: str | None
    stale: bool
    last_guard_trip: str | None = None


# --------------------------------------------------------------------------- chat


class ChatIn(BaseModel):
    message: str


class ChatIntentOut(BaseModel):
    title: str | None = None
    year: int | None = None
    month: int | None = None
    genre: str | None = None
    about: bool = False


class ChatOut(BaseModel):
    reply: str
    intent: ChatIntentOut
    results: list[MovieOut]
    suggestions: list[str]
    matched: bool


@app.post("/api/chat", response_model=ChatOut)
async def chat(payload: ChatIn, request: Request):
    """Answer a free-text question about the slate.

    Pure function over the cache — no model call, no external request, no cost, and
    therefore no rate limit and no 503. See PRD-chat.md §7.
    """
    if not payload.message or not payload.message.strip():
        raise HTTPException(status_code=422, detail="message must not be empty")

    movies = await load_catalogue()
    if not movies:
        return ChatOut(
            reply="The slate is empty right now — try refreshing it.",
            intent=ChatIntentOut(),
            results=[],
            suggestions=[],
            matched=False,
        )

    ratings = await user_ratings(user_key(request, None))
    answer = chat_engine.answer(
        payload.message, list(movies.values()), app_url=os.getenv("APP_URL", "")
    )
    query = answer.query
    return ChatOut(
        reply=answer.reply,
        intent=ChatIntentOut(
            title=query.title if query else None,
            year=query.year if query else None,
            month=query.month if query else None,
            genre=query.genre if query else None,
            about=query.about if query else False,
        ),
        results=[to_out(m, ratings.get(m.id)) for m in answer.movies],
        suggestions=answer.suggestions,
        matched=answer.matched,
    )


@app.get("/api/chat/suggestions", response_model=list[str])
async def chat_suggestions():
    """Starter chips for the chat view's first load."""
    movies = await load_catalogue()
    return chat_engine._default_suggestions(list(movies.values()))


@app.get("/api/schedule", response_model=ScheduleOut)
async def schedule_state():
    """When the catalogue last refreshed and when it is next due.

    Useful for spotting a schedule that has stopped working — `stale` is true when the
    slate is older than the refresh interval, which should only happen if refreshes are
    failing.
    """
    if not db.available():
        return ScheduleOut(enabled=False, last_success=None, last_attempt=None,
                           next_due=None, stale=False)
    last_success = await scheduler._read("refresh_last_success")
    last_attempt = await scheduler._read("refresh_last_attempt")
    now = datetime.utcnow()
    next_due = None
    if last_success:
        next_due = (last_success + scheduler.FRESH_FOR).isoformat(timespec="seconds")
    return ScheduleOut(
        enabled=scheduler._enabled(),
        last_success=last_success.isoformat(timespec="seconds") if last_success else None,
        last_attempt=last_attempt.isoformat(timespec="seconds") if last_attempt else None,
        next_due=next_due,
        stale=bool(last_success is None or now >= last_success + scheduler.FRESH_FOR),
        last_guard_trip=await scheduler._read_raw("refresh_guard_tripped"),
    )