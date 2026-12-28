# ReelBrain: Build Plan and Tasks

Version 1.0 · Ordered, dependency-aware task list with acceptance criteria.
Companion docs: PRD.md, DESIGN.md, ARCHITECTURE.md, TESTING.md

Estimates are rough focused hours for one developer. Check boxes as you complete tasks. A task is done only when its acceptance criteria pass and its tests (see TESTING.md) are written and green.

---

## How to use this with an AI coding assistant

1. Put all five docs in the repo root so the assistant can read them.
2. Work one task at a time, in order. Give the assistant the task ID, the relevant doc sections, and the acceptance criteria.
3. For each task: implement, write the tests named in TESTING.md, run them, then tick the box.
4. Do not start a phase until the previous milestone's exit criteria are met.
5. Keep the module boundaries from ARCHITECTURE.md section 3. External services (yt-dlp, Whisper, OCR, LLM providers, Telegram) sit behind small interfaces so tests can replace them.
6. When a doc and the code disagree, fix the code or update the doc in the same change; do not let them drift.

## Conventions

- Python 3.11+, type hints everywhere, `ruff` for lint and format.
- Async only in the bot layer and the LLM client; the worker pipeline may be synchronous.
- All timestamps stored as UTC ISO strings; convert to the configured timezone only at the edges.
- No secrets in code or logs.
- Every new config key gets a default, validation, and a line in `config.yaml`.

---

## Milestones at a glance

| Milestone | Outcome | Phases | Est. hours |
|---|---|---|---|
| M0 | Project runs, tools verified | 0 | 3 |
| M1 | Share a link, get a summary back | 1 to 4 | 14 |
| M2 | Search finds reels by meaning | 5 | 6 |
| M3 | Deadlines remind you, weekly digest | 6 | 7 |
| M4 | Backlog imported, OCR on | 7 | 5 |
| M5 | Daily-driver reliable | 8 | 8 |
| Total MVP to v1 | | | about 43 |

Phase 9, Phase 10, and Phase 11 are post-v1 optional add-ons: provider expansion (OpenRouter request overrides and NVIDIA), the isolated LightRAG graph companion, alternative download backends (instaloader fallback and gallery-dl), and Facebook Reels (public single Reels plus the optional Selenium profile/page collector). They are tracked separately below and not counted in the MVP hours.

---

## Phase 0: Setup (M0)

- [x] **T0.1 Repo and tooling** (1h)
  Create the layout from ARCHITECTURE.md section 3, `pyproject.toml` with pinned dependencies, `ruff` and `pytest` config, `.gitignore`, `.env.example`.
  *Accept:* `pip install -e .` works; `pytest` runs (zero tests is fine); `ruff check` passes.

- [x] **T0.2 Verify system dependencies** (1h)
  Verify `ffmpeg`, `yt-dlp`, SQLite with FTS5, a writable data directory, Telegram authentication, and at least one configured LLM provider. Also probe optional `sqlite-vec`, Ollama, RapidOCR, and placeholder config values. Write `scripts/doctor.py` with REQUIRED failures versus OPTIONAL WARN lines, and print memory use for each process.
  *Accept:* `python scripts/doctor.py` exits nonzero only for a REQUIRED failure; `sqlite-vec` failure reports that the NumPy fallback will be used; Ollama and RapidOCR are warnings when unavailable; placeholders are warnings.

- [x] **T0.3 Telegram bot and secrets** (0.5h)
  The owner creates the BotFather bot, obtains the Telegram and optional provider credentials, and fills `.env` locally. The application supplies only `.env.example` and `doctor.py`; never request secrets in chat. Do not install or require Ollama in Phase 0.
  *Accept:* after the owner fills `.env`, `doctor.py` validates the Telegram token with `getMe` and confirms at least one configured LLM provider without printing secrets.

- [x] **T0.4 Config and logging** (0.5h)
  `config.py` loads `.env` and `config.yaml` into validated pydantic models; `logging_setup.py` writes a rotating file log and console log with secret redaction.
  *Accept:* invalid config fails at startup with a readable error; tokens never appear in logs.

**M0 exit:** `doctor.py` is green and config loads.

---

## Phase 1: Storage

- [x] **T1.1 Schema and migrations** (1.5h) *(needs T0.4)*
  `schema.sql` per ARCHITECTURE.md section 5 (tables, indexes, FTS5, triggers, vector table), `migrate.py` using `PRAGMA user_version`.
  *Accept:* a fresh database is created at version 1; running migrations twice is a no-op; FTS triggers keep `reels_fts` in sync on insert, update, delete.

