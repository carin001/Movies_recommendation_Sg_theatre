# PRD — Cine Chat

**A chat box on the Cine web app for asking about films by title, year, month, type, and the app itself**

| Field | Value |
|---|---|
| Version | 1.0 |
| Date | 18 Nov 2026 |
| Status | Ready to build — D1, D2 and D3 decided (§13.1, §9.1, §13.4) |
| Applies to | The deployed `cine` app (TMDB Singapore slate) |
| Platform | Substrait — no contract changes |
| New dependencies | **None** |
| New tables | **None required** |

---

## 1. Summary

Add a chat box to the Cine app. A visitor types what they're looking for — a film name, a
year, a month, a genre ("type") — and the app answers from the cached Singapore slate:
matching films, or a recommendation, or a clear "not showing" with alternatives.

**The product rule that shapes everything:** the app can only talk about films *currently
showing in Singapore*. There are 20 of them. Most titles a visitor types will not be on
the shelf — *Parasite*, *Dune*, *Titanic* will all miss. The design must make that
honest and useful rather than broken.

---

## 2. What the app actually has

Verified against the live slate (`GET /api/movies`, 18 Nov 2026):

| Field | Available | Use for chat |
|---|---|---|
| `title` | ✅ | **Film name** queries |
| `release_date` | ✅ full ISO date | **Year** and **month** queries |
| `genres` | ✅ | **Type** queries |
| `runtime`, `certification`, `cast`, `directors`, `keywords` | ✅ | Filters and follow-ups |
| `overview`, `tagline`, `trailer_url`, `reviews` | ✅ | Detail answers |

### 2.1 Two constraints found by testing

**a) Film language / format is absent — but "version" is answerable.** There is no
`original_language`, `spoken_languages`, `format` or `subtitle` data on any film. However
**"version" was scoped (D2, §9.1) to the app itself and its genre vocabulary**, both of
which are fully answerable. Only film-language and format questions ("Tamil", "IMAX")
remain out of scope, and the chat says so plainly.

**b) Every film is from 2026.** The live slate runs 2026-10-08 → 2026-11-12. So:

| Query | Result |
|---|---|
| "2026 movies" | Returns all 20 — a weak answer |
| "2025 movies" | **Zero matches** — must be handled as an honest empty |
| "October movies" | 7 films — genuinely useful |
| "November movies" | 13 films — genuinely useful |

Month is a *much* better filter than year on this catalogue. The chat should say so.

---

## 3. Goals & non-goals

### 3.1 Goals
| # | Goal |
|---|---|
| G1 | Answer a film-name query with the matching film, or a clear "not showing" plus alternatives |
| G2 | Filter the slate by year and month |
| G3 | Filter by type (genre), alone or combined with year/month |
| G4 | When a query matches nothing, **always suggest alternatives** — never a dead end |
| G5 | Work with no LLM, no new dependency, and no cost per query |
| G6 | Be honest about limits ("only 20 films are showing") rather than pretending |
| G7 | Answer "version" / "types" questions about the app and its genre vocabulary |

### 3.2 Non-goals (v1)
Free-form conversation, multi-turn memory, **film-language / dub / format** answers (§9.2),
films not currently showing, booking links, LLM-generated prose, voice input.

---

## 4. Why no LLM

The earlier CineMatch PRD proposed an LLM recommender. It is deliberately **not** used here:

| Reason | Evidence |
|---|---|
| Latency | 1–4 s vs **<50 ms** for in-process parsing |
| Cost | Per-query vs **zero** |
| Non-determinism | Same query, different answer — untestable |
| Structured output unavailable | The gateway in this environment ignores `output_config.format` and returned `output_tokens: 900` with **zero text** (measured) |
| The task is parsing, not reasoning | Title/year/month/type extraction over 20 rows is a parser, not a prompt |

A parser is testable, auditable, localisable and free. That is the right tool.

---

## 5. The chat contract

### 5.1 Input → intent

Every message is parsed into a query object:

```
{ title?, year?, month?, genre?, raw }
```

Parsing is layered, cheapest first:

| Layer | Example input | Extraction |
|---|---|---|
| 1. Title | `Godzilla`, `cat in the hat` | `title="godzilla"` |
| 2. Year | `2026`, `films from 2025` | `year=2026` |
| 3. Month | `October`, `this month`, `nov` | `month=10` |
| 4. Genre ("type") | `horror`, `something funny`, `animation` | `genre="Horror"` |
| 5. App/version | `version`, `types`, `genres`, `what can I ask` | `intent="about"` (§9.2) |
| 6. Combinations | `horror in October`, `2026 comedy` | any two or more |

Precedence: a **known genre** always wins over an "about" word ("horror" is a filter, not
an about-request). "version" is only an "about" intent when no genre, title, year or month
also parsed.

