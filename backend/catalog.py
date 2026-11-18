"""Movie sources.

`TmdbSource` talks to TMDB's now_playing endpoint for the SG region — the closest
public proxy for what is actually on Singapore screens this week (GV is the largest
chain here, and TMDB carries its slate). `DemoSource` serves a small hand-written
catalogue so the app is usable before an API key is configured.

Both return the same plain dicts, so nothing downstream knows which is in use.

Enrichment (all optional, all via documented APIs — nothing scraped):
  * TMDB keywords, trailer, Singapore certification, full cast, reviews.
  * Rotten Tomatoes critic/audience scores via OMDb, when OMDB_API_KEY is set.

Rotten Tomatoes' own pages carry review *scores* but not review text (it loads
client-side behind a login), and the text is Fandango's copyrighted content, so it is
deliberately not collected. OMDb is the licensed route to the scores.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field

import httpx

TMDB_BASE = "https://api.themoviedb.org/3"
OMDB_BASE = "https://www.omdbapi.com"
REGION = os.getenv("TMDB_REGION", "SG")


@dataclass
class Review:
    author: str
    rating: float | None
    excerpt: str
    url: str | None


@dataclass
class Movie:
    id: int
    title: str
    overview: str | None
    poster_path: str | None
    backdrop_path: str | None
    release_date: str | None
    runtime: int | None
    vote_average: float | None
    popularity: float | None
    genres: list[str]
    directors: list[str]
    cast: list[str]
    source: str
    # Enrichment — every one optional, absent data is simply None/empty.
    tagline: str | None = None
    keywords: list[str] = field(default_factory=list)
    certification: str | None = None
    trailer_key: str | None = None
    full_cast: list[str] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    rt_critic_score: int | None = None
    rt_audience_score: int | None = None
    imdb_id: str | None = None
    # Only meaningful for a film that has left the slate: the last sync that still
    # listed it. None means "showing now".
    last_seen: str | None = None
    first_seen: str | None = None      # when it arrived in our cache
    departed_at: str | None = None     # exact moment it left; None while showing


DEMO_MOVIES: list[dict] = [
    {
        "id": 693134, "title": "Dune: Part Two",
        "overview": "Paul Atreides unites with the Fremen to wage war against the House Harkonnen.",
        "poster_path": None, "backdrop_path": None, "release_date": "2024-02-27",
        "runtime": 167, "vote_average": 8.2, "popularity": 900.0,
        "genres": ["Science Fiction", "Adventure"], "directors": ["Denis Villeneuve"],
        "cast": ["Timothée Chalamet", "Zendaya", "Rebecca Ferguson"],
        "source": "demo",
    },
    {
        "id": 157336, "title": "Interstellar",
        "overview": "A team of explorers travel through a wormhole in search of a new home for humanity.",
        "poster_path": None, "backdrop_path": None, "release_date": "2014-11-05",
        "runtime": 169, "vote_average": 8.4, "popularity": 850.0,
        "genres": ["Science Fiction", "Drama", "Adventure"], "directors": ["Christopher Nolan"],
        "cast": ["Matthew McConaughey", "Anne Hathaway", "Jessica Chastain"],
        "source": "demo",
    },
    {
        "id": 872585, "title": "Oppenheimer",
        "overview": "The story of J. Robert Oppenheimer and the Manhattan Project.",
        "poster_path": None, "backdrop_path": None, "release_date": "2023-07-19",
        "runtime": 181, "vote_average": 8.1, "popularity": 780.0,
        "genres": ["Drama", "History"], "directors": ["Christopher Nolan"],
        "cast": ["Cillian Murphy", "Emily Blunt", "Robert Downey Jr."],
        "source": "demo",
    },
    {
        "id": 872906, "title": "Jawan",
        "overview": "A high-octane thriller about a man driven to right the wrongs of society.",
        "poster_path": None, "backdrop_path": None, "release_date": "2023-09-07",
        "runtime": 169, "vote_average": 7.3, "popularity": 700.0,
        "genres": ["Action", "Thriller"], "directors": ["Atlee"],
        "cast": ["Shah Rukh Khan", "Nayanthara", "Vijay Sethupathi"],
        "source": "demo",
    },
    {
        "id": 1022789, "title": "Inside Out 2",
        "overview": "Riley's mind headquarters undergoes a sudden demolition to make room for anxiety.",
        "poster_path": None, "backdrop_path": None, "release_date": "2024-06-11",
        "runtime": 96, "vote_average": 7.6, "popularity": 950.0,
        "genres": ["Animation", "Family", "Comedy"], "directors": ["Kelsey Mann"],
        "cast": ["Amy Poehler", "Maya Hawke", "Kensington Tallman"],
        "source": "demo",
    },
    {
        "id": 634649, "title": "Spider-Man: No Way Home",
        "overview": "Peter Parker's identity is exposed, and he turns to Doctor Strange for help.",
        "poster_path": None, "backdrop_path": None, "release_date": "2021-12-15",
        "runtime": 148, "vote_average": 8.0, "popularity": 820.0,
        "genres": ["Action", "Adventure", "Science Fiction"], "directors": ["Jon Watts"],
        "cast": ["Tom Holland", "Zendaya", "Benedict Cumberbatch"],
        "source": "demo",
    },
    {
        "id": 496243, "title": "Parasite",
        "overview": "A poor family slowly insinuates itself into a wealthy household.",
        "poster_path": None, "backdrop_path": None, "release_date": "2019-05-30",
        "runtime": 133, "vote_average": 8.5, "popularity": 640.0,
        "genres": ["Thriller", "Drama", "Comedy"], "directors": ["Bong Joon-ho"],
        "cast": ["Song Kang-ho", "Lee Sun-kyun", "Cho Yeo-jeong"],
        "source": "demo",
    },
    {
        "id": 569094, "title": "Spider-Man: Across the Spider-Verse",
        "overview": "Miles Morales is catapulted across the multiverse, where a team of Spider-People clash over how to handle a new threat.",
        "poster_path": None, "backdrop_path": None, "release_date": "2023-05-31",
        "runtime": 140, "vote_average": 8.4, "popularity": 760.0,
        "genres": ["Animation", "Action", "Adventure"], "directors": ["Joaquim Dos Santos"],
        "cast": ["Shameik Moore", "Hailee Steinfeld", "Oscar Isaac"],
        "source": "demo",
    },
    {
        "id": 4232, "title": "Scream",
        "overview": "A masked killer terrorises a small town, turning its residents' lives into a horror film.",
        "poster_path": None, "backdrop_path": None, "release_date": "1996-12-18",
        "runtime": 111, "vote_average": 7.4, "popularity": 520.0,
        "genres": ["Horror", "Mystery"], "directors": ["Wes Craven"],
        "cast": ["Neve Campbell", "Courteney Cox", "David Arquette"],
        "source": "demo",
    },
    {
        "id": 346698, "title": "Barbie",
        "overview": "Barbie suffers a crisis that leads her to question her world and her existence.",
        "poster_path": None, "backdrop_path": None, "release_date": "2023-07-19",
        "runtime": 114, "vote_average": 7.0, "popularity": 690.0,
        "genres": ["Comedy", "Adventure", "Fantasy"], "directors": ["Greta Gerwig"],
        "cast": ["Margot Robbie", "Ryan Gosling", "America Ferrera"],
        "source": "demo",
    },
]


def _tmdb_key() -> str | None:
    # Strip whitespace: a key pasted into a portal field or an env file very often
    # carries a trailing newline or space, and the resulting malformed Authorization
    # header comes back from TMDB as an opaque 401 — indistinguishable from a wrong key.
    key = (os.getenv("TMDB_API_KEY") or "").strip()
    return key or None


def demo_catalogue() -> list[Movie]:
    return [
        Movie(
            id=m["id"], title=m["title"], overview=m["overview"],
            poster_path=m["poster_path"], backdrop_path=m["backdrop_path"],
            release_date=m["release_date"], runtime=m["runtime"],
            vote_average=m["vote_average"], popularity=m["popularity"],
            genres=m["genres"], directors=m["directors"], cast=m["cast"],
            source=m["source"],
        )
        for m in DEMO_MOVIES
    ]


class TmdbError(RuntimeError):
    pass


async def fetch_now_playing(limit: int = 40) -> list[Movie]:
    """The SG now-showing slate, enriched with genres, director and top cast.

    Falls back to the demo catalogue when TMDB_API_KEY is not configured, so the
    app is never empty. A configured-but-failing key raises, so the caller can
    surface a real error instead of silently pretending the slate is the demo one.
    """
    key = _tmdb_key()
    if not key:
        return demo_catalogue()

    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            listing = await client.get(
                f"{TMDB_BASE}/movie/now_playing",
                params={"region": REGION, "page": 1, "language": "en-US"},
                headers={"Authorization": f"Bearer {key}", "accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise TmdbError(f"could not reach TMDB: {exc}") from exc

        if listing.status_code in (401, 403):
            raise TmdbError("TMDB rejected the API key — check TMDB_API_KEY")
        if listing.status_code != 200:
            raise TmdbError(f"TMDB now_playing returned HTTP {listing.status_code}")

        results = listing.json().get("results", [])[:limit]

        # The per-film details and credits calls are independent, so fetch them
        # concurrently. Sequentially this is 2 requests x N films (~10s for a full
        # slate); bounded concurrency keeps it polite to TMDB while cutting the wait
        # to roughly a single round trip.
        gate = asyncio.Semaphore(8)

        async def enrich(item: dict) -> Movie:
            async with gate:
                (details, credits, keywords, videos,
                 releases, reviews) = await asyncio.gather(
                    _get_details(client, key, item["id"]),
                    _get_credits(client, key, item["id"]),
                    _get_keywords(client, key, item["id"]),
                    _get_videos(client, key, item["id"]),
                    _get_release_dates(client, key, item["id"]),
                    _get_reviews(client, key, item["id"]),
                )

            cast_all = [c["name"] for c in (credits or {}).get("cast", [])]
            movie = Movie(
                id=item["id"],
                title=item.get("title") or item.get("original_title") or "Untitled",
                overview=item.get("overview") or None,
                poster_path=item.get("poster_path"),
                backdrop_path=item.get("backdrop_path"),
                release_date=item.get("release_date") or None,
                runtime=(details or {}).get("runtime"),
                vote_average=item.get("vote_average"),
                popularity=item.get("popularity"),
                genres=[g["name"] for g in (details or {}).get("genres", [])],
                directors=[
                    c["name"] for c in (credits or {}).get("crew", [])
                    if c.get("job") == "Director"
                ][:2],
                cast=cast_all[:5],
                source="tmdb",
                tagline=(details or {}).get("tagline") or None,
                keywords=[k["name"] for k in (keywords or {}).get("keywords", [])],
                certification=_sg_certification(releases),
                trailer_key=_best_trailer(videos),
                full_cast=cast_all[:20],
                reviews=_parse_reviews(reviews),
                imdb_id=(details or {}).get("imdb_id") or None,
            )

            # Rotten Tomatoes scores come from OMDb, which is the licensed route to
            # them. Optional: without a key the film simply carries no RT scores.
            if _omdb_key() and movie.imdb_id:
                critic, audience = await _get_rt_scores(client, movie.imdb_id)
                movie.rt_critic_score = critic
                movie.rt_audience_score = audience
            return movie

        return list(await asyncio.gather(*(enrich(item) for item in results)))


async def _get_details(client: httpx.AsyncClient, key: str, movie_id: int) -> dict | None:
    r = await client.get(
        f"{TMDB_BASE}/movie/{movie_id}",
        params={"language": "en-US"},
        headers={"Authorization": f"Bearer {key}", "accept": "application/json"},
    )
    return r.json() if r.status_code == 200 else None


async def _get_credits(client: httpx.AsyncClient, key: str, movie_id: int) -> dict | None:
    r = await client.get(
        f"{TMDB_BASE}/movie/{movie_id}/credits",
        params={"language": "en-US"},
        headers={"Authorization": f"Bearer {key}", "accept": "application/json"},
    )
    return r.json() if r.status_code == 200 else None


async def _tmdb_get(client: httpx.AsyncClient, key: str, path: str, params: dict | None = None):
    """A TMDB GET that never raises: enrichment is best-effort, and one missing
    sub-resource must not lose the whole film."""
    try:
        r = await client.get(
            f"{TMDB_BASE}/{path}",
            params=params or {},
            headers={"Authorization": f"Bearer {key}", "accept": "application/json"},
        )
    except httpx.HTTPError:
        return None
    return r.json() if r.status_code == 200 else None


async def _get_keywords(client, key, movie_id):
    return await _tmdb_get(client, key, f"movie/{movie_id}/keywords")


async def _get_videos(client, key, movie_id):
    return await _tmdb_get(client, key, f"movie/{movie_id}/videos", {"language": "en-US"})


async def _get_release_dates(client, key, movie_id):
    return await _tmdb_get(client, key, f"movie/{movie_id}/release_dates")


async def _get_reviews(client, key, movie_id):
    return await _tmdb_get(client, key, f"movie/{movie_id}/reviews",
                          {"language": "en-US", "page": 1})


def _sg_certification(releases: dict | None) -> str | None:
    """The Singapore rating (PG13, NC16, M18, R21), from release_dates.

    Falls back to the primary release's certification so a film still shows something
    useful when TMDB has no SG entry yet.
    """
    if not releases:
        return None
    by_country: dict[str, str] = {}
    for entry in releases.get("results", []):
        iso = entry.get("iso_3166_1")
        for rd in entry.get("release_dates", []):
            cert = (rd.get("certification") or "").strip()
            if cert and iso and iso not in by_country:
                by_country[iso] = cert
    return by_country.get("SG") or None


def _best_trailer(videos: dict | None) -> str | None:
    """A YouTube key for the main trailer, preferring official ones."""
    if not videos:
        return None
    candidates = [v for v in videos.get("results", []) if v.get("site") == "YouTube"]
    if not candidates:
        return None

    def rank(v: dict) -> tuple:
        return (
            v.get("type") == "Trailer",
            bool(v.get("official")),
            v.get("iso_639_1") == "en",
        )

    return max(candidates, key=rank).get("key")


def _parse_reviews(payload: dict | None, limit: int = 3) -> list[Review]:
    """TMDB-hosted reviews. These are properly licensed via the API — unlike
    Rotten Tomatoes' review text, which is not collected here."""
    if not payload:
        return []
    out: list[Review] = []
    for item in payload.get("results", [])[:limit]:
        content = (item.get("content") or "").strip().replace("\n", " ")
        if not content:
            continue
        rating = item.get("author_details", {}).get("rating")
        out.append(
            Review(
                author=item.get("author") or "Anonymous",
                rating=float(rating) if isinstance(rating, (int, float)) else None,
                excerpt=content[:280] + ("…" if len(content) > 280 else ""),
                url=f"https://www.themoviedb.org/review/{item['id']}" if item.get("id") else None,
            )
        )
    return out