- [x] **T1.2 Connection helper** (0.5h)
  `connect()` applies the PRAGMAs, sets `row_factory`, loads `sqlite-vec` when available.
  *Accept:* WAL mode is on; two processes can read and write concurrently without errors in a stress test.

- [x] **T1.3 Repositories** (2h)
  `reels.py`, `jobs.py`, `reminders.py`, `kv.py` with the operations listed below.
  - reels: insert, get by id or shortcode, update fields, set status, set category (with override flag), list recent, list by category, list unseen, delete.
  - jobs: enqueue, atomic claim (the `RETURNING` query), mark done, reschedule with backoff, mark failed, recover stale.
  - reminders: create, due, mark sent, cancel for reel, snooze.
  - kv: set with TTL, get, purge expired.
  *Accept:* each function has a unit test; claim is atomic under concurrent callers; claim order respects priority then id.

- [x] **T1.4 Vector storage with fallback** (1.5h) *(needs T1.2)*
  `search/vector.py` exposes `upsert(reel_id, vec)`, `knn(vec, k)`. Implement the `sqlite-vec` backend and the NumPy-BLOB backend; choose at startup.
  *Accept:* both backends return the same top results on a fixed test set.

**Exit check:** repository tests green.

---

## Phase 2: Capture bot

- [x] **T2.1 URL parsing and normalization** (1.5h)
  `urls.py` per ARCHITECTURE.md 10.4: extract many Instagram and Facebook URLs from text, normalize to canonical form, compute shortcode (`fb_<video_id>` for Facebook), resolve share links with redirects.
  *Accept:* all cases in TESTING.md section 4.1 pass, including tracking parameters, `/reels/`, `/p/`, mixed text, unresolved share links, Facebook URL variants, spoofed hosts, and namespaced Facebook shortcodes.

- [x] **T2.2 Bot skeleton and auth** (1.5h) *(needs T1.3)*
  `bot/app.py` builds the application; `auth.py` allowlist filter; `/start` and `/help`.
  *Accept:* messages from a non-allowed user get no reply and cause no DB writes.

- [x] **T2.3 Capture handler** (1.5h) *(needs T2.1, T2.2)*
  Extract URLs, insert reel and job in one transaction, ack after commit, duplicate reply, multi-URL reply.
  *Accept:* sending the same reel twice yields one row and one job; acknowledgement arrives in under 2 s; unsupported non-Instagram/Facebook URLs get the unsupported message.

- [x] **T2.4 Renderer** (2h)
  `render.py` implements the templates in DESIGN.md section 4 with HTML escaping, truncation, relative date phrases, and pagination helpers.
  *Accept:* snapshot tests for each template; output never exceeds 4096 characters; hostile strings (`<script>`, `&`, very long text) are escaped or truncated.

- [x] **T2.5 Callbacks** (1.5h) *(needs T2.4)*
  `callbacks.py` for `cat`, `set`, `st`, `del`, `delc`, `rty`, `open`; unknown callbacks give a toast.
  *Accept:* category change sets `category_overridden`; status changes cancel reminders for `done` and `archived`; stale callbacks do not crash.

---

## Phase 3: Worker pipeline

- [x] **T3.1 Extractor: metadata** (1.5h) *(needs T0.2)*
  `extract.py` function `fetch_metadata(url)` wrapping `yt-dlp --dump-json`, returning caption, author, upload date, duration, with timeouts and typed errors.
  *Accept:* works on a real public reel; run live test L-1 immediately when T3.1 exists. If it fails, stop and report the failure rather than silently adding a workaround. Failure modes raise `ExtractError` with a reason (private, not found, timeout, blocked).

- [x] **T3.2 Extractor: media** (1.5h)
  Download low-res video, produce 16 kHz mono WAV and keyframes, in a per-job temp directory removed in `finally`.
  *Accept:* temp directory is gone after success and after a forced failure; image-only post skips media gracefully.

- [x] **T3.3 Transcription** (1.5h)
  `transcribe.py` with Groq as the default backend and lazy local faster-whisper `base` int8 fallback, language detection, and VAD. Load the local model only when fallback is used.
  *Accept:* a short English fixture transcribes correctly; silent audio returns an empty string without error; model name is configurable.

- [x] **T3.4 OCR on keyframes** (1.5h)
  `ocr.py`: dedupe frames by perceptual hash, cap frame count, run RapidOCR, filter by confidence, dedupe lines. Failure is non-fatal.
  *Accept:* a fixture frame with known text returns that text; OCR exception yields an empty string and a log line.

