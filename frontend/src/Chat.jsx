import { useEffect, useRef, useState } from "react";
import { getChatSuggestions, sendChat } from "./api";
import { Certification, Poster, Scores, Spinner } from "./components";

// Ask about a film by name, year, month or type. Deliberately not a general chatbot:
// it answers from the ~20 films showing this week, and says so when it can't.
// See PRD-chat.md.

export default function Chat({ onSelectMovie }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [suggestions, setSuggestions] = useState([]);
  const [error, setError] = useState(null);
  const bottom = useRef(null);
  const field = useRef(null);

  useEffect(() => {
    getChatSuggestions()
      .then(setSuggestions)
      .catch(() => setSuggestions(["Horror", "Films from October", "What's new?"]));
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  async function ask(text) {
    const message = (text ?? input).trim();
    if (!message || busy) return;
    setInput("");
    setError(null);
    setMessages((prev) => [...prev, { role: "user", text: message }]);
    setBusy(true);
    try {
      const reply = await sendChat(message);
      setMessages((prev) => [...prev, { role: "app", ...reply }]);
      if (reply.suggestions?.length) setSuggestions(reply.suggestions);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
      field.current?.focus();
    }
  }

  function onKeyDown(event) {
    // Enter sends; Shift+Enter is not needed for single-line input, but guard
    // against IME composition so Chinese/Japanese input is not submitted mid-word.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      ask();
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-2xl bg-white p-4 ring-1 ring-slate-200">
        <p className="text-sm text-slate-600">
          Ask about a film by name, year, month or type — from{" "}
          <span className="font-medium text-slate-900">this week's Singapore slate only</span>.
        </p>
      </div>

      <div className="space-y-3" aria-live="polite">
        {messages.length === 0 && (
          <div className="rounded-2xl bg-slate-50 p-4 text-sm text-slate-600">
            Try one of the suggestions below, or type a film name.
          </div>
        )}

        {messages.map((msg, i) =>
          msg.role === "user" ? (
            <div key={i} className="flex justify-end">
              <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2 text-sm text-white">
                {msg.text}
              </div>
            </div>
          ) : (
            <div key={i} className="flex justify-start">
              <div className="max-w-[92%] space-y-3 rounded-2xl rounded-bl-sm bg-white px-4 py-3 text-sm text-slate-700 ring-1 ring-slate-200">
                <p className="whitespace-pre-line">{msg.reply}</p>
                {msg.results?.length > 0 && (
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {msg.results.map((movie) => (
                      <li key={movie.id}>
                        <button
                          type="button"
                          onClick={() => onSelectMovie?.(movie.id)}
                          className="flex w-full gap-3 rounded-xl p-2 text-left hover:bg-slate-50"
                        >
                          <div className="h-20 w-14 shrink-0 overflow-hidden rounded-md bg-slate-100">
                            <Poster movie={movie} />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-medium text-slate-900">
                              {movie.title}
                            </p>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Certification value={movie.certification} />
                              {movie.runtime ? (
                                <span className="text-[11px] text-slate-500">
                                  {movie.runtime} min
                                </span>
                              ) : null}
                            </div>
                            {/* TMDB score (and RT when an OMDb key is configured) */}
                            <div className="mt-1">
                              <Scores movie={movie} />
                            </div>
                          </div>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ),
        )}

        {busy && <Spinner label="Looking…" />}
        {error && (
          <div className="rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-700 ring-1 ring-rose-200">
            {error}
          </div>
        )}
        <div ref={bottom} />
      </div>

      {suggestions.length > 0 && (
        <div>
          <p className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-400">
            {messages.length === 0 ? "Try asking" : "Try"}
          </p>
          <div className="flex flex-wrap gap-2">
            {suggestions.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => ask(chip)}
                disabled={busy}
                className="rounded-full bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-200 disabled:opacity-50"
              >
                {chip}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="sticky bottom-0 -mx-5 border-t border-slate-200 bg-slate-50 px-5 py-3">
        <div className="flex items-center gap-2">
          <input
            ref={field}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="e.g. horror, October, godzilla"
            aria-label="Ask about a film"
            className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none focus:border-slate-500"
          />
          <button
            type="button"
            onClick={() => ask()}
            disabled={busy || !input.trim()}
            className="rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
          >
            Ask
          </button>
        </div>
      </div>
    </div>
  );
}