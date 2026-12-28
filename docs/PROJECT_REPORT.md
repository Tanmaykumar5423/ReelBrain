# ReelBrain — Project Status and Verification Report

**Date:** 2026-12-25 (first audit pass; updated 2026-12-25 after the Phase 9 provider-expansion and LightRAG companion pass — see §10; updated 2026-12-26 after the Phase 10 alternative-download-backends pass — see §11; updated 2026-12-26 after the live end-to-end worker/memory/LightRAG verification pass — see §12; updated 2026-12-27 after the Facebook Reels integration pass — see §13)
**Project:** ReelBrain — a local-first searchable knowledge base for saved Instagram and Facebook reels (Telegram bot + background worker + SQLite)
**Working copy:** `reel_organiser/` local project directory (git branch `main`, remote `origin` = `https://github.com/Tanmaykumar5423/ReelBrain.git`)
**Code source:** the original git repository (HEAD `57b3c7a`, "fix: export a consistent sqlite snapshot"), copied without `data/`, caches, secrets, or media; the working copy now has its own git history on `main` pushed to the owner's `ReelBrain` repository with secrets and local data excluded.

---

## 1. Summary at a glance

| Area | Result |
|---|---|
| Task checklist (`TASKS.md`) | **55 of 58 complete**; open: T7.4 (real-backlog throttle tuning), T8.6 (private golden set), T9.5 (full-library LightRAG sync/quota) — all need owner data or live quota. Phase 11 (Facebook Reels, T11.1–T11.3) is complete and detailed in §13 |
| Test suite | **390 passed** (`python -m pytest -q`, 12.13 s) after the 2026-12-27 Facebook pass (+91 tests versus 299 in §12): Facebook URL parsing/capture, worker classification, Facebook collector/sync and CLI, importer, and doctor coverage. Historical gate at §12: 299 passed in 33.17 s |
| Lint and format | `ruff check src tests scripts` — all checks passed; `ruff format --check src tests scripts` — 126 files already formatted (2026-12-27) |
| Doctor (`scripts/doctor.py`) | §12 gate: 15 PASS, 1 WARN (Ollama placeholder); sqlite-vec 0.1.9 loads (`PASS`); optional `gallery-dl` 1.32.23 and `instaloader` 4.16.1 PASS; Telegram `getMe` succeeded. The Facebook pass adds an optional `selenium` check (`PASS` when installed, `WARN` otherwise); Selenium is not installed in this environment |
| Live OCR check (T7.3) | **Passed** — public overlay-heavy reel produced a grounded summary; OCR-only run (empty caption + transcript) also produced a useful summary. T7.3 checked |
| Sample evaluation (T8.6 smoke) | Groq and Gemini both **1.000** on every metric on the 5-reel invented sample set after prompt tuning; p95 latency 1.46 s / 2.90 s |
| Provider keys (Phase 9) | Groq valid (2402 ms), Gemini valid (1458 ms), OpenRouter valid (1855 ms, `nvidia/nemotron-3.5-lightning:free`), NVIDIA valid (1629 ms, `nvidia/nemotron-3.5-super-vl-120b-a12b`), Ollama placeholder skipped |
| Optional LightRAG companion (Phase 9) | Live server `/health` 200 on loopback with API key + JWT auth; 3 synthetic reels synced incrementally (inserted / unchanged / updated); `/query` returned grounded context; WebUI graph captured |
| Live end-to-end pass (2026-12-26) | Real reel `DgzvGflJa-g` processed through the live worker (transcript + OCR + Groq enrichment + Telegram card step), stored `partial` because yt-dlp metadata is login-gated; SQLite FTS5 + sqlite-vec memory search verified on the live DB; LightRAG synced the real reel, answered a grounded hybrid query, and rendered in the WebUI with captured screenshots (§12) |
| Download backends (Phase 10) | yt-dlp remains default; optional `gallery-dl` worker backend and automatic `instaloader` fallback; `gallery-dl` companion CLI for single URL, batch file, and profile; covered by 59 new offline tests with fakes; live Instagram download owner-gated (cookies/rate limits) |
| Facebook Reels (Phase 11) | Public single Facebook Reels through shared capture/importer/worker pipeline with `fb_<video_id>` shortcodes; optional Selenium `facebook-reels` profile/page collector (print, `--csv`, `--import`); live-verified public Reel metadata + MP4 download through `yt-dlp 2024.12.23` and share-link resolution; 91 new offline tests; live channel collection owner-gated (manual Chrome login) (§13) |
| Defects fixed in this work | 20 items total: 7 first audit pass (§4) + 3 Phase 9 follow-ups (§10.4) + 3 Phase 10 fixes (§11.4) + 7 live-verification fixes (§12.4), each verified |
| Screenshots | 10 images in [`docs/screenshots/`](screenshots/) — live commands (01–03), rendered bot template previews (04–06), evaluation (07), LightRAG WebUI graph from the synthetic sample pass (08), live real-reel LightRAG Documents and Knowledge Graph pages (09–10) |
| Remaining work | T7.4 backlog import, T8.6 private golden/search sets, T9.5 real-library LightRAG sync, M4/M5 owner UAT and one-week soak, live Instagram download check with owner cookies, live Facebook profile/channel collection with manual Chrome login — see §7, §10, §11, §13 |

The project was already a complete implementation before the first pass. The first pass audited it against `TASKS.md`/`TESTING.md`, fixed issues exposed by live testing, verified T7.3, and produced this report. The follow-up Phase 9 pass added working OpenRouter/NVIDIA provider configuration, provider request overrides, and the optional LightRAG companion with its own tests and live verification (§10). The Phase 10 pass added optional alternative download backends and the gallery-dl companion CLI with offline verification (§11). The final 2026-12-26 pass then ran the real worker, live memory/search, and LightRAG WebUI/sync/query path on a real reel, fixing seven more runtime defects exposed by that run (§12). The 2026-12-27 Phase 11 pass added Facebook Reels support: public single Reel URLs through capture, import, and the yt-dlp worker, plus the optional Selenium profile/channel collector CLI (§13).

---

## 2. What was already complete

Every task in Phases 0–6, plus T7.1, T7.2, T8.1–T8.5 and T8.7, was already implemented and checked in `TASKS.md`:

| Phase | Done / total | What is implemented |
|---|---|---|
| Phase 0 — Setup (M0) | 4 / 4 | Project layout, settings loader (`config.yaml` + `.env`), SQLite connection with schema/migrations, CLI entry point, test harness |
| Phase 1 — Storage | 4 / 4 | `reels`, `jobs`, `provider_state`, `provider_usage`, `kv` tables; FTS5 index; vector storage with NumPy fallback when `sqlite-vec` is absent |
| Phase 2 — Capture bot | 5 / 5 | Allowlisted Telegram bot: share a reel link to queue it, plain text searches, card rendering with inline buttons, `/start`, `/help` |
| Phase 3 — Worker pipeline | 6 / 6 | Job queue, yt-dlp media download, ffmpeg audio extraction, transcription (Groq or local faster-whisper fallback), OCR on sampled frames, enrichment, indexing, retry/backoff, durable partial saves |
| Phase 4 — LLM layer | 6 / 6 | Provider router across Groq, Gemini, OpenRouter, and optional Ollama; rate-limit limits and cooldowns; strict JSON schema validation; category prompts; deterministic fallback |
| Phase 5 — Search (M2) | 5 / 5 | Hybrid keyword (FTS5) + vector search with filters (`cat:`, `status:`, `since:`), result cards, pagination |
| Phase 6 — Time-awareness (M3) | 6 / 6 | Time-sensitivity detection, deadline extraction with confidence, reminder polling and delivery, "Done / Snooze 1 day / Open" reminder actions, timing question, weekly digest with send-once protection |
| Phase 7 - Import and OCR (M4) | 3 / 4 | Importer core (JSON/HTML/ZIP Instagram and Facebook URL exports, saved-posts preference, dedupe), CLI + Telegram upload + progress edits; OCR enabled and tuned (T7.3); **T7.4 open** |
| Phase 8 — Reliability and polish (M5) | 6 / 7 | Launcher `python -m reelbrain run` with restart backoff, admin commands (`/status`, `/retry`, `/delete`, `/export`, `/stats`), nightly `VACUUM INTO` backups + retention + startup integrity check, permanent-failure notifications, startup checks, README/autostart docs, Docker files; **T8.6 open** |

Supporting files already present: `README.md` (install, Docker, commands, Windows/macOS/Linux autostart, backups, troubleshooting), `HANDOFF.md`, `Dockerfile`, `compose.yaml`, `.dockerignore`, `evals/sample_golden.jsonl`, and helper scripts `scripts/doctor.py`, `scripts/smoke_providers.py`, `scripts/smoke_ocr.py`, `scripts/run_eval.py`, `scripts/provider_report.py`, `scripts/dump_eval_candidates.py`.

---

## 3. What was left, and what happened to it

### T7.3 Enable and tune OCR — **now complete and checked**

The code already ran OCR by default with `max_frames_for_ocr: 8`, `ocr_confidence_threshold: 0.6`, `keyframe_interval_s: 2`, but it had never been run live. In this pass:

1. Ran `scripts/smoke_ocr.py` against a real public reel using its already-downloaded local MP4 (URL metadata lookup was bypassed with `--video-file`): OCR + Groq transcription + Groq LLM returned a title, a grounded summary, category `career`, five tags and source language.
2. Checked OCR quality directly on the video: the configured settings (confidence 0.6, 2 s interval, 8-frame setting) produced text from 34 OCR frames, 59 lines and 1532 characters; lowering the threshold to 0.4 produced 65 noisier lines and raising the frame setting to 16 produced 76 noisier lines. The existing settings were kept.
3. Ran an **OCR-only** proof with caption and transcript deliberately empty: the 1532 OCR characters were enough for Groq to return a useful summary ("Multiple Outreach Messages Highlighting Internship and Marketing Opportunities"), category `career`, tags, and no invented deadline. That satisfies the acceptance criterion: *on-screen-text-only reels produce useful summaries*.
4. Ticked T7.3 in `TASKS.md` with a dated evidence note.

Screenshot: [`03-ocr-smoke.png`](screenshots/03-ocr-smoke.png).

### T7.4 Throttle tuning for free tiers — **still open (needs owner backlog)**

The acceptance criterion is *fewer than 10% of LLM calls hit a rate limit during a real backlog import*, which requires the owner's Instagram export. A simulated throttle test exists in `tests/unit/test_llm_router.py` (`test_import_batch_rate_limit_throttle_under_10_percent`), and `scripts/provider_report.py` reads the per-provider `provider_usage` counters (`requests`, `attempts`, `rate_limits`) recorded by schema v3. The current `config.yaml` limits (Groq 24 rpm / 6400 tpm / 800 rpd / 160000 tpd; Gemini 8 rpm / 150 rpd; OpenRouter 16 rpm / 45 rpd; `worker.import_min_interval_s: 20`) are conservative defaults, not tuned against a real backlog. Procedure: `HANDOFF.md` → "Manual T7.4 procedure and M4 exit".

### T8.6 Golden-set evaluation — **still open (needs private data)**

What was done here:

- Ran `scripts/run_eval.py --mode enrich` against the committed 5-reel **invented** sample set for Groq and Gemini (see §5.4). Both reached 1.000 on every metric after the prompt fix described in §4.
- Confirmed the earlier OpenRouter key rejection (HTTP 401 "User not found") in the first pass; the Phase 9 follow-up replaced the OpenRouter model configuration and live smoke now passes (§10.1), though the private golden set is still needed to score it.
- Copied the two aggregate reports to [`docs/evidence/`](evidence/).

Why the box stays open: `TESTING.md` §6 requires a private 40-reel golden set (with time-sensitive, explicit-date, relative-date, Hindi/Hinglish, low-speech and ambiguous-category examples) and `§6.4` says the sample set is never a substitute for it. There is also a separate private 30-query search set. Neither exists in the working copy, and creating labels for the owner's real reels is owner work. Procedure: `HANDOFF.md` → "Manual T8.6 private evaluation".

---

## 4. Defects found and fixed

| # | File | Problem found | Fix | Test |
|---|---|---|---|---|
| 1 | `src/reelbrain/worker/extract.py` | `_default_runner` always passed `check=False` to `subprocess.run`, so a caller supplying `check=True` crashed with `TypeError: got multiple values for keyword argument 'check'` | Only default `check` when the caller did not pass it | `tests/unit/test_media_extract.py` (regression test added — 1 new test) |
| 2 | `scripts/smoke_ocr.py` | Printing OCR/LLM output containing non-ASCII characters crashed on Windows cp1252 consoles | Added `_configure_console` / `_safe_print` (reconfigure stdout/stderr to UTF-8 with replacement fallback) | `tests/unit/test_smoke_ocr.py` (regression test added — 1 new test) |
| 3 | `tests/unit/test_hybrid.py` | Fixture hard-coded `saved_at = 2026-10-xx`, so the `since:7` filter test failed once the real date moved past it | Seed `saved_at` relative to `datetime.now(UTC)` | existing hybrid tests pass (1 baseline failure fixed) |
| 4 | `src/reelbrain/llm/prompt.py` | Gemini returned `deadline_confidence: 1.0` (a number) instead of `"high" \| "medium" \| "low"`, failing schema validation (0.800 schema validity, 0.800 category accuracy on the sample set) | Expanded `SYSTEM_TEMPLATE` to spell out every JSON field, its type and allowed values, explicitly stating `deadline_confidence` is a string and never a number | `tests/unit/test_llm_t41.py` assertion added; sample eval rose to 1.000 for both providers |
| 5 | `src/reelbrain/bot/app.py` | `/help` only listed `/start` and `/help` even though 14 commands are registered | `/help` now lists every registered command (`/find`, `/recent`, `/cat`, `/unseen`, `/due`, `/digest`, `/status`, `/retry`, `/delete`, `/import`, `/export`, `/stats`, plus `/start` and `/help`) and the capture hint | `tests/unit/test_bot_app.py` (new test asserts every registered command appears) |
| 6 | `src/reelbrain/scheduling/digest.py` | Digest lines rendered as `• • <link>` (bullet added in both the section and `_title_link`) and every line was separated by a blank line | Removed the duplicate bullet and join lines with single newlines inside a section (blank line only between sections), matching the `DESIGN.md` §4.9 template | `tests/unit/test_digest.py` assertions for no `• •`, no double-spaced bullets, single bullet before links |
| 7 | `pyproject.toml` | `config.py` directly imports and calls `dotenv.load_dotenv()` but `python-dotenv` was not declared; pytest-asyncio warned about unset `asyncio_default_fixture_loop_scope` on every run | Declared `python-dotenv==1.0.1`; set `asyncio_default_fixture_loop_scope = "function"` | full suite runs warning-free; package metadata consistent |

No production behavior was redesigned. Known documentation mismatches that were **not** changed (out of scope for the remaining tasks) are listed in `HANDOFF.md` under "Known gaps and doc mismatches" — mainly the digest missing the `DESIGN.md` §4.9 buttons and 5-title cap, and `scripts/run_eval.py` not doing a schema-repair retry or reporting provider exceptions.

---

## 5. Verification evidence

### 5.1 Test suite, lint and format

```
python -m pytest -q                                -> 224 passed in 11.70s
python -m pytest -m unit -q                        -> 220 passed, 4 deselected in 11.25s
python -m pytest -m integration -q                 -> 3 passed, 221 deselected in 3.19s
python -m pytest -m "not unit and not integration" -> 1 passed, 223 deselected in 2.88s
ruff check .                                       -> All checks passed!
ruff format --check .                              -> 117 files already formatted
```

The first audit baseline before fixes was 197 tests with 1 failure (`test_hybrid_supports_vector_only_results_and_combined_filters`, date-dependent). After the seven first-pass fixes the total was 200. Phase 9 added 24 tests: 19 in `tests/unit/test_lightrag.py` plus 5 provider/doctor/config tests in `test_llm_providers.py`, `test_doctor.py`, and `test_config.py`, for 224 total. No network is needed for the default suite. Phase 9 files are formatted at 117 files; `.lightrag/` and `.lightrag-venv/` are excluded from ruff in `pyproject.toml`.

![Test and lint gate](screenshots/02-tests-and-lint.png)

### 5.2 Environment doctor

`python scripts/doctor.py` output (local username redacted in the image; the report keeps only the findings):

- **PASS** Python 3.12.1 · ffmpeg 9.0.2 · yt-dlp 2024.12.23 · SQLite FTS5 3.43.1 · data directory writable · Telegram token (`getMe` succeeded) · numeric allowed Telegram user ID · configured cloud provider key (expected env names derived from `config.yaml`, including OpenRouter and NVIDIA) · Ollama configured · RapidOCR installed · Groq transcription key configured · current process memory 82.5 MiB working set
- **WARN** sqlite-vec unavailable (NumPy fallback will be used) · Ollama model is a config placeholder (Ollama is optional and is not used)
- The `01-doctor.png` screenshot is from the first pass; the current output adds `PASS Ollama: configured` and the provider-key check now derives expected env names from `config.yaml`.

![Doctor output](screenshots/01-doctor.png)

### 5.3 Providers and live OCR smoke

`python scripts/smoke_providers.py` (Phase 9 pass):

| Provider | Result |
|---|---|
| groq | valid — 2402 ms |
| gemini | valid — 1458 ms |
| openrouter | valid — 1855 ms (`nvidia/nemotron-3.5-lightning:free` with `reasoning: {enabled: false}` and fallback `nvidia/nemotron-3.5-super-vl:free`) |
| nvidia | valid — 1629 ms (`nvidia/nemotron-3.5-super-vl-120b-a12b`, `chat_template_kwargs: {enable_thinking: false}`) |
| ollama | skipped (placeholder model) |

The first pass recorded Groq valid (936 ms), Gemini valid (6102 ms), and OpenRouter invalid (HTTP 401 "User not found"). The Phase 9 pass updated the OpenRouter model configuration, added request overrides, and added NVIDIA (see §10.1); all four cloud providers now return valid JSON.

`python scripts/smoke_ocr.py "https://www.instagram.com/reel/DdoX73hxjuE/" --video-file "<local MP4>"` — live Groq result:

- **Title:** How to Land 50+ Internships via LinkedIn in 6 Months
- **Category:** career
- **Tags:** linkedin, internships, personal branding, college students, networking
- **Summary:** generated from OCR frames plus the transcript, grounded in the reel's content.

OCR-only proof (same local MP4 and OCR output, caption and transcript forced empty; 34 OCR frames, 59 lines, 1532 characters):