Genre words map to the slate's TMDB genres, with synonyms:

**The 12 genres that exist** (fetched from the live app, 18 Nov 2026 — this is the
complete vocabulary; do not invent genres not in this list):

| Genre | Films | User may also say |
|---|---|---|
| Action | 8 | fight, explosive, guns |
| Thriller | 8 | tense, suspense, edge of seat |
| Horror | 6 | scary, fright, spooky |
| Fantasy | 5 | magic, mythical |
| Drama | 5 | serious, emotional |
| Comedy | 4 | funny, laugh, humour |
| Adventure | 3 | quest, journey |
| Crime | 3 | heist, gangster, detective, cops |
| Science Fiction | 2 | sci-fi, scifi, space, futuristic |
| Animation | 2 | cartoon, animated |
| Family | 1 | kids, children, all ages |
| Romance | 1 | love, romantic, date |

Counts drift as the slate turns over; **the vocabulary is stable, the counts are not**.
The parser matches on the genre name and the synonyms, and reports live counts.

### 5.2 Title resolution — three tiers

Tested against the real catalogue. Ordinary `difflib` fails on typos; **windowed**
matching fixes it.

| Tier | Method | Example | Result |
|---|---|---|---|
| 1 | Normalised substring | `godzilla` | ✅ Godzilla Minus Zero |
| 2 | Token overlap ≥ 0.5 | `the cat in hat` | ✅ The Cat in the Hat |
| 3 | Windowed `SequenceMatcher` ≥ 0.72 | `godzila` (0.82) | ✅ Godzilla Minus Zero |

Windowed ratio is measured over the best matching slice of the title, not the whole
string: `godzila` scores **0.82** windowed vs **0.54** whole-string, which is the
difference between a hit and a miss.

Below tier 3 → **no match**, which is a first-class answer (§5.4).

### 5.3 Response types

| Case | Response |
|---|---|
| **Exact film** | Poster, title, year, runtime, SG rating, one-line synopsis, genres. "Currently showing in Singapore." |
| **Filter results** (year/month/type) | List of matches, capped at 5, with a count: *"7 films from October"* |
| **No match** | Honest explanation + **alternatives** (§5.4) |
| **Version request** | *"I don't have language or format details for films."* + nearest real answer (§9) |
| **Empty input / gibberish** | *"Tell me a film name, a year, a month, or a genre."* |

### 5.4 When the request doesn't match — the alternatives rule

**This is the most important behaviour in the document.** Most queries will miss, so the
miss path is the common path, not an edge case.

Ranked fallback, always producing something:

1. **Year known but empty** → "No 2025 films in the slate — everything showing is from
   2026. Here's what's new this month:" + 3 current films.
2. **Title not showing** → "**Parasite** isn't in the slate. Currently showing that's
   closest:" + up to 3 films sharing a genre with the query if the genre is inferable,
   else 3 most recently released.
3. **Genre with no results** → "Nothing matching that. What's on:" + genre histogram of
   the actual slate (*"Horror (5), Action (8), Comedy (4)…"*).
4. **Unparseable** → the three most recent releases.

Every miss response ends with a way forward — a suggestion chip the user can tap
(§6.3). The chat never terminates a conversation with nothing.

### 5.5 Answer wording

- Always state scope: *"in Singapore cinemas"*, because that's the limit.
- Never claim availability or showtimes — we have neither.
- Never invent a film. Every title in a response must exist in the cached slate; a test
  asserts this (§8.3).
- Keep answers under ~3 short paragraphs.

---

## 6. UI

### 6.1 Placement

- A dedicated **`/chat`** view, reached from a **home card** at the top of the "For you"
  tab (§13.4). This is the only app-wide entry point.
- Chat **sits alongside** browse, the ratings recommender and the quiz; none is removed
  (§13.1).
- Those views are otherwise **unchanged**, and no state is shared between chat and them.

### 6.2 Message display

- User messages right-aligned, app replies left-aligned.
- Film cards inside replies are the **same component as the browse grid** — no new card
  design, so posters, ratings and certification stay consistent.
- Replies render instantly (no spinner); see §8 performance.

### 6.3 Suggestion chips

Below the input, always visible, and **refreshed after every reply**:

```
[ Films from October ]  [ Horror ]  [ What's new? ]  [ 2026 ]
```

On a miss, the chips become the suggested alternatives, so recovery is one tap.

### 6.4 Accessibility
- Input labelled; chips are buttons with visible focus.
- Replies announced via `aria-live="polite"`.
- ≥44 px touch targets; works at 200% zoom.

---

## 7. API

```
POST /api/chat
  { "message": "horror in October" }
  → 200 {
      "reply": "7 films from October. 2 are horror:",
      "intent": { "month": 10, "genre": "Horror" },
      "results": [ { ...MovieOut } ],
      "suggestions": ["Films from November", "Thriller", "What's new?"],
      "matched": true
    }
```