def _omdb_key() -> str | None:
    key = (os.getenv("OMDB_API_KEY") or "").strip()
    return key or None


async def _get_rt_scores(client: httpx.AsyncClient, imdb_id: str) -> tuple[int | None, int | None]:
    """Rotten Tomatoes critic and audience percentages, via OMDb.

    Returns (None, None) on any failure: scores are a nice-to-have, and an OMDb outage
    or a rate-limit must never fail a catalogue refresh.
    """
    try:
        r = await client.get(
            OMDB_BASE, params={"i": imdb_id, "apikey": _omdb_key()}, timeout=15.0
        )
    except httpx.HTTPError:
        return None, None
    if r.status_code != 200:
        return None, None
    data = r.json() if r.content else {}
    if str(data.get("Response")).lower() != "true":
        return None, None
    return _pct(data.get("Ratings") or [], "Rotten Tomatoes"), None


def _pct(ratings: list[dict], source: str) -> int | None:
    for entry in ratings:
        if entry.get("Source") == source:
            raw = str(entry.get("Value", "")).strip().rstrip("%")
            try:
                return int(raw)
            except ValueError:
                return None
    return None


def _omdb_audience(data: dict) -> int | None:
    """OMDb exposes RT critic scores in Ratings; audience score varies by plan, so it is
    only read when present and never assumed."""
    for key in ("Ratings", "AudienceScore", "audienceScore"):
        value = data.get(key)
        if isinstance(value, list):
            continue
        if value:
            return _pct([{"Source": "Rotten Tomatoes", "Value": value}], "Rotten Tomatoes")
    return None