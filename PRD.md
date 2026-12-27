# ReelBrain: Product Requirements Document

Version 1.0 · Owner: Tanmay · Status: ready to build
Companion docs: DESIGN.md, ARCHITECTURE.md, TASKS.md, TESTING.md

---

## 1. Summary

ReelBrain is a personal tool that turns saved Instagram and Facebook reels into a searchable, categorized, time-aware knowledge base. The user shares a reel to a Telegram bot. ReelBrain extracts the content (caption, speech, on-screen text), uses an LLM to produce a summary, category, tags, and any deadline, stores everything locally, and later resurfaces it through search, reminders, and a weekly digest.

Hard constraint: **total running cost must be $0.** No paid APIs, no paid hosting, no credit card on file.

## 2. Problem

- Useful reels (AI, DSA, productivity, internship and placement updates, health and workout) get saved and never revisited.
- When the user later needs a specific reel, Instagram's or Facebook's saved list has no usable search, so it cannot be found.
- Some reels are only useful at a specific time (an application deadline, an event, a limited-time update), and the user misses them.
- There is no summary view, so the value of a saved reel is locked behind rewatching it.

## 3. Goals

| ID | Goal |
|---|---|
| G1 | Capture a reel in one tap (share to bot) with no manual typing. |
| G2 | Make every saved reel findable by meaning, not just exact words. |
| G3 | Auto-summarize and auto-categorize reels into the user's own topic groups. |
| G4 | Surface time-sensitive reels before their deadline. |
| G5 | Resurface saved-but-never-opened reels so they stop being forgotten. |
| G6 | Run entirely on free tools and free tiers, with graceful fallback to fully local operation. |

## 4. Non-goals (v1)

- Multi-user support, accounts, or sharing between users.
- A native mobile app or a web UI (Telegram is the only interface in v1).
- Reading the user's Instagram or Facebook "Saved" collection directly through scraping or by logging in as the user. The optional `facebook-reels` collector only scrolls a public profile/page Reels tab in a user-driven Chrome window with manual login; it never reads Saved items or stores credentials.
- Re-hosting, redistributing, or permanently storing reel video or audio.
- Image-only posts and carousels with no video (best-effort caption capture only).
- Real-time sync with Instagram or Facebook.

## 5. User and context

- **User:** a single person (the owner), technically capable, comfortable running Python on their own machine.
- **Interface:** Telegram on phone (primary) and desktop.
- **Host:** the user's own laptop or home machine, which is on for most of the day.
- **Locale:** India (default timezone Asia/Kolkata). Reels may be in English, Hindi, or Hinglish.

## 6. User stories

| ID | Story |
|---|---|
| US-1 | As a user, I share a reel to the bot and get a short summary and category back, so I know it was saved and what it says. |
| US-2 | As a user, I type a vague description ("that reel about referral tips for freshers") and get the right reel back. |
| US-3 | As a user, I am reminded 3 days, 1 day, and on the day of a deadline mentioned in a reel. |
| US-4 | As a user, I get a weekly digest grouped by category, so I review what I saved. |
| US-5 | As a user, I am told which saved reels I never opened, so they do not rot. |
| US-6 | As a user, I can fix a wrong category with one tap, and the fix sticks. |
| US-7 | As a user, I import my existing saved reels in bulk so my backlog is searchable too. |
| US-8 | As a user, I mark reels as seen, done, or archived so reminders and digests stay relevant. |
| US-9 | As a user, I trust that the system costs nothing and still works when a free API is rate-limited. |

## 7. Functional requirements

Priority: P0 = MVP, P1 = needed for daily use, P2 = later.

### 7.1 Capture

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-01 | P0 | Accept an Instagram reel or post URL or a public Facebook Reel URL sent to the bot and acknowledge within 2 seconds. | Bot replies "Saved, processing" before any extraction starts. |
| FR-02 | P0 | Deduplicate by shortcode (`ABC123` for Instagram; `fb_<video_id>` for Facebook). | Sending the same reel twice (any URL variant or share link) creates one record and replies with the existing card. |
| FR-03 | P0 | Ignore every Telegram user except the configured owner. | Messages from other IDs produce no reply and no DB writes. |
| FR-04 | P1 | Accept multiple URLs in one message, and URLs inside forwarded messages. | Each distinct reel is queued once. |
| FR-05 | P1 | Resolve Instagram `/share/` and Facebook `/share/r/`, `/share/v/`, and `fb.watch/` links and strip tracking parameters. | Any copy-link or share-sheet URL normalizes to one canonical URL. |
| FR-06 | P1 | Bulk import from an Instagram or Facebook URL export. | See section 7.6. |
| FR-07 | P1 | Accept Facebook `reel`/`reels`, `watch?v=`, `video.php?v=`, `[user/]videos/<id>`, and share URLs; reject spoofed hosts and URLs with credentials; skip the Instagram-only instaloader fallback for Facebook. | Facebook URLs canonicalize to `https://www.facebook.com/reel/<id>/` or `https://www.facebook.com/watch/?v=<id>` with namespaced `fb_<id>` shortcodes; public Reels download via yt-dlp; typed failure reasons (`unsupported_url`, `not_found`, `private`, `blocked`) are recorded. |

