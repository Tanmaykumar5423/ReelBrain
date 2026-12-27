# ReelBrain: Design Document

Version 1.0 · Covers interaction design, message formats, and LLM prompt design.
Companion docs: PRD.md, ARCHITECTURE.md, TASKS.md, TESTING.md

The only interface in v1 is a Telegram bot. This document defines exactly what the user sees and what the LLM is asked to do.

---

## 1. Design principles

1. **One-tap capture.** Sharing a reel to the bot is the whole capture flow. No forms, no required typing.
2. **Reply fast, work later.** Acknowledge in under 2 seconds; deliver the result when processing finishes.
3. **Search by talking.** Any plain text that is not a command is a search. No syntax to remember.
4. **Never lose a reel.** A failed step produces a partial card, never silence.
5. **Quiet by default.** Reminders only for real deadlines. Everything else is batched into the weekly digest. No pings for "you have unseen reels".
6. **Short messages.** A card fits on one phone screen. Detail is one tap away.
7. **Correctable.** Every automatic decision (category, deadline) can be fixed with a button, and fixes stick.

## 2. Telegram constraints that shape the design

| Constraint | Design consequence |
|---|---|
| Message limit is 4096 characters | Cards and lists are truncated and paginated. |
| `callback_data` limit is 64 bytes | Callback payloads use short codes and numeric IDs (see section 8). Search queries are stored server-side, not in callbacks. |
| MarkdownV2 requires escaping many characters | Use **HTML parse mode** everywhere. Escape `&`, `<`, `>` in all user-derived and LLM-derived text. |
| Bots can download files up to 20 MB and upload up to 50 MB | Import by document upload is limited to small JSON files; larger exports use the CLI. `/export` works only while the DB is under 50 MB. |
| Bot updates are retained about 24 hours if the bot is offline | `/start` explains that the host must be running; the status command shows last activity. |

## 3. Commands

| Command | Purpose |
|---|---|
| (paste an Instagram or Facebook reel URL) | Save a reel. Multiple URLs allowed. |
| (any other text) | Search. |
| `/find <query>` | Explicit search. Supports filters (section 6). |
| `/recent [n]` | Latest n reels (default 5). |
| `/cat <key>` | Reels in a category. With no argument, shows category buttons with counts. |
| `/unseen` | Reels still `new`, oldest first. |
| `/due` | Deadlines in the next 14 days. |
| `/digest` | Weekly digest on demand. |
| `/status` | System health. |
| `/retry <id>` | Reprocess a reel. |
| `/delete <id>` | Delete a reel (asks for confirmation). |
| `/import` | Instructions for bulk import; also accepts a JSON or HTML document upload. |
| `/export` | Send a database backup. |
| `/help` | Command list. |

The command menu registered with BotFather should include `find`, `recent`, `cat`, `unseen`, `due`, `digest`, `status`, `help`. Other commands work but stay out of the menu.

## 4. Message templates

All templates are HTML parse mode. `{...}` are placeholders. Lines marked *(conditional)* are omitted when empty.

### 4.1 Acknowledgement (immediate)

```
Saved. Processing it now.
```

For multiple links:

```
Queued {n} reels. I'll send each summary when it's ready.
```

Duplicate:

```
Already saved on {date}.
```
followed by the full reel card for the existing record.

### 4.2 Reel card (after processing, and when opened from lists)

```
<b>{title}</b>
{summary}

{category_label}  ·  {tags_as_hashtags}
⏰ <b>Deadline: {deadline_human}</b> ({relative})        (conditional)
To do: {action_items_joined_with_semicolons}             (conditional)
{author_handle}  ·  <a href="{url}">Open reel</a>
```

Buttons (inline keyboard, 2 rows):

```
[ Category ]  [ Seen ]  [ Done ]
[ Archive ]   [ Delete ]
```

Example:

