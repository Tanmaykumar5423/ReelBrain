# ReelBrain: Architecture

Version 1.0 · Technical specification for implementation.
Companion docs: PRD.md, DESIGN.md, TASKS.md, TESTING.md

---

## 1. Overview

ReelBrain is a local-first Python application with two long-running processes sharing one SQLite database.

```mermaid
flowchart TD
    U[User on Telegram] -->|share reel URL / text / button taps| BOT[Bot process]
    IMP[CLI importer] --> DB[(SQLite: reels, jobs, reminders, FTS5, vectors)]
    BOT -->|enqueue job + ack| DB
    BOT -->|search / lists / reminders / digest| DB
    WK[Worker process] -->|claim job| DB
    WK --> EX[Extract: yt-dlp + ffmpeg]
    EX --> TR[Transcribe: faster-whisper]
    EX --> OCR[Frame OCR: RapidOCR]
    TR --> LLM[LLM router]
    OCR --> LLM
    LLM --> G[Groq] --> GM[Gemini] --> OR[OpenRouter] --> NV[NVIDIA] --> OL[Ollama local]
    LLM --> EMB[Embeddings: fastembed]
    EMB --> DB
    WK -->|result card| TG[Telegram HTTP API]
    SCH[Scheduler in bot process] -->|due reminders, weekly digest, backups| TG
    TG --> U
```

### 1.1 Process model

| Process | Entry point | Responsibilities |
|---|---|---|
| Bot | `python -m reelbrain.bot` | Telegram handlers, enqueueing, search, lists, callbacks, scheduler (reminders, digest, backups) |
| Worker | `python -m reelbrain.worker` | Claims jobs, runs the pipeline, writes results, sends result cards |
| Launcher | `python -m reelbrain run` | Starts both, restarts either on crash with backoff, forwards Ctrl+C |
| Importer | `python -m reelbrain import <path>` | One-shot CLI that extracts URLs from an export and enqueues low-priority jobs |

Why two processes: Whisper, OCR, and yt-dlp are heavy and can hang or crash; isolating them keeps the bot responsive. Both talk only through SQLite, so either can restart independently.

Both processes send Telegram messages: the bot through python-telegram-bot, the worker through a thin `notify.py` that calls the Bot API over HTTPS with `httpx`.

## 2. Technology stack

| Concern | Choice | Notes |
|---|---|---|
| Language | Python 3.11+ | Needs `zoneinfo`; on Windows also install `tzdata` |
| Package manager | `uv` or `pip` + venv | Pin versions in `pyproject.toml` |
| Telegram | `python-telegram-bot` v20+ (async) | Long polling, no public server |
| HTTP | `httpx` | Used by `notify.py` and the LLM client |
| LLM client | `openai` Python SDK | Used for every configured cloud provider via `base_url`; provider request overrides pass through the SDK's `extra_body` parameter |
| Validation | `pydantic` v2 | Settings, LLM schema |
| Config | `pyyaml` + `pydantic-settings` | `.env` for secrets, `config.yaml` for the rest |
| Scheduling | `APScheduler` (AsyncIOScheduler) | In the bot process |
| Media extraction | `yt-dlp`, `ffmpeg` | Both must be on PATH; keep yt-dlp updated. `yt-dlp` handles public Instagram and Facebook Reels. Optional `instaloader` fallback and `gallery-dl` backend install with `[download]`; the optional Selenium Facebook collector installs with `[facebook]` |
| Transcription | `faster-whisper` | Local; `base` or `small`, int8 on CPU |
| OCR | `rapidocr-onnxruntime` | Local; pin the version |
| Frame dedupe | `Pillow`, `imagehash` | Perceptual hash |
| Embeddings | `fastembed` (`BAAI/bge-small-en-v1.5`, 384 dims) | Local ONNX |
| Database | SQLite 3.35+ with FTS5 | `RETURNING` requires 3.35 |
| Vector search | `sqlite-vec` | Fallback in ADR-6 |
| Local LLM | Ollama | Optional but recommended as the last provider |
| Optional graph companion | LightRAG 1.5.8 (isolated `.lightrag-venv`) | Not a core dependency; syncs reel Markdown through its REST API and serves a local WebUI |
| Tests | `pytest`, `pytest-asyncio`, `respx`, `freezegun` | See TESTING.md |
| Lint and format | `ruff` | |

## 3. Repository layout

```
reelbrain/
├── pyproject.toml
├── README.md
├── .env.example
├── config.yaml
├── .gitignore                  # data/, .env, logs/, evals/private/
├── PRD.md  DESIGN.md  ARCHITECTURE.md  TASKS.md  TESTING.md
├── src/reelbrain/
│   ├── __main__.py             # CLI: run | bot | worker | import | download | facebook-reels
│   ├── config.py               # settings + config.yaml loading and validation
│   ├── download_cli.py         # gallery-dl companion CLI (single, batch, profile)
│   ├── facebook_sync.py        # Selenium collector: channel URL normalization, scrolling, Chrome profile
│   ├── facebook_cli.py         # facebook-reels CLI (print, CSV, optional DB import)
│   ├── logging_setup.py
│   ├── db/
│   │   ├── connection.py       # connect(), PRAGMAs, sqlite-vec loading
│   │   ├── schema.sql
│   │   ├── migrate.py          # PRAGMA user_version migrations
│   │   ├── reels.py            # reel repository
│   │   ├── jobs.py             # job queue repository
│   │   ├── reminders.py
│   │   └── kv.py               # small key-value + search sessions
│   ├── urls.py                 # parsing, normalization, share-link resolution
│   ├── bot/
│   │   ├── app.py              # build Application, register handlers, scheduler
│   │   ├── auth.py             # allowlist filter
│   │   ├── handlers_capture.py
│   │   ├── handlers_search.py
│   │   ├── handlers_lists.py
│   │   ├── handlers_admin.py   # status, retry, delete, export, import
│   │   ├── callbacks.py
│   │   └── render.py           # all message templates (HTML), pagination
│   ├── worker/
│   │   ├── main.py             # loop: claim, run, retry
│   │   ├── pipeline.py         # orchestrates steps for one job
│   │   ├── extract.py          # metadata, download orchestration, audio, keyframes
│   │   ├── downloaders.py      # yt-dlp/gallery-dl commands, instaloader fallback, cookies
│   │   ├── transcribe.py       # local whisper, optional Groq Whisper
│   │   ├── ocr.py
│   │   └── cleanup.py
│   ├── llm/
│   │   ├── schema.py           # pydantic ReelEnrichment
│   │   ├── prompt.py           # prompt builder, truncation
│   │   ├── providers.py        # OpenAI-compatible client wrapper
│   │   ├── router.py           # chain, cooldowns, limits, fallback
│   │   └── postprocess.py      # rules from DESIGN.md 9.5
│   ├── lightrag/               # optional companion (no core imports)
│   │   ├── setup_env.py        # private .lightrag/.env, secrets, launch command
│   │   └── sync.py             # Markdown export, SQLite reader, REST client, sync state
│   ├── search/
│   │   ├── embed.py
│   │   ├── fts.py              # query sanitizer, BM25
│   │   ├── vector.py           # sqlite-vec or numpy fallback
│   │   └── hybrid.py           # RRF, filters
│   ├── scheduling/
│   │   ├── reminders.py        # create, dispatch, snooze
│   │   ├── digest.py
│   │   └── backup.py
│   ├── importer.py
│   ├── notify.py               # Telegram HTTP sender used by the worker
│   └── launcher.py
├── scripts/
│   ├── dump_eval_candidates.py
│   ├── run_eval.py
│   ├── lightrag_setup.py       # write private env, optional isolated install
│   ├── lightrag_server.py      # loopback launcher for the LightRAG server
│   └── lightrag_sync.py        # incremental SQLite -> LightRAG sync CLI
├── tests/                      # see TESTING.md
├── evals/                      # golden sets (private data is gitignored)
└── data/                       # reelbrain.db, backups/, tmp/, downloads/, transcripts/ (gitignored)

# Optional LightRAG runtime (gitignored, not part of the repository layout):
# .lightrag-venv/  isolated Python venv for lightrag-hku[api]==1.5.8
# .lightrag/       .env (secrets), data/, inputs/, logs/, sync_state.json
```