- **Title:** Multiple Outreach Messages Highlighting Internship and Marketing Opportunities
- **Category:** career
- **Tags:** internship, marketing, hiring, networking, joboffers
- **Time sensitive:** False; **deadline:** None
- **Summary:** "The reel displays on-screen text of several messages from different users offering internship positions, seeking marketing leadership, and proposing collaborations. It showcases a mix of job offers, brand building requests, and networking outreach without any explicit deadlines."

![OCR smoke](screenshots/03-ocr-smoke.png)

### 5.4 Enrichment evaluation on the invented sample set

Command: `python scripts/run_eval.py --mode enrich --provider <name> --golden evals/sample_golden.jsonl`

| Metric | Target (`TESTING.md` §6) | Groq | Gemini |
|---|---|---|---|
| Schema validity | ≥ 0.98 | 1.000 | 1.000 |
| Category accuracy | ≥ 0.85 | 1.000 | 1.000 |
| Time-sensitive F1 | ≥ 0.85 | 1.000 | 1.000 |
| Deadline precision | ≥ 0.90 | 1.000 | 1.000 |
| Deadline recall | ≥ 0.75 | 1.000 | 1.000 |
| False-deadline rate | < 0.05 | 0.000 | 0.000 |
| p95 latency | — | 1.465 s | 2.901 s |