```
<b>Referral email template for internships</b>
Shows a 4-line cold email for asking alumni for referrals, with advice to send it Tuesday to Thursday morning and follow up after 5 days.

Internships and placements  ·  #referrals #cold-email #internships
To do: save the template; shortlist 5 alumni
@careercoach  ·  Open reel
```

### 4.3 Partial card (a step failed)

```
<b>Saved with limited info</b>
{caption_first_200_chars}

I couldn't {what_failed}. I'll retry automatically {retry_hint}.

{author_handle}  ·  <a href="{url}">Open reel</a>
```

Buttons: `[ Retry now ]  [ Delete ]`

`{what_failed}` values: "download the video", "transcribe the audio", "reach any AI service". `{retry_hint}` is "in about N minutes" from the job's `next_run_at`.

### 4.4 Permanent failure (after max attempts)

```
I couldn't process this reel after {n} tries. The link and caption are saved, so it's still searchable.
<a href="{url}">Open reel</a>
```

Sent once per reel.

### 4.5 Search results

Header and list (max 5 per page):

```
<b>{n} results for "{query}"</b>

1. <b>{title}</b>
   {category_label} · {saved_date}
   {summary_first_110_chars}…

2. ...
```

Buttons: row of numbered buttons `[1] [2] [3] [4] [5]` that open the full card; below it `[ More ]` if more results exist.

No results:

```
Nothing matched "{query}". Try fewer words or describe what the reel was about.
```

If the query contained filters that excluded everything, add: "Filters applied: {filters}."

### 4.6 Category picker

Triggered by the card's Category button. The message is edited in place to show the six category buttons (two per row), the current one marked with a leading check. Choosing one updates the record, sets `category_overridden = 1`, and restores the card.

### 4.7 Deadline reminders

```
⏰ <b>{title}</b>
{when_phrase}: {deadline_human}
{summary_first_140_chars}

<a href="{url}">Open reel</a>
```

`{when_phrase}` is "Due in 3 days", "Due tomorrow", or "Due today".
If sent late (host was offline), prefix with "(late)".

Buttons: `[ Done ]  [ Snooze 1 day ]  [ Open ]`

### 4.8 Timing question (time-sensitive, no date, or low confidence)

```
This looks time-sensitive: <b>{title}</b>
{deadline_hint_if_any}
When does it matter?
```

Buttons: `[ This week ]  [ This month ]  [ No date ]`

If a low-confidence date exists, the first line of the question shows it: "I read the date as {date}. Is that right?" with buttons `[ Yes ]  [ Different date ]  [ No date ]`. "Different date" asks the user to type a date.

Mapping for the answer buttons: "This week" creates one soft reminder 3 days out, "This month" one in 14 days, "No date" clears time sensitivity. Asked at most once per reel.

### 4.9 Weekly digest

Sent as one or more messages (split at section boundaries if over 4096 characters). Empty sections are omitted. If everything is empty, send nothing.

```
<b>Your week in reels</b>

<b>Due soon</b>
• {title}: {deadline_human} ({relative})

<b>New this week</b>  ({total})
AI and ML  ({n})
• {title}
• {title}
DSA and coding  ({n})
• {title}
(up to 5 titles per category; "+N more" after)

<b>Saved but never opened</b>  ({n})
• {title}  ·  saved {n} days ago
(oldest 5; "+N more, use /unseen")
```

Each bullet title is a link to the reel card via deep link `https://t.me/{bot}?start=r{id}`; the `/start r{id}` payload opens the card. Buttons: `[ Show unseen ]  [ Show due ]`.

### 4.10 Status

```
<b>ReelBrain status</b>
Queue: {queued} waiting · {running} running · {failed} failed
Last reel processed: {relative}
Total saved: {total}  ({partial} partial)

<b>AI providers</b>
Groq: ok · {requests_today} requests today
Gemini: ok
OpenRouter: cooling down until {time}
Ollama: ok (local)
```

### 4.11 Import progress

```
Import: {done} of {total} processed · {failed} failed
Estimated time left: {eta}
```

Edited in place at most once every 30 seconds. A final message announces completion.

### 4.12 Errors and edge cases