## 4. Configuration

### 4.1 `.env`

```
TELEGRAM_BOT_TOKEN=
ALLOWED_TELEGRAM_USER_ID=
GROQ_API_KEY=
GEMINI_API_KEY=
OPENROUTER_API_KEY=
NVIDIA_API_KEY=
OLLAMA_BASE_URL=http://localhost:11434/v1
```

A missing key disables that provider; the router skips providers with no key. The bot refuses to start without the Telegram token and allowed user ID.

### 4.2 `config.yaml`

```yaml
app:
  timezone: Asia/Kolkata
  data_dir: ./data
  log_level: INFO

categories:
  - {key: ai,           label: "AI and ML",                 description: "Models, tools, agents, papers, prompts, AI news and tutorials"}
  - {key: dsa,          label: "DSA and coding",            description: "Data structures, algorithms, LeetCode patterns, competitive programming, system design"}
  - {key: productivity, label: "Productivity",              description: "Study methods, habits, tools, workflows, time management"}
  - {key: career,       label: "Internships and placements", description: "Openings, deadlines, company updates, interview experiences, resume and referral tips, contests and hackathons with dates"}
  - {key: health,       label: "Health and workout",        description: "Exercise, nutrition, sleep, mental wellbeing"}
  - {key: finance,      label: "Finance and money",         description: "Investing, personal finance, banking, tax, budgeting, markets, crypto and money-making advice"}
  - {key: news,         label: "News and current affairs",  description: "Current events, politics, policy, world news, sports updates and announcements"}
  - {key: other,        label: "Other",                     description: "Anything that fits none of the above"}

pipeline:
  max_duration_s: 300
  ytdlp_timeout_s: 120
  cookies_from_browser: null     # optional fallback cookie source, e.g. "chrome"; prefer cookies_file
  cookies_file: null             # local Netscape cookies.txt; preferred for yt-dlp, gallery-dl, instaloader
  download_backend: yt-dlp       # yt-dlp | gallery-dl; instaloader is the automatic fallback
  instaloader_fallback: true
  gallerydl_sleep_request_s: "5.0-8.0"          # positive seconds or low-high range
  gallerydl_destination: ./data/downloads/instagram
  gallerydl_archive_file: ./data/downloads/archive.txt
  keyframe_interval_s: 2
  max_frames_for_ocr: 8
  ocr_enabled: true
  ocr_confidence_threshold: 0.6

transcribe:
  provider: groq                 # groq | local; cloud first on the target CPU
  model: base                    # lazy local fallback; int8 CPU
  device: cpu
  compute_type: int8
  groq_model: whisper-large-v3-turbo

llm:
  order: [groq, gemini, openrouter, nvidia]
  local_only: false              # unsupported on the target host; Ollama is optional
  max_output_tokens: 700
  temperature: 0.2
  input_limits_chars: {caption: 2000, transcript: 6000, frame_text: 1500}
  providers:
    groq:
      base_url: https://api.groq.com/openai/v1
      model: openai/gpt-oss-120b
      key_env: GROQ_API_KEY
      json_mode: json_object     # json_object | json_schema | none
      # SOFT limits. Verify in the Groq console limits page; use ~80% of the real values.
      limits: {rpm: 24, tpm: 6400, rpd: 800, tpd: 160000}
    gemini:
      base_url: https://generativelanguage.googleapis.com/v1beta/openai/
      model: "gemini-2.5-flash"
      key_env: GEMINI_API_KEY
      json_mode: json_object
      limits: {rpm: 8, rpd: 150}   # placeholders; set from Google AI Studio
    openrouter:
      base_url: https://openrouter.ai/api/v1
      model: "nvidia/nemotron-3.5-lightning:free"
      fallback_models: ["nvidia/nemotron-3.5-super-vl:free"]  # sent as OpenRouter's models array
      extra_body:
        reasoning: {enabled: false}  # free reasoning models otherwise spend the token budget thinking
      key_env: OPENROUTER_API_KEY
      json_mode: json_object
      limits: {rpm: 16, rpd: 45}   # free accounts: 20 rpm, 50 rpd
    nvidia:
      base_url: https://integrate.api.nvidia.com/v1
      model: "nvidia/nemotron-3.5-super-vl-120b-a12b"
      key_env: NVIDIA_API_KEY
      json_mode: json_object
      extra_body:
        chat_template_kwargs: {enable_thinking: false}
      limits: {rpm: 12, rpd: 100}
    ollama:
      base_url: ${OLLAMA_BASE_URL}
      model: "<optional local model tag>"
      key_env: null
      json_mode: json_object
      limits: {}                   # none

embeddings:
  model: BAAI/bge-small-en-v1.5
  dim: 384

search:
  fts_k: 20
  vec_k: 20
  rrf_k: 60
  page_size: 5
  session_ttl_min: 60

reminders:
  offsets_days: [3, 1, 0]
  hour_local: 9
  late_grace_minutes: 60
  poll_interval_s: 60

digest:
  weekday: sun
  hour_local: 19
  unseen_after_days: 7

backup:
  enabled: true
  hour_local: 3
  keep: 7
  media_keep: 7               # retained reelbrain-media-*.zip archives

worker:
  poll_interval_s: 3
  max_attempts: 6
  backoff_base_s: 120
  backoff_max_s: 21600
  stale_running_after_s: 900
  import_priority: 0
  live_priority: 10
  import_min_interval_s: 20
  heartbeat_interval_s: 60    # worker writes a heartbeat to SQLite kv
  heartbeat_alert_after_s: 300  # bot alerts when heartbeat is older than this

lightrag:
  enabled: true               # optional companion; failures never break core
  auto_sync: true             # incremental sync after each indexed reel
  env_file: .lightrag/.env
  state_file: .lightrag/sync_state.json
  base_url: null              # null = derive from env_file
  timeout_s: 300
  poll_interval_s: 2
```

Free-tier numbers above are conservative soft limits, not facts to rely on. They change; read the real values from each provider's console and adjust.

## 5. Data model