### 7.2 Processing

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-10 | P0 | Extract caption, author, upload date, and duration. | Fields populated for any public reel yt-dlp can read. |
| FR-11 | P0 | Transcribe reel audio locally; support English, Hindi, and Hinglish. | Transcript stored; language detected. |
| FR-12 | P1 | Extract on-screen text from keyframes. | Text overlay content appears in `frame_text`. |
| FR-13 | P0 | Produce structured enrichment: title, summary, category, tags, key points, action items, time-sensitivity, deadline. | Output validates against the schema in ARCHITECTURE.md. |
| FR-14 | P0 | Use a provider chain (Groq, Gemini, OpenRouter, NVIDIA, optional Ollama) with automatic fallback. | When provider 1 returns 429, the job completes via provider 2 without user action. |
| FR-15 | P0 | Degrade gracefully: if any step fails, save what exists and retry later. | A reel whose download fails is still stored with URL and any available caption and marked `partial`. |
| FR-16 | P0 | Delete temporary media after processing. | No video or audio files remain after a job ends. |
| FR-17 | P0 | Output title, summary, tags, and key points in English regardless of reel language. | Hindi reel yields English metadata. |
| FR-18 | P1 | When the primary media download fails, automatically retry with the optional instaloader fallback into the job's temporary directory. | A yt-dlp/gallery-dl failure still yields media, transcript, and OCR via instaloader when installed; if both fail the reel stays `partial` and retries; no media remains. |
| FR-19 | P2 | Offer gallery-dl as an optional alternative download backend and CLI for one Reel, a batch URL file, or a full profile (posts, reels, highlights) with exported `cookies.txt`, conservative `--sleep-request` pacing, and a download archive. | Config selects gallery-dl for worker media; `python -m reelbrain download` builds the expected gallery-dl commands (`--cookies`, `-d`, `--download-archive`, `--sleep-request`, `--input-file`, `-o include=posts,reels,highlights` for profiles); cookies.txt is preferred over browser cookies; missing files/settings fail clearly and cookies are never logged. |

### 7.3 Organization

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-20 | P0 | Assign exactly one category from a configurable list. | Category is always a valid key; unknown LLM output falls back to `other`. |
| FR-21 | P0 | Let the user change the category with inline buttons; the override is permanent. | Reprocessing never overwrites a manually set category. |
| FR-22 | P1 | Generate 3 to 8 lowercase tags per reel. | Tags present and deduplicated. |
| FR-23 | P0 | Track reel status: `new`, `seen`, `done`, `archived`. | Buttons and commands move status; digests and reminders respect it. |

### 7.4 Retrieval

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-30 | P0 | Any non-URL, non-command text message is a search query; `/find` does the same. | Returns top 5 results with title, category, date, one-line summary. |
| FR-31 | P0 | Search is hybrid: keyword (BM25) plus semantic (embeddings), fused by rank. | A paraphrased query finds a reel that shares no keywords with it (tested in TESTING.md). |
| FR-32 | P1 | Search filters: `cat:<key>`, `status:<value>`, `since:<days>`. | Filters narrow results as specified. |
| FR-33 | P0 | `/recent`, `/cat <key>`, `/unseen` list reels. | Paginated, newest first. |
| FR-34 | P0 | Tapping a result opens the full reel card. | Card matches DESIGN.md. |

### 7.5 Time-awareness and resurfacing

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-40 | P0 | Detect whether a reel is time-sensitive and extract a deadline date with a confidence level. | Deadline stored as an ISO date or null. |
| FR-41 | P0 | Create reminders at 3 days before, 1 day before, and on the deadline day (default 09:00 local). | Only future slots are created. |
| FR-42 | P1 | Reminders have Done, Snooze 1 day, and Open buttons. | Snooze reschedules; Done cancels remaining reminders. |
| FR-43 | P1 | If a reel is time-sensitive with no date, or the date confidence is low, ask the user for timing. | Bot asks once; answer creates or cancels reminders. |
| FR-44 | P0 | `/due` lists reels with deadlines in the next 14 days. | Sorted soonest first. |
| FR-50 | P0 | Weekly digest (default Sunday 19:00 local): due soon, new this week by category, never-opened reels older than 7 days. | Sent once per week; empty sections omitted. |
| FR-51 | P1 | `/digest` produces the digest on demand. | Same content as the scheduled one. |