- [x] **T3.5 Worker loop and retries** (2h) *(needs T1.3)*
  `worker/main.py` and `pipeline.py` per ARCHITECTURE.md 6.8: claim, run steps with incremental persistence, backoff with jitter, stale recovery, one-time failure notification, import throttle.
  *Accept:* killing the worker mid-job leaves the job recoverable; a failing step leaves earlier data saved; a live job overtakes queued import jobs.

- [x] **T3.6 Notifier** (1h)
  `notify.py` sends messages with `reply_markup` through the Bot API with retries; falls back to plain text on parse errors.
  *Accept:* a mocked 400 parse error triggers the plain-text resend; rate-limit responses are respected.

---

## Phase 4: LLM layer

- [x] **T4.1 Schema, prompt builder, post-processing** (2h) *(needs T0.4)*
  `llm/schema.py`, `prompt.py` (category definitions generated from config, truncation rule from DESIGN.md 9.3), `postprocess.py` (rules in DESIGN.md 9.5).
  *Accept:* every post-processing rule has a test; prompt for a maximum-size input stays under about 3,000 tokens.

- [x] **T4.2 Provider client** (2h)
  `providers.py`: OpenAI-compatible wrapper, error classification table from ARCHITECTURE.md 7.1, JSON mode handling, `Retry-After` parsing.
  *Accept:* mocked responses for 200, 429 (with and without `Retry-After`), 401, 402, 5xx, timeout, and 400-on-response-format each map to the right error class.

- [x] **T4.3 Router** (3h) *(needs T4.1, T4.2)*
  `router.py` per ARCHITECTURE.md 7.2: ordered chain, cooldowns persisted in `provider_state`, sliding-window rpm and tpm, daily rpd and tpd counters, one repair attempt, fall-through, `AllProvidersFailed`.
  *Accept:* tests cover first-provider success, fall-through on 429, fall-through on invalid JSON, skip on missing key, skip during cooldown, soft-limit skip, local-only mode, and all-fail.

- [x] **T4.4 Wire enrichment into the pipeline** (1.5h) *(needs T3.5, T4.3)*
  Step 5 and 6 of the pipeline: enrich, write fields, respect category override, embed, index, send the card.
  *Accept:* end-to-end with mocks: a URL sent to the bot produces a card with title, summary, category, tags.

- [x] **T4.5 Embeddings** (1h)
  `search/embed.py` using fastembed, model loaded once, batch support.
  *Accept:* returns 384-dimension vectors; the embedding text format follows ARCHITECTURE.md 5.3.

- [x] **T4.6 Real-provider smoke test** (1h)
  Script that runs one fixture through each configured provider and prints validity and latency.
  *Accept:* at least two providers return valid output; Ollama works as a last resort.

**M1 exit:** With the bot and worker running, sharing a real public reel returns a correct card within a few minutes, using at least one free provider, and no media files are left on disk.

---

## Phase 5: Search (M2)

- [x] **T5.1 FTS query builder** (1h)
  `search/fts.py`: tokenization, sanitization, prefix wildcards, BM25 query with column weights.
  *Accept:* queries containing quotes, parentheses, `OR`, `NEAR`, and Unicode never raise errors; exact-title match ranks first.