Before the prompt fix (defect #4), Gemini scored 0.800 schema validity and 0.800 category accuracy. Aggregate reports: [`evidence/2026-12-25-groq.json`](evidence/2026-12-25-groq.json), [`evidence/2026-12-25-gemini.json`](evidence/2026-12-25-gemini.json). These are **aggregate-only** outputs on 5 invented reels — a pipeline/prompt check, not the T8.6 private evaluation.

![Golden-set evaluation](screenshots/07-eval-metrics.png)

### 5.5 Telegram bot message previews

These three images are **not live Telegram screenshots**. They were produced by feeding a seeded temporary SQLite database (real-looking but invented reels plus the public demo reel's live Groq output) through ReelBrain's actual rendering functions — `render_card`, `render_reminder`, `render_search_results`, `handle_status`, `handle_due`, `handle_digest` and `DigestService.messages` — and converting the resulting Telegram HTML to styled previews. They prove the real templates' final text, buttons and layout; actual Telegram delivery still needs the owner's live bot session (M4/M5 UAT).

**Reel card and deadline reminder** (from `render_card` and `render_reminder`):

![Bot card preview](screenshots/04-bot-card-preview.png)

**Search, due list and `/status`** (from `render_search_results`, `handle_due`, `handle_status`):

![Bot search and status preview](screenshots/05-bot-search-preview.png)

**Weekly digest** (from `DigestService.messages` / `handle_digest`; the `• •` double-bullet and double-spacing bug fixed in this pass would have been visible here):

![Bot digest preview](screenshots/06-bot-digest-preview.png)

### 5.6 CLI and Docker packaging sanity

- `python -m reelbrain --help` lists `import`, `run`, `bot`, `worker`; `python -m reelbrain run --help` works.
- `docker compose config -q` exits 0 (Compose file is valid). Building the image and running the container was not done here (no Docker daemon use in this pass).

---

## 6. Files added or changed in this pass

Changed (relative to the source repository working state):

| File | Change |
|---|---|
| `src/reelbrain/worker/extract.py` | `_default_runner` duplicate `check` kwarg fix |
| `scripts/smoke_ocr.py` | UTF-8-safe console output on Windows |
| `src/reelbrain/llm/prompt.py` | Explicit JSON field/type contract in the enrichment system prompt |
| `src/reelbrain/bot/app.py` | `/help` lists every registered command |
| `src/reelbrain/scheduling/digest.py` | Removed duplicate bullets and blank-line spacing in digest messages |
| `pyproject.toml` | Declared `python-dotenv==1.0.1`; set `asyncio_default_fixture_loop_scope = "function"` |
| `tests/unit/test_media_extract.py` | Regression test for `check=True` pass-through |
| `tests/unit/test_smoke_ocr.py` | Regression test for safe console printing |
| `tests/unit/test_hybrid.py` | Date-relative fixture seeding |
| `tests/unit/test_llm_t41.py` | Prompt asserts `deadline_confidence` string contract |
| `tests/unit/test_bot_app.py` | `/help` lists all registered commands |
| `tests/unit/test_digest.py` | Digest bullet and spacing assertions |
| `TASKS.md` | T7.3 checked with live evidence note; status notes on T7.4 and T8.6 |
| `HANDOFF.md` | Refreshed verified/unverified state, fixes, known gaps |
| `README.md` | Link to this report under "Status and verification" |

Phase 9 additions (provider expansion and optional LightRAG companion):

| File | Change |
|---|---|
| `src/reelbrain/config.py` | `ProviderConfig.extra_body` (free-form request overrides) |
| `src/reelbrain/llm/providers.py` | `LLMProviderClient` sends `extra_body` and merges non-empty `fallback_models` into `extra_body["models"]` |
| `src/reelbrain/runtime.py` | Passes each provider's `extra_body` to the client |
| `scripts/doctor.py` | Derives expected provider key environment names from `config.yaml` (includes `NVIDIA_API_KEY`); formatted |
| `scripts/smoke_providers.py`, `scripts/run_eval.py`, `scripts/smoke_ocr.py` | Pass provider `extra_body` through; `smoke_ocr.py` reads it with `getattr` for minimal fake configs |
| `config.yaml` | `openrouter` updated to `nvidia/nemotron-3.5-lightning:free` with fallback and `reasoning.enabled: false`; `nvidia` added (`https://integrate.api.nvidia.com/v1`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `chat_template_kwargs.enable_thinking: false`); `llm.order: [groq, gemini, openrouter, nvidia]` |
| `src/reelbrain/lightrag/setup_env.py` | Private `.lightrag/.env` generation (Gemini/OpenRouter/NVIDIA LLM bindings, Gemini embeddings), generated API key/JWT secret/WebUI password, install and loopback launch helpers, `.env` loader/writer, existing-provider detection |
| `src/reelbrain/lightrag/sync.py` | Deterministic reel Markdown, read-only SQLite load, atomic hash state, LightRAG REST client, incremental sync with conflict/delete/timeout handling, scriptable transport |
| `src/reelbrain/lightrag/__init__.py` | Package marker |
| `scripts/lightrag_setup.py`, `scripts/lightrag_server.py`, `scripts/lightrag_sync.py` | Setup, loopback server launcher (`--check`), and incremental sync CLIs |
| `tests/unit/test_lightrag.py` | 19 offline LightRAG tests |
| `tests/unit/test_llm_providers.py`, `test_doctor.py`, `test_config.py` | 5 provider/doctor/config tests for overrides, key derivation and NVIDIA |
| `pyproject.toml` | `[tool.ruff] extend-exclude` for `.lightrag`, `.lightrag-venv` |
| `.gitignore` | Already ignores `.lightrag/` and `.lightrag-venv/` |
| `.lightrag-venv/` (gitignored runtime) | Isolated venv with `lightrag-hku[api]==1.5.8` and `lightrag-server` |
| `.lightrag/.env` (gitignored runtime) | Locally generated private configuration; never printed or committed |
| `README.md`, `ARCHITECTURE.md`, `PRD.md`, `TASKS.md`, `TESTING.md`, `HANDOFF.md` | Provider expansion, LightRAG quickstart/architecture/requirements/tasks/tests, and refreshed status |

Added:

- `docs/PROJECT_REPORT.md` (this report)
- `docs/screenshots/01-doctor.png` … `07-eval-metrics.png`, plus `08-lightrag-graph.png` (synthetic sample pass), `09-lightrag-live-documents.png` and `10-lightrag-live-graph.png` (real reel `DgzvGflJa-g` in the live WebUI)
- `docs/evidence/2026-12-25-groq.json`, `docs/evidence/2026-12-25-gemini.json`

No source file, test, config, media file, secret, cookie or owner data was deleted. This working copy is not a git repository, so nothing was committed; the docs contain only redacted terminal captures, aggregate metrics, invented sample data and one public reel's output. Generated LightRAG credentials live only in gitignored `.lightrag/.env`; temporary sample sync data and state used for live verification were outside the repository or removed.

---

## 7. What remains — owner checklist

In recommended order:

1. **T7.4 — tune throttling on a real backlog.** All four cloud provider keys now pass the smoke test (Groq, Gemini, OpenRouter, NVIDIA). With `python -m reelbrain run` active, run `python -m reelbrain import "<export path>"`, then `python scripts/provider_report.py --since YYYY-MM-DD --until YYYY-MM-DD`. Adjust only `llm.providers.<name>.limits` and `worker.import_min_interval_s`; repeat until fewer than 10% of LLM calls hit a rate limit. Then tick T7.4. (Also covers M4 D-1–D-4 UAT: live share during import, restart mid-import, `/status` while active.) Full steps: `HANDOFF.md`.
2. **T8.6 — private evaluation.** Create the private 40-reel golden set at `evals/private/golden.jsonl` per `TESTING.md` §6.1–6.2 (use `scripts/dump_eval_candidates.py` as a starting point), run `scripts/run_eval.py --mode enrich` for Groq, Gemini, OpenRouter and optionally NVIDIA, review 10 summaries for grounding and all Hindi/Hinglish outputs for English, then build `evals/private/search_queries.jsonl` (30 queries) and run `--mode search`. Tick T8.6 only when the thresholds in `TESTING.md` §6 are met on the private set.
3. **T9.5 — full-library LightRAG sync.** With `.lightrag/.env` configured and the server running (`python scripts/lightrag_server.py`), run `python scripts/lightrag_sync.py --dry-run` then `python scripts/lightrag_sync.py --timeout 900`. Check `.lightrag/logs/lightrag.log` or the WebUI for `failed` documents and quota errors; if Gemini's free-tier extraction quota is the bottleneck, stop the server, switch with `python scripts/lightrag_setup.py --provider openrouter --force` (or `nvidia`), restart and re-sync. Confirm grounded query answers and that a repeat sync reports no new inserts, then tick T9.5. Full steps: `HANDOFF.md` → "Manual T9.5 procedure".
4. **M4/M5 owner checks.** Live bot cycles (`/due`, reminders, `/digest`, `/find` from a phone), supervisor child-kill test (D-6), overnight backup check (D-7), live `/export` and `/delete` (D-8/D-9), failure-injection F-1–F-16, security SEC-1–SEC-10, performance P-1–P-7, and the one-week soak (D-10). Checklist: `HANDOFF.md` → "Ordered M4/M5 machine checklist".
5. **Docker validation.** On a machine with Docker Desktop/Engine, run `docker compose build` and `docker compose up` to validate the container path (only `docker compose config -q` was verified here; Docker-based LightRAG provisioning is not implemented/tested, only the isolated `.lightrag-venv` launcher).

Optional polish (not blocking v1): bring the digest message fully in line with `DESIGN.md` §4.9 (buttons, 5-title cap, "saved n days ago" suffix, category display names), and make `scripts/run_eval.py` surface provider exceptions and perform the documented single repair retry.

---

## 8. Reproduce the verification

From the repository root in PowerShell (never paste `.env` contents into shared logs):

```powershell
python -m pytest -q
python -m pytest -m unit -q
python -m pytest -m integration -q
ruff check .
ruff format --check .
python scripts/doctor.py
python scripts/smoke_providers.py
python scripts/smoke_ocr.py "https://www.instagram.com/reel/DdoX73hxjuE/" --video-file "C:\path\to\local-reel.mp4"
python scripts/run_eval.py --mode enrich --provider groq --golden evals/sample_golden.jsonl
python scripts/run_eval.py --mode enrich --provider gemini --golden evals/sample_golden.jsonl
docker compose config -q
```

Optional LightRAG companion (uses provider quota; never paste `.lightrag/.env` contents into logs):

```powershell
python scripts/lightrag_setup.py --install      # writes private .lightrag/.env, installs pinned server in .lightrag-venv
python scripts/lightrag_server.py --check
python scripts/lightrag_server.py               # terminal 1: loopback 127.0.0.1:9621
python scripts/lightrag_sync.py --dry-run       # terminal 2
python scripts/lightrag_sync.py
```

---

## 9. Data hygiene

- No secrets, API keys, Telegram tokens, `.env` contents, cookies, or private evaluation text appear in this report, its evidence files, or its screenshots. The doctor screenshot redacts the local username.
- The evaluation sample set (`evals/sample_golden.jsonl`) is invented, and its reports contain only aggregate metrics.
- The OCR smoke used a public marketing reel and a temp copy of the downloaded MP4 outside the repository; temporary frame folders are removed by the script.
- The bot preview screenshots use seeded sample rows (one of which mirrors the public reel's live Groq output) and are explicitly labelled as rendered previews, not live Telegram captures.
- LightRAG live verification used a temporary 3-reel synthetic sample database and state file outside the repository (invented reels), then cleared the generated sample graph data, inputs and logs from `.lightrag/`; `.lightrag-venv/` and `.lightrag/` are gitignored. `.lightrag/.env` remains locally with generated API key, JWT secret and WebUI password (plus provider keys referenced from the environment); none of its contents are printed by the scripts, included in this report, or tracked. The WebUI screenshot shows only the invented sample graph.

---

## 10. Phase 9 follow-up pass: provider expansion and LightRAG companion

This pass added the post-v1 Phase 9 scope to `TASKS.md` (T9.1–T9.5) and implemented T9.1–T9.4; T9.5 is owner-gated on a real library and quota run. The final gate after this pass is **224 passed**, `ruff check .` clean, and `ruff format --check .` reporting 117 files already formatted. No core behavior regressed.

### 10.1 Provider expansion (T9.1)

- **Request overrides.** `ProviderConfig` gained `extra_body: dict`; `LLMProviderClient` accepts `extra_body` and `fallback_models`. It sends the mapping through the OpenAI SDK's top-level `extra_body` argument (the SDK rejects unknown top-level keyword arguments) and, when `fallback_models` is non-empty, merges it as `extra_body["models"]` for OpenRouter. Empty overrides are omitted entirely. Runtime, `smoke_providers.py`, `run_eval.py`, and `smoke_ocr.py` pass the configured override (the OCR smoke reads it with `getattr(..., "extra_body", {})` so minimal fake configs still work).
- **OpenRouter.** Replaced the placeholder with `nvidia/nemotron-3.5-lightning:free`, fallback `nvidia/nemotron-3.5-super-vl:free`, and `extra_body.reasoning: {enabled: false}`. The previously reported HTTP 401 is gone in live smoke (all four cloud providers now validate).
- **NVIDIA.** Added provider `nvidia` at `https://integrate.api.nvidia.com/v1` using `NVIDIA_API_KEY`, model `nvidia/nemotron-3.5-super-vl-120b-a12b`, with `extra_body.chat_template_kwargs.enable_thinking: false`. `llm.order` is now `[groq, gemini, openrouter, nvidia]`; Ollama remains the optional placeholder entry skipped by the smoke.
- **Doctor.** `scripts/doctor.py` now derives expected provider key environment names from `config.yaml` (including `NVIDIA_API_KEY`) instead of a hardcoded list.
- **Live results.** `python scripts/smoke_providers.py`: Groq valid (2402 ms), Gemini valid (1458 ms), OpenRouter valid (1855 ms), NVIDIA valid (1629 ms), Ollama skipped (placeholder). A realistic enrichment probe through the real config loader, `LLMProviderClient`, and `postprocess` returned valid JSON from OpenRouter (5019 ms) and NVIDIA (3294 ms), both with a career category, deadline `2026-12-27`, and high confidence.
- **Probing findings.** Free reasoning models spent their token budget on reasoning/thinking and returned empty content (`EMPTY_CONTENT`, `finish_reason=length`) even with 2000-token caps; that is why the request overrides disable thinking. Free model availability is volatile (one candidate rejected the reasoning override with HTTP 400, others returned HTTP 429), so the config is model-specific and `scripts/smoke_providers.py` should be repeated after any model change. NVIDIA also offers a smaller `nano-omni` variant that returned unparseable JSON in probing. These are live notes, not automated tests. OpenRouter/NVIDIA have not yet been scored on the private golden set (T8.6 remains owner-gated).

### 10.2 Optional LightRAG companion (T9.2, T9.3)

- **Isolation.** `lightrag-hku[api]==1.5.8` is installed only in gitignored `.lightrag-venv/`; it is not declared in `pyproject.toml`, and the core bot, worker, database, and default tests never import it. Runtime configuration, data, inputs, logs, and sync state live under gitignored `.lightrag/`.
- **Configuration (`scripts/lightrag_setup.py`, `src/reelbrain/lightrag/setup_env.py`).** Generates `.lightrag/.env` with `HOST=127.0.0.1`, `PORT=9621`, defaults to Gemini LLM (`gemini-2.5-flash`) and Gemini embeddings (`gemini-embedding-001`, 1536 dims), plus three generated secrets: `LIGHTRAG_API_KEY`, `TOKEN_SECRET`, and a WebUI password in `AUTH_ACCOUNTS=admin:<password>`. `--provider openrouter|nvidia|gemini` and `--model` select another configured LLM binding (embeddings still use Gemini, so `GEMINI_API_KEY` is required). Re-running preserves the existing env unless `--force` is passed. Scripts print only non-secret settings and never print generated credentials. Conservative settings for free tiers: `MAX_ASYNC_LLM=2`, `MAX_PARALLEL_INSERT=1`, `EMBEDDING_BATCH_NUM=16`, `LLM_TIMEOUT=240`, `ENTITY_EXTRACTION_USE_JSON=true`, `LIGHTRAG_DEFAULT_UI=webui`, local JSON/NetworkX/NanoVectorDB storage.
- **Launcher (`scripts/lightrag_server.py`).** `--check` validates the installed executable; startup refuses any `HOST` other than loopback (`127.0.0.1`, `localhost`, `::1`), launches `lightrag-server` from `.lightrag-venv` with `.lightrag/.env` injected into the child environment, forces UTF-8 IO on Windows, and forwards termination.
- **Incremental sync (`scripts/lightrag_sync.py`, `src/reelbrain/lightrag/sync.py`).** Reads `data/reelbrain.db` read-only, formats each reel deterministically as Markdown, uses `file_source=reelbrain-reel-<id>.md`, and stores SHA-256 hashes in `.lightrag/sync_state.json` (atomic temp-file replace). Dry-run writes nothing and makes no requests. New reels are inserted and polled to `processed`; unchanged reels are skipped; changed reels delete the old LightRAG document (retrying `busy`) and insert the new content; HTTP 409 source conflicts are recovered by listing/deleting the stale server document; `failed` documents are reported and never recorded in state; polling timeouts and 401/403/HTTP/connection errors produce clear messages.
- **Live verification (2026-12-25).** Server `/health` returned 200 (`auth_mode: enabled`, `webui_available: true`, version `1.5.8`, 44 OpenAPI paths). Against a temporary synthetic sample DB outside the repository:
  - Sync run 1 (`--limit 1`): reel 1 inserted; run 2: reel 1 unchanged, reels 2 and 3 inserted; editing reel 2's summary: reel 2 updated (old document deleted, content reinserted). All 3 documents reached `processed` with 1 chunk each (1383–1491 chars).
  - Graph: 15 entity labels listed; `/graphs?label=16GB+GPU` returned 6 nodes / 5 edges; the WebUI Knowledge Graph showed 3 documents, 14 nodes, 11 edges.
  - Query: `POST /query` in `mix` mode returned context containing the seeded `TCS NQT`, `December 27`, `27 Dec`, and `Ninja` facts, and its answer cited `reelbrain-reel-1.md`.
  - WebUI: headless Chrome logged in as `admin` at `/webui/`, listed the 3 processed documents, and captured the Knowledge Graph page to [`docs/screenshots/08-lightrag-graph.png`](screenshots/08-lightrag-graph.png).
  - Cleanup: the sample server, headless browser, temporary sample DB/state, and the generated sample graph data under `.lightrag/{data,inputs,logs}` were removed/cleared; `.lightrag/.env` remains private and gitignored, and no temp data lives in `data/`.

### 10.3 Tests and documentation (T9.4)

- `tests/unit/test_lightrag.py` adds **19** offline tests: env defaults/generated secrets, OpenRouter/NVIDIA bindings, explicit errors, preservation vs `--force`, env-file quoting round-trip, install/launch commands, setup and server CLI secret redaction, deterministic Markdown, read-only SQLite loading with filters, state round-trip/validation, insert/skip/update sync, full mode/state loss/conflict recovery, failed documents and polling timeout, dry-run no-write, pagination/busy delete retry, client auth/HTTP errors, scriptable transport behaviour, and sync CLI dry-run/missing key/fake transport.
- Provider/doctor/config tests add **5** tests: `extra_body` and fallback `models` are not top-level kwargs, no `extra_body` when absent, real SDK serializes `extra_body` fields in request JSON, doctor key detection follows configured order, and default config has working order plus reasoning overrides. Total suite: **224 passed** (220 unit, 3 integration, 1 marker-less).
- Docs synced: `README.md` (requirements, keys, provider chain, LightRAG quickstart and troubleshooting, status), `ARCHITECTURE.md` (provider list, overrides, directory layout, new §17 LightRAG isolation/sync/limits), `PRD.md` (FR-14, FR-76, non-goals, risk table, assumptions), `TESTING.md` (§4.5 override tests, §4.12 LightRAG offline tests, gate note), `TASKS.md` (Phase 9 tasks and evidence), `HANDOFF.md` (state, procedures, T9.5 checklist), and this report.
- `pyproject.toml` `[tool.ruff] extend-exclude` skips `.lightrag` and `.lightrag-venv`; `.gitignore` already ignored them.

### 10.4 Follow-up fixes

| # | File | Problem found | Fix | Test |
|---|---|---|---|---|
| 8 | `src/reelbrain/lightrag/setup_env.py` | LightRAG's startup `check_env_file()` requires a `.env` file in its working directory; an initial `lightrag.env` name produced a "No .env file found" warning | Named the private file `.lightrag/.env` and updated setup/launcher/sync references | `tests/unit/test_lightrag.py` env round-trip, setup/launch, and sync CLI tests |
| 9 | `src/reelbrain/lightrag/setup_env.py` | Re-running setup against an existing env derived the provider only from `LLM_BINDING`, which is `openai` for OpenRouter/NVIDIA and could not tell them apart | `_provider_from_existing` matches base URL + model against `config.yaml` before falling back to `LLM_BINDING` | `test_create_environment_preserves_secrets_unless_forced`, OpenRouter/NVIDIA binding tests |
| 10 | `scripts/smoke_ocr.py` | After provider overrides were added, minimal fake configs without `extra_body` raised `AttributeError` in three OCR smoke tests | Read the override with `getattr(provider_config, "extra_body", {})` | `tests/unit/test_smoke_ocr.py` (5 passed) |

### 10.5 Not verified / remaining for Phase 9

- **T9.5:** full-library LightRAG sync and free-tier quota tuning on the owner's real database. Gemini's free tier (~8 requests/minute, 150 requests/day) is the default bottleneck; a larger library may need multiple runs or `--provider openrouter`/`nvidia`. Procedure in `HANDOFF.md` → "Manual T9.5 procedure".
- **Docker-based LightRAG** is not implemented or tested (no Docker daemon here); only the isolated `.lightrag-venv` launcher path is verified.
- The LightRAG sync state is local; if the LightRAG data directory is wiped while the state file survives, re-sync with `--full` or delete `.lightrag/sync_state.json`.

---

## 11. Phase 10 follow-up pass: alternative download backends

This pass added the post-v1 Phase 10 scope to `TASKS.md` (T10.1–T10.3) and implemented all three tasks. `yt-dlp` remains the default; optional `instaloader` retries failed worker downloads, `gallery-dl` is selectable as an alternative worker backend, and `python -m reelbrain download` is a gallery-dl companion CLI. Final gate: **292 passed**, `ruff check .` clean, `ruff format --check .` reports **121 files already formatted**, and `python scripts/doctor.py` reports **14 PASS / 2 WARN**. No core behavior regressed; live Instagram downloads remain owner-gated.

### 11.1 Configurable backends and automatic instaloader fallback (T10.1)

- **Settings (`src/reelbrain/config.py`, `config.yaml`).** `PipelineConfig` gained `download_backend: Literal["yt-dlp", "gallery-dl"] = "yt-dlp"`, `instaloader_fallback: bool = True`, `gallerydl_sleep_request_s: str = "5.0-8.0"` (validated as positive seconds or an ordered low-high range), `gallerydl_destination: str = "./data/downloads/instagram"`, and `gallerydl_archive_file: str = "./data/downloads/archive.txt"`. Invalid backends and sleep ranges raise `ConfigError`; matching keys were added to `config.yaml`.
- **Download adapters (`src/reelbrain/worker/downloaders.py`).** New typed `DownloadError(reason)` with shared helpers: `failure_reason`, `shortcode_from_url`, `validate_sleep_request`, `normalize_profile_username`, `load_netscape_cookies`, `build_worker_gallerydl_command`, `build_gallerydl_command`, `run_gallerydl_command`, `find_video_file`, `download_with_ytdlp`, `download_with_gallerydl`, and `download_with_instaloader`.
  - yt-dlp keeps its `worst[ext=mp4]/worst` command and passes both browser and file cookie flags when configured (existing behavior preserved).
  - The worker gallery-dl command uses `-d <job_dir> --sleep-request <range> <url>` with `--cookies` preferred over `--cookies-from-browser` and **no** download archive (the temp job dir is deleted and retries must re-download). Nested output is located recursively by video suffix and non-zero size.
  - On a primary `DownloadError` with `instaloader_fallback: true`, the worker lazily imports instaloader, loads only Instagram-domain cookies from a Netscape `cookies.txt` into the session (plus `X-CSRFToken` from `csrftoken`), calls `Post.from_shortcode(loader.context, shortcode)`, and streams `post.video_url` to `<job_dir>/<shortcode>.mp4`. It uses `sleep=True`, limited connection attempts, and maps rate-limit/login/forbidden/not-found/connection/timeout errors to typed reasons; partial files are removed and cookie values are never logged or included in errors. A successful primary download with no video (image-only post) returns `MediaResult(False, False, 0)` without triggering fallback or ffmpeg.
- **Media step (`src/reelbrain/worker/extract.py`, `pipeline.py`, `scripts/smoke_ocr.py`).** `extract_media` selects the primary backend, runs the fallback on `DownloadError`, and always removes the temp job dir. `make_media_step` and the OCR smoke read the new pipeline fields with `getattr` defaults so minimal fake configs keep working; runtime passes settings through `make_media_step`. Existing cleanup and error-wrapping behavior is preserved.
- **Optional extra (`pyproject.toml`).** New `[download]` extra pins `instaloader==4.16.1` and `gallery-dl==1.32.23`; neither is a core dependency and neither is imported by default tests or core runtime.

### 11.2 gallery-dl companion CLI (T10.2)

- **Implementation (`src/reelbrain/download_cli.py`, `src/reelbrain/__main__.py`).** `python -m reelbrain download` accepts exactly one of a Reel URL, `--input-file FILE`, or `--profile USERNAME`, plus `--cookies`, `--cookies-from-browser`, `--destination`, `--archive`, `--sleep-request`, and `--config`. Defaults come from `pipeline.gallerydl_*` and `pipeline.cookies_*` via `load_config`. Validation rejects zero/multiple modes, non-http(s) URLs, missing input/cookie files, invalid profile names, and invalid sleep ranges with exit code `2`; runtime/tool failures return `1`; success returns `0`. Errors and help never echo cookie contents.
- **Command construction.** Always passes `-d <destination> --download-archive <archive> --sleep-request <range>`; single URL appends the URL, `--input-file` appends `--input-file <path>`, and `--profile` normalizes the username and appends `-o include=posts,reels,highlights` plus `https://www.instagram.com/<username>/`. Exported `cookies.txt` (`--cookies`) is always preferred over `--cookies-from-browser`; destination and archive parent directories are created before running.
- **Top-level CLI.** `download` is listed in `python -m reelbrain --help`; `__main__.main` returns an `int` and only calls `raise SystemExit(main())` under `__main__`, preserving import-based tests. `download` arguments are delegated before the top-level parser (see §11.4).

### 11.3 Doctor, tests, documentation, and gate (T10.3)

- **Doctor (`scripts/doctor.py`).** Optional checks report `PASS  gallery-dl` via `shutil.which("gallery-dl")` (avoiding the slow `--version` call) and `PASS/WARN  instaloader` via `importlib.util.find_spec`. They never affect the exit code; required checks are unchanged.
- **Tests.** The new `tests/unit/test_downloaders.py` (49 tests) and `tests/unit/test_download_cli.py` (10 tests), together with extended config, doctor, OCR smoke, media-step, and existing media-extraction tests, cover all 13 cases in `TESTING.md` §4.13: yt-dlp pass/fail, automatic fallback, disabled fallback, both-fail cleanup, gallery-dl backend command/archive omission/nested video, image-only post, cookie parsing and non-echo, fake instaloader adapter error mapping, CLI command construction/precedence/validation/exit codes, config defaults/validation, and step/smoke wiring. All new tests are offline with fake runners/sessions/module and temp dirs.
- **Docs synced.** `README.md` (requirements, optional extra, config keys, new download section with single/batch/profile examples, backup/download troubleshooting, status), `ARCHITECTURE.md` (stack, tree, config keys, §6.2/§6.2.1 flow and CLI, error matrix, privacy, future-backend notes), `PRD.md` (FR-18/FR-19 and Instagram risk row), `TESTING.md` (§4.13 13 cases, boundary row), `TASKS.md` (Phase 10 tasks ticked with verification notes), `HANDOFF.md` (status, evidence, owner-gated checks, commands), and this report.
- **Gate run 2026-12-26 (Windows PowerShell, Python 3.12.1):**
  - `python -m pytest -q` → **292 passed** in 21.82 s; `-m unit` → 288 passed, 4 deselected; `-m integration` → 3 passed, 289 deselected; `-m "not unit and not integration"` → 1 passed, 291 deselected.
  - `python -m ruff check .` → all checks passed; `python -m ruff format --check .` → 121 files already formatted.
  - `python scripts/doctor.py` → 14 PASS (Python, ffmpeg, yt-dlp, SQLite FTS5, data directory, Telegram getMe, allowed user ID, cloud provider key, Ollama configured, RapidOCR, Groq transcription key, gallery-dl, instaloader, working-set memory), 2 WARN (sqlite-vec fallback; Ollama placeholder).
  - `python -m reelbrain download --help` lists all download flags; `python -m reelbrain download` with no mode exits `2` with `provide exactly one of a Reel URL, --input-file, or --profile`; `python -m reelbrain --help` lists `download`. Installed optional tools in the host Python: `gallery-dl 1.32.23` (`gallery-dl --version`), `instaloader 4.16.1` (API signature inspected).

### 11.4 Implementation fixes and notes

| # | Area | Problem found | Fix | Test |
|---|---|---|---|---|
| 11 | `src/reelbrain/__main__.py` | Putting `nargs=argparse.REMAINDER` in the `download` subparser still let the top-level parser reject option-like args (`--profile`, `--cookies`) as unrecognized | Delegate `argv[:1] == ["download"]` to `download_cli.main(argv[1:])` before building the top-level parser; keep `download` listed for `--help` | `test_main_cli_delegates_download_arguments`, `test_download_cli_*` |
| 12 | Tests (`test_doctor.py`, `test_download_cli.py`) | Calling `run_checks()` or `load_config()` with defaults loaded the real repo `.env` into `os.environ`, breaking a later LightRAG test that expects a missing key | Monkeypatch `doctor.load_dotenv` / `download_cli.load_config` in those tests so unit tests remain isolated | Full-suite pass; `test_setup_cli_reports_without_leaking_secrets` |
| 13 | Cookie fixture (`test_downloaders.py`) | Netscape format requires the domain flag (`TRUE`/`FALSE`) to match a leading dot; a host-only `i.instagram.com` row with `TRUE` made `MozillaCookieJar` reject the file | Fixture computes the flag from the domain | `test_load_netscape_cookies_filters_to_instagram_domains`, `test_download_with_instaloader_streams_video_with_cookies` |

### 11.5 Not verified / remaining for Phase 10

- **Live Instagram downloads are owner-gated.** No real account cookies were used and no Instagram download request was made. The installed tools' flags/API were checked locally, but live behavior depends on the owner's cookies, IP, and Instagram rate limits/challenges. Procedure: `HANDOFF.md` → "Manual live download check (optional, owner-gated)".
- **Docker** was not rebuilt (no daemon here). The Dockerfile installs `.[local]`; the optional `download` extra is not bundled in the image, so gallery-dl/instaloader are unavailable inside the stock container unless the image is extended.
- **Existing open items unchanged:** T7.4, T8.6, and T9.5 remain owner-gated on real data/quota; M4/M5 UAT and the one-week soak remain pending. The default test suite remains network-free; optional tools are not needed for core behavior.

---

## 12. Live end-to-end verification pass: worker, memory, and LightRAG WebUI (2026-12-26)

This pass exercised the real runtime against one public Instagram reel (`https://www.instagram.com/reel/DgzvGflJa-g/`, shortcode `DgzvGflJa-g`) using the local `data/reelbrain.db`. The pass fixed seven defects exposed by live execution (below), then re-ran the gates: **299 passed**, `ruff check .` clean, `ruff format --check .` — **122 files already formatted**, and `python scripts/doctor.py` — **15 PASS / 1 WARN** (only the optional Ollama model placeholder). No credentials, cookie values, `.env` contents, or private data are reproduced here.

### 12.1 Live worker run

- **Command and state.** `python -m reelbrain worker` ran with the real `config.yaml`/`.env`, Groq transcription and enrichment, `data/reelbrain.db`, and the local media directory. Reel id 1 (`DgzvGflJa-g`) and job id 1 went from queued through retries to `jobs.status='done'`, `attempts=5`, `finished_at='2026-12-26T08:11:26Z'`.
- **Observed pipeline outputs.** Media extraction succeeded on the final attempt after the yt-dlp download failed and the automatic `instaloader` fallback ran; ffmpeg/OCR and Groq transcription produced a 1232-character transcript and 105-character OCR text; Groq enrichment returned title `Train Your Mind to Persist Through Pain and Setbacks`, category `productivity`, `llm_provider='groq'`, a 239-character summary, tags, key points, action items, and `source_language='English'`. The vector index held 1 row in `reels_vec`, and the Telegram card step executed without error on the completed attempt.
- **Metadata limitation.** yt-dlp metadata extraction failed with Instagram's login/rate-limit response (`Requested content is not available, rate-limit reached or login required`), so `author`, `caption`, `upload_date`, and `duration_s` remain `NULL` and the reel is stored with `processing_state='partial'`. The successful transcript, OCR, enrichment, vector index, and card are retained. After the pipeline fix in §12.4, a metadata-only failure no longer triggers a retry loop; the job completed as `done`. `processed_at` was backfilled to the job's actual `finished_at` after the live run, because the timestamp field was added to the pipeline in this pass.
- **Download fallback.** yt-dlp metadata and media acquisition remain login-gated on this host; `instaloader` anonymous fallback succeeded for media only. Supplying valid local session cookies is required to fill the remaining metadata fields.

### 12.2 Memory and search

- **Vector backend.** `sqlite_vec` 0.1.9 is importable and loaded through `reelbrain.db.connection.connect`; `create_backend` selected `SqliteVecBackend` and `SELECT vec_version()` returned `v0.1.9`. The `reels_vec` virtual table contained 1 row for reel 1, and a vector `knn` query returned `(1, 0.8026)`.
- **Search behavior.** Keyword FTS5 queries `quitting` and `resilience` returned reel 1; a query with no match (`mantra`) returned no rows. Four hybrid queries (`train your mind`, `quitting pain`, `perseverance daily habits`, `cat:productivity mindset`) all returned reel 1 in 1.54 s total. The embedder used the cached local `BAAI/bge-small-en-v1.5` model (384 dimensions) in 5.15 s in a fresh process instead of stalling on a Hub check (~173.82 s measured before the local-first fix), with online download as fallback.
- **Bot runtime wiring.** `python -m reelbrain bot` stayed alive through a 20-second smoke window; the runtime now injects a partial `hybrid_search` (embedder + vector backend) into Telegram `bot_data` so plain-text `/find`/search does not call `hybrid_search` without its required keyword arguments. This is covered by offline unit tests; a live Telegram text search was not sent.

### 12.3 LightRAG live sync, query, and WebUI

- **Server.** `python scripts/lightrag_server.py` served `http://127.0.0.1:9621` (`/health` 200: `status=healthy`, `auth_mode=enabled`, `core_version=1.5.8`, `api_version=0355`, `webui_available=true`, WebUI title `ReelBrain Graph`). The loopback server was left running for inspection; no ReelBrain bot or worker process was left running.
- **Real-reel sync.** `python scripts/lightrag_sync.py --timeout 600 --poll-interval 5` inserted the first version of reel 1 and, after the real DB title changed on a later worker attempt, updated the same document (`doc-84816bc2e52215fb7c852235c1b38252`). The document status was `processed`, 1 chunk, and `.lightrag/sync_state.json` recorded its SHA-256. A follow-up `python scripts/lightrag_sync.py --dry-run` reported `reel 1: unchanged (reelbrain-reel-1.md)` and `1 reels (unchanged=1)`.
- **Graph API.** `/graph/label/list` returned 4 labels (`Mental Resilience`, `Mindset`, `Perseverance`, `Train Your Mind to Persist Through Pain and Setbacks`); `/graphs?label=*` returned 4 nodes and 4 edges (title node connected to Mindset, Perseverance, and Mental Resilience, plus the Mindset–Perseverance edge).
- **Grounded query.** `POST /query` in `hybrid` mode with `include_references=true` answered the question about training the mind to persist through pain and setbacks in 5.11 s, citing `[1]` mapped to `reelbrain-reel-1.md`.
- **WebUI visual proof.** Headless Edge logged in at `/webui/` with the credentials from private `.lightrag/.env` (username `admin`; password never printed or copied). The Documents page showed the single processed document (`Completed (1)`, 1 chunk, 2393 characters) and the Knowledge Graph page rendered `node: 4`, `edge: 4`, `Connected` with the reel title node wired to Mindset, Perseverance, and the fourth cluster. Screenshots: [`09-lightrag-live-documents.png`](screenshots/09-lightrag-live-documents.png) and [`10-lightrag-live-graph.png`](screenshots/10-lightrag-live-graph.png).

### 12.4 Defects found and fixed in the live pass

| # | File | Problem found | Fix | Test |
|---|---|---|---|---|
| 14 | `src/reelbrain/runtime.py` | `run_worker` passed the embedding model positionally to `Embedder`, whose constructor takes keyword-only `model_name`; startup raised `TypeError` | Pass `model_name=settings.embeddings.model` | `tests/unit/test_runtime.py::test_run_worker_wires_keyword_only_embedder` |
| 15 | `src/reelbrain/worker/pipeline.py` | The index step passed a `sqlite3.Row` to `embedder.embed`, which expects a dict with `.get`; indexing crashed after enrichment | Convert row with `dict(row)` before embedding | `tests/unit/test_worker.py::test_index_step_reads_sqlite_row_and_upserts_vector` |
| 16 | `src/reelbrain/search/embed.py` | The lazy embedder constructed `TextEmbedding` online-first, stalling ~174 s checking Hugging Face even when the model was cached | Try the cached local model first (`local_files_only=True`) and fall back to online download on `ValueError` | `tests/unit/test_embed.py::test_embedder_uses_cached_model_before_downloading` |
| 17 | `src/reelbrain/runtime.py` | `run_bot` never installed `bot_data["search"]`; search handlers calling `hybrid_search` fell back to missing required keyword arguments | Inject `partial(hybrid_search, embedder=..., vector_backend=create_backend(connection))` into `bot_data` | `tests/unit/test_runtime.py::test_run_bot_wires_hybrid_search_with_embeddings` |
| 18 | `src/reelbrain/search/vector.py` | `SqliteVecBackend.upsert` used `INSERT OR REPLACE` into the `vec0` table, raising `UNIQUE constraint failed on reels_vec primary key` on every retry after the first index | Delete the existing rowid and insert in the same transaction | `tests/unit/test_vector.py::test_sqlite_vec_backend_upsert_replaces_existing_row` |
| 19 | `src/reelbrain/worker/pipeline.py` | A metadata-only failure raised `RetryableError` after successful media/enrichment/index/card, re-downloading and re-sending cards on every retry; `processed_at` was never written | Track metadata failure separately, persist `processing_state='partial'` with successful enrichment, index and run the card once, complete the job without retry, and set `processed_at` | `tests/unit/test_worker.py::test_pipeline_metadata_failure_keeps_successful_enrichment_without_retry`; existing pipeline tests assert `processed_at` |
| 20 | `scripts/doctor.py` | The sqlite-vec probe called raw `load_extension("vec0")` and ignored the installed `sqlite_vec` Python package, reporting a false WARN while the worker used `SqliteVecBackend` | Reuse `reelbrain.db.connection._load_sqlite_vec` in the probe and close the probe connection | `tests/unit/test_doctor.py::test_sqlite_vec_probe_uses_package_loader` |

### 12.5 Final gate and remaining caveats

- **Gate run 2026-12-26 (Windows PowerShell, Python 3.12.1):** `python -m pytest -q` → **299 passed** in 33.17 s; `-m unit` → 295 passed, 4 deselected; `-m integration` → 3 passed, 296 deselected; `python -m ruff check .` → all checks passed; `python -m ruff format --check .` → 122 files already formatted; `python scripts/doctor.py` → 15 PASS / 1 WARN (only the optional Ollama placeholder; sqlite-vec now PASS).
- **Reel 1 remains partial by design** until Instagram metadata is fetched with valid session cookies (`author`, `caption`, `upload_date`, `duration_s` are empty). Its searchable summary, OCR, transcript, vector, card step, and LightRAG document all work.
- **Not verified in this pass:** a live Telegram text search/digest/reminder loop, live replies/callbacks with the restarted bot, Docker, the private golden/search sets (T8.6), a real backlog quota run (T7.4), a full-library LightRAG sync (T9.5), M4/M5 UAT, and the one-week soak. No worker or bot process was left running; the LightRAG server remains on `127.0.0.1:9621` for inspection.

## 13. Phase 11 Facebook Reels integration pass (2026-12-27)

This pass added Facebook Reels support on top of the existing Instagram pipeline. Public single Facebook Reels are handled by the existing capture, import, and worker paths; a separate optional Selenium-based collector discovers Reel URLs from a Facebook profile/page Reels tab. No new service, paid API, or schema migration was required.

### 13.1 What was implemented

- **URL parsing and normalization (`src/reelbrain/urls.py`).** Accepted Facebook URLs (case-insensitive, http/https, no credentials): `facebook.com/reel/<digits>`, `facebook.com/reels/<digits>`, `facebook.com/share/r/<code>`, `facebook.com/share/v/<code>`, `facebook.com/watch/?v=<digits>`, `facebook.com/video.php?v=<digits>`, `facebook.com/[user/]videos/<digits>`, and `fb.watch/<code>`. `share/...` and `fb.watch` URLs are resolved by following redirects with the existing share resolver (max depth 2). Reel/reels URLs canonicalize to `https://www.facebook.com/reel/<id>/`; watch/video/videos URLs canonicalize to `https://www.facebook.com/watch/?v=<id>`. Facebook shortcodes are namespaced `fb_<video_id>` to avoid collisions with Instagram shortcodes. Spoofed hostnames (for example `facebook.com.evil.com`) and malformed IDs are rejected. `extract_reels` merges Instagram and Facebook matches in text order and deduplicates by namespaced shortcode.
- **Capture, bot copy, and importer.** `capture_message` saves all supported Instagram and Facebook URLs in one transaction before acknowledging; Telegram startup/help/import copy now says "Instagram or Facebook". `importer.import_reels` accepts normalized `ReelURL` objects (used both by export-file import and `facebook-reels --import`), deduplicates by shortcode, inserts new reels with `source='import'`, and queues one priority-0 job per new reel.
- **Worker download and failure classification (`worker/downloaders.py`, `worker/extract.py`).** `yt-dlp` remains the default downloader and handles public single Facebook Reels; no vendored downloader is needed. The automatic `instaloader` fallback is skipped for non-Instagram URLs (`shortcode_from_url(url) is None`), so a Facebook failure propagates its original error. `failure_reason(stderr)` now classifies `unsupported_url` ("unsupported url"), `not_found` (404 / not found / does not exist), `private`, `blocked` (sign in, log in, login, bot, cookies), or `failed`.
- **Optional Facebook profile/page collector (`src/reelbrain/facebook_sync.py`, `facebook_cli.py`).** `python -m reelbrain facebook-reels <url>` normalizes a profile/page URL to its Reels tab (bare profile path → `/<name>/reels`; `profile.php`/`people` keep their query and gain `sk=reels_tab`; existing `reel`/`reels`/`videos` paths or `sk=reels_tab` are used as-is), starts Chrome with Selenium using a persistent profile at `--profile-dir` or `<data_dir>/facebook-chrome-profile`, pauses for manual Facebook login in that window (skipped with `--no-wait`), scrolls the Reels tab, and collects deduplicated canonical Reel URLs. Flags: `--csv PATH` (one URL per row, creates parent directories), `--import` (queue into `<data_dir>/reelbrain.db` via `import_reels`), `--limit N`, `--scroll-pause SECONDS` (default 3.0), `--max-scrolls N` (default 100), `--config PATH`. URLs print to stdout unless `--csv` or `--import` is given. Exit codes: `0` success, `1` runtime failure/no Reels, `2` invalid arguments/URL/config, `130` Ctrl+C. A URL that looks truncated after the profile id (for example a `profile.php?id=...` URL missing its `&sk=reels_tab` query because the shell split it) emits a warning and still gets the Reels tab added.
- **Optional extra and doctor.** `pyproject.toml` adds `facebook = ["selenium>=4.6"]`; `scripts/doctor.py` reports `selenium` as an optional check (`PASS` when installed, `WARN` when missing, never `FAIL`). Selenium is not installed in this environment.

### 13.2 Offline verification

- New `tests/unit/test_facebook_sync.py` and `tests/unit/test_facebook_cli.py` cover channel URL normalization (bare profile, trailing slash, `/reels`, query stripping, `profile.php`/`people` `sk=reels_tab`, invalid hosts/schemes/credentials/empty input, shell-truncation warning), Selenium availability/browser errors, scrolling and deduplication with fake drivers/clock, link extraction, persistent-profile path resolution, CSV/print/import modes, limit handling, config errors, and exit codes.
- Extended `tests/unit/test_urls.py`, `test_capture.py`, `test_downloaders.py`, `test_extract.py`, `test_importer.py`, and `test_bot_app.py` cover Facebook URL variants, share-link resolution, spoofed domains/credentials, `fb_` shortcode dedupe (including mixed Instagram + Facebook messages and variants `reel`/`watch`), the instaloader fallback suppression for Facebook, failure-reason mapping, import/queue behavior for normalized reels, and updated Telegram copy.

### 13.3 Live verification evidence

Public Facebook Reels were probed through the existing `yt-dlp==2024.12.23` without cookies or login:

| Probe | Result |
|---|---|
| `https://www.facebook.com/reel/636216875539019/` | Normalizes to `fb_636216875539019` / `https://www.facebook.com/reel/636216875539019/`; metadata author `Steven Bartlett`, upload date `2025-07-17`, duration `60.84` s; downloaded `video.mp4` of `1876018` bytes |
| `https://www.facebook.com/reel/1124406203414707/` | Normalizes to `fb_1124406203414707`; metadata author `Sonu Paswan`, upload date `2026-11-02`, duration `20.999` s |
| `https://www.facebook.com/share/r/1CGJMSBwjW/` | Share link resolves to `https://www.facebook.com/reel/1124406203414707/` |

No Facebook credentials, cookies, or Chrome profile data were requested, stored, logged, or committed. Pre-existing local media/transcripts under `data/` were left untouched.

### 13.4 Gate and owner-gated items

- **Gate run 2026-12-27:** `python -m pytest -q` → **390 passed** in 12.13 s; `python -m ruff check src tests scripts` → all checks passed; `python -m ruff format --check src tests scripts` → 126 files already formatted. (Historical `ruff check .` / `ruff format --check .` also cover the same files while excluding `.lightrag*` via `pyproject.toml`.)
- **Not verified live:** Facebook profile/page channel scraping through `facebook-reels` requires `selenium>=4.6`, Chrome, and manual Facebook login in the persistent Chrome window; it is owner-gated and covered offline with fake drivers/runners. Private, login-gated, or region-restricted Reels may still fail with typed `blocked` or `unsupported_url` reasons. Facebook's page structure, login prompts, and rate limits can change over time.

## 14. Ten-upgrade Telegram and library pass (2026-12-27)

This pass implemented ten requested ReelBrain upgrades across the bot, worker, storage, search, and optional integrations. All work is offline-tested; the real LightRAG full-library sync was also completed against the local database.

### 14.1 What was implemented

- **Grounded `/ask` with citations.** `qa.py` builds a numbered-source prompt and extractive fallback; `LLMRouter.answer` adds plain-text completion (`json_mode="none"`); `handlers_search.handle_ask` resolves `answerer` or `llm_router`, and `render_answer` renders numbered source citations with open buttons. Provider failures fall back to extractive answers.
- **Saved-file Telegram commands.** `artifacts.py` resolves reel ids, `r<id>`, and shortcodes; finds persisted videos/transcripts/metadata under `data/downloads/` and `data/transcripts/` with legacy `downloads/instagram/<shortcode>/` fallback and safe path checks. `handlers_files.py` implements `/video`, `/transcript`, and `/bundle` (ZIP with video, transcript, metadata sidecar, and reel metadata) with 50 MB refusal limits.
- **Automatic LightRAG incremental sync and `/sync`.** `lightrag/service.py` centralizes key/URL resolution, client construction, sync execution, and summaries; `scripts/lightrag_sync.py` uses it. `run_pipeline` gained an `after_index` hook; the runtime runs an incremental sync per indexed reel when `lightrag.enabled` and `lightrag.auto_sync` are true (failures logged, never fail the reel job). Bot `/sync [full]` runs sync in a worker thread and reports action counts; LightRAG config keys are validated in strict settings models.
- **`finance` and `news` categories.** Added to `config.yaml` and verified by config tests.
- **Telegram batch link progress.** Multi-link captures get one `import_batch` id; `import_progress` includes rows with `import_batch IS NOT NULL`; single-link acknowledgement text is unchanged; multi-link acknowledgements are edited in the background with complete/total, running, queued, and failed counts. `/status` shows the latest batch (including Telegram batches).
- **Richer exports.** `/export` with no argument keeps the tested SQLite snapshot behavior; `/export json|csv|ics|md` (aliases `markdown`, `obsidian`, `vault`, `ical`, `calendar`) builds JSON, CSV, RFC-style all-day `.ics` deadline events, or a Markdown/Obsidian vault ZIP with notes, category pages, and index. All exports remain bounded by the 50 MB check.
- **Media/transcript backups and `/storage`.** Nightly APScheduler job writes `reelbrain-media-<timestamp>.zip` with `downloads/`, `transcripts/`, and `manifest.json` (sizes and SHA-256), retaining `backup.media_keep` archives (default 7). `/storage` reports database, downloads, transcripts, backups, logs, and temp sizes plus free disk space.
- **Normalized language metadata and Hindi/Hinglish search.** `languages.py` normalizes names/locales (`English`->`en`, `Hindi`->`hi`, `Hinglish`->`hi-latn`, etc.); schema migration v4 rewrites legacy values on connect. `search/hindi.py` adds synonym groups and approximate Devanagari/Latin transliteration; FTS query construction expands query tokens so Latin queries match Devanagari transcripts and vice versa.
- **Always-on Windows operation and heartbeat alerts.** `heartbeat.py` records worker heartbeats in SQLite `kv` every `worker.heartbeat_interval_s` (default 60), exposes status formatting, and deduplicates stale/missing alerts in `kv`. `/status` includes heartbeat online/offline state (configured by `worker.heartbeat_alert_after_s`, default 300). The bot schedules a `worker-heartbeat` watch every 60 seconds that sends one Telegram alert per stale/missing episode. `scripts/install_windows_tasks.ps1` registers `ReelBrain-Bot`, `ReelBrain-Worker`, and optional `ReelBrain-LightRAG` tasks with logon triggers, restart-on-failure, no execution time limit, and `IgnoreNew`; `scripts/uninstall_windows_tasks.ps1` removes them. Both scripts pass PowerShell syntax validation.
- **Optional Facebook profile collector docs/scripts.** The existing `python -m reelbrain facebook-reels` collector and its options, exit codes, and owner-gated Selenium login flow remain documented in README and ARCHITECTURE; no credentials or cookies were requested or stored.

### 14.2 Live verification

- **Full-library LightRAG sync.** Against the running local server (`http://127.0.0.1:9621`, `/health` 200), `python scripts/lightrag_sync.py --full` synced reels 1-8 (`reel 1` updated; reels 2-8 inserted), then hit a Gemini embedding free-tier HTTP 429 while processing reel 9. An incremental `python scripts/lightrag_sync.py` after the rate-limit window skipped the 8 unchanged reels, updated reel 9, and inserted reels 10-12: `Synced: 12 reels (inserted=3, unchanged=8, updated=1)`. `.lightrag/sync_state.json` has 12 documents, all `status=processed`, and the server document list has 12 documents, all `processed` (sources `reelbrain-reel-1.md` through `reelbrain-reel-12.md`).
- **Real database migration.** Connecting with ReelBrain migrated `data/reelbrain.db` to schema version 4 and normalized language metadata to `en=3`, `hi=9`; reel 1 remains `processing_state='partial'` with its existing content intact.
- **Previous artifacts preserved.** Neither the pre-existing `data/media/DdoX73hxjuE.wav`, `data/transcripts/DdoX73hxjuE.{json,txt}`, nor `data/downloads/instagram/DgzvGflJa-g/` was modified by this pass.
- **Task Scheduler registration attempt.** Running `scripts/install_windows_tasks.ps1 -WithLightRAG` from this non-elevated shell returned `Access is denied` (`HRESULT 0x80070005`), so no tasks were registered here. The script and README document that registration requires an elevated ("Run as administrator") PowerShell window; `-StartNow` starts the tasks, and `uninstall_windows_tasks.ps1` removes them.
- **No secrets exposed.** No `.env` contents, LightRAG API key, WebUI password, Telegram token, or Facebook credentials were printed or committed. `.lightrag/` and `data/` remain gitignored.

### 14.3 Gate and caveats

- **Gate run 2026-12-27 (updated 2026-12-28):** `python -m pytest -q` -> **445 passed** in 13.82 s; `python -m ruff check src tests scripts` -> all checks passed; `python -m ruff format --check src tests scripts` -> 145 files already formatted. `test_extract.py` now also covers the `instaloader` metadata fallback used when yt-dlp Instagram metadata is login-gated.
- New offline test modules cover artifacts, exports, storage/media backup, QA and `/ask`, saved-file handlers, admin features (`/export` formats, `/storage`, `/sync`, heartbeat in `/status`), heartbeat and scheduled watchdog, language/Hindi search, LightRAG service, batch capture, and config additions.
- **Not live-verified:** Telegram handler interactions (`/ask`, `/video`, `/transcript`, `/bundle`, `/export`, `/storage`, `/sync`, batch progress edits) are covered by offline handler tests; Windows Task Scheduler tasks still need an elevated run to register; Gemini embedding quota can still pause large LightRAG syncs (resume with `/sync` or the sync script); live Facebook profile collection remains owner-gated on Selenium/Chrome/manual login.