### 7.6 Import

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-60 | P1 | Import from an Instagram or Facebook URL export by extracting every reel and post URL from the exported files. | Works for JSON and HTML exports without depending on an exact schema. |
| FR-61 | P1 | Imports are low priority and throttled so live shares are never delayed. | A live share during a 200-reel import is processed ahead of queued import jobs. |
| FR-62 | P1 | Imports are resumable and report progress. | Restarting mid-import loses nothing; `/status` shows progress. |

### 7.7 Operations

| ID | Pri | Requirement | Acceptance |
|---|---|---|---|
| FR-70 | P0 | `/status` shows queue depth, last success, failures, and per-provider health. | Matches DESIGN.md. |
| FR-71 | P0 | One command starts everything and auto-restarts crashed processes. | `python -m reelbrain run`. |
| FR-72 | P1 | Nightly database backup, keep the last 7. | Files appear in `data/backups/`. |
| FR-73 | P1 | `/export` sends the database file via Telegram if under 50 MB. | File received. |
| FR-74 | P1 | `/retry <id>` and `/delete <id>` (with confirmation). | Work as described. |
| FR-75 | P2 | `/reindex` recomputes embeddings (needed after changing the embedding model). | All rows re-embedded. |
| FR-76 | P2 | Optionally sync stored reels into a local LightRAG graph companion exposed only on loopback. | Setup generates private credentials; dry run and incremental sync skip unchanged reels; an absent or failing companion never affects core processing or the database. |
| FR-77 | P2 | Optionally collect Reel URLs from a Facebook profile/page Reels tab with a Selenium-driven Chrome window. | `python -m reelbrain facebook-reels <url>` uses a persistent local Chrome profile, waits for manual login unless `--no-wait`, collects deduplicated canonical Reel URLs, and prints, writes `--csv`, and/or queues via `--import`; missing Selenium is an optional `WARN`. |

## 8. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-1 Cost | $0 recurring. No paid API or service may be a hard dependency. Every paid-or-limited service must have a free fallback. |
| NFR-2 Privacy | Video and audio are never retained. Only text is stored, locally. A `llm.local_only` switch forces all LLM and transcription work onto the user's machine. |
| NFR-3 Performance | Acknowledgement under 2 s. On the target Windows host, the processing-time target assumes cloud transcription and cloud LLM use: median reel processed in under 90 s and p95 under 5 min. Search under 1.5 s for 10,000 reels. |
| NFR-4 Reliability | A job is persisted before the user is acknowledged. A crash or reboot loses no accepted reel. All steps are idempotent. |
| NFR-5 Capacity | 10,000 reels; database under 200 MB. |
| NFR-6 Portability | Python 3.11+, runs on Windows, macOS, and Linux. |
| NFR-7 Maintainability | Categories, providers, models, schedules, and limits are configuration, not code. Core logic has automated tests (see TESTING.md). |
| NFR-8 Security | Single-user allowlist; secrets only in `.env`; parameterized SQL only; Telegram messages HTML-escaped. |
| NFR-9 Observability | Rotating log file, `/status` command, and one user-visible alert when a job permanently fails. |

## 9. Category taxonomy (defaults)

Configurable in `config.yaml`. The LLM must choose exactly one key.

| Key | Label | Covers |
|---|---|---|
| `ai` | AI and ML | Models, tools, agents, papers, prompts, AI news |
| `dsa` | DSA and coding | Algorithms, data structures, LeetCode patterns, competitive programming, system design |
| `productivity` | Productivity | Study methods, habits, workflows, tools |
| `career` | Internships and placements | Openings, deadlines, company updates, interview experiences, resume and referral tips, contests and hackathons with dates |
| `health` | Health and workout | Exercise, nutrition, sleep, mental wellbeing |
| `other` | Other | Anything else |

## 10. Scope by release

| Release | Contents |
|---|---|
| MVP (M1 to M3) | Capture, dedupe, extraction, transcription, LLM enrichment with provider chain, storage, hybrid search, category and status buttons, deadline reminders, weekly digest, `/status` |
| v1 (M4 to M5) | OCR, bulk import, search filters, snooze and timing questions, backups, export, retry and delete, supervisor |
| Later | Read-only web search page, Chrome extension to save from desktop, per-category digests, spaced-repetition style resurfacing, export to Obsidian or Notion Markdown, learning from category corrections, optional LightRAG knowledge-graph companion |

## 11. Success metrics

| Metric | Target |
|---|---|
| Shared reels reaching `complete` or `partial` within 10 minutes | 95% or higher |
| Category accuracy on the golden set | 85% or higher |
| Search Recall@5 on the search eval set | 80% or higher |
| Deadline precision (reminders with a correct date) | 90% or higher. A wrong reminder is worse than a missing one. |
| Monthly spend | $0 |
| Behavioral | Count of `new` reels older than 14 days trends down month over month |