- [x] **T5.2 Hybrid ranking and filters** (2h) *(needs T4.5, T1.4, T5.1)*
  `search/hybrid.py`: parse `cat:`, `status:`, `since:`; run both searches; RRF fusion; archived exclusion.
  *Accept:* paraphrase test passes (a query sharing no words with a reel's text still finds it); filters work alone and combined.

- [x] **T5.3 Search handlers and pagination** (1.5h) *(needs T2.4)*
  Plain-text search, `/find`, result list with numbered open buttons, "More" using stored sessions, opening marks `seen`.
  *Accept:* results render per DESIGN.md 4.5; expired sessions give a friendly message.

- [x] **T5.4 List commands** (1h)
  `/recent`, `/cat`, `/unseen`, `/due` (due arrives in Phase 6 but the command shell can start here).
  *Accept:* paginated, newest first (oldest first for `/unseen`).

- [x] **T5.5 Search quality evaluation** (0.5h of setup; ongoing)
  Build the search eval set described in TESTING.md section 7 and the `scripts/run_eval.py` search mode.
  *Accept:* Recall@5 of at least 0.8 on the set; hybrid beats keyword-only and vector-only.

**M2 exit:** `/find` and plain-text queries find the right reel in the top 5 for most vague descriptions.

---

## Phase 6: Time-awareness (M3)

- [x] **T6.1 Reminder creation rules** (1.5h) *(needs T1.3, T4.4)*
  `scheduling/reminders.py`: create offsets at the configured hour, skip past slots and low-confidence, replace on deadline change, cancel on `done` and `archived`, soft reminders, snooze.
  *Accept:* all cases in TESTING.md section 4.6 pass using a frozen clock.

- [x] **T6.2 Dispatcher** (1.5h)
  APScheduler job polling due reminders; sends the template in DESIGN.md 4.7 with buttons; marks sent; "(late)" prefix; catch-up on startup.
  *Accept:* a reminder 2 hours overdue is sent once with "(late)"; no duplicates after restart.

- [x] **T6.3 Reminder buttons** (1h)
  Done, Snooze, Open handlers.
  *Accept:* Snooze moves the reminder to the next 09:00 local; Done cancels all remaining reminders for the reel.

- [x] **T6.4 Timing question flow** (1.5h)
  Ask once for time-sensitive reels with no date or a low-confidence date; handle the button answers and the typed "different date".
  *Accept:* each answer produces the right reminder state; the question is never asked twice (`timing_asked`).

- [x] **T6.5 `/due`** (0.5h)
  *Accept:* lists deadlines within 14 days, soonest first, excluding `done` and `archived`.

- [x] **T6.6 Weekly digest** (2h)
  `scheduling/digest.py` and the `/digest` command; sections per DESIGN.md 4.9; splitting at 4096; duplicate protection via `kv`.
  *Accept:* empty sections omitted; nothing is sent when all sections are empty; restart near the schedule does not double-send.

**M3 exit:** A reel with a stated date produces reminders at the right times; the digest groups reels correctly.

---

## Phase 7: Import and OCR enablement (M4)

- [x] **T7.1 Importer core** (2h)
  `importer.py` per ARCHITECTURE.md section 11: walk files or zip, prefer saved-posts files, regex-extract, normalize, dedupe, enqueue at priority 0.
  *Accept:* all cases in TESTING.md section 4.9 pass, including a synthetic export with likes and comments files that must be ignored.

- [x] **T7.2 Import entry points and progress** (1.5h)
  CLI command; document-upload handler for small files; progress in `/status`; periodic edited progress message.
  *Accept:* a 200-URL import completes without blocking live shares; restart mid-import resumes.

- [x] **T7.3 Enable and tune OCR** (1h)
  Turn on OCR by default; tune frame count and confidence on real reels with on-screen text.
  *Accept:* on-screen-text-only reels produce useful summaries.
  *Verified 2026-12-25:* live OCR smoke on a public overlay-heavy reel and an OCR-only run (empty caption and transcript) both produced grounded summaries with Groq. Settings: 8 frames, 0.6 confidence, 2 s interval. Evidence in `docs/PROJECT_REPORT.md`.

- [ ] **T7.4 Throttle tuning for free tiers** (0.5h)
  Run a real backlog import and adjust `limits` and `import_min_interval_s` so providers rarely return 429.
  *Accept:* fewer than 10% of LLM calls hit a rate limit during import.
  *Status 2026-12-25:* Remaining; needs the owner's real Instagram backlog to measure live rate-limit rates. The simulated throttle test and `scripts/provider_report.py` are in place.

**M4 exit:** The backlog is searchable.

---

## Phase 8: Reliability and polish (M5)

- [x] **T8.1 Launcher** (1.5h)
  `python -m reelbrain run` starts bot and worker, restarts on crash with backoff, handles Ctrl+C cleanly.
  *Accept:* killing either child process results in a restart within seconds.

- [x] **T8.2 Admin commands** (1.5h)
  `/status` (queue, last success, provider health), `/retry`, `/delete` with confirmation, `/export`, `/stats`.
  *Accept:* outputs match DESIGN.md 4.10; `/export` refuses files over 50 MB with a clear message.

- [x] **T8.3 Backups and integrity** (1h)
  Nightly `VACUUM INTO`, retention of 7, `PRAGMA quick_check` at startup.
  *Accept:* old backups pruned; a corrupted test database blocks startup with a restore hint.

- [x] **T8.4 Failure notifications** (0.5h)
  One message when a reel permanently fails.
  *Accept:* sent exactly once per reel.

- [x] **T8.5 Startup checks** (1h)
  Verify ffmpeg, yt-dlp, config validity, at least one usable LLM provider; print clear remediation.
  *Accept:* each missing prerequisite yields a one-line actionable error.

- [ ] **T8.6 Golden-set evaluation** (2h)
  Build the enrichment golden set (TESTING.md section 6), run `scripts/run_eval.py` across providers, and tune the prompt if category accuracy is below target.
  *Accept:* category accuracy 85% or higher; deadline precision 90% or higher.
  *Status 2026-12-25:* Remaining; needs the owner's private 40-reel golden set under `evals/private/`. On the 5-reel invented sample set, Groq and Gemini both scored all metrics at 1.000 after prompt tuning (see `docs/PROJECT_REPORT.md`). The provider expansion later on 2026-12-25 made live provider smoke pass for Groq, Gemini, OpenRouter (`nvidia/nemotron-3.5-lightning:free`) and NVIDIA (`nvidia/nemotron-3.5-super-vl-120b-a12b`), all with valid JSON; the private set remains owner-gated.

- [x] **T8.7 README and service setup** (1h)
  Setup steps, a command reference, instructions to run at login on Windows, macOS, and Linux, and a troubleshooting section (yt-dlp updates, rate limits, Ollama).
  *Accept:* a clean machine can be set up from the README alone.

**M5 exit:** Runs for a week unattended on the real machine with no manual intervention other than occasional yt-dlp updates.

---

## Phase 9: Provider expansion and optional LightRAG companion (post-v1 add-on)

- [x] **T9.1 Configurable provider request overrides and NVIDIA provider** (1h)
  Add `ProviderConfig.extra_body`, pass it through `LLMProviderClient` and the runtime/smoke/eval callers, update OpenRouter to a working free model with reasoning disabled and fallbacks, add NVIDIA as a provider with thinking disabled, and make `doctor.py` derive expected key environment names from `config.yaml`.
  *Accept:* `extra_body` is merged into the SDK request payload (with non-empty `fallback_models` as `models`) and omitted when empty; NVIDIA is in `llm.order`; unit tests cover payload construction and doctor key detection; live `scripts/smoke_providers.py` returns valid output for at least two providers.
  *Verified 2026-12-25:* `scripts/smoke_providers.py` — Groq valid (2402 ms), Gemini valid (1458 ms), OpenRouter valid (1855 ms), NVIDIA valid (1629 ms), Ollama skipped (placeholder). Realistic enrichment with the real config loader returned valid career/deadline output from OpenRouter and NVIDIA.

- [x] **T9.2 Isolated LightRAG environment and loopback launcher** (1h)
  Add `reelbrain.lightrag.setup_env`, `scripts/lightrag_setup.py`, and `scripts/lightrag_server.py` for the optional pinned LightRAG 1.5.8 server in gitignored `.lightrag-venv`, with private settings in `.lightrag/.env`.
  *Accept:* setup generates API key, WebUI password, and token secret without printing secrets; preserves an existing env unless `--force`; supports Gemini, OpenRouter, and NVIDIA LLM bindings with Gemini embeddings; launcher rejects non-loopback `HOST`; `--check` validates the install.
  *Verified 2026-12-25:* setup wrote `.lightrag/.env` (`Provider: gemini`, `Model: gemini-2.5-flash`, `Embeddings: gemini / gemini-embedding-001`); `--check` passed; live server answered `/health` with `200` (`auth_mode: enabled`, `webui_available: true`, version `1.5.8`) on `127.0.0.1:9621`. Docker provisioning was not tested (no Docker daemon).

- [x] **T9.3 Incremental SQLite-to-LightRAG sync and client** (2h)
  Add `reelbrain.lightrag.sync` and `scripts/lightrag_sync.py`: read-only SQLite load, deterministic reel Markdown, hash-based state, REST client, and update/conflict/timeout handling.
  *Accept:* dry-run plans without network or state writes; unchanged reels are skipped; changed reels delete the prior document and insert the new one; 409 source conflicts, busy deletes, failed extraction, and polling timeouts are covered by unit tests with a fake LightRAG server.
  *Verified 2026-12-25:* live against the running server using a temporary sample DB of 3 synthetic reels and a temporary state file — first run inserted 1 reel; second inserted 2 and left 1 `unchanged`; editing reel 2 produced `updated` (old document deleted, content reinserted); documents reported `processed`; `/query` (`mix`) context contained `TCS NQT` and `December 27` and the answer cited the seeded reel; 15 entity labels listed and `/graphs?label=16GB+GPU` returned 6 nodes / 5 edges; WebUI login and Knowledge Graph page rendered (3 docs, 14 nodes, 11 edges; `docs/screenshots/08-lightrag-graph.png`). Sample graph data and temp state were removed after verification. Re-verified 2026-12-26 on the real `data/reelbrain.db`: real reel `DgzvGflJa-g` inserted, then updated after title change (`doc-84816bc2e52215fb7c852235c1b38252`, `processed`, 1 chunk), dry-run reported unchanged, `/graphs?label=*` returned 4 nodes / 4 edges, and hybrid `/query` answered with citation to `reelbrain-reel-1.md` (report §12.3; screenshots `09-lightrag-live-documents.png`, `10-lightrag-live-graph.png`).

- [x] **T9.4 Tests, documentation, and screenshots for provider expansion and LightRAG** (0.5h)
  Add `tests/unit/test_lightrag.py` plus provider/doctor/config tests; update README, ARCHITECTURE, PRD, TASKS, HANDOFF, and PROJECT_REPORT; add the graph screenshot.
  *Accept:* all new and existing tests pass without network, `ruff check .` and `ruff format --check .` pass, docs match the implementation and commands.
  *Verified 2026-12-25:* `tests/unit/test_lightrag.py` adds 19 offline tests (setup env/launch/CLI, Markdown formatting, readonly SQLite load, state round-trip, fake-transport incremental sync, conflict recovery, busy deletes, timeouts, dry-run, sync CLI). `python -m pytest -q` — 224 passed (unit 220 passed / 4 deselected; integration 3 passed; marker-less 1 passed); `python -m ruff check .` passed; `python -m ruff format --check .` — 117 files already formatted. Docs updated; screenshot at `docs/screenshots/08-lightrag-graph.png`.

- [ ] **T9.5 Full-library LightRAG sync and free-tier quota tuning** (0.5h)
  Sync the owner's real `data/reelbrain.db` into LightRAG and tune the LightRAG LLM binding or request pacing so extraction completes within free-tier quotas.
  *Accept:* every indexable real reel reaches `processed` (or has an explicit, understood error), a sampled query returns a grounded answer, and repeat syncs report unchanged reels.
  *Status 2026-12-25:* Remaining; needs the owner's real database and real extraction quota. The default Gemini binding is limited to about 8 requests/minute and 150 requests/day; a large library may need multiple days, a different `--provider`, or quota-safe batching. On 2026-12-26 one real reel (`DgzvGflJa-g`) was synced, queried, and rendered live (report §12.3), but the full-library sync and quota tuning remain open.

---

## Phase 10: Alternative download backends (post-v1 add-on)

- [x] **T10.1 Configurable download backends with automatic instaloader fallback** (1.5h)
  Add pipeline settings and `worker/downloaders.py`: yt-dlp remains the default primary media downloader, gallery-dl is selectable as an alternative primary backend, and instaloader automatically retries a failed primary download by fetching `Post.from_shortcode(context, shortcode)` and streaming `post.video_url` to `{shortcode}.mp4`. Support Netscape `cookies.txt` (local only), request pacing (`gallerydl_sleep_request_s`), and an optional `[download]` dependency extra. Wire settings through `extract_media`, `make_media_step`, runtime, and the OCR smoke script.
  *Accept:* new keys have defaults, validation, and `config.yaml` entries; yt-dlp failure falls back to instaloader when enabled, is skipped when disabled, and both failing leaves a clean temp dir and typed `RuntimeError`; gallery-dl backend uses cookies.txt ahead of browser cookies, passes the configured sleep-request range, excludes an archive (temp media is deleted), and finds nested gallery-dl output; cookies are never logged; all tests are offline with fake runners/downloaders; `ruff` clean.
  *Verified 2026-12-26:* `src/reelbrain/worker/downloaders.py` + config/pipeline/extract/smoke_ocr wiring + `[download]` extra (`instaloader==4.16.1`, `gallery-dl==1.32.23`); 49 offline tests in `tests/unit/test_downloaders.py`; config defaults/invalid backend/sleep tests; `ruff` clean. Live Instagram fallback remains owner-gated (cookies/rate limits).

- [x] **T10.2 gallery-dl CLI for single Reels, batch lists, and full profiles** (1h)
  Add `python -m reelbrain download` with mutually exclusive modes: one Reel URL, `--input-file FILE`, or `--profile USERNAME` (adds `-o include=posts,reels,highlights`), plus `--cookies`, `--cookies-from-browser`, `--destination`, `--archive`, and `--sleep-request`. Defaults come from `pipeline.gallerydl_*` and `pipeline.cookies_*`; exported cookies.txt is preferred for all downloads.
  *Accept:* command construction and validation are covered by offline unit tests; cookies.txt takes precedence over browser cookies; archive and sleep-request are always passed; invalid mode combinations, missing input/cookies files, bad profile names, and bad sleep ranges return clear errors without echoing cookie contents; non-zero gallery-dl exits produce a non-zero CLI result; docs list single, batch, and profile examples.
  *Verified 2026-12-26:* `src/reelbrain/download_cli.py` and `__main__.py` delegation; 10 offline tests in `tests/unit/test_download_cli.py`; `python -m reelbrain download --help` lists all flags, invalid mode exits 2, `python -m reelbrain --help` lists `download`; README documents single, batch, and profile examples. Live downloads remain owner-gated.

- [x] **T10.3 Doctor checks, documentation, and verification gate for download backends** (0.5h)
  Add optional `PASS`/`WARN` doctor checks for `instaloader` and `gallery-dl` (never required), update `README.md`, `ARCHITECTURE.md`, `PRD.md`, `TESTING.md`, `HANDOFF.md`, and `docs/PROJECT_REPORT.md`, and run the full gate.
  *Accept:* `doctor.py` still fails only for required prerequisites and reports missing optional download backends as WARN; full unit/integration suite, `ruff check .`, and `ruff format --check .` pass; docs match the implementation; live Instagram download behavior is documented as owner-gated (cookies/rate limits).
  *Verified 2026-12-26:* doctor 14 PASS / 2 WARN with optional `gallery-dl` (1.32.23) and `instaloader` (4.16.1) checks; `python -m pytest -q` — 292 passed (unit 288 passed / 4 deselected; integration 3 passed; marker-less 1 passed); `ruff check .` clean; `ruff format --check .` — 121 files formatted; docs synced and live downloads documented as owner-gated in README, HANDOFF, and `docs/PROJECT_REPORT.md` §11.5.

---

## Phase 11: Facebook Reels (post-v1 add-on)

- [x] **T11.1 Facebook URL parsing, capture, importer, and worker support** (1h)
  Extend `urls.py` to parse and normalize Facebook `reel`/`reels`, `share/r`, `share/v`, `watch?v=`, `video.php?v=`, `[user/]videos/<id>`, and `fb.watch` URLs with namespaced `fb_<video_id>` shortcodes; share capture/importer/worker paths; skip the `instaloader` fallback for non-Instagram URLs; classify Facebook downloader failures (`unsupported_url`, `not_found`, `private`, `blocked`); update Telegram copy.
  *Accept:* URL variants, spoofed hosts, credentials, share resolution, deduplication across Instagram/Facebook variants, importer queueing, and failure classification are covered offline; public Facebook Reels download via `yt-dlp`; docs describe the URL syntax and canonical forms.
  *Verified 2026-12-27:* live `yt-dlp==2024.12.23` metadata/MP4 checks on public Reels (reel `636216875539019`: author `Steven Bartlett`, `2025-07-17`, `60.84` s, `1876018`-byte MP4; reel `1124406203414707`: author `Sonu Paswan`, `2026-11-02`, `20.999` s) and `share/r/1CGJMSBwjW` resolving to reel `1124406203414707`. Offline tests added in `test_urls.py`, `test_capture.py`, `test_downloaders.py`, `test_extract.py`, and `test_importer.py`. Live profile/channel scraping remains owner-gated; no credentials or cookies were requested or stored.

- [x] **T11.2 Optional Selenium Facebook profile/page Reel collector and doctor check** (1.5h)
  Add `facebook_sync.py` and `facebook_cli.py`: normalize profile/page URLs to a Reels tab, launch Chrome with a persistent profile and manual-login pause (`--no-wait` to skip), scroll and collect deduplicated canonical Reel URLs, and support `--csv`, `--import`, `--limit`, `--profile-dir`, `--scroll-pause`, `--max-scrolls`, and `--config`. Register `python -m reelbrain facebook-reels`, add the optional `[facebook]` extra (`selenium>=4.6`), and report Selenium as optional `PASS`/`WARN` in `scripts/doctor.py`.
  *Accept:* channel URL normalization, shell-truncation warning, link extraction, scrolling/limits, CSV writing, DB import queueing, exit codes (`0`/`1`/`2`/`130`), and Selenium-unavailable errors are covered offline with fake drivers/runners; persistent profile defaults under gitignored `data/`; no credentials/cookies are printed or committed; live collection documented as owner-gated.

- [x] **T11.3 Tests, documentation, and verification gate for Facebook Reels** (0.5h)
  Add `tests/unit/test_facebook_sync.py` and `tests/unit/test_facebook_cli.py`; update `README.md`, `ARCHITECTURE.md`, `PRD.md`, `DESIGN.md`, `TESTING.md`, `TASKS.md`, `HANDOFF.md`, and `docs/PROJECT_REPORT.md`; run the full gate.
  *Accept:* all tests pass offline, `ruff check`/`ruff format --check` pass, docs match the implemented flags/exit codes/limitations, and the pre-existing `data/` media/transcripts are untouched.
  *Verified 2026-12-27:* `python -m pytest -q` — 390 passed in 12.13 s; `python -m ruff check src tests scripts` — clean; `python -m ruff format --check src tests scripts` — 126 files already formatted. Live channel scraping with manual Chrome login was not run (owner-gated).

---

## Phase 12: Ten-upgrade Telegram and library pass (2026-12-27)

- [x] **T12.1 Grounded `/ask` with citations** — `qa.py`, `LLMRouter.answer`, `handle_ask`, `render_answer`, extractive fallback.
- [x] **T12.2 Saved-file commands `/video`, `/transcript`, `/bundle`** — `artifacts.py`, `handlers_files.py`, safe lookup, legacy fallback, 50 MB refusal.
- [x] **T12.3 Automatic LightRAG incremental sync and `/sync [full]`** — `lightrag/service.py`, pipeline `after_index` hook, runtime wiring, `/sync` handler; full 12-reel sync completed.
- [x] **T12.4 `finance` and `news` categories** — added to `config.yaml` and config tests.
- [x] **T12.5 Telegram batch link progress** — `import_batch`, progress polling/edits, `/status` Telegram batch progress.
- [x] **T12.6 Richer exports** — JSON, CSV, `.ics`, Markdown/Obsidian vault ZIP via `/export <format>`; defaults preserved.
- [x] **T12.7 Media/transcript backups and `/storage`** — `backup_media` ZIP with manifest and `media_keep` retention; storage report.
- [x] **T12.8 Normalized language metadata and Hindi/Hinglish search** — `languages.py`, schema v4 migration, `search/hindi.py` expansion/transliteration.
- [x] **T12.9 Always-on Windows tasks and worker heartbeat alerts** — `heartbeat.py`, Worker heartbeat, `/status` status, scheduled watchdog alert, `install_windows_tasks.ps1`/`uninstall_windows_tasks.ps1`; registration requires an elevated PowerShell.
- [x] **T12.10 Optional Facebook profile collector docs/scripts** — `python -m reelbrain facebook-reels` documented with options, exit codes, and owner-gated Chrome login.
  *Verified 2026-12-27, updated 2026-12-28:* 445 tests passed; ruff check clean; ruff format check 145 files; live full-library LightRAG sync completed with 12 `processed` documents; real DB schema v4 language normalization `en=3`, `hi=9`; Task Scheduler scripts passed PowerShell parser validation (live registration needs elevation).

---

## Backlog (post-v1, unscheduled)

- Read-only web search page (FastAPI) over the same database.
- Chrome extension or share-sheet shortcut for saving from desktop.
- Per-category digests and configurable digest schedule via bot commands.
- Spaced-repetition style resurfacing of reference reels.
- Export to Obsidian or Notion Markdown.
- Learn from category corrections (few-shot examples drawn from overrides).
- Support for image posts and carousels with OCR-only processing.
- `/reindex` command and embedding model migration tooling.
- Query by time ("what did I save last month about DSA").

## Definition of done (every task)

1. Acceptance criteria met.
2. Unit tests written and passing; integration test added where the task crosses a module boundary.
3. `ruff` clean, type hints present.
4. No new secret, media file, or personal data committed.
5. Docs updated if behavior or configuration changed.

## Risk register for the build

| Risk | Watch for | Response |
|---|---|---|
| yt-dlp breaks on Instagram or Facebook | Many `ExtractError` in logs | Update yt-dlp; check automatic instaloader fallback (Instagram only; Facebook skips it); confirm partial cards still work; consider cookies.txt or the gallery-dl backend |
| Facebook login prompts, rate limits, or page changes block channel scraping | `facebook-reels` finds no Reels, Selenium/Chrome errors, or `blocked` downloads | Retry without `--no-wait` to log in manually in the persistent Chrome profile; keep scrolling conservative; update Selenium/Chrome; fall back to saving single public Reel links |
| Free-tier limits differ from config | Frequent 429s | Read real limits from consoles; lower soft limits; keep Ollama in the chain |
| Whisper too slow on host | Jobs over 5 minutes | Use `base`, cap `max_duration_s`, or enable the Groq transcription option |
| Local model too weak for JSON | Repair attempts on Ollama frequently fail | Use a larger local model or rely on cloud providers first |
| Scope creep | New features before M3 | Defer to the backlog |