- `results` reuses the existing `MovieOut` schema — no new response model.
- `matched: false` signals the miss path so the frontend can style it.
- 422 only if `message` is empty after trimming.
- **No 503, no rate limit, no external call.** The endpoint is a pure function of the
  cached slate.

`GET /api/chat/suggestions` returns starter chips for first load.

---

## 8. Non-functional

### 8.1 Performance
Parse + filter over 20 rows is in-process and trivially fast. Budget: **<50 ms** p95.
Measured baseline for comparison: the existing `/api/movies` round trip is ~150 ms.

### 8.2 Resilience
Works with `DATABASE_URL` unset (demo catalogue), with OMDb absent, and with TMDB down —
it reads the cache, never the network.

### 8.3 Acceptance tests

1. Every returned title exists in the cached slate — no invention.
2. `POST /api/chat` with `{"message":""}` → 422.
3. `"2025"` → `matched:false`, non-empty `results`, non-empty `suggestions`.
4. `"godzila"` → resolves to *Godzilla Minus Zero* (windowed match).
5. `"horror"` → all results have Horror in `genres`.
6. `"october"` → all results have `release_date` in October.
7. `"version"` → app description + the 12 genre counts (§9.2), `matched:true`.
8. `"IMAX"` / `"Tamil"` → unsupported-film-attribute reply with genre chips, not a crash.
9. `"Crime"` → only films whose `genres` contain Crime (3 films today).
10. `"types"` → returns the genre vocabulary, and the counts match `/api/movies`.
11. 30 manually reviewed queries produce a sensible reply — zero dead ends.

### 8.4 Localisation
Reply templates live in one module as format strings. English only in v1; the structure
allows zh/ms/ta later without rework. *(The app itself is English-only today.)*

---

## 9. "Version" — scope settled (D2)

### 9.1 Decision

| # | Question | Decision |
|---|---|---|
| D2 | What does "movie version" mean in this app? | **The web app itself** (`https://cine.dev.sctp-dsai-1.apps.pluto.substrait.build`) plus its **genre ("type") vocabulary**. It is **not** a film's language, dub/subtitle, or format. |

"Version" in the original request meant *which build/site of the app you are talking to*,
together with the set of film types available there — not print versions of films. That
reading is consistent with everything the app can actually answer.

### 9.2 What the chat therefore does with "version"

| User types | Reply |
|---|---|
| `version` | *"Cine — what's showing in Singapore this week. Updated daily from TMDB."* plus the genre counts |
| `types` / `genres` / `what types` | The 12 genres with live film counts (§5.1) |
| `Action`, `Thriller`, `Horror`, `Crime`, `Comedy`, `Drama`, … | A genre filter — the normal path |
| `Tamil` / `IMAX` / `dubbed` / `3D` | **Not supported.** Nearest real answer: *"I don't have language or format details — here's what's showing by type."* + genre chips |

So "version" is a **first-class, answerable intent** — it describes the app and its
catalogue vocabulary. Film-language and format questions remain out of scope and are
answered honestly rather than silently.

### 9.3 Consequence for the build

- **No migration. No new field. No change to `catalog.py`.**
- The app version is a constant; the canonical URL is `APP_URL` (injected by the platform)
  with a hard-coded fallback. Never derive it from a hard-coded hostname in code.
- Genre vocabulary is read from the cached slate at request time, so it self-corrects as
  the slate turns over.

This removes the last open build question: **C1–C3 need no schema change at all.**

---

## 10. What this is not

- Not a general-purpose chatbot. It answers questions about the 20 films showing.
- Not a replacement for the browse grid, the ratings-based recommender or the 2-tap quiz.
  All three remain; chat is a **third door** (§13.1).
- Not a film database. "Tell me about Dune" gets *"not showing — here's what is."*
- Not connected to any booking system.

---

## 11. Milestones

| Phase | Scope | Estimate |
|---|---|---|
| **C1** | Parser + matcher + `POST /api/chat` + tests (§8.3) | 1 day |
| **C2** | Chat UI, chips, cards, aria-live | 1 day |
| **C3** | Miss-path copy review; 30-query manual pass | 0.5 day |
| **C4** *(optional)* | Language data (§9 option B): migration + fetch + filter | 0.5 day |
| **C5** | Deploy + verify on live slate | 0.5 day |

**3–3.5 days**, no new dependency, no migration required for v1.

---

## 12. Risks