## 12. Constraints and assumptions

- Instagram and Facebook offer no official API for saved posts. Capture is by user-initiated sharing and by the user's own data export. Optional Facebook profile/page Reel URL discovery uses Selenium in a user-driven Chrome window with manual login; no credentials are requested or stored by ReelBrain.
- The target host is Windows 10 using native Windows Python and PowerShell: Intel i5-7300U (2 cores / 4 threads), 7.9 GB RAM with approximately 6 GB used at idle, SSD, and no discrete GPU.
- On this host, transcription defaults to Groq with lazy local faster-whisper `base` int8 fallback. Ollama is optional and is not installed or required in Phase 0; `llm.local_only` is unsupported on this host.
- fastembed, RapidOCR, and faster-whisper are lazy-loaded; the worker runs one job at a time. The NumPy vector fallback may cache the embedding matrix in the bot process and refresh it on writes.
- yt-dlp support for Instagram and Facebook Reels is unofficial and can break; it is treated as an unreliable dependency. Facebook profile/page enumeration is not done by yt-dlp and instead uses optional Selenium scrolling in a manually logged-in Chrome profile, which is subject to Facebook login prompts, rate limits, and page changes.
- Free LLM tiers have changed before and can change again; their limits must be read from each provider's console, not hardcoded as facts. Free OpenRouter and NVIDIA models may emit reasoning/thinking tokens that consume the JSON response budget, so the config carries provider-specific `extra_body` overrides disabling thinking.
- Optional companions (LightRAG) run in their own isolated environment and are never hard dependencies; the core bot, worker, and tests must work unchanged when they are absent.
- The host machine is on most of the day. Telegram retains undelivered bot updates for only about 24 hours.
- Personal use only, low volume, user's own saved content, no redistribution.

## 13. Risks and mitigations

| Risk | Likelihood | Mitigation |
|---|---|---|
| Instagram or Facebook blocks or changes behavior so yt-dlp fails | High over time | Save URL and caption as `partial`; retry with backoff; update yt-dlp regularly; automatic instaloader fallback (Instagram only); optional gallery-dl backend and local cookies.txt; run from a home IP |
| Facebook login prompts, rate limits, or page changes block channel scraping | Medium | Retry `facebook-reels` without `--no-wait` and log in manually in the persistent Chrome profile; keep scrolling conservative; save single public Reels directly or use export URLs |
| A free LLM tier shrinks or disappears | Medium | Five-provider chain including NVIDIA (Ollama optional); limits live in config. |
| Wrong deadline causes a wrong reminder | Medium | Confidence field; low confidence triggers a confirmation question instead of reminders; sanity rules reject implausible dates. |
| Hindi or Hinglish transcription is poor on the small model | Medium | Configurable Whisper model (`small` recommended for Hindi); LLM also uses caption and on-screen text. |
| Host machine is off for days | Medium | Queue persists; Telegram holds updates about 24 hours; user keeps the reel saved in Instagram/Facebook as a backup. |
| SQLite extension loading disabled in the user's Python | Medium | Documented fallback: store embeddings as BLOBs and run brute-force cosine search with NumPy (fine under 20,000 rows). |
| LLM returns malformed JSON | High | Schema validation, one repair retry, then fall through to the next provider. |
| Instagram/Facebook terms of service | Low at this scale | Personal use, own content, low volume, no media retention, no automated login; the optional Facebook collector relies on the user's own manual Chrome login and keeps its profile local (gitignored `data/`). |

## 14. Open questions

1. **Resolved:** Windows 10, native Windows Python, Intel i5-7300U, 7.9 GB RAM, no discrete GPU. This selects cloud Groq transcription by default and local faster-whisper `base` int8 only as a lazy fallback. Ollama remains optional and is not required in Phase 0.
2. Exact structure of the user's Instagram/Facebook export (varies by export version); the importer is URL-regex based to avoid depending on it. This does not block Phase 0.
3. Whether the user wants a different default digest day and time. The default remains Sunday 19:00 Asia/Kolkata and this does not block Phase 0.
4. Whether any additional categories are needed beyond the defaults. The six defaults remain in use and this does not block Phase 0.

## 15. Glossary

| Term | Meaning |
|---|---|
| Shortcode | The unique ID in a reel URL: the Instagram code `ABC123` in `/reel/ABC123/`, or the namespaced Facebook id `fb_<video_id>` (for example `fb_636216875539019`) |
| Enrichment | The LLM step that produces summary, category, tags, and deadline |
| Partial | A reel saved with incomplete data because a pipeline step failed |
| Provider chain | Ordered list of LLM services tried in turn until one succeeds |
| RRF | Reciprocal Rank Fusion, the method used to merge keyword and semantic search rankings |
| Golden set | Hand-labeled reels used to measure enrichment quality |
