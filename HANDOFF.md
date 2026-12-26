# ReelBrain handoff

## Current task

No implementation task is open in code. All phases through Phase 8 are implemented, plus the post-v1 Phase 9 add-on (provider expansion and optional LightRAG companion) and Phase 10 add-on (alternative download backends: automatic instaloader fallback and gallery-dl worker backend/CLI). 52 of 55 TASKS.md items are checked. The final verification gate after the 2026-12-26 live end-to-end pass is green (299 tests, ruff clean, 122 files formatted; doctor 15 PASS / 1 WARN — only the Ollama placeholder). The real worker now processes a public reel through transcript/OCR/Groq enrichment/vector/card (stored `partial` because yt-dlp metadata is login-gated), live memory search runs on FTS5 + sqlite-vec, and LightRAG has synced that real reel with a grounded query and live WebUI evidence (`docs/PROJECT_REPORT.md` §12). Remaining unchecked items all need owner data or a live quota run: T7.4 (throttle tuning on the owner's real backlog), T8.6 (private 40-reel golden set and private search set), and T9.5 (full-library LightRAG sync and free-tier quota tuning). T7.3 (OCR), T9.1–T9.4, and T10.1–T10.3 were verified and checked on 2026-12-25/26; live Instagram metadata/downloads remain owner-gated (cookies/rate limits). The full status report, evidence, and screenshots are in `docs/PROJECT_REPORT.md`; aggregate sample-set reports are copied to `docs/evidence/`.

## Verified

- 2026-12-26 live end-to-end pass (`docs/PROJECT_REPORT.md` §12): real worker on `data/reelbrain.db` processed public reel `DgzvGflJa-g` (job id 1 `done`, attempts 5) through instaloader media fallback, ffmpeg/OCR, Groq transcription (1232 chars) and enrichment (title `Train Your Mind to Persist Through Pain and Setbacks`, category `productivity`, summary 239 chars), vector index (`reels_vec` 1 row), and Telegram card step; stored `partial` because yt-dlp metadata is login-gated (`author`/`caption`/`upload_date`/`duration_s` NULL). Live memory: FTS5 + `sqlite-vec` 0.1.9 (`SqliteVecBackend`, `knn` → `(1, 0.8026)`), FTS `quitting`/`resilience` → reel 1, 4 hybrid queries → reel 1 in 1.54 s, embedder cache-first 5.15 s (was ~173.82 s). LightRAG: real reel synced/updated (`doc-84816bc2e52215fb7c852235c1b38252`, `processed`, 1 chunk), dry-run unchanged, 4 labels / 4 nodes / 4 edges, hybrid `/query` answered grounded with citation to `reelbrain-reel-1.md` in 5.11 s, WebUI login and graph rendered (`docs/screenshots/09-lightrag-live-documents.png`, `10-lightrag-live-graph.png`). Fixes: runtime embedder keyword and bot search wiring, pipeline row-to-dict index and metadata-only no-retry + `processed_at`, embedder cached-first, sqlite-vec upsert replace, doctor sqlite-vec package-loader probe. Final gate: `pytest -q` 299 passed in 33.17 s (unit 295 passed / 4 deselected; integration 3 passed / 296 deselected); `ruff check .` clean; `ruff format --check .` 122 files; `doctor.py` 15 PASS / 1 WARN (Ollama placeholder; sqlite-vec PASS). LightRAG loopback server left running on `127.0.0.1:9621`; no ReelBrain bot or worker process left running.
- 2026-12-26 final gate after Phase 10: `python -m pytest -q` — 292 passed (unit 288 passed / 4 deselected; integration 3 passed; marker-less 1 passed); `ruff check .` all checks passed; `ruff format --check .` — 121 files already formatted. `tests/unit/test_downloaders.py` (49 tests) and `tests/unit/test_download_cli.py` (10 tests) cover the download backends and CLI offline with fake runners, a fake instaloader module/session, and temp dirs; config, doctor, OCR smoke, media-step, and media-extraction tests were extended. `python scripts/doctor.py` on 2026-12-26: 14 PASS (including optional `gallery-dl` and `instaloader` as PASS), 2 WARN (sqlite-vec unavailable with NumPy fallback; Ollama model placeholder). `gallery-dl --version` reports `1.32.23`; `instaloader` 4.16.1 API checked locally. `python -m reelbrain download --help` lists all flags; missing-mode invocation exits 2 with a clear error; `python -m reelbrain --help` lists `download`. No real Instagram download request was made.
- 2026-12-25 final gate after Phase 9: `python -m pytest -q` — 224 passed; `python -m pytest -m unit` — 220 passed, 4 deselected; `python -m pytest -m integration` — 3 passed, 221 deselected; marker-less `-m "not unit and not integration"` — 1 passed. `ruff check .` and `ruff format --check .` pass (117 files formatted; `[tool.ruff] extend-exclude` excludes `.lightrag` and `.lightrag-venv`). Default tests run without network; provider and LightRAG HTTP behavior is faked.
- `python scripts/doctor.py` on 2026-12-25: 12 PASS (Python 3.12.1, ffmpeg 9.0.2, yt-dlp 2024.12.23, SQLite FTS5 3.43.1, data directory, Telegram getMe, allowed Telegram user ID, configured cloud provider key, Ollama configured, RapidOCR, Groq transcription key, 82.5 MiB working set); WARN for sqlite-vec unavailable (NumPy fallback) and unfilled Ollama model placeholder. Expected cloud key env names are derived from `config.yaml`.
- Provider expansion live (2026-12-25): `python scripts/smoke_providers.py` — Groq valid (2402 ms), Gemini valid (1458 ms), OpenRouter valid (1855 ms), NVIDIA valid (1629 ms), Ollama skipped (placeholder). `llm.order: [groq, gemini, openrouter, nvidia]`; OpenRouter uses `nvidia/nemotron-3.5-lightning:free` with fallback `nvidia/nemotron-3.5-super-vl:free` and `extra_body.reasoning.enabled: false`; NVIDIA uses `nvidia/nemotron-3.5-super-vl-120b-a12b` at `https://integrate.api.nvidia.com/v1` with `extra_body.chat_template_kwargs.enable_thinking: false`. A realistic enrichment probe (real config loader + provider client + postprocess, real date objects) returned valid JSON from OpenRouter (5019 ms) and NVIDIA (3294 ms), both `category=career`, `deadline=2026-12-27`, confidence `high`.
- Optional LightRAG companion live (2026-12-25): pinned `lightrag-hku[api]==1.5.8` installed in gitignored `.lightrag-venv`; `.lightrag/.env` generated with `HOST=127.0.0.1`, port `9621`, generated REST API key/JWT secret, WebUI login (`admin`), and a generated WebUI password. Gemini LLM `gemini-2.5-flash`, Gemini embeddings `gemini-embedding-001` (1536 dims). `python scripts/lightrag_setup.py` printed no secrets; `python scripts/lightrag_server.py --check` passed; server `/health` returned 200 (`auth_mode: enabled`, `webui_available: true`, version 1.5.8, 44 OpenAPI paths). Sync against a temp 3-reel synthetic sample DB (outside the repo): first run inserted 1, second inserted 2 and skipped 1 unchanged, editing reel 2 produced `updated` (old document deleted, content reinserted); documents reached `processed`; `/query` (`mix`) context contained the seeded `TCS NQT`/`December 27` facts and the answer cited the seeded document; 15 entity labels listed, `/graphs?label=16GB+GPU` returned 6 nodes / 5 edges, and the WebUI Knowledge Graph rendered 3 docs / 14 nodes / 11 edges (screenshot `docs/screenshots/08-lightrag-graph.png`). Temp sample DB/state were outside the repo; sample graph files in `.lightrag/data`, `inputs`, and `logs` were cleared after verification. `.lightrag/.env` remains locally (gitignored) with real keys/secrets — never print, copy, or commit it.
- Earlier same-day evidence retained: T7.3 live evidence: `python scripts/smoke_ocr.py "<public reel url>" --video-file "<local mp4>"` (Groq provider) produced a title, grounded summary, category `career`, tags and language from OCR + transcript. An OCR-only run with caption and transcript empty (34 frames, 59 lines, 1532 chars) produced a grounded summary, category and tags. OCR settings kept: enabled true, `max_frames_for_ocr: 8`, `ocr_confidence_threshold: 0.6`, `keyframe_interval_s: 2` (16 frames / lower threshold added noise in tuning runs).
- T8.6 sample evaluation after prompt tuning (`evals/sample_golden.jsonl`, 5 invented reels): Groq and Gemini both score 1.000 on schema validity, category accuracy, time-sensitive F1, deadline precision and deadline recall, 0.000 false-deadline rate; p95 latency 1.46 s (Groq) and 2.90 s (Gemini). Gemini first scored 0.800 schema validity / 0.800 category accuracy because one call returned `deadline_confidence: 1.0` (a number); the prompt now states the string contract. Reports are in `docs/evidence/2026-12-25-groq.json` and `docs/evidence/2026-12-25-gemini.json` (aggregate only).
- Fixes made on 2026-12-25, each with a regression test: `worker/extract.py` `_default_runner` no longer forces `check=False` (callers passing `check=True` hit a duplicate-kwarg `TypeError`); `scripts/smoke_ocr.py` writes UTF-8 safely on cp1252 Windows consoles and now reads provider `extra_body` with `getattr(provider_config, "extra_body", {})` so minimal fake configs still work; `tests/unit/test_hybrid.py` seeds `saved_at` relative to now instead of hard-coded dates; `llm/prompt.py` states the JSON fields, allowed values and types; `bot/app.py` `/help` lists every registered command; `scheduling/digest.py` no longer renders `• •` double bullets or blank lines between every digest line; `pyproject.toml` declares `python-dotenv`, sets `asyncio_default_fixture_loop_scope`, and excludes `.lightrag*` from ruff. Phase 9 fixes: LightRAG env file named `.env` (not `lightrag.env`) because LightRAG's startup `check_env_file()` requires `.env` in its working directory; `_provider_from_existing` matches an existing env to a configured provider by base URL and model before falling back to `LLM_BINDING`; `extra_body` table added to `ProviderConfig`/`LLMProviderClient` and merged into the SDK request.
- Phase 10 fixes/notes (2026-12-26): `__main__.py` delegates `download` before the top-level parser because `argparse.REMAINDER` inside a subparser does not capture option-like tokens such as `--profile`; the new doctor check monkeypatches `load_dotenv` and the CLI config-error test monkeypatches `load_config` so unit tests never load the private repo `.env` into `os.environ`; Netscape cookie fixtures set the domain flag to match the leading dot. Optional `gallery-dl`/`instaloader` checks use `shutil.which` (no slow `--version` call) and `importlib.util.find_spec`; `make_media_step` and `scripts/smoke_ocr.py` read new pipeline settings with `getattr` defaults so minimal fake configs keep working.
- Original audited baseline commit: a7fe64d. Code source is the owner's repository; the working copy was later initialized on `main` and pushed to `https://github.com/Tanmaykumar5423/ReelBrain` with secrets and local data excluded.
- T8.1 adds `python -m reelbrain run`, `bot`, and `worker`; the supervisor independently restarts children with capped exponential backoff and stops children on Ctrl+C. Unit suite includes fake-process restart and shutdown coverage.
- Runtime composition wires SQLite, provider routing, lazy embedding/transcription, OCR media extraction, pipeline enrichment/indexing, and Telegram card delivery. Runtime media processing persists Groq/local fallback transcripts and detected language with OCR text; stale temporary job folders are cleared at worker startup. Bot runtime polls due reminders, schedules the weekly digest in the configured timezone, catches up due reminders on startup, and sends timing questions/deadline reminders after enrichment.
- T7.1/T7.2: importer walks files or zip, prefers saved-posts files, regex-extracts, normalizes, dedupes and enqueues at priority 0; CLI, small-document upload, `/status` progress and the 30-second edited progress message are implemented. Integration tests cover a 200-URL import, live-share priority and restart resumption.
- T8.2 adds `/retry`, `/delete` with confirmation/cancel, `/export` with a consistent online-backup snapshot and 50 MB limit, `/stats`, and expanded `/status` with job counts, recent provider usage/cooldown, and import progress.
- T8.3 validates `PRAGMA quick_check` on database startup and refuses corrupt databases with a backup restore hint; nightly APScheduler job uses `VACUUM INTO` and prunes to configured retention (default 7). Schema v3 records provider attempts and HTTP 429 counts by provider and UTC day; `scripts/provider_report.py` reports the rate-limited percentage without prompt data or credentials.
- T8.4 worker's permanent-failure callback sends `render_failure` once per reel, including when duplicate jobs fail; persistent SQLite KV prevents repeats after restart.
- T8.5 fails early with one-line actionable messages for missing ffmpeg, yt-dlp, invalid category/provider config, or no keyed cloud provider. Doctor prints the resolved ffmpeg path.
- T8.7 README covers setup, commands, troubleshooting, Windows Task Scheduler, macOS launchd, and Linux systemd user-service instructions (T8.7 was checked on README review; no clean-machine install was performed).
- Docker deployment files (`Dockerfile`, `compose.yaml`, `.dockerignore`) use a non-root Python 3.11 CPU image with ffmpeg and local optional model dependencies, persist app data and model cache in separate named volumes, mount config read-only and imports read-only, and declare no inbound ports. `.dockerignore` excludes `.env`, data, cookies, logs, and private evaluation files.
- Cookie support is optional and unset by default (`pipeline.cookies_file: null`); local-video mode in `scripts/smoke_ocr.py` bypasses Instagram metadata lookup (which can return HTTP 403 even with valid cookies).

## Unverified or blocked

- T7.4 must remain unchecked until the owner runs a real backlog import through `python -m reelbrain run` and `scripts/provider_report.py` and confirms fewer than 10% of LLM calls hit a rate limit. Local `config.yaml` values (Groq 24 rpm / 6400 tpm / 800 rpd / 160000 tpd; Gemini 8 rpm / 150 rpd; OpenRouter 16 rpm / 45 rpd; `worker.import_min_interval_s: 20`) are conservative defaults, not tuned against a real backlog.
- T8.6 must remain unchecked until the owner labels the private 40-reel golden set (TESTING.md section 6.1) under `evals/private/golden.jsonl`, runs `scripts/run_eval.py --mode enrich` for each provider, and runs the private 30-query search set. `evals/sample_golden.jsonl` is invented smoke data only (TESTING.md section 6.4 forbids using it as the private evaluation). OpenRouter and NVIDIA now pass the provider smoke and a realistic enrichment probe, so all four cloud providers can be included in that run; NVIDIA is an optional extra not required for v1.
- T9.5 (full-library LightRAG sync and quota tuning) must remain unchecked until the full real ReelBrain database is synced. One real reel (`DgzvGflJa-g`) was synced, queried, and rendered live in the WebUI on 2026-12-26 (report §12), but a full library has not been run. Default LightRAG extraction uses Gemini's free tier (~8 requests/minute, 150 requests/day); a large library may take multiple days or need `lightrag_setup.py --provider openrouter --force` (or `nvidia`) before re-syncing. Free OpenRouter/NVIDIA models are slower and their reasoning/thinking must stay disabled for JSON output; enabling thinking in probes produced empty content (`finish=length`) or unparseable output with the default response budget.
- Live Instagram metadata via yt-dlp is login/rate gated on this host (`Requested content is not available, rate-limit reached or login required`). The verified reel in `data/reelbrain.db` is `processing_state='partial'` with `author`, `caption`, `upload_date`, and `duration_s` empty, while transcript, OCR, enrichment, vector, Telegram card step, and LightRAG document succeeded. A metadata-only failure now saves the partial content and completes the job without retry; valid local session cookies are needed to fill metadata. `instaloader` anonymous fallback covers media only.
- Live Instagram downloads with the new backends are owner-gated and unverified here: no real account cookies were used and no live download request was made. `gallery-dl` 1.32.23 and `instaloader` 4.16.1 are installed in the host Python, their command flags/API were checked locally, and command construction, fallback, cookie parsing, error mapping, cleanup, and CLI exit codes are covered offline with fakes. To verify on your own machine/IP, install `.[download]`, export a local `cookies.txt`, and use a conservative `--sleep-request`; never share or commit cookies. Live behavior can be limited by Instagram rate limits, login challenges, or private/age-restricted posts.
- Docker-based LightRAG deployment is not implemented or tested; only the isolated `.lightrag-venv` launcher path is verified. Docker image build and `docker compose up` for ReelBrain remain unverified here (no daemon); only `docker compose config -q` passed earlier.
- No M4 UAT (D-1 through D-5) has been run against the live bot: real backlog through the bot, live share during import, restart mid-import, `/status` while active, and a live reminder/digest cycle. T7.3 was verified via the OCR smoke script, not through a full Telegram share.
- No M5 work has been run: no real child-kill restart test (D-6; supervisor verified with fake processes only), no overnight scheduled-backup check (D-7; unit-tested only), no live `/export` or `/delete` Telegram check (D-8/D-9), no failure-injection F-1–F-16, security SEC-1–SEC-10 or performance P-1–P-7 review (TESTING.md sections 8–10), and no one-week soak (D-10).
- Docker image build and `docker compose up` have not been run in this environment; only `docker compose config -q` was validated. Validate container startup on a machine with Docker Desktop/Engine before relying on it. The Dockerfile installs `.[local]`; the optional `download` extra (`instaloader`, `gallery-dl`) is not bundled in the image, so those optional features are unavailable inside Docker unless the image is extended.
- A full real Telegram schedule run (reminders, timing question, weekly digest delivery) remains unverified live.
- No `.env` contents, data, cookies, or private evaluation files were copied into `docs/`; screenshots contain only public/sample data, and the local username is redacted in terminal captures.

## Known gaps and doc mismatches

- Digest messages omit the DESIGN.md section 4.9 `[ Show unseen ] [ Show due ]` buttons, the 5-title-per-category cap and "+N more" suffix, and the "saved n days ago" suffix; category labels use raw keys (e.g. `ai`) rather than display names. Double bullets and extra blank lines were fixed on 2026-12-25.
- `scripts/run_eval.py` enrichment scoring maps provider errors to `None` without diagnostics, and it does not perform a schema-repair retry before scoring (TESTING.md section 6.3 mentions "at most one repair").
- M4 gate order still conflicts with runtime being T8.1 after M4; runtime is implemented, but M4 UAT D-1 through D-5 still must be run locally before declaring M4 complete.
- Integration coverage consists of three import-oriented tests; broader cross-process integration and M4 UAT remain owner-run.

## Commands

PowerShell, from the repository root:

    python -m pytest -m unit
    python -m pytest -m integration
    ruff check .
    ruff format --check .
    python scripts/doctor.py

Optional LightRAG companion (when wanted; consumes provider quota):

    python scripts/lightrag_setup.py --install
    python scripts/lightrag_server.py --check
    python scripts/lightrag_server.py
    # in a second terminal:
    python scripts/lightrag_sync.py --dry-run
    python scripts/lightrag_sync.py

Optional gallery-dl CLI and download backends (live downloads are owner-gated; install `.[download]` first):

    python -m pip install -e ".[download]"
    python -m reelbrain download --help
    python -m reelbrain download "https://www.instagram.com/reel/SHORTCODE/" --cookies cookies.txt
    python -m reelbrain download --input-file urls.txt --cookies cookies.txt
    python -m reelbrain download --profile creator_name --cookies cookies.txt

Never run smoke scripts, live download commands with real cookies, or LightRAG sync with real providers unless you intend to consume their quota or download media. Never print or share secrets, cookies.txt, `.lightrag/.env`, private eval contents, or local reel data.

## Manual T7.3 procedure

After confirming the chosen reel is public and has large, mostly text-only overlays, run:

    python scripts/smoke_ocr.py "https://www.instagram.com/reel/SHORTCODE/"

The command uses the first configured Groq, Gemini, OpenRouter, or NVIDIA provider with a local key and a non-placeholder model. It sends any configured provider request overrides (`extra_body`), prints the provider, title, summary, category, and tags; it does not print OCR input or credentials. If OCR finds no readable text, it skips the provider call. It deletes temporary media in its cleanup path.

Inspect whether the summary is grounded in the visible overlay. If it misses text, adjust only these config.yaml values and rerun: pipeline.max_frames_for_ocr (currently 8), pipeline.ocr_confidence_threshold (0.6), and pipeline.keyframe_interval_s (2). Keep OCR enabled. Record the reel result and chosen values locally; do not send captions or transcripts here.

## Manual T7.4 procedure and M4 exit

Read the actual free-tier limits in the Groq, Google AI Studio, OpenRouter, and NVIDIA provider consoles. Tune only the corresponding llm.providers.<provider>.limits values (Groq rpm/tpm/rpd/tpd, Gemini rpm/rpd, OpenRouter rpm/rpd, NVIDIA rpm/rpd) to conservative values below those limits, plus worker.import_min_interval_s (currently 20 seconds). OpenRouter and NVIDIA request overrides disable reasoning/thinking so free models return JSON within the response budget; keep them unless live probing shows otherwise.

Start the application runtime in one PowerShell window, then enqueue the owner's export in a second PowerShell window:

    python -m reelbrain import "C:\path\to\instagram-export"

After the jobs finish, report the same UTC date range with:

    python scripts/provider_report.py --since YYYY-MM-DD --until YYYY-MM-DD

Compare each provider's rate-limited percentage with its console limits. Adjust only llm.providers.groq.limits (rpm/tpm/rpd/tpd), llm.providers.gemini.limits (rpm/rpd), llm.providers.openrouter.limits (rpm/rpd), llm.providers.nvidia.limits (rpm/rpd), and worker.import_min_interval_s. Keep soft limits below the provider's actual free-tier limits. Repeat until the combined rate is under 10%. Do not mark T7.4 complete before that result.

M4 exit requires importer tests, I-4, UAT D-1 through D-5, and the TESTING.md section 14 criteria. D-5 can be checked with the OCR smoke command above; D-1 through D-4 need the bot/worker runtime.

## Manual T8.6 private evaluation

Candidate export (creates a private file and refuses to overwrite an existing one):

    python scripts/dump_eval_candidates.py --db data/reelbrain.db --output evals/private/golden_candidates.jsonl

Copy that file to `evals/private/golden.jsonl`, then label every `expected` object using the format in TESTING.md section 6.2. Start with 40 representative reels; include at least 10 time-sensitive, 8 explicit-date, 4 relative-date, 4 Hindi/Hinglish, 5 low-speech, and 5 ambiguous-category examples. Set `category`, `time_sensitive`, `deadline` (ISO date or null), `must_mention`, and optionally `acceptable_categories`. Keep all labels and source text local.

Run one provider at a time with the free configured keys:

    python scripts/run_eval.py --mode enrich --provider groq --golden evals/private/golden.jsonl
    python scripts/run_eval.py --mode enrich --provider gemini --golden evals/private/golden.jsonl
    python scripts/run_eval.py --mode enrich --provider openrouter --golden evals/private/golden.jsonl
    python scripts/run_eval.py --mode enrich --provider nvidia --golden evals/private/golden.jsonl

Each command makes real API calls and uses free-tier quota. It prints only aggregate metrics and stores aggregate reports in gitignored `evals/results/`. Do not run it against a paid key. Manually review 10 summaries for grounding and all Hindi/Hinglish outputs for English. To make a private search set, create `evals/private/search_queries.jsonl` with 30 JSONL records of the form `{"query":"that reel about asking seniors for referrals","relevant_ids":[12]}` using actual reel IDs; include 8 no-keyword-overlap queries and 5 exact-name queries. Run `python scripts/run_eval.py --mode search --db data/reelbrain.db --queries evals/private/search_queries.jsonl`; only query numbers and result IDs are printed for misses.

T8.6 metric thresholds and manual language/grounding reviews remain unverified until the private sets are created and provider runs are made. M5 additionally needs the failure/security/performance reviews, UAT D-6 through D-10, and the one-week soak.

## Manual T9.5 procedure: full-library LightRAG sync

1. Keep the ReelBrain database at `data/reelbrain.db`. In terminal 1, ensure `.lightrag/.env` is configured (`python scripts/lightrag_setup.py`) and installed (`--install` if needed), then start `python scripts/lightrag_server.py` and confirm `/health` responds at `http://127.0.0.1:9621/health`.
2. In terminal 2, plan without contacting the server: `python scripts/lightrag_sync.py --dry-run` (optionally add `--limit 10` or `--reel-id <id>` first).
3. Run `python scripts/lightrag_sync.py --timeout 900` and let it finish; each new or changed reel is inserted and polled until LightRAG reports `processed`. Failed documents are reported and are not written to `.lightrag/sync_state.json`, so a later run retries them.
4. Inspect the LightRAG WebUI (`http://127.0.0.1:9621/webui`, username `admin`, password in `.lightrag/.env`) or `.lightrag/logs/lightrag.log` for `failed` documents or quota errors. If Gemini's free-tier quota is the bottleneck and you want to switch the extraction LLM, stop the server, run `python scripts/lightrag_setup.py --provider openrouter --force` (or `--provider nvidia`; `--force` rotates the LightRAG API key/WebUI password/JWT secret), restart the server, and re-run the sync. Gemini is still required for embeddings.
5. Before ticking T9.5, confirm in the WebUI that all indexable reels are `processed` (or every error is understood), ask a sample question in Retrieval and confirm the answer is grounded in real reels, then run `python scripts/lightrag_sync.py --dry-run` again and confirm no new inserts are planned. Do not copy reel text or `.lightrag/.env` into the repo or report.

## Manual live download check (optional, owner-gated)

The offline tests cover command construction, fallback, cookie parsing, error mapping, and cleanup. Do this only on your own machine and IP with your own cookies; it consumes live requests and may hit Instagram rate limits.

1. Install the optional tools with `python -m pip install -e ".[download]"`, then run `python scripts/doctor.py`. Expected: `gallery-dl` and `instaloader` show `PASS` when installed, or `WARN` (not `FAIL`) when missing.
2. Export a local Netscape `cookies.txt` from your browser on a machine you control. Keep it gitignored; never paste, share, or commit it.
3. Try one public Reel with conservative pacing and an explicit destination/archive (paths are configurable in `config.yaml`):
   `python -m reelbrain download "https://www.instagram.com/reel/SHORTCODE/" --cookies cookies.txt --destination data/downloads/instagram --archive data/downloads/archive.txt --sleep-request 5.0-8.0`
   Expected: files are saved under `data/downloads/instagram/`, the archive file is created, a repeat run skips already-downloaded media, and no cookie values appear in output. Exit `2` means an argument/input-file problem; exit `1` means gallery-dl was missing, timed out, or failed.
4. Repeat with `--input-file urls.txt` (one URL per line) and `--profile username` (posts, reels, and highlights) only if you intend to download those posts. Keep batches small and leave `--sleep-request` conservative.
5. Optional worker check: temporarily set `pipeline.download_backend: gallery-dl` (or leave `yt-dlp` and pick a reel where it fails) in `config.yaml`, restart `python -m reelbrain run`, share a Reel, and confirm extraction completes or reports a typed download failure; then restore your preferred backend. Do not lower the sleep request or retry aggressively if Instagram returns rate-limit/login errors.

## Ordered M4/M5 machine checklist (Windows PowerShell)

### M4

1. In the project root with the venv activated, run `python scripts/doctor.py`, `python -m pytest -m unit`, `python -m pytest -m integration`, `ruff check .`, and `ruff format --check .`. Expected: tests and lint pass; fix any `FAIL` doctor item. Telegram check requires live network access.
2. Start `python -m reelbrain run` in PowerShell window 1. Expected: startup checks pass; bot and worker stay running.
3. In window 2 run `python -m reelbrain import "C:\path\to\your\instagram-export"`. Expected: import summary reports found/new/already saved counts. Share a live reel to the bot during import. Expected: live-priority job completes before remaining import work.
4. Restart the runtime while import jobs remain. Expected: no duplicate reels and queued work resumes. Send `/status` while work is active; expected: total, complete, queued, running, failed, and provider state are visible.
5. Send one public, overlay-only reel to the bot. Expected: useful summary based on visible text. If needed, run `python scripts/smoke_ocr.py "https://www.instagram.com/reel/SHORTCODE/"` and tune the OCR values noted above. Confirm it is searchable.
6. Once backlog calls finish, run `python scripts/provider_report.py --since YYYY-MM-DD --until YYYY-MM-DD` with the backlog's UTC dates. Expected: combined rate-limited calls are below 10%. Adjust only configured provider limits and `worker.import_min_interval_s`, then repeat if needed. M4 exit also requires importer tests and integration I-4 green.

### M5

1. Complete private golden/search labeling and provider evaluations in the T8.6 procedure above. Expected: category accuracy >=85%, deadline precision >=90%, schema validity >=98%, time-sensitive F1 >=0.85, deadline recall >=0.75, false-deadline rate <5%, and the manual language/grounding checks pass. Use free-tier keys only.
2. With `python -m reelbrain run` active, use Task Manager **Details** to identify each ReelBrain child Python process and end the bot child, then the worker child one at a time. Expected: each child restarts within seconds while the other remains active (D-6).
3. Leave the runtime active through the configured backup hour. Check `data/backups/` the next day. Expected: a valid new SQLite backup exists and no more than 7 backups remain (D-7).
4. In Telegram run `/export`; expected: the database file arrives if <=50 MB, otherwise a clear refusal. Run `/delete <id>`, choose **Cancel** once and verify the row remains, then repeat and choose **Yes, delete**; expected: the confirmed reel disappears from search/lists (D-8/D-9).
5. Review every failure-injection case F-1–F-16, security case SEC-1–SEC-10, and performance check P-1–P-7 in TESTING.md sections 8–10; record outcomes privately. Expected: each documented expected behavior holds and performance targets are recorded.
6. Run the application continuously for seven days, recording starts/stops and any manual action. Expected: no intervention except occasional yt-dlp updates, no lost jobs, no paid calls, and backups retain at most 7 copies (D-10). M5 exit requires all prior steps plus D-6 through D-10.