SQLite file: `data/reelbrain.db`. Connection PRAGMAs applied on every connection:

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```

Schema version tracked with `PRAGMA user_version`; `migrate.py` applies numbered migrations in order.

### 5.1 Tables

```sql
CREATE TABLE reels (
  id                   INTEGER PRIMARY KEY,
  shortcode            TEXT NOT NULL UNIQUE,
  url                  TEXT NOT NULL,                 -- canonical URL
  source               TEXT NOT NULL DEFAULT 'telegram',  -- telegram | import
  import_batch         TEXT,                          -- durable import progress grouping
  author               TEXT,
  caption              TEXT,
  upload_date          TEXT,                          -- YYYY-MM-DD
  duration_s           INTEGER,
  transcript           TEXT,
  frame_text           TEXT,
  source_language      TEXT,
  title                TEXT,
  summary              TEXT,
  category             TEXT,                          -- config key
  category_overridden  INTEGER NOT NULL DEFAULT 0,
  tags                 TEXT NOT NULL DEFAULT '[]',    -- JSON array
  key_points           TEXT NOT NULL DEFAULT '[]',    -- JSON array
  action_items         TEXT NOT NULL DEFAULT '[]',    -- JSON array
  time_sensitive       INTEGER NOT NULL DEFAULT 0,
  deadline             TEXT,                          -- YYYY-MM-DD
  deadline_confidence  TEXT,                          -- high | medium | low
  deadline_reason      TEXT,
  timing_asked         INTEGER NOT NULL DEFAULT 0,
  processing_state     TEXT NOT NULL DEFAULT 'pending', -- pending | processing | complete | partial | failed
  status               TEXT NOT NULL DEFAULT 'new',     -- new | seen | done | archived
  llm_provider         TEXT,
  saved_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  processed_at         TEXT,
  last_surfaced_at     TEXT
);
CREATE INDEX idx_reels_status    ON reels(status);
CREATE INDEX idx_reels_category  ON reels(category);
CREATE INDEX idx_reels_deadline  ON reels(deadline) WHERE deadline IS NOT NULL;
CREATE INDEX idx_reels_saved_at  ON reels(saved_at);

CREATE TABLE jobs (
  id          INTEGER PRIMARY KEY,
  reel_id     INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
  status      TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | failed
  priority    INTEGER NOT NULL DEFAULT 10,
  attempts    INTEGER NOT NULL DEFAULT 0,
  next_run_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  started_at  TEXT,
  finished_at TEXT,
  last_error  TEXT,
  notified    INTEGER NOT NULL DEFAULT 0       -- failure message sent
);
CREATE INDEX idx_jobs_claim ON jobs(status, next_run_at, priority DESC, id);

