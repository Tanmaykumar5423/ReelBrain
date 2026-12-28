# ReelBrain

ReelBrain is a personal Telegram bot that saves Instagram and Facebook reel links, extracts captions, audio transcripts, and on-screen text, then stores searchable notes in a local SQLite database. It supports hybrid search, deadline reminders, weekly digests, and importing a saved-post export.

The application is designed for one user and local storage. External calls are made only to Instagram/Facebook via yt-dlp (or Selenium for the optional profile collector), Telegram, and whichever free-tier AI providers you configure. No paid API is required. Provider free-tier limits can change; set conservative limits in `config.yaml` and check the provider's current console. Ollama is optional and is not installed or required. An optional companion integration can also sync reels into a local [LightRAG](https://github.com/HKUDS/LightRAG) knowledge graph and WebUI.

Media downloads use `yt-dlp` by default, which handles public Instagram and Facebook Reels. Optional extras add an automatic `instaloader` fallback for failed Instagram worker downloads, a `gallery-dl` alternative backend plus companion CLI for single Reels, batch URL files, and full Instagram profiles, and a Selenium-based collector for Facebook profile/page Reels tabs. See [Alternative download backends and gallery-dl CLI](#alternative-download-backends-and-gallery-dl-cli-optional) and [Facebook Reels](#facebook-reels).

## Requirements

- Python 3.11 or newer
- `ffmpeg` and `yt-dlp` available on `PATH`
- A Telegram bot token and your numeric Telegram user ID
- At least one free-tier provider key: Groq, Gemini, OpenRouter, or NVIDIA
- Optional local extras for RapidOCR, fastembed, and local faster-whisper fallback
- Optional download extras for the automatic `instaloader` fallback and the `gallery-dl` alternative backend/CLI (`instaloader==4.16.1`, `gallery-dl==1.32.23`)
- Optional `facebook` extra (`selenium>=4.6`) for collecting Reel URLs from a Facebook profile/page tab in Chrome

ReelBrain uses SQLite FTS5 and automatically uses its NumPy vector fallback if `sqlite-vec` is unavailable.

## Run with Docker

Docker runs the bot and its single worker in one CPU-only container. The image includes ffmpeg, yt-dlp, OCR, embeddings, and the optional local Whisper fallback dependencies (it does not bundle the optional `download` or `facebook` extras). The model files download lazily and are kept in a Docker volume. No Ollama installation, GPU, or inbound network port is required.

Install Docker Desktop on Windows or Docker Engine with the Compose plugin on macOS/Linux. On Windows, use Linux containers. From the project folder, create the local environment file and folders:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
New-Item -ItemType Directory -Force imports
```

**macOS/Linux**

```sh
cp .env.example .env
mkdir -p imports
```

Edit `.env` locally with your Telegram token, allowed user ID, and at least one free-tier provider key. Do not paste secrets into the compose file. Adjust `config.yaml` on the host as needed, then start the service:

```sh
docker compose up -d --build
docker compose logs -f reelbrain
```

The SQLite database, logs, temporary processing files, and backups persist in the Docker-managed `reelbrain_data` volume. Model files persist in a separate Docker-managed volume. `config.yaml` and `imports/` are mounted from the host; config is read-only in the container. After changing it, restart with `docker compose restart reelbrain`.

To copy the database or backups to the host, use `/export` in Telegram for a consistent database snapshot, or run `docker compose cp reelbrain:/app/data/backups ./backups` after a backup has been created.

To import an Instagram or Facebook URL export, place it under `imports/` and run:

```sh
docker compose exec reelbrain python -m reelbrain import /imports/your-export.zip
```

Stop the service with `docker compose down`; this preserves the database and downloaded models. `docker compose down -v` removes both data and model volumes, so use it only when you intend to delete the database and download the models again. The compose service runs as a non-root user, limits numerical-library threads for small CPUs, and sends SIGINT on stop so the supervisor can terminate its children.

## Install

1. Install Python and ffmpeg for your operating system, then install yt-dlp with `python -m pip install --upgrade yt-dlp`.
2. From this folder, create and activate a virtual environment:

   **Windows PowerShell**

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -e .
   ```

   **macOS/Linux**

   ```sh
   python3.11 -m venv .venv
   . .venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -e .
   ```

3. For local OCR, semantic search embeddings, and local Whisper fallback, install the optional dependencies with `python -m pip install -e ".[local]"`. For the optional `instaloader` automatic fallback and `gallery-dl` backend/CLI, install the download extra with `python -m pip install -e ".[download]"`. For Facebook profile/page Reel URL collection, install the `facebook` extra with `python -m pip install -e ".[facebook]"`. Combine extras as `".[local,download,facebook]"` if you want all of them. These models and tools load only when used and need additional disk space and memory. On a low-memory computer, skip `[local]` until needed.
4. Copy `.env.example` to `.env`. Fill in `TELEGRAM_BOT_TOKEN`, `ALLOWED_TELEGRAM_USER_ID`, and at least one of `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or `NVIDIA_API_KEY`. Keep `.env` private; never send it to anyone or commit it.
5. Review `config.yaml`. Defaults use Groq-first transcription with local fallback, and the enrichment chain Groq → Gemini → OpenRouter → NVIDIA (Ollama is optional). OpenRouter and NVIDIA entries include request overrides (`extra_body`) that disable thinking so free reasoning models return JSON reliably. Keep models and limits aligned with your current free-tier access. For reels requiring login, set `pipeline.cookies_file` to a local yt-dlp/instaloader/gallery-dl Netscape-format cookie file (never commit or share it; `cookies.txt` is gitignored). `pipeline.cookies_file` is preferred over `pipeline.cookies_from_browser` for all download backends. Download settings default to `download_backend: yt-dlp`, `instaloader_fallback: true`, `gallerydl_sleep_request_s: "5.0-8.0"`, `gallerydl_destination: ./data/downloads/instagram`, and `gallerydl_archive_file: ./data/downloads/archive.txt`; `data/` is local and gitignored.
6. Check the machine and configuration:

   ```powershell
   python scripts/doctor.py
   ```

   On macOS/Linux, run the same command from the repository root. `PASS` lines are ready; `FAIL` lines need remediation. Optional `WARN` lines such as unavailable sqlite-vec, a missing optional `gallery-dl`/`instaloader`, or a placeholder model are safe. Telegram `getMe` requires network access.

## Start ReelBrain

Run this from the repository root with the virtual environment active:

```powershell
python -m reelbrain run
```

This starts the Telegram bot and the single-threaded worker under a supervisor. The supervisor restarts a crashed child with backoff. Use Ctrl+C to stop both processes. Keep the terminal open while using ReelBrain.

The bot is restricted to `ALLOWED_TELEGRAM_USER_ID`. Send it an Instagram or Facebook reel link to save it. The worker downloads media to a temporary per-job folder, then removes that folder after extraction. The final video is kept at `data/downloads/<shortcode>.<ext>` and the transcript at `data/transcripts/<shortcode>.txt` plus a `.json` metadata sidecar. Your database, logs, backups, and notes stay under `data/`.

## Commands

| Command | Purpose |
|---|---|
| `/start`, `/help` | Check the bot and show help |
| `/find <query>` | Search by meaning or exact words; `cat:`, `status:`, and `since:` filters are supported; Hindi/Hinglish queries match Devanagari and Latin spellings |
| `/ask <question>` | Answer from your saved reels with numbered citations, using the configured LLM router with an extractive fallback |
| `/recent` | Recently saved reels |
| `/cat <category>` | List a category |
| `/unseen` | List reels not opened yet |
| `/due` | List deadlines in the next 14 days |
| `/digest` | Generate the current weekly digest |
| `/status` | Queue, import progress, provider usage/cooldown state, and worker heartbeat online/offline state |
| `/video <id>` | Send the saved video file from `data/downloads/` (refused if over 50 MB) |
| `/transcript <id>` | Send the saved transcript text file from `data/transcripts/` |
| `/bundle <id>` | Send a ZIP with the saved video, transcript, metadata sidecar, and reel metadata |
| `/retry <id>` | Queue a reel for processing again |
| `/delete <id>` | Ask for confirmation before deleting a reel and related rows |
| `/export [db\|json\|csv\|ics\|md]` | Send a SQLite backup (default), JSON/CSV library export, `.ics` deadline calendar, or Markdown/Obsidian vault ZIP; refused if over 50 MB |
| `/storage` | Show disk usage for the database, downloads, transcripts, backups, logs, and temp files |
| `/sync [full]` | Trigger an incremental or full LightRAG sync now when LightRAG is enabled |
| `/stats` | Counts by category |
| `/import` | Instructions for importing an Instagram/Facebook URL export |

Sending several reel links in one Telegram message saves them as a batch; the acknowledgement message is edited with live `complete/total`, running, queued, and failed progress. Category keys include `finance` and `news` in addition to `ai`, `dsa`, `productivity`, `career`, `health`, and `other`. Language metadata is normalized to compact codes (`en`, `hi`, `hi-latn`, ...), so `/find padhai`, `/find पढ़ाई`, and `/find study` can retrieve the same Hindi or Hinglish reel.

To import from the command line while the bot and worker are running:

```powershell
python -m reelbrain import "C:\path\to\instagram-export"
```

The command also accepts a ZIP export. You can upload a small export file to the bot instead; `/status` shows import progress.

## Alternative download backends and gallery-dl CLI (optional)

Install the optional tools with `python -m pip install -e ".[download]"`; they are not required for core ReelBrain and are never needed by the default test suite.

- **Worker backends.** `pipeline.download_backend` is `yt-dlp` by default or `gallery-dl`. When the primary backend fails (non-zero exit, timeout, missing executable, or invalid output) and `pipeline.instaloader_fallback` is `true`, the worker retries with `instaloader`: it resolves the shortcode, streams `post.video_url` to `<job_dir>/<shortcode>.mp4`, applies local cookies when configured, and removes the temporary job folder afterwards. The final video is persisted at `<data_dir>/downloads/<shortcode>.<ext>` and any transcript at `<data_dir>/transcripts/<shortcode>.txt` with a `.json` metadata sidecar. The same setting also retries Instagram metadata lookup through `instaloader` when `yt-dlp` metadata is login-gated, filling `author`, `caption`, `upload_date`, and `duration_s` instead of leaving the reel `partial`. If the primary backend succeeds but downloads no video (an image-only post), the fallback does not run. If both attempts fail, the reel remains `partial` and retries as usual. Cookies are never logged.
- **gallery-dl companion CLI.** Download one Reel, a batch list, or a whole profile without running the bot:

  ```powershell
  # One Reel or post URL
  python -m reelbrain download "https://www.instagram.com/reel/SHORTCODE/" --cookies cookies.txt

  # Batch: a text file with one URL per line
  python -m reelbrain download --input-file urls.txt --cookies cookies.txt

  # Full profile (posts, reels, and highlights)
  python -m reelbrain download --profile creator_name --cookies cookies.txt
  ```

  Use exactly one of a URL, `--input-file`, or `--profile`. Defaults come from `config.yaml`: `pipeline.gallerydl_destination` (`./data/downloads/instagram`), `pipeline.gallerydl_archive_file` (`./data/downloads/archive.txt`), `pipeline.gallerydl_sleep_request_s` (`5.0-8.0`), and `pipeline.cookies_file` / `pipeline.cookies_from_browser`; override them with `--destination`, `--archive`, `--sleep-request`, `--cookies`, or `--cookies-from-browser`. Every invocation passes `-d`, `--download-archive`, and `--sleep-request`, and profile mode adds `-o include=posts,reels,highlights`. An exported `cookies.txt` is always preferred over browser cookies; missing files, bad profile names, bad sleep ranges, and invalid mode combinations exit with code `2`, and a gallery-dl failure exits non-zero with a clear message (cookie contents are never echoed). The archive lets repeat runs resume and skip already-downloaded media.

Keep `--sleep-request` conservative and use your own exported `cookies.txt` (for example from a browser extension you trust) rather than committing or sharing cookies. Live Instagram downloads depend on your account cookies and Instagram rate limits; they are owner-gated and not exercised by tests.

## Facebook Reels

**Single public Reels.** Send a Facebook Reel URL to the bot or import it from a URL export; the worker uses the same `yt-dlp` download and extraction pipeline as Instagram. Supported URL forms include:

- `https://www.facebook.com/reel/<id>/` and `https://www.facebook.com/reels/<id>/`
- `https://www.facebook.com/share/r/<code>/` and `https://www.facebook.com/share/v/<code>/` (resolved to the target Reel)
- `https://www.facebook.com/watch/?v=<id>`, `https://www.facebook.com/video.php?v=<id>`, and `https://www.facebook.com/<user>/videos/<id>/`
- `https://fb.watch/<code>/` (resolved to the target Reel)

Reel and `/reels/` URLs canonicalize to `https://www.facebook.com/reel/<id>/`. Facebook Reels use the namespaced shortcode `fb_<id>` (for example `fb_636216875539019`) so they cannot collide with Instagram shortcodes. Only Facebook hosts are accepted; `instaloader` fallback is skipped for non-Instagram URLs, and download failures record typed reasons such as `unsupported_url`, `not_found`, `private`, or `blocked` (login/cookies). Public Reels worked with `yt-dlp` in live checks without cookies; private, login-gated, or region-restricted Reels need a local session/cookies and may still be refused. Quote URLs containing `&` in PowerShell, for example `"https://www.facebook.com/watch/?v=1234567890"`.

**Profile/page channel collection (optional).** `yt-dlp` does not enumerate a Facebook profile's Reels tab. To discover Reel URLs from a profile, page, or Reels tab, install Selenium and open the channel in Chrome:

```powershell
python -m pip install -e ".[facebook]"
python -m reelbrain facebook-reels "https://www.facebook.com/creator"
```

The command normalizes a profile URL to its `/reels` tab (or adds `sk=reels_tab` for `profile.php`/`people` URLs), launches Chrome with a persistent profile under `<data_dir>/facebook-chrome-profile` (override with `--profile-dir`), and pauses so you can log in to Facebook manually in that window. Press Enter in the terminal to start scrolling and collecting Reel links. Use `--no-wait` when the saved Chrome profile is already logged in.

```powershell
# Print canonical Reel URLs (default)
python -m reelbrain facebook-reels "https://www.facebook.com/creator"

# Save one URL per CSV row
python -m reelbrain facebook-reels "https://www.facebook.com/creator" --csv fb-reels.csv

# Queue directly into ReelBrain's database for the worker, capped at 25
python -m reelbrain facebook-reels "https://www.facebook.com/creator" --import --limit 25
```

Useful options: `--limit N` stops after N Reels, `--scroll-pause` sets seconds between scrolls (default 3.0), `--max-scrolls` caps scroll steps (default 100), and `--config` points at a different `config.yaml` for the data directory. By default URLs are printed to stdout; with `--csv` and/or `--import` the URLs are not also printed. `--import` reuses the normal deduplicating importer and queues one job per new Reel; `--csv` creates parent directories if needed. Exit codes: `0` success, `1` runtime failure or no Reels found, `2` invalid arguments/URL/config, `130` cancelled with Ctrl+C.

Collection requires Chrome plus `selenium`; the interactive login happens only in your local Chrome window. ReelBrain never asks for, prints, or commits Facebook credentials or cookies; the persistent Chrome profile stays under the gitignored `data/` directory by default. Facebook's login prompts, rate limits, and page changes can limit or break channel collection; keep scrolling conservative and retry later if the Reels tab stops loading. A URL that looks truncated after the profile id triggers a warning so you can quote it; the collector adds the Reels tab automatically.

## Optional LightRAG knowledge graph

[LightRAG](https://github.com/HKUDS/LightRAG) is an optional companion, not part of the core bot/worker and not a dependency in `pyproject.toml`. When enabled, it builds a local entity/relationship graph and exposes a WebUI and query API on `http://127.0.0.1:9621`. ReelBrain's SQLite database remains the system of record; skipping this section does not affect capture, enrichment, or search.

1. Create the private configuration (and optionally install LightRAG 1.5.8 into its own `.lightrag-venv`):

   ```powershell
   python scripts/lightrag_setup.py --install
   ```

   This writes `.lightrag/.env` with a generated API key, WebUI password, and JWT secret. Both `.lightrag/` and `.lightrag-venv/` are gitignored. The setup and server scripts never print secrets. The default LLM binding is Gemini (`gemini-2.5-flash`) and embeddings always use Gemini `gemini-embedding-001` (1536 dimensions), so `GEMINI_API_KEY` must be set in `.env` even if you select another LLM provider. To use a different configured LLM provider for extraction and queries, pass `--provider openrouter`, `--provider nvidia`, or `--provider gemini` (with optional `--model`); re-running without `--force` keeps the existing secrets. `--force` regenerates them.

2. Check the launcher, then start the server in its own terminal:

   ```powershell
   python scripts/lightrag_server.py --check
   python scripts/lightrag_server.py
   ```

   The launcher refuses non-loopback `HOST` values in `.lightrag/.env`. The WebUI is at `http://127.0.0.1:9621/webui` (username `admin`; the password is in `.lightrag/.env`), API docs are at `/docs`, and runtime data/logs stay under `.lightrag/data/` and `.lightrag/logs/`.

3. Preview and run an incremental sync in another terminal:

   ```powershell
   python scripts/lightrag_sync.py --dry-run
   python scripts/lightrag_sync.py
   ```

   Sync reads `data/reelbrain.db` read-only, formats each reel as Markdown keyed by `file_source=reelbrain-reel-<id>.md`, and stores content hashes in `.lightrag/sync_state.json`. Unchanged reels are skipped; edited reels delete the old server document and insert the new one. Useful options: `--reel-id <id>` (repeatable), `--limit <n>`, `--full` (ignore hashes), `--db`, `--state`, `--base-url`, `--timeout`, `--poll-interval`.

   When `lightrag.enabled` and `lightrag.auto_sync` are true in `config.yaml` (the defaults), the worker automatically runs an incremental sync for each reel right after indexing, and the bot exposes `/sync` (incremental) and `/sync full` (re-sync every reel). Automatic sync failures are logged and never fail the reel's processing job. `lightrag.env_file`, `lightrag.state_file`, `lightrag.base_url`, `lightrag.timeout_s`, and `lightrag.poll_interval_s` control the service; keep `.lightrag/` private and gitignored. The full-library sync was run on 2026-12-27 against the real database; check `.lightrag/sync_state.json` or `/sync` for current coverage.

LightRAG's Gemini free tier allows only about 8 requests/minute and 150 requests/day; the generated config is deliberately conservative (`MAX_ASYNC_LLM=2`, `MAX_PARALLEL_INSERT=1`, `EMBEDDING_BATCH_NUM=16`). A large library can take a long time or exhaust a daily quota; sync later or switch the LightRAG LLM provider with `--provider`/`--force`. Extraction failures stay visible in the LightRAG WebUI and `.lightrag/logs/lightrag.log` and are never applied to the sync state.

## Run at login

### Windows 10 Task Scheduler

Use the same Windows account that owns the local `.env` and `data/` directory. The helper script registers separate always-on tasks for the Telegram bot and the worker (so each restarts independently), triggers them at logon, allows restart on failure every minute, removes the execution time limit, and ignores duplicate instances:

```powershell
# Registers ReelBrain-Bot and ReelBrain-Worker; add -WithLightRAG for the local LightRAG server
powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1

# Start the tasks immediately after registering
powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1 -StartNow

# Optional: also register and start the local LightRAG companion
powershell -ExecutionPolicy Bypass -File scripts\install_windows_tasks.ps1 -WithLightRAG -StartNow
```

Run the registration script from an elevated PowerShell window ("Run as administrator") if Task Scheduler returns `Access is denied` for your account. The script uses `.venv\Scripts\python.exe` when that virtual environment exists, otherwise the `python` on `PATH`; pass `-PythonPath` or `-ProjectRoot` to override either. Check status with `Get-ScheduledTask -TaskName 'ReelBrain*' | Format-Table TaskName, State`. Start or stop a task in Task Scheduler, with `Start-ScheduledTask` / `Stop-ScheduledTask`, or remove all ReelBrain tasks with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows_tasks.ps1
```

The worker records a heartbeat in the local SQLite `kv` table every `worker.heartbeat_interval_s` seconds (default 60). `/status` shows `Worker heartbeat: online (...)` or `offline (...)`; the bot checks every 60 seconds and sends one Telegram alert when the heartbeat is missing or older than `worker.heartbeat_alert_after_s` (default 300 seconds), then resets after the worker reports fresh heartbeats again. A single `ReelBrain` task running `python -m reelbrain run` also works if you prefer one supervisor process: use the same `New-ScheduledTaskAction -Argument '-m reelbrain run'` pattern with `scripts\install_windows_tasks.ps1` if you want to customize it.

### macOS launchd

Create `~/Library/LaunchAgents/local.reelbrain.plist`, replacing the two paths with absolute paths to your repository and its virtual environment. launchd runs the process from the repository root; keep `.env` there.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.reelbrain</string>
  <key>ProgramArguments</key><array><string>/ABS/PATH/TO/repo/.venv/bin/python</string><string>-m</string><string>reelbrain</string><string>run</string></array>
  <key>WorkingDirectory</key><string>/ABS/PATH/TO/repo</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/ABS/PATH/TO/repo/data/launchd.out.log</string>
  <key>StandardErrorPath</key><string>/ABS/PATH/TO/repo/data/launchd.err.log</string>
</dict></plist>
```

Load with `launchctl load ~/Library/LaunchAgents/local.reelbrain.plist`; unload with `launchctl unload ~/Library/LaunchAgents/local.reelbrain.plist`.

### Linux systemd user service

Create `~/.config/systemd/user/reelbrain.service`, replacing the absolute paths:

```ini
[Unit]
Description=ReelBrain Telegram bot and worker
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/ABS/PATH/TO/repo
ExecStart=/ABS/PATH/TO/repo/.venv/bin/python -m reelbrain run
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

Run `systemctl --user daemon-reload`, `systemctl --user enable --now reelbrain.service`, and `systemctl --user status reelbrain.service`. To stop it, use `systemctl --user disable --now reelbrain.service`. Keep the user session available at login; on headless machines, configure systemd lingering for your account.

## Backups and evaluation

When enabled in `config.yaml`, nightly backups at `backup.hour_local` use SQLite `VACUUM INTO` and retain the newest `backup.keep` database files (default 7) in `data/backups/`. A media backup job also writes `reelbrain-media-<UTC timestamp>.zip` containing `downloads/`, `transcripts/`, and `manifest.json` (byte sizes and SHA-256 hashes) and retains the newest `backup.media_keep` archives (default 7). `/storage` reports current disk usage, and `/export` can download a database backup or JSON/CSV/iCalendar/Markdown vault export. Startup performs `PRAGMA quick_check`; if it fails, restore a known-good backup before restarting.

Tests and local quality checks:

```powershell
python -m pytest -m unit
python -m pytest -m integration
ruff check .
ruff format --check .
```

For private enrichment/search evaluation, follow the safe local steps in [TESTING.md](TESTING.md#6-enrichment-evaluation-golden-set) and [HANDOFF.md](HANDOFF.md#manual-t86-private-evaluation). Do not commit files under `evals/private/` or `evals/results/`.

## Status and verification

Current build status (65 of 68 tasks complete), final test and lint results, live OCR, provider, LightRAG, download-backend, and Facebook Reel evidence, screenshots, and the short owner checklist for the remaining data-dependent gates are in [docs/PROJECT_REPORT.md](docs/PROJECT_REPORT.md). Remaining open items are T7.4 (throttle tuning on a real backlog import), T8.6 (private 40-reel golden set), and T9.5 (full-library LightRAG sync and quota tuning); steps are in [HANDOFF.md](HANDOFF.md). Live Instagram downloads with cookies/rate limits are owner-gated and were not run automatically. Live Facebook profile/channel collection with manual Chrome login is also owner-gated and covered offline with fake drivers; public single Facebook Reels were verified live with `yt-dlp`.

## Troubleshooting

- **yt-dlp can no longer read a public reel:** update the download tools with `python -m pip install -U yt-dlp instaloader gallery-dl` (install the optional extra first with `python -m pip install -e ".[download]"`), restart the bot and worker, and retry. When `instaloader_fallback` is enabled the worker automatically retries with `instaloader` after a yt-dlp failure. Some private or age-restricted reels need cookies; only configure a local cookie source you control.
- **gallery-dl or instaloader is missing:** run `python scripts/doctor.py`; these are optional checks, so a missing tool is `WARN`, never `FAIL`. Install with `python -m pip install -e ".[download]"` to use the `gallery-dl` worker backend, the `download` CLI, or the automatic `instaloader` fallback. The default yt-dlp path keeps working without them.
- **Facebook Reel saves only partially or fails:** public single Reels work through `yt-dlp`; private, login-gated, or region-restricted Reels may fail with `blocked` (login/cookies) or `unsupported_url`. Try a public Reel first and keep `yt-dlp` updated. If a Facebook link has `&` parameters in PowerShell, quote the whole URL.
- **`facebook-reels` says Selenium is unavailable:** install the optional extra with `python -m pip install -e ".[facebook]"` and make sure Chrome is installed. `doctor.py` shows `selenium` as `PASS` or optional `WARN`. No Reels found usually means the Chrome profile is not logged in to Facebook, the URL is not a profile/page, or Facebook rate-limited the Reels tab; retry without `--no-wait` and log in manually. Never share or commit the Chrome profile directory or Facebook cookies; leave `--profile-dir` under the gitignored `data/` directory unless you have another private location.
- **gallery-dl backend or download CLI errors:** `gallery-dl` must be installed and on `PATH`. `python -m reelbrain download` exits `2` for bad arguments (more than one of URL/`--input-file`/`--profile`, missing input or cookie file, invalid username or sleep range) and `1` when gallery-dl is missing, times out, or exits non-zero. Use exported `cookies.txt` with `--cookies`; it takes precedence over `--cookies-from-browser`. Keep `--sleep-request` conservative, use the archive for resume/dedupe, and never paste cookie contents into logs or issues. Live downloads use your own cookies and are subject to Instagram rate limits.
- **Metadata-only access fails after a manual download succeeded:** the OCR smoke command can reuse that local video, skip Instagram metadata/download, and combine local OCR with the configured transcription path: `python scripts/smoke_ocr.py "https://www.instagram.com/reel/SHORTCODE/" --video-file "C:\path\to\downloaded.mp4"`. In the worker, if media, transcript/OCR, and enrichment succeed but only metadata lookup fails (including the `instaloader` fallback), the reel is saved as `partial` with its searchable summary and the job completes without a retry loop; `author`, `caption`, `upload_date`, and `duration_s` stay empty until a later run has valid metadata access.
- **Frequent provider rate limits:** inspect `/status` and run `python scripts/provider_report.py --since YYYY-MM-DD --until YYYY-MM-DD`. Reduce the provider limits in `config.yaml` and/or increase `worker.import_min_interval_s`. Free-tier limits vary by provider and can change.
- **No usable AI provider:** set a key locally in `.env` for a configured Groq, Gemini, OpenRouter, or NVIDIA provider, then run `python scripts/doctor.py`. Never paste the key into chat or logs. `doctor.py` derives expected key names from `config.yaml`.
- **OpenRouter or NVIDIA model errors:** free models can be retired or rate-limited. Update the model id under `llm.providers.openrouter` or `llm.providers.nvidia` in `config.yaml`, keep the `extra_body` overrides that disable reasoning/thinking for JSON output, and re-run `python scripts/smoke_providers.py`.
- **Ollama warning or placeholder:** Ollama is optional. Leave it disabled/unreachable; ReelBrain skips it. Do not install it to make the application run.
- **LightRAG server will not start or sync fails:** run `python scripts/lightrag_setup.py` (add `--install` if the server is missing), then `python scripts/lightrag_server.py --check`. The server must be running for a non-dry-run `python scripts/lightrag_sync.py`, automatic post-index sync, or `/sync`. Run `/sync` (or `python scripts/lightrag_sync.py`) to resume after an error or quota limit; it skips already-synced reels. A Gemini embedding 429 quota error can stop a large sync partway; wait for the quota window or switch the LightRAG LLM provider with `scripts/lightrag_setup.py --provider openrouter --force` (embeddings still use Gemini). Check `.lightrag/logs/lightrag.log` for extraction/quota errors, and ensure `GEMINI_API_KEY` is set for embeddings. Use `--force` only when you want to rotate the LightRAG API key and WebUI password.
- **Worker heartbeat is offline or you get a heartbeat alert:** start the worker (or both tasks via Windows Task Scheduler). `/status` shows the last heartbeat age; the bot alerts once per missing/stale episode after `worker.heartbeat_alert_after_s` seconds. If the worker keeps crashing, check `data/logs/reelbrain.log`, run `python scripts/doctor.py`, and inspect `Get-ScheduledTask -TaskName 'ReelBrain*'`.
- **`/video`, `/transcript`, or `/bundle` says no saved file:** the reel was processed before artifact persistence or its files were removed; run `/retry <id>` to reprocess and recreate the files. Files over 50 MB are refused to stay within Telegram bot limits.
- **`/storage` shows growing backups:** lower `backup.keep` or `backup.media_keep` in `config.yaml`; old backups are pruned on the next scheduled backup. `/export db` downloads a one-off SQLite backup.
- **Missing ffmpeg or yt-dlp:** install the missing executable and add it to `PATH`. `python scripts/doctor.py` reports the resolved ffmpeg path, which can help identify a ShareX copy on Windows.
- **Reel is saved but only partially processed:** `/status` shows queued/running/failed jobs; `/retry <id>` schedules a retry. Existing captions remain searchable while extraction is unavailable.
- **Database integrity error:** stop the processes, copy the damaged database aside for diagnosis, restore the latest valid file from `data/backups/` as `data/reelbrain.db`, then restart and inspect logs.
- **Windows Hindi or emoji output:** ReelBrain configures UTF-8 console and file logging. If the terminal still renders incorrectly, use Windows Terminal or set the console code page to UTF-8 with `chcp 65001` before starting.