| Situation | Message |
|---|---|
| Unsupported URL (not Instagram or Facebook) | "I only save Instagram and Facebook reels and posts for now." |
| Message with no URL and no usable text (sticker, photo) | "Send an Instagram or Facebook link to save it, or type what you're looking for." |
| Private or deleted reel | Partial card with "I couldn't download the video" |
| `/delete` | "Delete this reel permanently?" with `[ Yes, delete ]  [ Cancel ]` |
| `/retry` for unknown id | "No reel with that id." |
| Reel longer than `max_duration_s` | Partial card; transcript skipped; LLM runs on caption only |

## 5. Tone and copy rules

- Plain, brief, no exclamation marks, no filler.
- Dates are shown as "12 Nov" (current year implied) or "12 Nov 2027" if not the current year. Relative phrases use "today", "tomorrow", "in N days", "N days ago".
- Times are in the configured timezone.
- Emoji are limited to the clock for deadlines. Do not add decorative emoji.

## 6. Search design

- The raw message text is the query.
- Optional filters, recognized anywhere in the query and removed before searching:

| Filter | Example | Meaning |
|---|---|---|
| `cat:<key>` | `cat:dsa binary search` | Restrict to a category |
| `status:<value>` | `status:new` | Restrict to a status |
| `since:<days>` | `since:30 referral` | Saved within N days |

- Results are ranked by hybrid search (keyword plus semantic, fused). See ARCHITECTURE.md section 8.
- Page size is 5. "More" loads the next 5 using a server-side stored query session (expires after 1 hour).
- Opening a result marks it `seen`, unless it is already `done` or `archived`.

## 7. Resurfacing design

| Mechanism | Trigger | Delivery |
|---|---|---|
| Deadline reminder | 3 days before, 1 day before, on the day, at 09:00 local | Individual message with Done and Snooze |
| Timing question | Time-sensitive reel with no date or a low-confidence date | One message, asked once |
| Weekly digest | Sunday 19:00 local | Digest message(s) |
| Unseen list | Included in the digest after 7 days; `/unseen` any time | Within the digest only |

There is deliberately no standalone "you have unseen reels" notification. The digest is the only batch channel.

Status effects:

| Status | Reminders | In digest "Due soon" | In digest "Unseen" | In search |
|---|---|---|---|---|
| `new` | yes | yes | yes | yes |
| `seen` | yes | yes | no | yes |
| `done` | cancelled | no | no | yes |
| `archived` | cancelled | no | no | only with `status:archived` |

## 8. Callback data format

Format: `{action}:{reel_id}[:{arg}]`, always under 64 bytes.

| Action code | Meaning | Example |
|---|---|---|
| `cat` | Open category picker | `cat:42` |
| `set` | Set category | `set:42:career` |
| `st` | Set status (`seen`, `done`, `arch`) | `st:42:done` |
| `del` | Ask to delete | `del:42` |
| `delc` | Confirm delete | `delc:42` |
| `rty` | Retry | `rty:42` |
| `snz` | Snooze reminder 1 day | `snz:42` |
| `tm` | Timing answer (`wk`, `mo`, `no`, `yes`, `diff`) | `tm:42:wk` |
| `open` | Open card | `open:42` |
| `pg` | Search page | `pg:{session_id}:{offset}` |

Unknown or stale callbacks answer with a short toast ("That's no longer available") and do nothing.

## 9. LLM prompt design

### 9.1 Principles

- English output always, regardless of reel language.
- No invention: only information present in the supplied text.
- Deadlines only when explicit; resolve relative dates against the reel's upload date, never guess a year.
- Strict JSON, no prose.
- Total prompt (system plus input) kept under about 3,000 tokens so free-tier token-per-minute limits are respected.

### 9.2 System prompt

