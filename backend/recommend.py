"""Content-based recommendations with an explanation.

The taste profile is built from the user's ratings: a rating above neutral pulls
its film's genres/directors/cast towards the positive side, below neutral pushes
them away. Each unseen film is then scored against that profile, and the strongest
contributors become the "why this?" line.

No training data and no cold-start problem: with zero ratings the fallback is
popularity, so the app is useful on the first visit.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from catalog import Movie

NEUTRAL = 5  # ratings are 0-10; the neutral point that contributes nothing


@dataclass
class Profile:
    genres: dict[str, float] = field(default_factory=dict)
    directors: dict[str, float] = field(default_factory=dict)
    actors: dict[str, float] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (self.genres or self.directors or self.actors)


def build_profile(ratings: list[tuple[int, int]], movies_by_id: dict[int, Movie]) -> Profile:
    """ratings is a list of (movie_id, score)."""
    profile = Profile()
    for movie_id, score in ratings:
        movie = movies_by_id.get(movie_id)
        if movie is None:
            continue
        # -5..+5, so a 10 adds 5 and a 0 subtracts 5.
        weight = float(score - NEUTRAL)
        if weight == 0:
            continue
        for genre in movie.genres:
            profile.genres[genre] = profile.genres.get(genre, 0.0) + weight
        for director in movie.directors:
            profile.directors[director] = profile.directors.get(director, 0.0) + weight * 1.5
        for actor in movie.cast:
            profile.actors[actor] = profile.actors.get(actor, 0.0) + weight
    return profile


def _normalise(values: dict[str, float]) -> dict[str, float]:
    if not values:
        return {}
    top = max(abs(v) for v in values.values()) or 1.0
    return {k: v / top for k, v in values.items()}


def score(movie: Movie, profile: Profile) -> tuple[float, list[str]]:
    """Return (score, reasons). Higher is better; reasons explain the match."""
    g = _normalise(profile.genres)
    d = _normalise(profile.directors)
    a = _normalise(profile.actors)

    total = 0.0
    reasons: list[str] = []

    genre_hits = [(genre, g[genre]) for genre in movie.genres if genre in g and g[genre] > 0]
    if genre_hits:
        genre_hits.sort(key=lambda pair: pair[1], reverse=True)
        total += sum(value for _, value in genre_hits) * 2.0
        reasons.append("You like " + ", ".join(name for name, _ in genre_hits[:2]))

    director_hits = [name for name in movie.directors if d.get(name, 0) > 0]
    if director_hits:
        total += sum(d[name] for name in director_hits) * 3.0
        reasons.append(f"{director_hits[0]} directed films you rated highly")

    actor_hits = [name for name in movie.cast if a.get(name, 0) > 0]
    if actor_hits:
        total += sum(a[name] for name in actor_hits) * 1.0
        reasons.append("Features " + ", ".join(actor_hits[:2]))

    # A small popularity nudge so ties resolve sensibly and the first visit still works.
    total += (movie.popularity or 0.0) / 1000.0

    return total, reasons


@dataclass
class Scored:
    movie: Movie
    score: float
    reasons: list[str]


def recommend(
    movies: list[Movie],
    ratings: dict[int, int],
    limit: int = 20,
) -> list[Scored]:
    """Rank unseen films for one user. Films the user rated are excluded."""
    movies_by_id = {m.id: m for m in movies}
    profile = build_profile(list(ratings.items()), movies_by_id)

    ranked: list[Scored] = []
    for movie in movies:
        if movie.id in ratings:
            continue
        value, reasons = score(movie, profile)
        if profile.is_empty:
            reasons = ["Popular in Singapore cinemas right now"]
        ranked.append(Scored(movie=movie, score=round(value, 3), reasons=reasons))

    ranked.sort(key=lambda s: s.score, reverse=True)
    return ranked[:limit]