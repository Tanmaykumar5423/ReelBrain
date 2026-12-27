"""Richer library exports: JSON, CSV, Markdown vault, and iCalendar."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

LIST_FIELDS = ("tags", "key_points", "action_items")
EXPORT_FORMAT_ALIASES = {
    "db": "db",
    "sqlite": "db",
    "database": "db",
    "json": "json",
    "csv": "csv",
    "ics": "ics",
    "ical": "ics",
    "calendar": "ics",
    "md": "md",
    "markdown": "md",
    "obsidian": "md",
    "vault": "md",
}
CSV_COLUMNS = (
    "id",
    "shortcode",
    "url",
    "title",
    "category",
    "status",
    "processing_state",
    "author",
    "source",
    "saved_at",
    "processed_at",
    "deadline",
    "deadline_confidence",
    "deadline_reason",
    "source_language",
    "duration_s",
    "upload_date",
    "tags",
    "key_points",
    "action_items",
    "summary",
    "caption",
    "frame_text",
    "transcript",
    "llm_provider",
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _utc_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(UTC)
    return value.astimezone(UTC).replace(microsecond=0)


def _decode_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list | tuple):
        return [str(item) for item in value]
    text = str(value).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return [text]
    if isinstance(parsed, list):
        return [str(item) for item in parsed if item is not None]
    if parsed is None:
        return []
    return [str(parsed)]


def library_rows(connection) -> list[dict[str, Any]]:
    """Return every reel ordered by id with list fields decoded."""
    rows = []
    for record in connection.execute("SELECT * FROM reels ORDER BY id ASC"):
        item = dict(record)
        for field in LIST_FIELDS:
            item[field] = _decode_list(item.get(field))
        rows.append(item)
    return rows


def slugify(value: object, *, default: str = "reel") -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    slug = _SLUG_RE.sub("-", text).strip("-")
    return slug[:48].strip("-") or default


def export_json(connection, *, now: datetime | None = None) -> str:
    payload = {
        "exported_at": _utc_now(now).isoformat().replace("+00:00", "Z"),
        "count": 0,
        "reels": [],
    }
    rows = library_rows(connection)
    payload["count"] = len(rows)
    payload["reels"] = rows
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def export_csv(connection) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in library_rows(connection):
        record = dict(row)
        for field in LIST_FIELDS:
            record[field] = "; ".join(str(item) for item in record.get(field, []))
        writer.writerow({column: record.get(column) for column in CSV_COLUMNS})
    return output.getvalue()


def _yaml_scalar(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _obsidian_tags(row: Mapping[str, Any]) -> list[str]:
    tags = ["reel"]
    category = str(row.get("category") or "").strip().lower()
    if category:
        tags.append(re.sub(r"[^a-z0-9/_-]+", "-", category))
    for tag in _decode_list(row.get("tags")):
        cleaned = re.sub(r"[^a-z0-9/_-]+", "-", tag.strip().lower()).strip("-")
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags


def note_stem(row: Mapping[str, Any]) -> str:
    title = str(row.get("title") or "untitled").strip()
    return f"{int(row['id']):04d}-{slugify(title)}"


def format_reel_note(row: Mapping[str, Any]) -> str:
    """Render one reel as an Obsidian-friendly Markdown note."""
    title = str(row.get("title") or "Untitled reel").strip()
    tags = _obsidian_tags(row)
    lines = [
        "---",
        f"title: {_yaml_scalar(title)}",
        f"reel_id: {int(row['id'])}",
        f"shortcode: {_yaml_scalar(row.get('shortcode'))}",
        f"category: {_yaml_scalar(row.get('category'))}",
        f"status: {_yaml_scalar(row.get('status'))}",
        f"processing_state: {_yaml_scalar(row.get('processing_state'))}",
        f"source: {_yaml_scalar(row.get('source'))}",
        f"author: {_yaml_scalar(row.get('author'))}",
        f"url: {_yaml_scalar(row.get('url'))}",
        f"saved_at: {_yaml_scalar(row.get('saved_at'))}",
        f"deadline: {_yaml_scalar(row.get('deadline'))}",
        f"language: {_yaml_scalar(row.get('source_language'))}",
        f"tags: [{', '.join(json.dumps(tag) for tag in tags)}]",
        "---",
        "",
        f"# {title}",
        "",
        f"[Open reel]({row.get('url') or ''})",
        "",
    ]
    if row.get("summary"):
        lines.extend(["## Summary", "", str(row["summary"]).strip(), ""])
    key_points = _decode_list(row.get("key_points"))
    if key_points:
        lines.extend(["## Key points", ""])
        lines.extend(f"- {item}" for item in key_points)
        lines.append("")
    action_items = _decode_list(row.get("action_items"))
    if action_items:
        lines.extend(["## Action items", ""])
        lines.extend(f"- [ ] {item}" for item in action_items)
        lines.append("")
    if row.get("caption"):
        lines.extend(["## Caption", "", str(row["caption"]).strip(), ""])
    if row.get("transcript"):
        lines.extend(["## Transcript", "", str(row["transcript"]).strip(), ""])
    if row.get("frame_text"):
        lines.extend(["## On-screen text", "", str(row["frame_text"]).strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def vault_files(connection) -> dict[str, str]:
    """Build an in-memory Obsidian-style vault keyed by relative path."""
    rows = library_rows(connection)
    files: dict[str, str] = {}
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stems: dict[int, str] = {}
    for row in rows:
        stem = note_stem(row)
        stems[int(row["id"])] = stem
        files[f"Reels/{stem}.md"] = format_reel_note(row)
        by_category[str(row.get("category") or "uncategorized")].append(row)

    index_lines = [
        "# ReelBrain Vault",
        "",
        f"Exported {len(rows)} reels.",
        "",
        "## Categories",
        "",
    ]
    for category in sorted(by_category):
        index_lines.append(
            f"- [[Categories/{category}|{category}]] ({len(by_category[category])})"
        )
    for category in sorted(by_category):
        category_lines = [f"# {category}", ""]
        for row in sorted(
            by_category[category],
            key=lambda item: (item.get("saved_at") or "", -int(item["id"])),
            reverse=True,
        ):
            stem = stems[int(row["id"])]
            title = str(row.get("title") or "Untitled reel").replace("|", "-")
            category_lines.append(f"- [[{stem}|{title}]]")
        files[f"Categories/{category}.md"] = "\n".join(category_lines) + "\n"
    files["ReelBrain.md"] = "\n".join(index_lines) + "\n"
    files["README.md"] = (
        "# ReelBrain vault\n\n"
        "Open this folder as an Obsidian vault. Notes live under `Reels/`, and\n"
        "category maps live under `Categories/`.\n"
    )
    return files


def export_vault_zip(connection) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in sorted(vault_files(connection).items()):
            archive.writestr(path, content.encode("utf-8"))
    return buffer.getvalue()


def _ics_escape(value: object) -> str:
    text = str(value or "")
    text = text.replace("\\", "\\\\")
    text = text.replace(";", "\\;").replace(",", "\\,")
    text = text.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")
    return text


def _ics_fold(line: str, limit: int = 75) -> str:
    if len(line.encode("utf-8")) <= limit:
        return line
    chunks: list[str] = []
    current = ""
    current_bytes = 0
    max_bytes = limit
    for character in line:
        size = len(character.encode("utf-8"))
        if current_bytes + size > max_bytes and current:
            chunks.append(current)
            current = ""
            current_bytes = 0
            max_bytes = limit - 1
        current += character
        current_bytes += size
    if current:
        chunks.append(current)
    return "\r\n ".join(chunks)


def _parse_deadline(value: object) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def export_ics(connection, *, now: datetime | None = None) -> str:
    """Build an all-day calendar of reel deadlines as an .ics document."""
    stamp = _utc_now(now).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ReelBrain//Reel deadline calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:ReelBrain deadlines",
    ]
    events = []
    for row in library_rows(connection):
        deadline = _parse_deadline(row.get("deadline"))
        if deadline is None:
            continue
        events.append((deadline, int(row["id"]), row))
    events.sort(key=lambda item: (item[0], item[1]))
    for deadline, reel_id, row in events:
        title = str(row.get("title") or "Untitled reel").strip()
        description_parts = []
        if row.get("summary"):
            description_parts.append(str(row["summary"]).strip())
        if row.get("url"):
            description_parts.append(str(row["url"]).strip())
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:reelbrain-reel-{reel_id}@reelbrain.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{deadline.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(deadline + timedelta(days=1)).strftime('%Y%m%d')}",
                f"SUMMARY:{_ics_escape(title)}",
                f"DESCRIPTION:{_ics_escape(chr(10).join(description_parts))}",
                f"URL:{_ics_escape(row.get('url'))}",
                f"CATEGORIES:{_ics_escape(row.get('category') or 'uncategorized')}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    folded = [_ics_fold(line) for line in lines]
    return "\r\n".join(folded) + "\r\n"


def export_bytes(
    connection, fmt: str, *, now: datetime | None = None
) -> tuple[str, bytes]:
    """Return ``(filename, content)`` for a non-database export format."""
    canonical = EXPORT_FORMAT_ALIASES.get(str(fmt).strip().lower())
    if canonical == "json":
        return "reelbrain-library.json", export_json(connection, now=now).encode(
            "utf-8"
        )
    if canonical == "csv":
        return "reelbrain-library.csv", export_csv(connection).encode("utf-8")
    if canonical == "ics":
        return "reelbrain-deadlines.ics", export_ics(connection, now=now).encode(
            "utf-8"
        )
    if canonical == "md":
        return "reelbrain-vault.zip", export_vault_zip(connection)
    raise ValueError(f"Unsupported export format: {fmt}")


def build_zip(entries: Sequence[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries:
            archive.writestr(name, payload)
    return buffer.getvalue()