| # | Risk | L | I | Mitigation |
|---|---|---|---|---|
| K1 | Most title queries miss → feels broken | **High** | High | §5.4 alternatives everywhere; chips on every miss; explicit "only 20 films showing" framing |
| K2 | Users expect films not in cinemas | High | Medium | State scope in every reply; never imply a catalogue beyond the slate |
| K3 | Version requests unanswerable | High | Medium | §9 decision; explicit limitation message rather than silence |
| K4 | Parser mis-reads ambiguous input (`"2026"` as year vs title) | Medium | Low | Titles win over years when both parse; document the precedence |
| K5 | Users read it as a general chatbot | Medium | Medium | Fixed suggestion chips steer to answerable questions |
| K6 | Over-matching a typo to the wrong film | Low | Medium | Tier-3 cutoff at 0.72; below that, treat as a miss and show alternatives |

---

## 13. Decisions

### 13.1 Decided

| # | Question | Decision |
|---|---|---|
| D1 | **Chat's relationship to the other entry points** | **Sits alongside both.** Chat, the ratings-based recommender and the 2-tap quiz all remain. Chat is a third door, not a replacement — see §13.2. |
| D2 | **What "version" means** | **The web app and its genre vocabulary** — not film language/format. Fully answerable; no schema change — see §9.1. |
| D3 | **Chat entry placement** | **A card in the home content flow**, above the first film. Not a header icon, not a footer bar — see §13.4. |

### 13.2 Consequences of D1 (chat sits alongside both)

Three ways in, each with a different strength. They must stay visibly distinct so a
visitor is never unsure which one they are in:

| Entry point | Best for | Interaction |
|---|---|---|
| **Browse** | "Show me everything" | Grid + filters |
| **Quiz** | "I don't know what I want" | 2 taps → 3 picks |
| **Chat** | "I know what I'm looking for" | Type a title, year, month or genre |

Rules that follow:

- **Chat is additive.** No existing route, component or endpoint is removed. `POST /api/chat`
  is a new endpoint; `/api/recommendations`, `/api/ratings` and `/api/movies` are untouched.
- **Chat lives at `/chat`**, and is reachable from a single entry affordance on the home
  and results views. It does **not** replace the pinned browse controls.
- **No shared state between the three.** A quiz answer does not seed the chat box; a chat
  result does not alter the ratings profile. Keeping them independent is what makes each
  one testable and keeps chat's "you asked, I answered" contract honest.
- **Copy must disambiguate.** The chat entry says *"Know what you're after? Ask."* — so
  nobody types a mood into a box that expects a title.
- **Version scope is unchanged** — chat remains the only surface that answers
  title/year/month/type questions; the quiz keeps its mood/audience taps.

Because nothing is replaced, this PRD stays additive to the deployed app: no migration is
required for v1, and the acceptance criteria in §8.3 concern only new behaviour.

### 13.3 Why a home card (D3 rationale)

Rejected alternatives, and why:

| Option | Verdict |
|---|---|
| **Header icon** | Rejected for v1. A speech bubble in a cinema app is genuinely ambiguous — it reads as support or feedback, not "ask about a film". It also competes with the existing *Refresh slate* button for header width on a 390 px phone. Costs a tap to discover what it does. |
| **Footer bar** | Rejected. A permanent pinned input costs ~60–70 px on **every** view and covers the bottom of the mobile scroll — and it implies chat is the primary input, contradicting D1 (chat is a third door, not the front door). |
| **Home card** ✅ | **Chosen.** Self-explanatory, teaches the capability once, shows example queries so the box is never blank and intimidating, and costs content space on **one** screen rather than all of them. |

The footer bar remains the right pattern **on `/chat` itself**, where the visitor has
already committed to chatting — that is a separate decision from the app-wide entry point.

### 13.4 Entry point specification (D3)

| Detail | Value |
|---|---|
| Placement | Top of the **"For you"** tab, in the content flow, above the first film card |
| Rendering | Full-width card, same `rounded-2xl` / `ring-1 ring-slate-200` treatment as the film cards — it must look like part of the app, not a banner ad |
| Copy | **"Know what you're after? Ask."** — then a one-line subtitle: *"Search by film name, year, month or type."* |
| Example chips | 3 tappable chips, tapping one sends that query immediately: `Horror`, `Films from October`, `What's new?` |
| Tap target | Whole card is tappable → navigates to `/chat` |
| Persistence | **Always shown.** No collapse-after-use behaviour in v1 — one less state to build and test |
| Position when "Now showing" is the active tab | Card is **not** shown; it belongs to "For you" only |
| Accessibility | Card is a `button`/link with visible focus; example chips are separate buttons with `aria-label`; ≥44 px targets |

**Copy note:** the wording deliberately says *"Know what you're after"* rather than
*"Ask me anything"* — it steers to the answerable question shape (title / year / month /
type) and away from open-ended chat, which §10 rules out.

### 13.5 Still open

1. **Month names in Malay/Chinese** when localisation arrives — confirm expected inputs.