// Small presentational pieces shared by both views.

export function Poster({ movie, className = "" }) {
  if (movie.poster_url) {
    return (
      <img
        src={movie.poster_url}
        alt={`${movie.title} poster`}
        loading="lazy"
        className={`h-full w-full object-cover ${className}`}
      />
    );
  }
  // No poster (demo catalogue, or TMDB hasn't one): a stable tinted placeholder so the
  // card still reads as a film rather than a broken image.
  const tint = ["bg-slate-700", "bg-indigo-800", "bg-emerald-800", "bg-amber-800", "bg-rose-800"][
    movie.id % 5
  ];
  return (
    <div className={`flex h-full w-full items-center justify-center p-3 ${tint} ${className}`}>
      <span className="text-center text-sm font-medium leading-tight text-white/90">
        {movie.title}
      </span>
    </div>
  );
}

export function Stars({ value = 0, onChange, size = "text-xl" }) {
  // 0-10 score rendered as 5 stars, half-step granularity.
  const filled = value / 2;
  return (
    <div className="flex items-center gap-0.5" role="group" aria-label="Rating">
      {[1, 2, 3, 4, 5].map((star) => {
        const active = filled >= star;
        const half = !active && filled >= star - 0.5;
        return (
          <button
            key={star}
            type="button"
            aria-label={`${star} of 5 stars`}
            onClick={() => onChange(star * 2)}
            className={`${size} leading-none transition-opacity hover:opacity-70 ${
              active ? "text-amber-400" : half ? "text-amber-400/60" : "text-slate-300"
            }`}
          >
            ★
          </button>
        );
      })}
    </div>
  );
}

export function Meta({ movie }) {
  const bits = [];
  if (movie.runtime) bits.push(`${movie.runtime} min`);
  if (movie.release_date) bits.push(movie.release_date.slice(0, 4));
  if (movie.vote_average) bits.push(`${movie.vote_average.toFixed(1)}/10`);
  return <span className="text-xs text-slate-500">{bits.join(" · ")}</span>;
}

export function Chips({ items, limit = 4 }) {
  if (!items?.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.slice(0, limit).map((item) => (
        <span
          key={item}
          className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
        >
          {item}
        </span>
      ))}
    </div>
  );
}

export function Certification({ value }) {
  if (!value) return null;
  // M18, R21, NC16 are restrictive — colour them so they read at a glance.
  const restrictive = /^(M18|R21|NC16)$/i.test(value);
  return (
    <span
      className={`rounded border px-1 py-0.5 text-[10px] font-semibold leading-none ${
        restrictive
          ? "border-rose-300 bg-rose-50 text-rose-700"
          : "border-slate-300 bg-slate-50 text-slate-600"
      }`}
      title="Singapore certification"
    >
      {value}
    </span>
  );
}

export function Scores({ movie }) {
  const items = [];
  if (movie.rt_critic_score != null) {
    items.push({ label: "RT", value: `${movie.rt_critic_score}%`, tone: "tomato" });
  }
  if (movie.rt_audience_score != null) {
    items.push({ label: "Audience", value: `${movie.rt_audience_score}%`, tone: "popcorn" });
  }
  if (movie.vote_average) {
    items.push({ label: "TMDB", value: movie.vote_average.toFixed(1), tone: "neutral" });
  }
  if (items.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {items.map((item) => (
        <span
          key={item.label}
          className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
            item.tone === "tomato"
              ? "bg-rose-50 text-rose-700 ring-1 ring-rose-200"
              : item.tone === "popcorn"
                ? "bg-amber-50 text-amber-800 ring-1 ring-amber-200"
                : "bg-slate-100 text-slate-600"
          }`}
          title={item.label}
        >
          {item.label} {item.value}
        </span>
      ))}
    </div>
  );
}

export function Spinner({ label = "Loading…" }) {
  return (
    <div className="flex items-center gap-3 text-sm text-slate-500">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-200 border-t-slate-600" />
      {label}
    </div>
  );
}

export function ErrorNote({ message, onRetry }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-700 ring-1 ring-rose-200">
      <span>{message}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="rounded-lg bg-rose-600 px-3 py-1 text-xs font-medium text-white hover:bg-rose-700"
        >
          Try again
        </button>
      )}
    </div>
  );
}