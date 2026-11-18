import { useCallback, useEffect, useState } from "react";
import * as api from "./api";
import { Certification, Chips, ErrorNote, Meta, Poster, Scores, Spinner, Stars } from "./components";
import Chat from "./Chat";
import Detail from "./Detail";

const TABS = [
  { key: "picks", label: "For you" },
  { key: "browse", label: "Now showing" },
  { key: "chat", label: "Ask" },
  { key: "past", label: "Previously shown" },
];

export default function App() {
  const [tab, setTab] = useState("picks");
  const [catalogue, setCatalogue] = useState(null);
  const [recommendations, setRecommendations] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyMovie, setBusyMovie] = useState(null);
  const [selectedId, setSelectedId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [movies, picks] = await Promise.all([api.getMovies(), api.getRecommendations()]);
      setCatalogue(movies);
      setRecommendations(picks);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function handleRate(movieId, score) {
    setBusyMovie(movieId);
    try {
      await api.rate(movieId, score);
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyMovie(null);
    }
  }

  async function handleReset(movieId) {
    setBusyMovie(movieId);
    try {
      await api.unrate(movieId);
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyMovie(null);
    }
  }

  async function handleSync() {
    setLoading(true);
    setError(null);
    try {
      await api.syncCatalogue();
      await load();
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  }

  const ratedCount = recommendations?.based_on_ratings ?? 0;
  const selectedMovie =
    catalogue?.movies?.find((movie) => movie.id === selectedId) ?? null;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-5 py-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">Cine</h1>
            <p className="text-xs text-slate-500">
              What to watch in Singapore cinemas
              {catalogue?.synced_at && ` · updated ${formatWhen(catalogue.synced_at)}`}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {ratedCount > 0 && (
              <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600">
                {ratedCount} rated
              </span>
            )}
            <button
              type="button"
              onClick={handleSync}
              disabled={loading}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Refresh slate
            </button>
          </div>
        </div>
        <div className="mx-auto flex max-w-5xl gap-1 px-5">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors ${
                tab === t.key
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-700"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-5 py-6">
        {error && (
          <div className="mb-4">
            <ErrorNote message={error} onRetry={load} />
          </div>
        )}

        {catalogue?.source === "demo" && (
          <div className="mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 ring-1 ring-amber-200">
            Showing the built-in demo catalogue. Add a <code className="font-mono">TMDB_API_KEY</code>{" "}
            secret to pull the live Singapore slate.
          </div>
        )}

        {loading && !catalogue ? (
          <Spinner label="Fetching this week's slate…" />
        ) : tab === "chat" ? (
          <Chat onSelectMovie={setSelectedId} />
        ) : tab === "past" ? (
          <Past onSelect={setSelectedId} />
        ) : tab === "picks" ? (
          <>
            <AskCard onOpen={() => setTab("chat")} />
            <ForYou
              recommendations={recommendations}
              busyMovie={busyMovie}
              onRate={handleRate}
              onReset={handleReset}
              onSelect={setSelectedId}
            />
          </>
        ) : (
          <Browse
            movies={catalogue?.movies ?? []}
            busyMovie={busyMovie}
            onRate={handleRate}
            onReset={handleReset}
            onSelect={setSelectedId}
          />
        )}
      </main>

      {selectedMovie && (
        <Detail
          movie={selectedMovie}
          onClose={() => setSelectedId(null)}
          onRate={async (id, score) => {
            await handleRate(id, score);
            setSelectedId(null);
          }}
        />
      )}
    </div>
  );
}


function Past({ onSelect }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    api
      .getPastShowings()
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, []);

  if (loading) return <Spinner label="Loading previously shown films…" />;
  if (error) return <ErrorNote message={error} />;

  const movies = data?.movies ?? [];

  if (movies.length === 0) {
    return (
      <div className="rounded-2xl bg-white p-8 text-center ring-1 ring-slate-200">
        <p className="text-sm text-slate-600">
          {data?.note ??
            "No films have left the slate yet since this catalogue started recording."}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-500">
        {data.count} film{movies.length === 1 ? "" : "s"} that have left Singapore
        cinemas, most recently seen first.
      </p>
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {movies.map((movie) => (
          <li
            key={movie.id}
            className="overflow-hidden rounded-2xl bg-white ring-1 ring-slate-200"
          >
            <button
              type="button"
              onClick={() => onSelect?.(movie.id)}
              className="w-full text-left"
            >
              <div className="relative h-40 w-full overflow-hidden bg-slate-100">
                <Poster movie={movie} />
                <span className="absolute left-1.5 top-1.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                  Left cinemas
                </span>
              </div>
              <div className="space-y-1.5 p-3">
                <h2 className="truncate text-sm font-semibold text-slate-900">
                  {movie.title}
                </h2>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Certification value={movie.certification} />
                  {movie.runtime ? (
                    <span className="text-[11px] text-slate-500">{movie.runtime} min</span>
                  ) : null}
                </div>
                <Scores movie={movie} />
                {movie.departed_at ? (
                  <p className="text-[11px] text-slate-400">
                    Left cinemas {formatWhen(movie.departed_at)}
                  </p>
                ) : movie.last_seen ? (
                  <p className="text-[11px] text-slate-400" title="Departed before this catalogue recorded departure dates">
                    Last listed {formatWhen(movie.last_seen)}
                  </p>
                ) : null}
              </div>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function AskCard({ onOpen }) {
  // The single app-wide entry point for chat (PRD-chat.md §13.4).
  // Whole card is tappable; example chips send their query directly.
  return (
    <button
      type="button"
      onClick={onOpen}
      className="mb-4 w-full rounded-2xl bg-white p-4 text-left ring-1 ring-slate-200 transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
    >
      <p className="text-sm font-semibold text-slate-900">Know what you're after? Ask.</p>
      <p className="mt-0.5 text-xs text-slate-500">
        Search by film name, year, month or type.
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {["Horror", "Films from October", "What's new?"].map((example) => (
          <span
            key={example}
            className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600"
          >
            {example}
          </span>
        ))}
      </div>
    </button>
  );
}


function ForYou({ recommendations, busyMovie, onRate, onReset, onSelect }) {
  if (!recommendations) return null;
  const { recommendations: picks, note } = recommendations;

  if (picks.length === 0) {
    return (
      <div className="rounded-2xl bg-white p-8 text-center ring-1 ring-slate-200">
        <p className="text-sm text-slate-600">
          {note ?? "Nothing left to recommend — rate something in Now showing."}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {note && <p className="text-sm text-slate-500">{note}</p>}
      <ol className="grid gap-4 sm:grid-cols-2">
        {picks.map((pick, index) => (
          <li
            key={pick.movie.id}
            className="flex gap-3 overflow-hidden rounded-2xl bg-white p-3 ring-1 ring-slate-200"
          >
            <div className="relative h-36 w-24 shrink-0 overflow-hidden rounded-lg bg-slate-100">
              <Poster movie={pick.movie} />
              <span className="absolute left-1 top-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                #{index + 1}
              </span>
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <button
                type="button"
                onClick={() => onSelect(pick.movie.id)}
                className="min-w-0 text-left"
              >
                <h2 className="truncate text-sm font-semibold text-slate-900 hover:underline">
                  {pick.movie.title}
                </h2>
                <div className="flex flex-wrap items-center gap-2">
                  <Meta movie={pick.movie} />
                  <Certification value={pick.movie.certification} />
                </div>
              </button>
              <Scores movie={pick.movie} />
              <Chips items={pick.movie.genres} limit={3} />
              <p className="line-clamp-2 text-xs text-slate-600">{pick.movie.overview}</p>
              {pick.reasons.length > 0 && (
                <p className="text-xs font-medium text-emerald-700">
                  {pick.reasons[0]}
                </p>
              )}
              <div className="mt-auto flex items-center gap-2">
                <Stars
                  value={pick.movie.your_rating ?? 0}
                  onChange={(score) => onRate(pick.movie.id, score)}
                  size="text-lg"
                />
                {pick.movie.your_rating != null && (
                  <button
                    type="button"
                    onClick={() => onReset(pick.movie.id)}
                    disabled={busyMovie === pick.movie.id}
                    className="text-[11px] text-slate-400 hover:text-slate-600"
                  >
                    clear
                  </button>
                )}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Browse({ movies, busyMovie, onRate, onReset, onSelect }) {
  if (!movies.length) {
    return (
      <div className="rounded-2xl bg-white p-8 text-center text-sm text-slate-600 ring-1 ring-slate-200">
        No films cached yet — hit “Refresh slate”.
      </div>
    );
  }
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {movies.map((movie) => (
        <li key={movie.id} className="overflow-hidden rounded-2xl bg-white ring-1 ring-slate-200">
          <div className="h-44 w-full overflow-hidden bg-slate-100">
            <Poster movie={movie} />
          </div>
          <div className="space-y-2 p-3">
            <button
              type="button"
              onClick={() => onSelect(movie.id)}
              className="w-full text-left"
            >
              <h2 className="truncate text-sm font-semibold text-slate-900 hover:underline">
                {movie.title}
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <Meta movie={movie} />
                <Certification value={movie.certification} />
              </div>
            </button>
            <Scores movie={movie} />
            <Chips items={movie.genres} limit={3} />
            <p className="line-clamp-2 text-xs text-slate-600">{movie.overview}</p>
            {movie.directors.length > 0 && (
              <p className="truncate text-[11px] text-slate-500">
                Dir. {movie.directors.join(", ")}
              </p>
            )}
            <div className="flex items-center justify-between pt-1">
              <Stars
                value={movie.your_rating ?? 0}
                onChange={(score) => onRate(movie.id, score)}
                size="text-lg"
              />
              {movie.your_rating != null && (
                <button
                  type="button"
                  onClick={() => onReset(movie.id)}
                  disabled={busyMovie === movie.id}
                  className="text-[11px] text-slate-400 hover:text-slate-600"
                >
                  clear
                </button>
              )}
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}

function formatWhen(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}