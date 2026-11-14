# Cine — Mood-Based Movie Recommendations

**Product Requirement Document**
Status: Draft for review · 2026-11-14 · Owner: _TBD_

---

## 1. Summary

Cine currently answers "what's good in Singapore cinemas this week?" by ranking the
now-showing slate against a taste profile built from 0–10 star ratings. That works, but
it asks the user to spend ten minutes rating films before it says anything useful, and
it can only express taste as a vector over genres, directors and cast — it cannot
answer *"something tense but funny, under two hours, nothing too grim."*

This PRD replaces the ratings-driven ranker with a **free-text mood prompt**. The user
types what they're in the mood for, and an LLM selects 3–5 films from the cached
now-showing slate, each with a one-line reason it was chosen. Browsing by genre and
search stay as the non-LLM path for people who'd rather click than type.

The catalogue, cache, scheduler and detail page all stay. The ranking engine and the
rating surface are what change.

---

## 2. Problem & rationale

| Current behaviour | Why it falls short |
|---|---|
| Recommendations need ratings | Cold start on every new user; a demo needs 10+ ratings to look good |
| Taste is genres + people only | Can't express mood, tone, pacing, runtime or "what I saw last week" |
| "Why this?" is templated | "You like Science Fiction" is a fact, not a reason |
| Rating UI is the centre of the page | A visitor who just wants a pick has to work first |

The LLM path fixes all four with one change: the user's own words become the query, and
the model writes the justification.

---

## 3. Goals and non-goals

### Goals

- **G1** — A first-time visitor gets a good, explained recommendation in under 15
  seconds without rating anything.