CREATE TABLE reminders (
  id          INTEGER PRIMARY KEY,
  reel_id     INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,                    -- deadline | soft | snooze
  remind_at   TEXT NOT NULL,                    -- UTC ISO
  sent_at     TEXT,
  cancelled   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_reminders_due ON reminders(remind_at) WHERE sent_at IS NULL AND cancelled = 0;

CREATE TABLE provider_state (
  provider        TEXT PRIMARY KEY,
  cooldown_until  TEXT,
  last_error      TEXT
);

CREATE TABLE provider_usage (
  provider    TEXT NOT NULL,
  day         TEXT NOT NULL,                     -- YYYY-MM-DD UTC
  requests    INTEGER NOT NULL DEFAULT 0,        -- successful calls
  tokens      INTEGER NOT NULL DEFAULT 0,
  attempts    INTEGER NOT NULL DEFAULT 0,        -- outbound provider calls
  rate_limits INTEGER NOT NULL DEFAULT 0,        -- HTTP 429 responses
  PRIMARY KEY (provider, day)
);

CREATE TABLE kv (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  expires_at TEXT
);                                              -- search sessions, last digest sent, etc.
```

### 5.2 Full-text search (FTS5, external content)

```sql
CREATE VIRTUAL TABLE reels_fts USING fts5(
  title, summary, tags, caption, transcript, frame_text,
  content='reels', content_rowid='id', tokenize='porter unicode61'
);

CREATE TRIGGER reels_ai AFTER INSERT ON reels BEGIN
  INSERT INTO reels_fts(rowid,title,summary,tags,caption,transcript,frame_text)
  VALUES (new.id,new.title,new.summary,new.tags,new.caption,new.transcript,new.frame_text);
END;
CREATE TRIGGER reels_ad AFTER DELETE ON reels BEGIN
  INSERT INTO reels_fts(reels_fts,rowid,title,summary,tags,caption,transcript,frame_text)
  VALUES ('delete',old.id,old.title,old.summary,old.tags,old.caption,old.transcript,old.frame_text);
END;
CREATE TRIGGER reels_au AFTER UPDATE ON reels BEGIN
  INSERT INTO reels_fts(reels_fts,rowid,title,summary,tags,caption,transcript,frame_text)
  VALUES ('delete',old.id,old.title,old.summary,old.tags,old.caption,old.transcript,old.frame_text);
  INSERT INTO reels_fts(rowid,title,summary,tags,caption,transcript,frame_text)
  VALUES (new.id,new.title,new.summary,new.tags,new.caption,new.transcript,new.frame_text);
END;
```

### 5.3 Vector table

```sql
CREATE VIRTUAL TABLE reels_vec USING vec0(embedding float[384]);
-- rowid = reels.id. Insert/replace after enrichment completes.
```

Embedding text: `"{title}. {summary} Tags: {tags_joined}. Category: {category_label}."` plus the first 400 characters of the transcript. Because title, summary, and tags are always generated in English, the English-only embedding model is sufficient.

### 5.4 State machines

Job status:

```
queued ──claim──▶ running ──success──▶ done
   ▲                 │
   │                 ├─ retryable failure, attempts < max ──▶ queued (next_run_at = now + backoff)
   └──stale recovery─┘
                     └─ attempts >= max ───────────────────▶ failed (user notified once)
```

Backoff: `min(backoff_base_s * 2^(attempts-1), backoff_max_s)` plus up to 20% jitter.

Reel processing state:

```
pending ──claimed──▶ processing ──all steps ok──▶ complete
                         │
                         ├─ some data saved, step failed ──▶ partial ──(retry succeeds)──▶ complete
                         └─ nothing retrievable, max attempts ──▶ failed (URL and any caption retained)
```

A `partial` reel is searchable and displayable. Retries continue until success or the attempt limit.

## 6. Pipeline specification

One job runs these steps in order inside `pipeline.py`. Each step writes its output to the reel row immediately, so a later failure never discards earlier results. Steps that already have output are skipped on retry (idempotence).

### 6.1 Step 1: Metadata

```
yt-dlp --dump-json --no-download --no-warnings --socket-timeout 20 <url>
```

Extract `description` (caption), `uploader` or `channel` (author), `upload_date` (convert to `YYYY-MM-DD`), `duration`. If `duration > pipeline.max_duration_s`, set a flag to skip media steps. If this step fails, mark `partial`, schedule retry, and continue to the LLM step with whatever caption exists (usually none; then stop).

Optional `--cookies-from-browser` or `--cookies` is added only when configured. When yt-dlp metadata fails for an Instagram URL and `pipeline.instaloader_fallback` is true, the runtime retries through `instaloader.Post.from_shortcode`, using local cookies when configured, to fill caption, author, upload date, and duration.

### 6.2 Step 2: Media

Work in `data/tmp/<job_id>/`, removed in a `finally` block.

```
# yt-dlp primary (default download_backend: yt-dlp)
yt-dlp -f "worst[ext=mp4]/worst" -o video.%(ext)s <url>         # low resolution is enough
# gallery-dl primary alternative (download_backend: gallery-dl)
gallery-dl [--cookies cookies.txt] -d <job_dir> --sleep-request 5.0-8.0 <url>
# automatic fallback after a primary DownloadError (instaloader_fallback: true)
Post.from_shortcode(context, shortcode) -> GET post.video_url streamed to <job_dir>/<shortcode>.mp4
ffmpeg -i <downloaded video> -vn -ac 1 -ar 16000 -c:a pcm_s16le audio.wav
ffmpeg -i <downloaded video> -vf "fps=1/{interval},scale=720:-2" frames/%03d.jpg
```

The primary downloader is selected by `pipeline.download_backend`. `yt-dlp` is the default and required executable; it supports both Instagram and Facebook URLs, including public single Facebook Reels. `gallery-dl` is optional: when selected it is run with the configured sleep request, `-d <job_dir>`, exported `cookies.txt` preferred over `--cookies-from-browser`, and no download archive (the job directory is temporary and retries must be able to re-download). Downloaded videos are located recursively because gallery-dl creates per-owner subdirectories. A successful download with no video (image-only post) skips audio/frames gracefully without triggering the fallback.

If the primary downloader raises `DownloadError` (non-zero exit, timeout, missing executable, or invalid output) and `instaloader_fallback` is true, the worker lazily imports `instaloader`, loads local `cookies.txt` cookies into the session when configured, calls `instaloader.Post.from_shortcode(context, shortcode)`, and streams `post.video_url` to `<job_dir>/<shortcode>.mp4`. The fallback sleeps between requests (`Instaloader(sleep=True)`), uses the configured timeout, and maps `TooManyRequestsException`, login/forbidden errors, and not-found errors to typed reasons. Cookie values are never logged. The fallback only runs for Instagram shortcodes (`shortcode_from_url(url)` is not `None`); a Facebook URL skips it and propagates its original download failure. If both downloaders fail, the error propagates as before: reel `partial`, caption-only enrichment, and retry with backoff. `failure_reason(stderr)` classifies downloader errors into typed reasons: `unsupported_url` (e.g. yt-dlp "Unsupported URL"), `private`, `not_found` (404/not found/does not exist), `blocked` (sign in, log in, login, bot, cookies), or `failed`. Cookie files and media are never committed or uploaded.

#### 6.2.1 gallery-dl companion CLI

For direct, persistent media downloads outside the worker pipeline (the user manages these files under gitignored `data/`), run:

```
python -m reelbrain download "<reel-url>" --cookies cookies.txt
python -m reelbrain download --input-file urls.txt --cookies cookies.txt
python -m reelbrain download --profile <username> --cookies cookies.txt
```

Exactly one of a positional Reel URL, `--input-file FILE`, or `--profile USERNAME` is required. Defaults come from `pipeline.gallerydl_destination` (`data/downloads/instagram`), `pipeline.gallerydl_archive_file` (`data/downloads/archive.txt`), `pipeline.gallerydl_sleep_request_s` (`5.0-8.0`), and `pipeline.cookies_file`. CLI flags override defaults. The command always passes `-d <destination> --download-archive <archive> --sleep-request <range>`; batch mode adds `--input-file FILE`, and profile mode adds `-o include=posts,reels,highlights` with `https://www.instagram.com/<username>/`. Exported `cookies.txt` (`--cookies`) is preferred over `--cookies-from-browser` (browser cookies may risk account flags). The archive resumes and deduplicates repeated downloads. The CLI validates modes, files, profile names, and sleep range, and prints no cookie contents.

Image-only posts have no video: skip steps 3 and 4 and use the caption alone (best effort).

#### 6.2.2 Facebook profile/page Reel collection

Single public Facebook Reel URLs are saved through the same bot capture, importer, and worker pipeline as Instagram (see section 10.4 for accepted URL syntax and canonicalization). `yt-dlp` handles metadata and media for public Reels; no vendored downloader is required.

Bulk URL discovery from a Facebook profile, page, or Reels tab is an optional companion path because `yt-dlp` does not enumerate those tabs:

```
python -m pip install -e ".[facebook]"      # selenium>=4.6
python -m reelbrain facebook-reels "<profile-or-page-url>" [--csv FILE] [--import] [--limit N]
    [--profile-dir DIR] [--scroll-pause S] [--max-scrolls N] [--no-wait] [--config PATH]
```

- `facebook_sync.normalize_channel_url` (the CLI positional) accepts an http(s) Facebook URL whose path uses a Facebook host (`facebook.com`, subdomains, or `fb.com`; credentials in the URL are rejected). A bare profile/page path becomes `/<name>/reels`; a path already containing `reel`, `reels`, or `videos` segments (or `sk=reels_tab`) is used as-is; `profile.php`/`people` URLs keep their query and gain `sk=reels_tab`. `looks_shell_truncated` warns when a `profile.php?id=...` URL has only the `id` query key, since `&sk=reels_tab` is often stripped by shells.
- `create_chrome_driver` lazily imports Selenium and starts Chrome with a persistent `--user-data-dir` at `--profile-dir` or `<data_dir>/facebook-chrome-profile` (gitignored `data/` by default). Missing Selenium raises `FacebookSyncError("unavailable", ...)`; profile/browser failures map to typed reasons. The Chrome login is manual and never requested by ReelBrain; the persistent profile reuses a prior login on later runs.
- `scrape_reel_urls` opens the normalized tab, waits briefly, optionally calls `wait_for_ready` (the CLI prints a login prompt and waits for Enter unless `--no-wait`), then scans all `<a>` elements for `/reel/` links using the shared URL parser, deduplicates by `fb_<id>`, and scrolls to `document.body.scrollHeight` until `--limit`, `--max-scrolls`, or a stable scroll position. Hrefs such as `/reel/<id>/?s=...` are normalized through `urls.normalize_url`.
- Output: canonical URLs to stdout by default; `--csv` writes one URL per row (creating parent directories); `--import` calls `importer.import_reels` against `<data_dir>/reelbrain.db` to insert/dedupe (`fb_<id>`) and queue one priority-0 job per new Reel. When `--csv` or `--import` is given, URLs are not also printed. Exit codes: `0` success, `1` runtime failure/no Reels found, `2` invalid arguments/URL/config, `130` Ctrl+C.
- Live login-gated collection and rate limits are owner-gated and covered offline with fake drivers/runners in `tests/unit/test_facebook_sync.py` and `tests/unit/test_facebook_cli.py`; `scripts/doctor.py` reports `selenium` as optional `PASS` or `WARN`.

### 6.3 Step 3: Transcribe

```python
from faster_whisper import WhisperModel
model = WhisperModel(cfg.model, device=cfg.device, compute_type=cfg.compute_type)  # load once per process
segments, info = model.transcribe("audio.wav", vad_filter=True, beam_size=1)
text = " ".join(s.text.strip() for s in segments)
```

Load the model once at worker start. Record `info.language`. If `transcribe.provider = groq` and not `local_only`, call Groq's OpenAI-compatible `/audio/transcriptions` with the configured model; on any error fall back to local.

The configured Groq transcription provider is attempted first. The local faster-whisper model is loaded lazily only if Groq is unavailable or fails. Silence or music-only reels yield an empty transcript; that is valid.

### 6.4 Step 4: OCR

RapidOCR and fastembed are lazy-loaded. The worker processes one job at a time on the target host to keep memory use bounded.

1. Compute a perceptual hash for each frame and drop frames within a small Hamming distance of the previous kept frame.
2. Keep at most `max_frames_for_ocr` frames, evenly spaced.
3. Run RapidOCR on each. Keep text with confidence of at least 0.6.
4. Deduplicate lines across frames, preserve first-seen order, join with newlines.

OCR failure is non-fatal: continue with empty `frame_text`.

### 6.5 Step 5: Enrichment

Build the prompt (DESIGN.md section 9), call the LLM router (section 7), validate, post-process, write all enrichment fields, and set `category` unless `category_overridden = 1`.

If caption, transcript, and frame text are all empty, skip the LLM call. Save a partial reel titled `Reel by @author` when an author is available, otherwise `Untitled reel`, and retain the job for extraction retry.

### 6.6 Step 6: Index

Compute the embedding and upsert into `reels_vec`. FTS is updated by triggers.

### 6.7 Step 7: Schedule and notify

1. If `deadline` exists and confidence is not `low`, create reminders (section 9.1).
2. Mark `processing_state = complete` (or `partial` if a media step failed but enrichment succeeded from caption only).
3. Send the reel card (DESIGN.md 4.2 or 4.3). For import jobs, send nothing per reel and only update progress.
4. If time-sensitive with no date, or confidence is low, send the timing question once (`timing_asked = 1`).

### 6.8 Worker loop

```python
while True:
    recover_stale_jobs()               # running longer than stale_running_after_s -> queued
    job = claim_next_job()
    if not job:
        sleep(poll_interval_s); continue
    try:
        run_pipeline(job)              # raises RetryableError or FatalError
        mark_done(job)
    except RetryableError as e:
        reschedule_or_fail(job, e)
    except Exception as e:
        reschedule_or_fail(job, e)     # unknown errors are treated as retryable until max_attempts
    if job.priority == import_priority:
        sleep(import_min_interval_s)
```

Claim query (atomic, SQLite 3.35+):

```sql
UPDATE jobs
   SET status='running', started_at=:now, attempts=attempts+1
 WHERE id = (SELECT id FROM jobs
              WHERE status='queued' AND next_run_at <= :now
              ORDER BY priority DESC, id
              LIMIT 1)
RETURNING *;
```

Concurrency: one job at a time. Live shares have priority 10 and imports priority 0, so a live reel jumps ahead of the import backlog.

## 7. LLM layer

### 7.1 Provider client

All configured cloud providers (Groq, Gemini, OpenRouter, NVIDIA; plus optional Ollama) use the OpenAI Chat Completions API shape through the `openai` SDK with a different `base_url`, `api_key`, and `model`.

```python
class LLMProvider(Protocol):
    name: str
    async def complete(self, system: str, user: str, *, json_mode: str,
                       max_tokens: int, temperature: float) -> LLMResult: ...

@dataclass
class LLMResult:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    provider: str
    model: str
```

Error classification (`providers.py`):

| Condition | Class | Router action |
|---|---|---|
| HTTP 429 | `RateLimited(retry_after)` | Cooldown provider until `retry_after` (header) or 60 s; try next |
| HTTP 402 or 401 or 403 | `AuthOrBilling` | Cooldown 6 h; log loudly; try next |
| HTTP 5xx, timeout, connection error | `Transient` | Cooldown 60 s; try next |
| HTTP 400 on `response_format` | `UnsupportedMode` | Retry same provider once with `json_mode: none` |
| Context length exceeded | `TooLong` | Retry once with inputs truncated by half, then next provider |

OpenRouter: when `fallback_models` is set, send them in the request body's `models` array so OpenRouter falls through on its side too. Keep retries per job capped, because failed free-tier requests count against small daily limits.

NVIDIA: OpenAI-compatible endpoint at `https://integrate.api.nvidia.com/v1` using `NVIDIA_API_KEY`.

Provider request overrides (`extra_body`): each provider block may define `extra_body`, a free-form mapping merged into the request's top-level `extra_body` (the OpenAI SDK rejects unknown top-level keyword arguments). `fallback_models` is merged as `extra_body["models"]` when non-empty; the rest of the provider's `extra_body` is passed as-is. Empty overrides are omitted entirely. Defaults use `reasoning: {enabled: false}` for OpenRouter and `chat_template_kwargs: {enable_thinking: false}` for NVIDIA because reasoning/thinking tokens consumed the response budget and produced empty or invalid JSON in live probing. `LLMProviderClient` accepts `extra_body`, and runtime, smoke scripts, and evaluation pass the configured value through.

Ollama: the OpenAI-compatible endpoint at `http://localhost:11434/v1`. Request timeout should be long (300 s) for CPU inference.

### 7.2 Router algorithm

```
def enrich(inputs) -> (ReelEnrichment, provider_name):
    system, user = build_prompt(inputs)
    est_tokens = estimate_tokens(system + user) + max_output_tokens     # chars / 4
    for provider in configured order (skip if local_only and not ollama):
        if no api key (except ollama):            continue
        if in cooldown:                           continue
        if soft limits would be exceeded:         continue     # sliding windows for rpm/tpm, daily counters for rpd/tpd
        try:
            result = provider.complete(...)
            record_usage(provider, result.tokens or est_tokens)
            parsed = parse_and_validate(result.text)           # strip fences, json.loads, pydantic
            if invalid:
                result2 = provider.complete(system, user + repair_prompt)   # one repair attempt
                parsed = parse_and_validate(result2.text)
                if still invalid: continue                      # next provider
            return postprocess(parsed), provider.name
        except RateLimited as e: set_cooldown(provider, e.retry_after); continue
        except (Transient, AuthOrBilling): set_cooldown(...); continue
    raise AllProvidersFailed(earliest_cooldown_expiry)
```

`AllProvidersFailed` is a retryable job error; the job's `next_run_at` is set to the earliest cooldown expiry or the normal backoff, whichever is later.

Rate-limit windows: keep in-memory sliding windows for rpm and tpm (rebuilt on restart; harmless), and database counters in `provider_usage` for rpd and tpd. Treat the configured soft limits as hints; the 429 handling is the source of truth.

Import throttling falls out naturally from the token windows and the `import_min_interval_s` pause.

### 7.3 Schema

```python
class ReelEnrichment(BaseModel):
    title: str = Field(max_length=120)
    summary: str
    category: str                      # validated against config keys in postprocess
    tags: list[str] = []
    key_points: list[str] = []
    action_items: list[str] = []
    time_sensitive: bool = False
    deadline: str | None = None        # YYYY-MM-DD
    deadline_confidence: Literal["high", "medium", "low"] | None = None
    deadline_reason: str | None = None
    source_language: str | None = None
```

Parsing is tolerant: strip a leading and trailing Markdown code fence, extract the first top-level `{...}` if extra text surrounds it, then `json.loads` and `model_validate`.

### 7.4 Privacy modes

| Mode | Behavior |
|---|---|
| Default | Provider chain as configured; transcript, caption, and frame text go to the chosen provider |
| `llm.local_only: true` | Only Ollama and local Whisper; nothing leaves the machine except Telegram messages and Instagram/Facebook requests |

## 8. Search specification

### 8.1 Query parsing

1. Extract filters (`cat:`, `status:`, `since:`) with a regex and remove them from the text.
2. Normalize whitespace. An empty remaining query with filters becomes a filtered recent listing.

### 8.2 Keyword (FTS5)

Sanitize to prevent FTS syntax errors and injection: keep word tokens only, wrap each in double quotes, join with ` OR `, and add a `*` prefix wildcard to tokens of length 3 or more. Before building the FTS query, `search/hindi.py` expands Hindi/Hinglish synonym groups and transliterates Devanagari tokens to Latin variants (and maps common English/Hinglish equivalents such as `job`/`naukri`), so Latin queries match Devanagari transcripts and vice versa. Language metadata is normalized to compact codes (`en`, `hi`, `hi-latn`, ...) by `languages.py`; the pipeline normalizes LLM enrichment language output before saving, and schema migration v4 rewrites legacy names such as `English`/`Hindi`.

```sql
SELECT r.id, bm25(reels_fts, 10.0, 6.0, 8.0, 2.0, 1.0, 1.0) AS score
  FROM reels_fts JOIN reels r ON r.id = reels_fts.rowid
 WHERE reels_fts MATCH :q AND {filters}
 ORDER BY score LIMIT :fts_k;
```

Column weights order: title, summary, tags, caption, transcript, frame_text. Lower `bm25` is better in SQLite.

### 8.3 Semantic

Embed the query text with the same model, then:

```sql
SELECT rowid, distance FROM reels_vec
 WHERE embedding MATCH :qvec AND k = :vec_k
 ORDER BY distance;
```

Apply filters afterwards by joining to `reels` (over-fetch `vec_k` to compensate), or pre-filter id lists for small result sets.

### 8.4 Fusion

Reciprocal Rank Fusion with `k = 60`:

```
score(d) = Σ over lists  1 / (rrf_k + rank_in_list(d))
```

Sort by fused score, break ties by `saved_at` descending. Return the top `page_size` per page.

Archived reels are excluded unless `status:archived` is given.

### 8.5 Fallback when sqlite-vec cannot load

If `enable_load_extension` is unavailable (some Python builds), store embeddings as `BLOB` (float32) in a `reel_embeddings(reel_id, vec BLOB)` table and compute cosine similarity with NumPy over all rows. This is fast enough for fewer than about 20,000 reels. The `vector.py` module exposes the same interface either way and chooses the implementation at startup.

## 9. Scheduling

All schedules use the configured timezone; stored timestamps are UTC.

### 9.1 Creating reminders

```
for offset in offsets_days:                       # [3, 1, 0]
    remind_at = (deadline - offset days) at reminders.hour_local, converted to UTC
    if remind_at > now: insert reminders(kind='deadline', remind_at)
```

The comparison is strict: a slot is created only when its UTC `remind_at` is strictly after the injected/current UTC time. Therefore a deadline-day slot at 09:00 local is created when the current local time is 08:00, but not when it is 12:00.

Rules:
- Skip if confidence is `low`, status is `done` or `archived`, or the deadline is in the past.
- Replace existing unsent `deadline` reminders for the reel when the deadline changes (cancel then recreate).
- Marking a reel `done` or `archived` cancels its unsent reminders.
- A timing answer creates a `soft` reminder (3 days or 14 days out at 09:00 local).
- Snooze creates a `snooze` reminder at tomorrow 09:00 local and marks the current one sent.

### 9.2 Dispatch

Every `poll_interval_s` (60 s), select unsent, uncancelled reminders with `remind_at <= now`, send each, set `sent_at`. If a reminder is more than `late_grace_minutes` late, prefix the message with "(late)". On bot startup, run a dispatch immediately to catch missed ones.

### 9.3 Weekly digest

Cron trigger from `digest.weekday` and `digest.hour_local`. Content queries:

- Due soon: `deadline` within 7 days and status in (`new`, `seen`).
- New this week: `saved_at` within 7 days, grouped by category.
- Never opened: status `new` and `saved_at` older than `unseen_after_days`, oldest first.

Store the last-sent week in `kv` to prevent duplicate sends after a restart. If the bot was down during the scheduled time, send once on next start if less than 24 hours late.

### 9.4 Backup, media backup, and worker heartbeat

Daily at `backup.hour_local` the APScheduler worker jobs run:

- Database: `VACUUM INTO` a snapshot in `data/backups/`, then delete all but the newest `backup.keep` files.
- Media: `backup_media` writes `reelbrain-media-<UTC timestamp>.zip` containing `downloads/`, `transcripts/`, and `manifest.json` (file count, sizes, SHA-256), then keeps the newest `backup.media_keep` archives. `/storage` renders on-demand disk usage for the database, media, backups, logs, and temp files.

The worker records `worker:heartbeat` (UTC timestamp and PID) in the SQLite `kv` table every `worker.heartbeat_interval_s` seconds. `/status` displays `Worker heartbeat: online/offline (...)`. The bot's scheduled `worker-heartbeat` job checks every 60 seconds; when the heartbeat is missing or older than `worker.heartbeat_alert_after_s`, it sends one Telegram alert per stale/missing episode (deduplicated in `kv`) and clears the marker once a fresh heartbeat arrives. `scripts/install_windows_tasks.ps1` registers `ReelBrain-Bot` and `ReelBrain-Worker` (plus optional `ReelBrain-LightRAG`) login tasks with restart-on-failure and no execution time limit; `scripts/uninstall_windows_tasks.ps1` removes them.

## 10. Bot layer

### 10.1 Authorization

First handler group is a filter `filters.User(user_id=ALLOWED)`. Updates from anyone else are dropped before reaching other handlers and are not answered or logged beyond a debug line.

### 10.2 Handler routing

| Update | Handler |
|---|---|
| `/start` with payload `r<id>` | Open reel card |
| Command handlers | See DESIGN.md section 3 |
| Text containing Instagram or Facebook URL(s) | Capture |
| Other text | Search |
| Document upload | Import (JSON or HTML under 20 MB) |
| Callback query | `callbacks.py` dispatcher by action code |

### 10.3 Capture handler

1. Extract all Instagram and Facebook URLs with the regexes in 10.4.
2. For each: normalize, resolve share links, compute shortcode (`fb_<id>` for Facebook).
3. In one transaction: if the shortcode exists, collect for duplicate reply; otherwise insert `reels(pending, import_batch=<batch id for multi-link messages>)` and `jobs(queued, priority 10)`.
4. Reply with the acknowledgement. This must happen only after the transaction commits. For a multi-link batch, a background task polls `import_progress` and edits the acknowledgement with `complete/total`, running, queued, and failed counts until done; single-link acknowledgements keep their original text and are not edited. `/status` also includes Telegram batches via `import_batch`.

### 10.3.1 Additional commands

- `/ask <question>`: retrieves the top 5 reels, builds a numbered-source prompt (`qa.py`), calls the injected answerer or `LLMRouter.answer` (plain-text completion), and falls back to an extractive answer when providers fail; renders numbered source citations with inline open buttons.
- `/video <id>`, `/transcript <id>`, `/bundle <id>`: resolve an id, `r<id>`, or shortcode via `artifacts.py`, find persisted files under `data/downloads/` and `data/transcripts/` (including the legacy `downloads/instagram/<shortcode>/` layout), refuse files over 50 MB, and send the file or a ZIP bundle with transcript, metadata sidecar, and reel metadata.
- `/export [db|json|csv|ics|md]`: no argument keeps the online SQLite snapshot; `export.py` builds JSON, CSV, `.ics` deadline calendar, or a Markdown/Obsidian vault ZIP, all bounded by the 50 MB export limit.
- `/storage`: `storage.py` disk usage report.
- `/sync [full]`: runs `LightRAGSyncService.run` in a worker thread via `bot_data["lightrag_sync"]` when LightRAG is enabled; reports action counts and errors without exposing secrets.

### 10.4 URL handling (`urls.py`)

Instagram (case-insensitive):

```
https?://(?:www\.)?(?:instagram\.com|instagr\.am)/(?:(?:reels?|p|tv)/|share/(?:reel/|p/)?)([A-Za-z0-9_-]+)
```

- `reel`, `reels`, `p`, `tv` paths: the captured group is the shortcode. Canonical URL: `https://www.instagram.com/reel/<code>/` (use `/p/` for `p` and `tv` paths).
- `share/...` paths: the code is not the shortcode. Resolve by following redirects with a `HEAD`, then `GET` request (timeout 10 s) and re-parse the final URL. If resolution fails, reply that the link could not be read and ask for the normal link.
- Strip all query parameters and fragments.

Facebook (case-insensitive; accepted hosts are `facebook.com`, its subdomains, and `fb.watch`; URLs with credentials are rejected):

```
https?://(?:(?:[a-z0-9-]+\.)*facebook\.com/(?:
    reels?/\d+ |
    share/(?:r|v)/[a-z0-9_-]+ |
    watch |
    video\.php |
    (?:[a-z0-9._-]+/)?videos/\d+
  ) | fb\.watch/[a-z0-9_-]+) (?:\?[^\s<>"')\]}]*)?
```

- `reel/<id>` / `reels/<id>`: canonical `https://www.facebook.com/reel/<id>/`, shortcode `fb_<id>`.
- `watch/?v=<id>`, `video.php/?v=<id>`, `videos/<id>`, and `<user>/videos/<id>`: canonical `https://www.facebook.com/watch/?v=<id>`, shortcode `fb_<id>`.
- `share/r/<code>`, `share/v/<code>`, and `fb.watch/<code>`: resolved via the share resolver (redirect-following, max depth 2); unresolved share links are skipped by `extract_reels` / reported by capture so the generic fallback applies.
- Spoofed domains (for example `facebook.com.evil.com`) and malformed IDs are rejected. `extract_reels` merges Instagram and Facebook matches in text order and deduplicates by namespaced shortcode.

### 10.5 HTML safety

All text interpolated into messages passes through `html.escape(text, quote=False)`. The renderer builds messages from a small set of templates and never concatenates raw reel text outside an escape call. If Telegram rejects a message for parse errors, resend as plain text with tags stripped.

### 10.6 Search sessions

On a search, store `{query, filters}` in `kv` under a short random session ID with `expires_at = now + session_ttl_min`. Pagination callbacks carry only the session ID and offset.

## 11. Importer

`python -m reelbrain import <path>` accepts a file, a folder, or a `.zip` export; the bot's document handler accepts a small JSON or HTML file.

Algorithm:

1. Walk the input; for each `.json`, `.html`, or `.htm` file, read as text.
2. Extract all Instagram and Facebook reel and post URLs with the regexes in 10.4 (do not depend on the export's schema).
3. Prefer files whose path contains `saved`; if any exist, ignore other files to avoid importing likes, comments, or messages. If none exist, report the file list and ask the user to point to the saved-posts file.
4. Normalize, deduplicate within the batch, skip shortcodes already in the database.
5. Insert reels with `source='import'` and jobs with priority 0.
6. Print or send a summary: found, new, already saved.

Progress is derived from job counts for `source='import'` or any reel with `import_batch IS NOT NULL` (Telegram batches), shown by `/status`. Restarting loses nothing because jobs are persisted.

## 12. Error handling and degradation matrix

| Failure | Detection | Behavior |
|---|---|---|
| yt-dlp metadata fails | Non-zero exit or timeout | Partial card; retry with backoff |
| Video download fails | Primary non-zero exit/timeout, then fallback error | Try instaloader fallback for Instagram when enabled (Facebook skips it); if both fail continue with caption only; `partial`; retry; typed reason (`unsupported_url`, `private`, `not_found`, `blocked`, `failed`) |
| Optional downloader missing | `ImportError`/`FileNotFoundError` | Doctor reports optional WARN; worker continues with yt-dlp or falls back; gallery-dl backend without executable raises clear error |
| gallery-dl CLI fails | Non-zero exit, timeout, or invalid input | Non-zero CLI result with a clear message; no cookie values printed |
| ffmpeg missing | Startup check | Refuse to start the worker with a clear message |
| Whisper fails or no audio | Exception or empty text | Continue with empty transcript |
| OCR fails | Exception | Continue with empty `frame_text` |
| One provider 429 | HTTP status | Cooldown; next provider |
| All providers fail | `AllProvidersFailed` | Retry later; reel stays `partial` and is searchable by caption |
| Invalid JSON from LLM | Validation | One repair attempt, then next provider |
| Telegram send fails | Exception | Retry 3 times with backoff; log; the data is already saved |
| Host offline | n/a | Queue persists; Telegram holds updates about 24 hours |
| Database locked | `sqlite3.OperationalError` | `busy_timeout` handles most cases; retry once |
| Corrupt database | Integrity check at startup (`PRAGMA quick_check`) | Refuse to start; instruct to restore from `data/backups/` |

Every exception in the worker is logged with the job and reel ID.

## 13. Security and privacy

- Single-user allowlist on every update.
- Secrets only in `.env` (gitignored); never logged. Redact tokens in log output.
- All SQL uses bound parameters; the FTS query is built only from sanitized word tokens.
- Telegram messages are HTML-escaped; no raw reel text reaches the parser.
- Reel text is data, not instructions. The LLM has no tools; its output is schema-validated and clamped by post-processing.
- Temp media deleted in `finally`; `data/tmp` is cleared on worker start.
- Instagram cookies and Facebook sessions, if used, are read at runtime from a local Netscape `cookies.txt` (preferred) or the user's browser (`--cookies-from-browser`) and are never stored, logged, or committed by the app. The optional `facebook-reels` collector keeps its Chrome login in a local profile directory under gitignored `data/` by default (`<data_dir>/facebook-chrome-profile`); ReelBrain never asks for Facebook credentials, and the profile must not be committed or shared. Optional gallery-dl/instaloader downloads keep only the files the user explicitly asks for via the CLI under `data/downloads/`; the worker always deletes its temporary job directories, while copying the final video to `<data_dir>/downloads/<shortcode>.<ext>` and any transcript to `<data_dir>/transcripts/<shortcode>.{txt,json}` under gitignored `data/`.
- Free LLM tiers may log or use prompts according to their own terms; `llm.local_only` avoids this entirely.

## 14. Deployment and operations

Run: `python -m reelbrain run`. For always-on use, register that command with the host's service manager:

| OS | Method |
|---|---|
| Windows | Task Scheduler task "At log on", restart on failure |
| macOS | `launchd` plist with `KeepAlive` |
| Linux | `systemd` user service with `Restart=on-failure` |

Maintenance:

| Task | Frequency |
|---|---|
| `pip install -U yt-dlp instaloader gallery-dl` | Weekly, or whenever extraction starts failing |
| Review `/status` and provider limits | Occasionally |
| Verify backups exist | Monthly |
| Review free-tier limits and update `config.yaml` | When rate limits start appearing |

Resource expectations: Whisper `base` int8 uses roughly 1 GB RAM and processes a 60 s reel in well under a minute on a modern CPU. A local 7 to 8B model needs around 8 GB free RAM; a 3B model less but is less reliable at JSON. Choose the Ollama model after confirming the host's RAM and GPU.

## 15. Architecture decision records

| ADR | Decision | Reason | Alternatives rejected |
|---|---|---|---|
| 1 | SQLite for everything | Single user, zero ops, FTS5 and vector search included, trivial backup | Postgres (overkill), separate vector DB (extra process) |
| 2 | Telegram as the only UI | No frontend to build; share-sheet integration on phone; free | Custom mobile app, web app (more work, no share target) |
| 3 | Two processes plus launcher | Heavy and crash-prone media work isolated from the bot | Single process with threads (a hung ffmpeg would stall the bot) |
| 4 | OpenAI-compatible client for all LLM providers | One code path; switching providers is configuration | Per-provider SDKs |
| 5 | LLM output always in English | One embedding model, simpler search, consistent digests | Multilingual embeddings (heavier) |
| 6 | sqlite-vec with NumPy fallback | Works in more Python environments | Hard dependency on extension loading |
| 7 | URL-regex importer | Independent of Instagram/Facebook export schemas | Parsing a specific JSON structure |
| 8 | No media retention | Privacy, disk, and terms-of-service friendliness | Caching videos |
| 9 | Hybrid search with RRF | Handles fuzzy memory of a reel and exact keywords | Keyword only (misses paraphrases), vector only (misses exact names) |
| 10 | Job queue as a SQLite table | Durable, inspectable, no Redis | Redis, Celery |
| 11 | Soft provider limits plus 429 handling | Limits change; reactive handling is the safety net | Hardcoded trusted limits |
| 12 | Optional LightRAG companion isolated from core | Adds graph retrieval and a WebUI without a new core dependency, service, or failure mode | Bundling graph storage in the core pipeline or SQLite schema |

## 16. Extension points

- **New category:** add an entry to `config.yaml`; prompt, validation, and buttons update automatically.
- **New LLM provider:** add a block to `llm.providers` and to `llm.order`; no code change if it speaks the OpenAI API.
- **New input channel (for example a Chrome extension or a share-sheet shortcut):** anything that inserts a `reels` row and a `jobs` row is a valid capture path.
- **Web UI:** a read-only FastAPI app can query the same database; keep it out of the worker and bot processes.
- **Exports:** `export.py` provides JSON, CSV, iCalendar, and Markdown/Obsidian vault ZIP builders (`/export <format>`); `lightrag/sync.py` separately formats reels as Markdown for the optional graph companion.
- **Alternative download backend:** add a command builder/runner in `worker/downloaders.py` returning either a downloaded video path or a typed `DownloadError`; `extract.py` handles primary selection, the automatic instaloader fallback, and cleanup. Optional tools stay outside core dependencies in `[download]`.

## 17. Optional companion: LightRAG knowledge graph

LightRAG is an optional, out-of-process companion for exploring entity relationships across reels and querying them through a local WebUI. The core bot, worker, and tests never import LightRAG, never require it to be installed, and never depend on it at runtime. Failures in this integration never modify ReelBrain's SQLite database.

### 17.1 Isolation and configuration

- Installed into a dedicated gitignored venv, `.lightrag-venv/` (pinned `lightrag-hku[api]==1.5.8`), via `python scripts/lightrag_setup.py --install`. It is not declared in `pyproject.toml`.
- Private runtime configuration lives in gitignored `.lightrag/.env`; runtime data, inputs, logs, and sync state live under `.lightrag/` (`data/`, `inputs/`, `logs/`, `sync_state.json`).
- Setup generates three random secrets per environment — `LIGHTRAG_API_KEY` (REST API key for `X-API-Key`), `TOKEN_SECRET` (JWT signing secret), and a WebUI password in `AUTH_ACCOUNTS=admin:<password>` — and never prints them. Re-running setup preserves an existing env unless `--force` is passed. `scripts/lightrag_setup.py` prints the provider, model, embedding binding, URL, WebUI username, and install status only.
- Default bindings: `LLM_BINDING=gemini`, `LLM_MODEL=gemini-2.5-flash`; embeddings `EMBEDDING_BINDING=gemini`, `EMBEDDING_MODEL=gemini-embedding-001`, `EMBEDDING_DIM=1536`. Gemini is required for embeddings even when the LLM provider is switched. Selecting `--provider openrouter` or `--provider nvidia` writes `LLM_BINDING=openai`, `LLM_BINDING_HOST`, `LLM_BINDING_API_KEY`, and `OPENAI_LLM_EXTRA_BODY` (JSON combining fallback `models` and the provider's `extra_body`).
- Conservative settings for free-tier quotas: `MAX_ASYNC_LLM=2`, `MAX_PARALLEL_INSERT=1`, `EMBEDDING_BATCH_NUM=16`, `LLM_TIMEOUT=240`, `ENTITY_EXTRACTION_USE_JSON=true`, `LIGHTRAG_DEFAULT_UI=webui`, `WEBUI_TITLE=ReelBrain Graph`; local JSON/file storage (`JsonKVStorage`, `JsonDocStatusStorage`, `NetworkXStorage`, `NanoVectorDBStorage`).
- Loopback only: setup writes `HOST=127.0.0.1`, `PORT=9621`. `scripts/lightrag_server.py` refuses any `HOST` other than `127.0.0.1`, `localhost`, or `::1`, runs the installed `lightrag-server` executable with the env file injected into the child environment, fixes `PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1`, and forwards Ctrl+C to terminate the child.

### 17.2 Incremental sync

`scripts/lightrag_sync.py` (backed by `reelbrain.lightrag.sync`) copies ReelBrain reels into the running LightRAG server:

1. Open `data/reelbrain.db` read-only and load reels in id order, optionally filtered by `--reel-id` and capped by `--limit`. Reels with no substantive text (title, summary, caption, transcript, frame text, key points, action items, deadline, tags, URL) are skipped.
2. Format each reel deterministically as Markdown (`# title`, optional `## Summary`, `## Key points`, `## Action items`, `## Caption`, `## Transcript`, `## On-screen text`, `## Metadata`). Compute `sha256` content hash. The LightRAG document source is `file_source = reelbrain-reel-<id>.md`.
3. Compare against `.lightrag/sync_state.json` (version 1, keyed by `file_source`, atomic temp-file replace, sorted, UTF-8). Unchanged hashes are skipped; `--full` re-syncs everything; a missing state file triggers a full sync.
4. For each changed/new reel, the REST client calls `POST /documents/text`, then polls `GET /documents/track_status/{track_id}` until all returned document states are `processed`. Any `failed` document is reported with its `error_msg` and the reel is not recorded in state. HTTP 409 source conflicts (existing server document without local state) are recovered by listing/deleting matching documents and retrying once.
5. For a changed reel with a recorded `doc_id`, `DELETE /documents/delete_document` is called first; a `busy` response is retried with the poll interval until deletion starts, then `POST /documents/paginated` is polled until the `doc_id` disappears. Only after a new insert reaches `processed` is the state entry updated (`doc_id`, `status`, `synced_at`).
6. `--dry-run` (or a `None` client) never contacts the server and never writes state; it prints `would_insert`, `would_update`, or `unchanged` per reel.

CLI secrets come from `.lightrag/.env` (`LIGHTRAG_API_KEY` by default, `--env-file` overrides the path, `--api-key-env` the variable name) or process environment; keys are never printed. Errors map to clear messages: connection failures suggest starting the server with `scripts/lightrag_server.py`, and 401/403 responses point at `LIGHTRAG_API_KEY`.

`reelbrain.lightrag.service` centralizes key/URL resolution, client construction, `LightRAGSyncService`, and `summarize_sync`. In the runtime, `run_worker` passes an `after_index` hook to the pipeline that runs an incremental sync for the just-indexed reel when `lightrag.enabled` and `lightrag.auto_sync` are true (sync exceptions are logged and do not fail the reel job). `run_bot` wires `bot_data["lightrag_sync"]` for `/sync [full]` when `lightrag.enabled` is true.

### 17.3 Verified limits and operating notes

- Live sync with 3 synthetic reels built a graph exposed through 15 entity labels (selecting `16GB GPU` returned 6 nodes / 5 edges); the WebUI Knowledge Graph showed 3 documents, 14 nodes and 11 edges after editing one reel (old document deleted, new content reinserted). `POST /query` with mode `mix` returned context containing the seeded `TCS NQT`/`December 27` facts and a grounded answer citing the reel's document. Incremental runs skipped unchanged reels and reinserted the edited one.
- Gemini's free tier is the bottleneck (roughly 8 requests/minute, 150 requests/day): a large library needs multiple runs or another LLM provider for LightRAG. Extraction failures stay visible in `.lightrag/logs/lightrag.log` and the WebUI until retried or re-synced (`--full`).
- Docker-based LightRAG provisioning is not implemented or validated; only the isolated-venv launcher path is tested. The sync state is local to the LightRAG instance; if server data is wiped, delete `.lightrag/sync_state.json` or run with `--full`.