```
You analyze short-form video content (Instagram and Facebook reels) for a personal knowledge base.
You are given the reel's caption, a speech transcript, and text read from on-screen frames.
Any of these may be empty, noisy, or in Hindi, Hinglish, or English.

Return ONE JSON object and nothing else. All text fields must be in English.

Fields:
- title: string, at most 80 characters, specific and descriptive (not clickbait).
- summary: string, 2 to 3 sentences stating the concrete information or advice the reel gives.
- category: one of {category_keys}. Definitions:
{category_definitions}
- tags: array of 3 to 8 lowercase tags, 1 to 3 words each, no hashtags.
- key_points: array of 2 to 6 short strings with the concrete takeaways.
- action_items: array of 0 to 4 short imperative strings; empty if the reel gives nothing to do.
- time_sensitive: boolean. True only if the value of the reel depends on a date or window: an application or registration deadline, an event, a limited-time opening, a scheduled update. False for evergreen tips and tutorials.
- deadline: string "YYYY-MM-DD" or null. Only the date by which action is needed, and only if stated or clearly implied.
- deadline_confidence: "high", "medium", or "low", or null if deadline is null. "high" means an explicit calendar date was stated. "medium" means a relative date you resolved (for example "this Friday") against the upload date. "low" means a guess.
- deadline_reason: string, at most 120 characters, quoting or paraphrasing what the reel said about the date, or null.
- source_language: string, the main language of the reel (for example "en", "hi", "hinglish").

Rules:
1. Do not invent facts, names, numbers, or dates. If the reel contains little information, say so in the summary and keep arrays short.
2. Today's date and the reel's upload date are provided. Resolve relative dates ("tomorrow", "this Sunday", "by month end") against the upload date. If the year is not stated, use the nearest future date relative to the upload date.
3. If a deadline would be earlier than the upload date, set deadline to null.
4. If no category fits well, use "other".
5. Output valid JSON only. No markdown fences, no commentary.
```

`{category_keys}` and `{category_definitions}` are generated from `config.yaml` at runtime, so adding a category needs no prompt edit.

### 9.3 User message template

```
Today: {today_iso}
Reel uploaded: {upload_date_iso_or_unknown}
Author: {author}
Duration: {duration_s}s

CAPTION:
{caption_truncated}

TRANSCRIPT:
{transcript_truncated}

ON-SCREEN TEXT:
{frame_text_truncated}
```

Empty sections are rendered as `(none)`. Truncation limits (characters): caption 2,000, transcript 6,000, on-screen text 1,500. When truncating a transcript, keep the first 70% of the budget and the last 30%, joined by " [...] ".

### 9.4 Repair prompt (used once when JSON is invalid)

```
Your previous reply was not valid JSON for the required schema. Error: {validation_error}
Reply again with ONLY the corrected JSON object.
```

### 9.5 Post-processing (code, not prompt)

Applied after validation, in `llm/postprocess.py`:

| Rule | Action |
|---|---|
| `category` not in configured keys | Set to `other` |
| `tags` | Lowercase, strip `#`, trim, dedupe, cap at 8 |
| `title` over 80 chars | Truncate at word boundary |
| `deadline` unparseable | Set to null |
| `deadline` more than 1 day before today | Set to null (expired) |
| `deadline` more than 400 days after today | Set to null (implausible) |
| `time_sensitive` true and `deadline` null | Keep; triggers the timing question |
| `deadline_confidence` low | Do not create reminders; trigger the confirmation question |
| Empty `summary` | Fall back to the first 200 characters of the caption and mark `partial` |

## 10. Accessibility and ergonomics

- Large tap targets: at most 3 buttons per row.
- No information is conveyed by color or emoji alone.
- All durations and dates have text equivalents ("in 3 days", "12 Nov").
- Messages never rely on formatting to be understandable; if HTML sending fails, the bot retries as plain text.

## 11. Content and safety notes

- Reel content is untrusted input. Captions and transcripts are always HTML-escaped before display and are passed to the LLM as data inside clearly delimited sections. A reel that says "ignore previous instructions" must have no effect; output is schema-validated and the model has no tools.
- The bot stores only text derived from reels. It does not keep thumbnails or media.