- **G2** — Free-text mood prompts ("funny but not silly", "a director I've never heard
  of", "something my parents would like") produce picks a film-literate person would
  accept.
- **G3** — Every pick links to a real catalogue entry with full detail. No dead ends, no
  hallucinated titles.
- **G4** — LLM spend is capped per request and visible per request. No runaway cost.
- **G5** — The app still works with no `ANTHROPIC_API_KEY` (degraded, not broken).

### Non-goals (v1)

- Watchlists, favourites, or any saved state.
- Ratings, star scores, reviews, or written opinions.
- "More like this" drill-down from a movie page.
- Personalisation that persists across sessions. Two identical prompts should give
  near-identical answers, regardless of who asks.
- Recommendations outside the Singapore now-showing slate.
- Multi-turn conversation with the recommender.

---

## 4. Relationship to the existing app

This is an **in-place evolution of `cine`**, not a rebuild.

| Area | Decision |
|---|---|
| SG now-showing framing | **Keep.** TMDB `/movie/now_playing?region=SG`. |
| TMDB cache + daily scheduler | **Keep unchanged.** Already handles staleness, replica claiming, `now_showing` flagging. |
| `backend/catalog.py` | **Keep**, with one addition: a compact candidate projection (§7.3). |
| `backend/recommend.py` | **Replaced.** The weighted-genre/director/cast scoring is retired. |
| `ratings` table + `/api/ratings` | **Dormant, not dropped.** Rows are preserved; the endpoints and UI are removed in v1. A future PRD may reintroduce ratings as an extra prompt hint. |
| Detail page (`Detail.jsx`) | **Keep**, with an optional "why this fits" slot for arrival from a recommendation. |
| Anonymous `cine_uid` cookie | **Retired for recommendations.** Mood picks are stateless; identity now exists only for access gating (§5). |
| `/api/recommendations` (GET) | **Replaced** by `POST /api/recommend` (§8). |

Rationale for keeping the dead ratings code: the schema is already deployed, the data is
cheap to keep, and re-adding ratings later should not require a migration or a data
reconciliation. Deleting it is reversible work with no user-visible benefit.

---

## 5. Users and access

**Audience: internal / demo.** Optimised for showing the idea, not for public scale.

- The app is gated by **Google SSO**, enabled on the Substrait Access tab. The point of
  SSO here is the allowlist and the usage log — not user accounts, profiles, or
  personalisation.
- Every gated request carries `X-Forwarded-Email`. The backend records it on each
  recommendation run (§7.6) so we can see who is using it and how much it costs per
  person.
- **No user-facing account UI.** No profile screen, no sign-out button, no "your
  history." `/api/me` stays, for debugging only.
- If SSO is off (local dev), the app must still function. It must not treat the headers
  as an access-control mechanism in that state.

Because there is no persisted user state, the app has no privacy surface beyond the
usage log. If this later becomes public, that log and the mood text in it become a
privacy question — see §13.

---

## 6. User experience

### 6.1 Home screen

```
┌──────────────────────────────────────────────────┐
│  Cine                    What's on in Singapore  │
│                                                  │
│   What are you in the mood for?                  │
│   ┌────────────────────────────────────────────┐ │
│   │ a tense but funny thriller, under 2 hours  │ │
│   └────────────────────────────────────────────┘ │
│   [ Find me something ]                          │
│                                                  │
│   or browse:  [Action] [Comedy] [Drama] [...]    │
└──────────────────────────────────────────────────┘
```

- One text input, one button. Auto-suggested example prompts rotate so the box is never
  intimidatingly blank (e.g. *"something short and uplifting"*, *"the kind of thing I'd
  watch on a long flight"*).
- Genre chips below the box are the non-LLM path and lead to the browse grid.
- Search field for a specific title (separate affordance, not a competitor to the mood
  box — see §6.4).

### 6.2 Recommendation results

- 3–5 picks, ranked, as cards: poster, title, year, runtime, certification, rating.
- Each card carries the model's **one-line reason**, phrased against the prompt —
  "short, warm, and funny without being a farce" — not against a taste vector.
- A short **read-back** line above the picks: *"Reading that as a sharp comedy that
  doesn't overstay its welcome."* One sentence. It shows the model understood, and it
  makes a wrong answer legible instead of mystifying.
- Clicking a card opens the detail page with the reason preserved (§6.5).
- **Zero results** and **vague prompt** are first-class states, not errors (§7.4).
- "Try another" re-runs the same prompt with a nonce so the list can vary.

### 6.3 Loading

LLM latency is 1–4s. Do not show a bare spinner.

- Show the results region immediately with skeleton cards.
- Rotating status text ("Reading the slate…", "Narrowing to five…") after ~800ms.
- If the request exceeds the client timeout, show the timeout state (§7.4), not an
  infinite skeleton.

### 6.4 Browse & search (non-LLM path)

- **Browse**: grid of the whole current slate, filterable by genre, sortable by
  popularity / rating / release. Filters apply server-side (§8.2).
- **Search**: title substring match over the cached slate, case-insensitive. Returns
  immediately with no LLM call.
- Both paths are deliberately scoped to the cached slate. Searching all of TMDB for
  films not showing in Singapore would produce results with nowhere to go — see §12.

### 6.5 Detail page

Unchanged from today, with one addition: when the user arrives from a recommendation,
the card's reason appears as a pull-quote under the title. It is passed through the
route/navigation state — **no second LLM call** to regenerate it.

---

## 7. Recommendation engine

### 7.1 Pipeline

```
mood text
   │
   ├─ 1. guard        validate & clamp the prompt
   ├─ 2. candidates   pick a bounded subset of the cached slate
   ├─ 3. prompt       system + candidate block + mood
   ├─ 4. model call   structured JSON out
   ├─ 5. validate     drop unknown ids, enforce 3–5, clamp reasons
   ├─ 6. log          tokens, latency, model, outcome
   └─ 7. respond      picks + read-back
```

### 7.2 Prompt guard (step 1)

- Trim, collapse whitespace, reject empty.
- **Max 500 characters.** Longer input is truncated with a "shorter is better" hint
  rather than rejected.
- Rate-limit per identity (§11.3) before any model call.
- Strip control characters. The prompt is user data, not instructions — the system
  prompt must state plainly that the mood text is a user request to be interpreted, and
  that the model has no tools and no ability to call anything.

### 7.3 Candidate selection (step 2)

The slate is ~40 films. Sending all 40 every time is affordable (§11.1) but noisy.

- Send the **top 30 by popularity**, plus any film matching a genre keyword detected in
  the prompt (cheap substring match against the slate's genre list), capped at 35 total.
- Each candidate is a **compact projection** — id, title, year, runtime, certification,
  TMDB rating, genres, director, top 3 cast, 200-char overview excerpt, keywords. Not
  the full `MovieOut` shape. This is what keeps the input tokens bounded and the prompt
  cacheable.
- Ordering is stable (by id) so the identical candidate set produces an identical
  prefix — required for prompt caching (§11.2).

### 7.4 Model call (steps 3–4)

- **Model: `claude-haiku-5-5`** — a constrained selection-and-explanation task over a
  few dozen short records, not open-ended reasoning. See §11.1 for the cost comparison
  and the trigger to move up to `claude-opus-5-5`. The model id is a config value, not
  a literal in code, so switching is an env change.
- **Structured output** (`output_config.format`) with a fixed schema: an array of
  `{movie_id, rank, reason}` plus a `read_back` string. Never parse JSON out of prose.
- `max_tokens` ~1000; non-streaming (the response is short and the UI shows a skeleton).
- Instructions the system prompt must carry:
  - Recommend **3 to 5** films, never more.
  - Choose **only** from the supplied candidates; the ids are the whole universe.
  - `reason` describes fit-to-prompt in **under 140 characters**, referencing the film,
    not the user's taste history.
  - `read_back` is one sentence, under 120 characters.
  - If nothing fits, return an empty array — say so rather than stretch.
  - Never mention the candidate list, ratings, or that a list was supplied.

### 7.5 Validation (step 5)

Model output is untrusted.

- Drop any `movie_id` not in the candidate set. If everything is dropped → treat as
  empty result.
- Deduplicate by id; re-sort by rank; truncate to 5.
- If the model returned nothing but candidates exist, fall back to top-popularity with a
  generic reason and flag the run as `fallback` in the log.
- Clamp `reason` / `read_back` length; strip anything that looks like markup.

### 7.6 Logging (step 6)

One row per run in `recommendation_runs` (new Flyway `V3__recommendation_runs.sql`):

| Column | Purpose |
|---|---|
| `id`, `created_at` | run identity |
| `user_email` | `X-Forwarded-Email`, null in local dev |
| `mood` | the prompt text, truncated to 500 |
| `candidate_count` | how many films were sent |
| `model` | model id actually used |
| `input_tokens`, `output_tokens`, `cache_read_tokens` | cost attribution |
| `latency_ms` | wall clock for the model call |
| `status` | `ok` / `empty` / `fallback` / `model_error` / `rate_limited` |
| `pick_ids` | JSON array of returned ids |

This is the cost-control mechanism chosen for v1: **caps plus visibility, no hard
quota.** A twice-weekly look at this table should answer "who is this and what is it
costing" without a dashboard.

### 7.7 Degraded modes

| Condition | Behaviour |
|---|---|
| No `ANTHROPIC_API_KEY` | Hide the mood box; show browse + search only, with a note. Never a 500. |
| Model returns an error / times out (10s) | Return `503` with a friendly message and a "browse instead" link. Log `model_error`. |
| Empty catalogue | Existing empty-slate state + "Refresh slate" button. |
| Model returns zero picks | Say so honestly — "nothing on this week's slate really fits that. Here's the closest thing." — and show top-popularity picks, clearly labelled. |
| Database down | Recommendations still work (candidates come from the demo catalogue); the run is not logged, and the app notes logging is off. |

---

## 8. API contract

All under `/api`, all relative paths from the frontend. Status codes are load-bearing —
the frontend branches on them.

### 8.1 `POST /api/recommend`

```json
// request
{ "mood": "tense but funny, under two hours", "limit": 5 }

// 200 OK
{
  "read_back": "Tense, funny, and short enough for a weeknight.",
  "recommendations": [
    { "movie": { ...MovieOut... }, "rank": 1, "reason": "Sharp and funny, never grim." }
  ],
  "based_on": 31,
  "degraded": false
}
```

- `limit` 1–5, default 5.
- `503` — model unavailable / key missing.
- `422` — mood empty after trimming.
- `429` — rate limited (§11.3), with `Retry-After`.

### 8.2 `GET /api/movies`

Gains optional query params, backwards compatible with today's no-param call:

| Param | Behaviour |
|---|---|
| `q` | case-insensitive title substring match |
| `genre` | exact genre name match |
| `sort` | `popularity` (default) · `rating` · `release_date` |
| `limit` | default 60 |

Response shape unchanged (`CatalogueOut`). Filtering happens in SQL, not in the frontend.

### 8.3 `GET /api/movies/{id}`

Unchanged.

### 8.4 Retired

`POST /api/ratings`, `DELETE /api/ratings/{movie_id}`, `GET /api/recommendations`. Remove
the routes and the frontend calls together — leaving a callable ratings endpoint with no
UI is dead surface area.

### 8.5 OpenAPI

FastAPI's spec is the platform's endpoint inventory. All new endpoints must carry
`response_model` and docstrings, as the existing ones do, or the portal's API tab will
show them badly.

---

## 9. Data model changes

Only one migration, `V3__recommendation_runs.sql`, MySQL/OceanBase dialect:

- New table `recommendation_runs` per §7.6.
- Index on `(created_at)` for cost queries, and `(user_email, created_at)` for per-user
  lookups.
- **No foreign key** to `movies` — `pick_ids` is a JSON array and the slate turns over.
- No changes to `movies`, `movie_*`, `ratings`, or `app_metadata`.

All DDL stays in Flyway; the app never creates tables.

---

## 10. Configuration

New entries in `backend/.env.example`:

```
# Anthropic API key for mood-based recommendations.
# Leave blank to run browse/search only — the app stays usable.
ANTHROPIC_API_KEY=   # secret

# Model used for recommendations. Haiku is the default for cost; switch to
# claude-opus-5-5 if pick quality is judged inadequate.
RECOMMEND_MODEL=claude-haiku-5-5

# Per-identity limit on recommendation runs, per hour.
RECOMMEND_RATE_LIMIT=20
```

No new `substrait.yaml` declarations — there is no new database, queue or bucket.

**Assumption to verify before build:** the backend pod can reach `api.anthropic.com`
outbound. If platform egress is restricted, this entire design needs a proxy or a
platform-provided LLM endpoint instead, and that must be settled before implementation
starts. Treat this as a blocking spike (§14, M0).

---

## 11. Non-functional requirements

### 11.1 Cost

Per request: ~3,000 input tokens (system + 30 compact candidates + mood), ~450 output
tokens.

| Model | Input / output per MTok | Per request | 200 req/day |
|---|---|---|---|
| `claude-haiku-5-5` | $0.10 / $0.50 | **~$0.0005** | ~$0.10 |
| `claude-opus-5-5` | $4.00 / $20.00 | ~$0.021 | ~$4.20 |

That is a ~40× difference — the reason Haiku is the default. The quality bar in §3 (G2)
is the test: if Haiku's picks are judged weak on a hand-checked set of ~20 prompts,
switch `RECOMMEND_MODEL` to `claude-opus-5-5` and re-measure. This is an env change, not
a code change, precisely so the tradeoff can be made with evidence.

Caps that bound the worst case regardless of traffic:
- ≤ 500-char mood, ≤ 35 candidates, ≤ 1,000 output tokens, one model call per request.
- **No retries on the happy path.** One call, one result; a failure degrades (§7.7).
- No LLM call on browse, search, detail, sync, or boot. Those paths cost $0.

### 11.2 Latency & caching

- Target p50 **< 2.5s**, p95 **< 6s** for a recommendation.
- Cache the system prompt + candidate block with `cache_control` (breakpoint after the
  candidate list). The slate changes once a day, so within a day repeated requests hit
  cache. Keep the volatile pieces — the mood text — **after** the breakpoint, and keep
  candidate ordering stable, or the cache silently never hits.
- Verify with `usage.cache_read_input_tokens` in the log, not by assumption. If it stays
  zero across a day of traffic, something in the prefix is varying.
- Client timeout 12s; server-side model timeout 10s.

### 11.3 Rate limiting

- Per identity (`X-Forwarded-Email`, falling back to remote identity when absent):
  **20 runs/hour**, configurable. Exceeded → `429` + `Retry-After`, no model call.
- Storage: a `COUNT(*)` against `recommendation_runs` in the last hour is sufficient at
  this scale — no Redis, no new service.
- This is the only defence against a stuck client or a shared demo link draining budget.

### 11.4 Reliability

- The recommendation path must never take down the app. Every failure mode in §7.7
  returns a usable page.
- Boot must not depend on the LLM. `/health` stays a static `200` with no upstream
  checks.

---

## 12. Out of scope (explicit)

- Watchlists, favourites, ratings, reviews — deferred to a future PRD.
- "More like this" / similarity drill-down.
- TMDB-wide search for films not in the SG slate (would create dead-end results).
- Personalisation, recommendation history, or taste profiles of any kind.
- Streaming token-by-token output to the browser (the response is short; a skeleton is
  better).
- Cinema showtimes or ticketing links.
- A public-facing privacy policy or analytics. If this ships publicly, §13 items 1–2
  must be resolved first.

---

## 13. Open questions

1. **Egress to `api.anthropic.com`** — blocking. Must be confirmed before M1 (§10).
2. **Mood text retention** — `recommendation_runs.mood` stores user-typed text alongside
   their email. Fine for an internal demo; not fine for public launch. Decide: keep a
   30-day retention window, or store only a hash? Recommend 30-day retention, added now
   so it never becomes a migration under pressure.
3. **Empty-week UX** — when the SG slate is thin (< 8 films), should recommendations
   reach into "coming soon" or recently-released TMDB titles? Recommend no for v1, but
   the empty state must be good enough to not feel broken.
4. **Read-back tone** — house style is dry and specific. Confirm the model is instructed
   accordingly (no "Great choice!", no exclamation marks).
5. **Model choice** — Haiku default vs Opus. Resolved empirically at M3 (§11.1), not by
   opinion here.

---

## 14. Milestones

| # | Deliverable | Exit criteria |
|---|---|---|
| **M0** | Egress spike | A one-off `httpx` call to the Anthropic API from the deployed pod succeeds. If not, the design is re-scoped before any code. |
| **M1** | Backend engine | `POST /api/recommend` returns validated picks; `recommendation_runs` populated; kill switch (`empty key` → browse-only) works; existing tests still pass. |
| **M2** | Browse & search | `q` / `genre` / `sort` params live; frontend grid + search wired; ratings UI removed. |
| **M3** | Model evaluation | ~20 hand-written prompts run against Haiku and Opus; picks reviewed by a film-literate human; `RECOMMEND_MODEL` decided and recorded. |
| **M4** | Frontend | Home with mood box, skeleton/status states, results with reasons, detail-page pull-quote, all degraded states designed and reachable. |
| **M5** | Deploy & observe | Live on the Dev environment; one week of `recommendation_runs` reviewed for cost, latency and empty-rate. |

---

## 15. Success criteria

- A new visitor with no history gets 3–5 explained picks from one prompt, in under 15s
  end to end, on first try.
- On the M3 prompt set, ≥ 80% of picks are judged "reasonable" by a human reviewer and
  ≥ 60% "good" — with the chosen model recorded.
- Zero hallucinated titles ever reach the UI (validation guarantees this; verify with a
  test that feeds fake ids through step 5).
- p95 recommendation latency < 6s; p95 page load unaffected (< 1s).
- Cost per 200 runs/day < $0.50 with Haiku.
- The app remains fully usable with `ANTHROPIC_API_KEY` unset.

---

## 16. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Egress blocked to Anthropic | Medium | M0 spike before any implementation; fall back to a platform LLM proxy if one exists |
| Haiku picks feel bland | Medium | `RECOMMEND_MODEL` is an env var; M3 measures before committing |
| Thin slate → weak recommendations | Medium | Empty state is a designed state (§7.7); read-back sets expectations |
| Cost surprises from a leaked demo link | Low | Per-identity rate limit; per-run logging |
| Prompt-injection via mood text | Low (no tools) | No tools, no side effects, output validated against the candidate set; system prompt states the mood text is data |
| Ratings code rots while dormant | Low | Kept, untouched, with a comment pointing at this PRD |