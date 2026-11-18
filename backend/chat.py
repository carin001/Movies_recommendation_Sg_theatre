"""Cine Chat — parse a free-text question into a query over the cached slate.

Deliberately not an LLM. Every input is parsed into {title, year, month, genre,
intent} by deterministic rules, then answered from the cached film list. That makes
the behaviour testable, free, and instant (<50 ms) — see PRD-chat.md §4.

The central design constraint (PRD-chat.md §5.4): most title queries will MISS,
because the app only knows the ~20 films showing this week. A miss is therefore a
first-class answer that must always suggest alternatives, never a dead end.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from catalog import Movie

# --------------------------------------------------------------------------- vocabulary

# The complete genre vocabulary (fetched from the live slate). Synonyms map to these;
# do not invent genres outside this set — the cache will never contain them.
GENRE_SYNONYMS: dict[str, list[str]] = {
    "Action": ["action", "fight", "fighting", "explosive", "guns", "shootout"],
    "Thriller": ["thriller", "tense", "suspense", "suspenseful", "edge of seat", "nail-biting"],
    "Horror": ["horror", "scary", "fright", "frightening", "spooky", "creepy", "terrifying"],
    "Fantasy": ["fantasy", "magic", "magical", "mythical", "myth"],
    "Drama": ["drama", "dramatic", "serious", "emotional", "moving"],
    "Comedy": ["comedy", "funny", "laugh", "laughs", "humour", "humor", "comic"],
    "Adventure": ["adventure", "quest", "journey", "exploration"],
    "Crime": ["crime", "heist", "gangster", "detective", "cops", "police", "robbery"],
    "Science Fiction": ["science fiction", "sci-fi", "scifi", "sci fi", "space", "futuristic"],
    "Animation": ["animation", "animated", "cartoon"],
    "Family": ["family", "kids", "children", "all ages", "kid-friendly"],
    "Romance": ["romance", "romantic", "love", "dating"],
}

MONTHS: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

# Singapore film classifications (IMDA). These are the values the slate actually
# carries — verified against the live catalogue: PG, PG13, NC16, M18.
# R21/EX/G do not appear today but are recognised so a future slate works.
CERT_ALIASES: dict[str, list[str]] = {
    "G": ["g rated", "general"],
    "PG": ["pg", "pg rated", "parental guidance"],
    "PG13": ["pg13", "pg-13", "pg 13"],
    "NC16": ["nc16", "nc-16", "nc 16"],
    "M18": ["m18", "m-18", "m 18"],
    "R21": ["r21", "r-21", "r 21"],
    "EX": ["ex rated"],
}

CERT_ORDER = ["G", "PG", "PG13", "NC16", "M18", "R21", "EX"]

# Rating-intent words: "best", "top rated", "highest rated", "highest tmdb rating".
RATING_SORT_WORDS = (
    # Superlatives that mean "rank by score".
    "best", "top", "top rated", "top-rated", "well rated", "well-rated",
    "highest rated", "highest-rated", "highest rating", "best rated", "best-rated",
    "greatest", "good",
    # Direct references to ratings themselves — these were previously parsed as
    # film titles, turning "rating" into a miss (reported bug).
    "rating", "ratings", "rated", "rate", "score", "scores", "scored",
    "highly rated", "highest score", "tmdb rating", "tmdb score",
    "review", "reviews", "reviewed", "well reviewed",
)

# Words that signal "tell me about the app / what can I ask", not a film query.
ABOUT_WORDS = (
    "version", "types", "type", "genres", "genre list", "what can i ask",
    "what can you do", "help", "how does this work", "about",
)

# Words that ask about a film attribute we do not hold (PRD-chat.md §9.2).
UNSUPPORTED_ATTRIBUTES = (
    "imax", "3d", "4dx", "dolby", "gold class", "dubbed", "dub", "subtitle",
    "subtitled", "tamil", "hindi", "mandarin", "malay", "cantonese", "japanese",
    "korean", "language", "languages", "format",
)

# Filler that adds no meaning to a title match ("films about godzilla").
STOPWORDS = {
    "the", "a", "an", "film", "films", "movie", "movies", "show", "showing", "shown",
    "about", "in", "from", "of", "for", "me", "any", "something", "watch", "what",
    "whats", "what's", "is", "are", "there", "this", "that", "week", "showing",
    "recommend", "suggest", "find", "looking", "want", "see", "can", "i", "you",
    "and", "or", "with", "on", "at", "to", "by",
    # Rating modifiers must not survive into a title fragment, or "tmdb rating"
    # would leave "tmdb" behind and be resolved as a film named "tmdb".
    "tmdb", "rt", "imdb", "omdb", "rating", "ratings", "rated", "rate",
    "score", "scores", "scored", "highly", "highest", "best", "top", "well",
    "greatest", "good", "review", "reviews", "reviewed",
}

TITLE_MATCH_CUTOFF = 0.72
TOKEN_OVERLAP_CUTOFF = 0.5

MAX_RESULTS = 5


# --------------------------------------------------------------------------- query


@dataclass
class Query:
    raw: str
    title: str | None = None      # normalised title fragment to resolve
    year: int | None = None
    month: int | None = None
    genre: str | None = None
    cert: str | None = None       # PG / PG13 / NC16 / M18 …
    sort: str | None = None       # "rating" when the user asks for the best
    min_rating: float | None = None  # "rating above 7" -> 7.0
    about: bool = False
    unsupported: str | None = None  # the attribute the user asked for (imax, tamil…)


@dataclass
class Answer:
    reply: str
    movies: list[Movie] = field(default_factory=list)
    query: Query | None = None
    matched: bool = True
    suggestions: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- parsing


def normalise(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"^(the|a|an)\s+", "", text)
    text = re.sub(r"[^a-z0-9\s]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _find_genre(low: str) -> str | None:
    """Longest synonym match wins, so 'science fiction' beats 'fiction'."""
    best: tuple[int, str] | None = None
    for genre, words in GENRE_SYNONYMS.items():
        for word in words:
            if re.search(rf"\b{re.escape(word)}\b", low):
                if best is None or len(word) > best[0]:
                    best = (len(word), genre)
    return best[1] if best else None


def _find_cert(low: str) -> str | None:
    """Match a classification token. Longest alias wins so 'pg13' beats 'pg'."""
    best: tuple[int, str] | None = None
    for cert, aliases in CERT_ALIASES.items():
        for alias in aliases:
            #  does not work between letters and digits, so use explicit guards.
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low):
                if best is None or len(alias) > best[0]:
                    best = (len(alias), cert)
                break
    return best[1] if best else None


def _find_sort(low: str) -> str | None:
    for word in RATING_SORT_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", low):
            return "rating"
    return None


def _find_min_rating(low: str) -> float | None:
    """Pick up a numeric rating threshold the user states.

    Handles 'above 7', 'over 7.5', 'at least 8', '8/10', and the TMDB
    '7 out of 10' phrasing. Returns None when no plausible threshold is present.
    """
    patterns = [
        r"(?:above|over|better than|at least|minimum|min|>=?)\s*(\d(?:\.\d)?)\b",
        r"\b(\d(?:\.\d)?)\s*(?:/\s*10|out of 10)\b",
        r"\b(\d(?:\.\d)?)\+",
    ]
    for pattern in patterns:
        match = re.search(pattern, low)
        if match:
            try:
                value = float(match.group(1))
            except ValueError:
                continue
            # Only trust values that make sense on a 0-10 scale.
            if 0 < value <= 10:
                return value
    return None


def _find_year(low: str) -> int | None:
    for match in re.finditer(r"\b(19\d{2}|20\d{2})\b", low):
        year = int(match.group(1))
        if 1900 <= year <= 2100:
            return year
    return None


def _find_month(low: str) -> int | None:
    for name, number in MONTHS.items():
        if re.search(rf"\b{name}\b", low):
            return number
    return None


def _find_unsupported(low: str) -> str | None:
    for word in UNSUPPORTED_ATTRIBUTES:
        if re.search(rf"\b{re.escape(word)}\b", low):
            return word
    return None


def parse(message: str) -> Query:
    """Turn a message into a Query. Layered, cheapest first (PRD-chat.md §5.1)."""
    raw = message
    low = message.lower().strip()
    query = Query(raw=raw)

    query.genre = _find_genre(low)
    query.year = _find_year(low)
    query.month = _find_month(low)
    query.cert = _find_cert(low)
    query.sort = _find_sort(low)
    query.min_rating = _find_min_rating(low)
    if query.min_rating is not None and query.sort is None:
        query.sort = "rating"
    query.unsupported = _find_unsupported(low)

    # Strip everything already consumed, then anything left is a possible title.
    residue = low
    if query.genre:
        for word in GENRE_SYNONYMS[query.genre]:
            residue = re.sub(rf"\b{re.escape(word)}\b", " ", residue)
    if query.year:
        residue = re.sub(rf"\b{query.year}\b", " ", residue)
    if query.month:
        for name, number in MONTHS.items():
            if number == query.month:
                residue = re.sub(rf"\b{name}\b", " ", residue)
    if query.unsupported:
        residue = re.sub(rf"\b{re.escape(query.unsupported)}\b", " ", residue)
    if query.cert:
        for alias in CERT_ALIASES[query.cert]:
            residue = re.sub(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", " ", residue)

    # Rating-sort words are modifiers, not part of a title.
    for word in RATING_SORT_WORDS:
        residue = re.sub(rf"\b{re.escape(word)}\b", " ", residue)

    # The threshold phrase ("above 7", "8/10") is a modifier too.
    residue = re.sub(r"(?:above|over|better than|at least|minimum|min|>=?)\s*\d(?:\.\d)?\b", " ", residue)
    residue = re.sub(r"\b\d(?:\.\d)?\s*(?:/\s*10|out of 10)\b", " ", residue)
    residue = re.sub(r"\b\d(?:\.\d)?\+", " ", residue)
    residue = re.sub(r"\babove\b", " ", residue)

    words = [w for w in normalise(residue).split() if w not in STOPWORDS]

    # "about" words must be recognised BEFORE residue is treated as a title, or
    # "version"/"types" would be resolved as film names. Precedence is fixed by
    # PRD-chat.md §5.1: a concrete signal (genre/year/month) beats an about-word,
    # but an about-word beats a leftover-fragment "title".
    has_concrete = any([query.year, query.month, query.genre, query.cert, query.min_rating])
    if not has_concrete and _is_about_phrase(low):
        query.about = True
        return query

    if words:
        query.title = " ".join(words)

    return query


def _is_about_phrase(low: str) -> bool:
    """True when the message asks about the app rather than about a film.

    Matched as whole words so 'about' inside a title cannot trigger it, and checked
    against the un-stripped message so a consumed genre word cannot hide it.
    """
    for word in ABOUT_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", low):
            return True
    return False


# --------------------------------------------------------------------------- matching


def resolve_title(fragment: str, movies: list[Movie]) -> Movie | None:
    """Three-tier title resolution (PRD-chat.md §5.2).

    1. normalised substring
    2. token overlap >= 0.5
    3. windowed SequenceMatcher >= 0.72

    Tier 3 compares the query against the best-matching *slice* of each title rather
    than the whole string: 'godzila' scores 0.82 windowed against 'Godzilla Minus
    Zero' but only 0.54 whole-string, which is the difference between a hit and a miss.
    """
    target = normalise(fragment)
    if not target:
        return None

    # Tier 1 — substring of the normalised title.
    for movie in movies:
        if target in normalise(movie.title):
            return movie

    # Tier 2 — token overlap (Jaccard).
    target_words = set(target.split())
    best: tuple[float, Movie] | None = None
    for movie in movies:
        title_words = set(normalise(movie.title).split())
        if not title_words or not target_words:
            continue
        overlap = len(target_words & title_words) / len(target_words | title_words)
        if best is None or overlap > best[0]:
            best = (overlap, movie)
    if best and best[0] >= TOKEN_OVERLAP_CUTOFF:
        return best[1]

    # Tier 3 — windowed fuzzy.
    fuzzy: tuple[float, Movie] | None = None
    for movie in movies:
        score = _windowed_ratio(target, normalise(movie.title))
        if fuzzy is None or score > fuzzy[0]:
            fuzzy = (score, movie)
    if fuzzy and fuzzy[0] >= TITLE_MATCH_CUTOFF:
        return fuzzy[1]

    return None


def _windowed_ratio(needle: str, haystack: str) -> float:
    if not needle or not haystack:
        return 0.0
    if len(needle) >= len(haystack):
        return difflib.SequenceMatcher(None, needle, haystack).ratio()
    span = len(needle) + 3
    best = 0.0
    for i in range(max(1, len(haystack) - span + 1)):
        window = haystack[i:i + span]
        best = max(best, difflib.SequenceMatcher(None, needle, window).ratio())
    return best


# --------------------------------------------------------------------------- answering


def _by_genre(movies: list[Movie], genre: str) -> list[Movie]:
    return [m for m in movies if genre in m.genres]


def _by_month(movies: list[Movie], month: int) -> list[Movie]:
    return [
        m for m in movies
        if m.release_date and _month_of(m.release_date) == month
    ]


def _by_year(movies: list[Movie], year: int) -> list[Movie]:
    return [
        m for m in movies
        if m.release_date and m.release_date[:4] == str(year)
    ]


def _month_of(iso: str) -> int | None:
    try:
        return int(iso[5:7])
    except (ValueError, IndexError):
        return None


def _by_cert(movies: list[Movie], cert: str) -> list[Movie]:
    return [m for m in movies if (m.certification or "").upper() == cert.upper()]


def _sort_by_rating(movies: list[Movie]) -> list[Movie]:
    """Highest TMDB rating first; unrated films sink."""
    return sorted(movies, key=lambda m: m.vote_average or 0, reverse=True)


def _rating_text(movie: Movie) -> str:
    parts = []
    if movie.vote_average is not None:
        parts.append(f"TMDB {movie.vote_average:.1f}/10")
    if movie.rt_critic_score is not None:
        parts.append(f"RT {movie.rt_critic_score}%")
    return " · ".join(parts) if parts else "not yet rated"


def _cert_text(movie: Movie) -> str:
    return movie.certification.upper() if movie.certification else "rating pending"


def _describe_result(movie: Movie) -> str:
    """One line: title — cert, runtime, TMDB score."""
    bits = [_cert_text(movie)]
    if movie.runtime:
        bits.append(f"{movie.runtime} min")
    if movie.vote_average is not None:
        bits.append(f"TMDB {movie.vote_average:.1f}/10")
    if movie.rt_critic_score is not None:
        bits.append(f"RT {movie.rt_critic_score}%")
    return f"{movie.title} — " + ", ".join(bits)


def _newest(movies: list[Movie], limit: int = 3) -> list[Movie]:
    dated = [m for m in movies if m.release_date]
    dated.sort(key=lambda m: m.release_date, reverse=True)
    return dated[:limit]


def _cert_histogram(movies: list[Movie]) -> str:
    counts: dict[str, int] = {}
    for movie in movies:
        cert = (movie.certification or "pending").upper()
        counts[cert] = counts.get(cert, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{cert} ({n})" for cert, n in ranked)


def _genre_histogram(movies: list[Movie]) -> str:
    counts: dict[str, int] = {}
    for movie in movies:
        for genre in movie.genres:
            counts[genre] = counts.get(genre, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{genre} ({n})" for genre, n in ranked)


def _rank_for_alternatives(movies: list[Movie], query: Query) -> list[Movie]:
    """Order alternatives so the most plausible suggestion comes first."""
    def key(movie: Movie):
        shares_genre = 1 if query.genre and query.genre in movie.genres else 0
        same_month = 1 if query.month and movie.release_date and _month_of(movie.release_date) == query.month else 0
        return (shares_genre, same_month, movie.popularity or 0)

    return sorted(movies, key=key, reverse=True)


MONTH_NAMES = {v: k.title() for k, v in MONTHS.items() if len(k) > 3}


def _default_suggestions(movies: list[Movie], limit: int | None = None) -> list[str]:
    """Example prompts, generated from what the current slate can actually answer.

    Hard-coded chips rot as the catalogue turns over (a "Films from October" chip
    asked in December returns nothing). Every chip here is derived from the live
    cache, and only offered when the query it produces would return results.

    Ordering is deliberate: a mixed set that teaches the *kinds* of question the box
    accepts (title, type, month, classification, rating) rather than five variations
    of one.
    """
    if not movies:
        return ["What's new?"]

    chips: list[str] = []

    # 1. A concrete film — teaches that titles work, and always resolves.
    newest = _newest(movies, 1)
    if newest:
        chips.append(newest[0].title)

    # 2. The two most plentiful genres — teaches that types work.
    counts: dict[str, int] = {}
    for movie in movies:
        for genre in movie.genres:
            counts[genre] = counts.get(genre, 0) + 1
    top_genres = [g for g, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2]
    chips.extend(top_genres[:2])

    # 3. The most recent month present — teaches that months work.
    months_present = sorted({_month_of(m.release_date) for m in movies if m.release_date} - {None})
    if months_present:
        month_name = MONTH_NAMES.get(months_present[-1])
        if month_name:
            chips.append(f"Films from {month_name}")

    # 4. The most common classification — teaches that ratings-by-age work.
    cert_counts: dict[str, int] = {}
    for movie in movies:
        if movie.certification:
            cert_counts[movie.certification] = cert_counts.get(movie.certification, 0) + 1
    if cert_counts:
        top_cert = max(cert_counts.items(), key=lambda kv: kv[1])[0]
        chips.append(top_cert)

    # 5. A rating query, but only if something actually clears the bar.
    if any((m.vote_average or 0) >= 7 for m in movies):
        chips.append("Best rated")
    if any((m.vote_average or 0) >= 8 for m in movies):
        chips.append("Rated 8+")

    # 6. A combination, which is where the chat is most useful.
    if top_genres and cert_counts:
        chips.append(f"Best {top_genres[0]}")

    # De-duplicate, preserving order, and cap.
    seen: set[str] = set()
    unique = [c for c in chips if not (c in seen or seen.add(c))]
    return unique[:limit] if limit else unique


def answer(message: str, movies: list[Movie], app_url: str = "") -> Answer:
    """Answer one message against the cached slate. Pure — no I/O, no state."""
    if not message or not message.strip():
        return Answer(
            reply="Tell me a film name, a year, a month, or a type of film.",
            matched=False,
            suggestions=_default_suggestions(movies),
        )

    query = parse(message)
    low = message.lower()

    # --- unsupported film attribute (language / format / print) -----------------
    if query.unsupported and not any([query.title, query.year, query.month]):
        return Answer(
            reply=(
                f"I don't have {query.unsupported.upper()} details — I only know what's showing "
                f"in Singapore cinemas this week. You can browse by type instead:"
            ),
            movies=[],
            query=query,
            matched=False,
            suggestions=["Horror", "Comedy", "Action", "What's new?"],
        )

    # --- about the app ---------------------------------------------------------
    if query.about:
        counts = _genre_histogram(movies)
        certs = _cert_histogram(movies)
        return Answer(
            reply=(
                f"Cine — what's showing in Singapore cinemas this week. "
                f"{len(movies)} films right now, updated daily."
                + (f" {app_url}" if app_url else "")
                + f"\n\nThe types on offer: {counts}"
                + f"\n\nClassifications: {certs}"
            ),
            movies=[],
            query=query,
            matched=True,
            suggestions=_default_suggestions(movies),
        )

    # --- title query -----------------------------------------------------------
    if query.title:
        found = resolve_title(query.title, movies)
        if found:
            return Answer(
                reply=f"Yes — {_describe_result(found)}. Showing in Singapore cinemas.",
                movies=[found],
                query=query,
                matched=True,
                suggestions=["Films from October", "Horror", "What's new?"],
            )
        # A miss. Offer the closest things we can stand behind.
        alternatives = _rank_for_alternatives(movies, query)[:3]
        if query.genre:
            closer = f"Here's what's on in {query.genre}:"
        else:
            closer = "Here's what's on:"
        return Answer(
            reply=(
                f"I can't find \"{message.strip()}\" in this week's Singapore slate — "
                f"there are only {len(movies)} films showing right now. {closer}"
            ),
            movies=alternatives,
            query=query,
            matched=False,
            suggestions=_default_suggestions(movies),
        )

    # --- structured filters (year / month / genre) -----------------------------
    results = list(movies)
    described: list[str] = []

    if query.genre:
        results = _by_genre(results, query.genre)
        described.append(query.genre)
    if query.cert:
        results = _by_cert(results, query.cert)
        described.append(query.cert)
    if query.month:
        results = _by_month(results, query.month)
        month_name = next(
            (n.title() for n, v in MONTHS.items() if v == query.month and len(n) > 3),
            f"month {query.month}",
        )
        described.append(month_name)
    if query.year:
        results = _by_year(results, query.year)
        described.append(str(query.year))
    if query.min_rating is not None:
        results = [m for m in results if (m.vote_average or 0) >= query.min_rating]
        # A threshold counts as a filter in its own right — without this, "rating
        # above 7" with no genre/year would fall through to the unparseable branch.
        # Threshold-only query: leave `described` empty and let the header say it.
        pass

    if not described and query.sort == "rating" and query.min_rating is None:
        shown = _sort_by_rating(list(movies))[:MAX_RESULTS]
        listing = "\n".join("• " + _describe_result(m) for m in shown)
        return Answer(
            reply=f"Highest rated in this week's slate (by TMDB score):\n{listing}",
            movies=shown,
            query=query,
            matched=True,
            suggestions=_default_suggestions(movies),
        )

    if not described and query.min_rating is not None:
        if results:
            shown = _sort_by_rating(results)[:MAX_RESULTS]
            listing = "\n".join("• " + _describe_result(m) for m in shown)
            return Answer(
                reply=(
                    f"Rated {query.min_rating:g}+ in this week's slate, best first:"
                    f"\n{listing}"
                ),
                movies=shown,
                query=query,
                matched=True,
                suggestions=_default_suggestions(movies),
            )
        best = _sort_by_rating(list(movies))[:3]
        listing = "\n".join("• " + _describe_result(m) for m in best)
        return Answer(
            reply=(
                f"Nothing here is rated {query.min_rating:g}+. "
                f"The highest rated are:\n{listing}"
            ),
            movies=best,
            query=query,
            matched=False,
            suggestions=_default_suggestions(movies),
        )

    if not described:
        # Nothing parsed at all — treat as unparseable free text.
        return Answer(
            reply=(
                "I'm not sure what to look for there. Try a film name ("
                + (movies[0].title if movies else "a title")
                + "), a year, a month, or a type like horror."
            ),
            movies=_newest(movies, 3),
            query=query,
            matched=False,
            suggestions=_default_suggestions(movies),
        )

    label = " ".join(described).lower()

    if results:
        if query.sort == "rating":
            results = _sort_by_rating(results)
        shown = results[:MAX_RESULTS]
        count = len(results)
        header = (
            f"{count} film{'s' if count != 1 else ''} matching {label}"
            + (f" — showing the top {len(shown)}." if count > len(shown) else ".")
        )
        if query.sort == "rating":
            where = f" {label}" if described else ""
            if query.min_rating is not None:
                header = f"Rated {query.min_rating:g}+{where}, best first:"
            else:
                header = f"Best rated{where} (by TMDB score):"
        # Listing the key facts in the reply means the answer is useful even
        # before the cards are read — and readable if the cards fail to render.
        listing = "\n".join("• " + _describe_result(m) for m in shown)
        return Answer(
            reply=f"{header}\n{listing}",
            movies=shown,
            query=query,
            matched=True,
            suggestions=_default_suggestions(movies),
        )

    # A filter that matched nothing — the honest empty (PRD-chat.md §5.4 case 1/3).
    if query.year and not query.genre and not query.month:
        years = sorted({m.release_date[:4] for m in movies if m.release_date})
        if not years:
            span = "recently"
        elif years[0] == years[-1]:
            span = years[0]
        else:
            span = f"{years[0]}–{years[-1]}"
        reply = (
            f"There are no {query.year} films in this slate — everything showing is from "
            f"{span}."
        )
    elif query.min_rating is not None:
        best = _sort_by_rating(list(movies))[:3]
        listing = "\n".join("• " + _describe_result(m) for m in best)
        reply = (
            f"Nothing matches {label} in this week's slate. "
            f"The highest rated here are:\n{listing}"
        )
    else:
        reply = (
            f"Nothing matches {label} in this week's slate. "
            f"What's on: {_genre_histogram(movies)}."
        )
    return Answer(
        reply=reply,
        movies=_newest(movies, 3),
        query=query,
        matched=False,
        suggestions=_default_suggestions(movies),
    )