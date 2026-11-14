import { useEffect } from "react";
import { Certification, Chips, Meta, Poster, Scores, Stars } from "./components";

// Full detail for one film: synopsis, certification, trailer, cast, reviews and
// scores. Rendered as a modal so it works without adding a router.
export default function Detail({ movie, onClose, onRate }) {
  // Escape closes; the body stops scrolling underneath.
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [onClose]);

  if (!movie) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/60 p-4 sm:p-8"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="w-full max-w-2xl overflow-hidden rounded-2xl bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={movie.title}
      >
        <div className="relative">
          {movie.backdrop_url ? (
            <img
              src={movie.backdrop_url}
              alt=""
              className="h-40 w-full object-cover sm:h-52"
            />
          ) : (
            <div className="h-24 w-full bg-slate-800" />
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="absolute right-3 top-3 rounded-full bg-black/60 px-2.5 py-1 text-sm text-white hover:bg-black/80"
          >
            ✕
          </button>
        </div>

        <div className="p-5">
          <div className="flex gap-4">
            <div className="h-36 w-24 shrink-0 overflow-hidden rounded-lg bg-slate-100">
              <Poster movie={movie} />
            </div>
            <div className="min-w-0 flex-1 space-y-2">
              <div>
                <h2 className="text-lg font-semibold leading-tight text-slate-900">
                  {movie.title}
                </h2>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <Meta movie={movie} />
                  <Certification value={movie.certification} />
                </div>
              </div>
              {movie.tagline && (
                <p className="text-xs italic text-slate-500">“{movie.tagline}”</p>
              )}
              <Scores movie={movie} />
              <Chips items={movie.genres} limit={6} />
            </div>
          </div>

          {movie.overview && (
            <p className="mt-4 text-sm leading-relaxed text-slate-700">{movie.overview}</p>
          )}

          {movie.trailer_url && (
            <a
              href={movie.trailer_url}
              target="_blank"
              rel="noreferrer noopener"
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700"
            >
              ▶ Watch trailer
            </a>
          )}

          <div className="mt-4 flex items-center gap-3 border-t border-slate-100 pt-4">
            <span className="text-xs font-medium text-slate-600">Your rating</span>
            <Stars
              value={movie.your_rating ?? 0}
              onChange={(score) => onRate(movie.id, score)}
              size="text-xl"
            />
          </div>

          {(movie.directors.length > 0 || movie.cast.length > 0) && (
            <dl className="mt-4 space-y-1.5 text-xs">
              {movie.directors.length > 0 && (
                <div className="flex gap-2">
                  <dt className="w-16 shrink-0 text-slate-500">Director</dt>
                  <dd className="text-slate-700">{movie.directors.join(", ")}</dd>
                </div>
              )}
              {movie.cast.length > 0 && (
                <div className="flex gap-2">
                  <dt className="w-16 shrink-0 text-slate-500">Cast</dt>
                  <dd className="text-slate-700">
                    {(movie.full_cast?.length ? movie.full_cast : movie.cast).join(", ")}
                  </dd>
                </div>
              )}
            </dl>
          )}

          {movie.keywords?.length > 0 && (
            <div className="mt-4">
              <p className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                Themes
              </p>
              <Chips items={movie.keywords} limit={10} />
            </div>
          )}

          {movie.reviews?.length > 0 && (
            <div className="mt-4">
              <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                Reviews
              </p>
              <ul className="space-y-3">
                {movie.reviews.map((review, i) => (
                  <li key={i} className="rounded-lg bg-slate-50 p-3">
                    <div className="mb-1 flex items-center gap-2">
                      <span className="text-xs font-semibold text-slate-700">
                        {review.author}
                      </span>
                      {review.rating != null && (
                        <span className="text-[11px] text-slate-500">
                          {review.rating}/10
                        </span>
                      )}
                    </div>
                    <p className="text-xs leading-relaxed text-slate-600">{review.excerpt}</p>
                    {review.url && (
                      <a
                        href={review.url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="mt-1 inline-block text-[11px] text-slate-400 underline hover:text-slate-600"
                      >
                        source
                      </a>
                    )}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[10px] text-slate-400">
                Reviews via TMDB. Rotten Tomatoes scores via OMDb.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}