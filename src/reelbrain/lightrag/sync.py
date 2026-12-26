"""Incremental sync of ReelBrain reels into a local LightRAG server."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SYNC_STATE_NAME = "sync_state.json"
STATE_VERSION = 1
DEFAULT_BASE_URL = "http://127.0.0.1:9621"
DEFAULT_TIMEOUT_S = 900.0
DEFAULT_POLL_INTERVAL_S = 2.0
PAGE_SIZE = 200
MAX_PAGES = 1000
TERMINAL_SUCCESS = frozenset({"processed"})
TERMINAL_FAILURE = frozenset({"failed"})
REEL_COLUMNS = (
    "id",
    "shortcode",
    "url",
    "source",
    "author",
    "caption",
    "upload_date",
    "duration_s",
    "transcript",
    "frame_text",
    "source_language",
    "title",
    "summary",
    "category",
    "tags",
    "key_points",
    "action_items",
    "deadline",
    "deadline_confidence",
    "deadline_reason",
    "processing_state",
    "status",
    "llm_provider",
    "saved_at",
    "processed_at",
)

Transport = Callable[
    [str, str, dict[str, str], bytes | None, float], "TransportResponse"
]


class LightRAGSyncError(RuntimeError):
    """Raised when reels cannot be synced into LightRAG."""


class LightRAGClientError(LightRAGSyncError):
    """Raised when the LightRAG HTTP API returns an error."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class LightRAGConflictError(LightRAGClientError):
    """Raised on HTTP 409 from the LightRAG API."""


class LightRAGTimeoutError(LightRAGSyncError):
    """Raised when LightRAG does not finish an operation before the deadline."""


class StateError(LightRAGSyncError):
    """Raised when the local sync state file cannot be trusted."""


@dataclass(frozen=True)
class TransportResponse:
    status: int
    body: bytes


@dataclass(frozen=True)
class ReelDocument:
    reel_id: int
    file_source: str
    markdown: str
    content_hash: str
    title: str


@dataclass(frozen=True)
class SyncResult:
    reel_id: int
    file_source: str
    action: str
    doc_id: str | None = None
    detail: str | None = None


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 timestamp with a Z suffix."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_status(value: Any) -> str:
    """Normalize LightRAG document status values for comparisons."""
    return str(value or "").strip().lower()


def reel_file_source(reel_id: int) -> str:
    """Return the stable, safe LightRAG file_source for a reel."""
    return f"reelbrain-reel-{int(reel_id)}.md"


def content_hash(markdown: str) -> str:
    """Return a stable content hash for change detection."""
    digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list | tuple):
        items: Sequence[Any] = value
    else:
        text = str(value).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [text]
        if isinstance(parsed, list):
            items = parsed
        elif parsed is None:
            return []
        else:
            item = str(parsed).strip()
            return [item] if item else []
    cleaned = [_clean(item) for item in items]
    return [item for item in cleaned if item]


def is_indexable(row: Mapping[str, Any]) -> bool:
    """Return True when a reel has at least one piece of usable knowledge."""
    text_fields = ("summary", "caption", "transcript", "frame_text")
    if any(_clean(row.get(field)) for field in text_fields):
        return True
    return bool(_as_list(row.get("key_points")) or _as_list(row.get("action_items")))


def _display_title(row: Mapping[str, Any]) -> str:
    title = re.sub(r"\s+", " ", _clean(row.get("title"))).strip()
    if title:
        return title
    summary = _clean(row.get("summary"))
    if summary:
        first = re.sub(r"\s+", " ", summary.splitlines()[0]).strip().rstrip(".")
        if len(first) > 80:
            first = first[:77].rstrip() + "..."
        if first:
            return first
    shortcode = _clean(row.get("shortcode"))
    return f"Reel {shortcode}" if shortcode else f"Reel {row.get('id', '')}".strip()


def format_reel_markdown(row: Mapping[str, Any]) -> str:
    """Render one reel as deterministic Markdown for LightRAG ingestion."""
    lines: list[str] = [f"# {_display_title(row)}", "", "## Metadata", ""]

    url = _clean(row.get("url"))
    if url:
        lines.append(f"- URL: {url}")
    shortcode = _clean(row.get("shortcode"))
    if shortcode:
        lines.append(f"- Shortcode: {shortcode}")
    author = _clean(row.get("author"))
    if author:
        lines.append(f"- Creator: {author}")
    category = _clean(row.get("category"))
    if category:
        lines.append(f"- Category: {category}")
    upload_date = _clean(row.get("upload_date"))
    if upload_date:
        lines.append(f"- Upload date: {upload_date}")
    deadline = _clean(row.get("deadline"))
    if deadline:
        confidence = _clean(row.get("deadline_confidence")) or "unknown"
        lines.append(f"- Deadline: {deadline} (confidence: {confidence})")
    deadline_reason = _clean(row.get("deadline_reason"))
    if deadline_reason:
        lines.append(f"- Deadline note: {deadline_reason}")
    duration = _clean(row.get("duration_s"))
    if duration:
        lines.append(f"- Duration: {duration} seconds")
    language = _clean(row.get("source_language"))
    if language:
        lines.append(f"- Source language: {language}")
    tags = _as_list(row.get("tags"))
    if tags:
        lines.append(f"- Tags: {', '.join(tags)}")
    source = _clean(row.get("source"))
    if source:
        lines.append(f"- Source: {source}")

    summary = _clean(row.get("summary"))
    if summary:
        lines.extend(["", "## Summary", "", summary])

    key_points = _as_list(row.get("key_points"))
    if key_points:
        lines.extend(["", "## Key points", ""])
        lines.extend(f"- {item}" for item in key_points)

    action_items = _as_list(row.get("action_items"))
    if action_items:
        lines.extend(["", "## Action items", ""])
        lines.extend(f"- {item}" for item in action_items)

    caption = _clean(row.get("caption"))
    if caption:
        lines.extend(["", "## Caption", "", caption])

    transcript = _clean(row.get("transcript"))
    if transcript:
        lines.extend(["", "## Transcript", "", transcript])

    frame_text = _clean(row.get("frame_text"))
    if frame_text:
        lines.extend(["", "## On-screen text", "", frame_text])

    return "\n".join(lines).rstrip() + "\n"


def load_reel_documents(
    db_path: Path,
    *,
    reel_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ReelDocument]:
    """Read indexable reels from the ReelBrain database without modifying it."""
    if limit is not None and limit < 1:
        raise LightRAGSyncError("limit must be a positive integer")
    path = Path(db_path)
    if not path.exists():
        raise LightRAGSyncError(f"Database not found: {path}")
    if reel_ids:
        ids = sorted({int(reel_id) for reel_id in reel_ids})
    else:
        ids = []
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as error:
        raise LightRAGSyncError(f"Unable to open database {path}: {error}") from error
    connection.row_factory = sqlite3.Row
    try:
        query = f"SELECT {', '.join(REEL_COLUMNS)} FROM reels"
        params: list[Any] = []
        if ids:
            placeholders = ", ".join("?" for _ in ids)
            query += f" WHERE id IN ({placeholders})"
            params.extend(ids)
        query += " ORDER BY id ASC"
        rows = [dict(row) for row in connection.execute(query, params)]
    except sqlite3.Error as error:
        raise LightRAGSyncError(f"Unable to read reels from {path}: {error}") from error
    finally:
        connection.close()

    documents: list[ReelDocument] = []
    for row in rows:
        if not is_indexable(row):
            continue
        markdown = format_reel_markdown(row)
        documents.append(
            ReelDocument(
                reel_id=int(row["id"]),
                file_source=reel_file_source(int(row["id"])),
                markdown=markdown,
                content_hash=content_hash(markdown),
                title=_display_title(row),
            )
        )
        if limit is not None and len(documents) >= limit:
            break
    return documents


def load_state(path: Path) -> dict[str, dict[str, Any]]:
    """Load the incremental sync state keyed by file_source."""
    state_path = Path(path)
    if not state_path.exists():
        return {}
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise StateError(
            f"Unable to read LightRAG sync state {state_path}: {error}"
        ) from error
    if not isinstance(payload, dict):
        raise StateError(f"LightRAG sync state {state_path} must be a JSON object")
    version = payload.get("version", STATE_VERSION)
    if version != STATE_VERSION:
        raise StateError(
            f"Unsupported LightRAG sync state version {version!r} in {state_path}"
        )
    documents = payload.get("documents", {})
    if not isinstance(documents, dict):
        raise StateError(
            f"LightRAG sync state {state_path} has an invalid documents mapping"
        )
    return {
        str(key): dict(value)
        for key, value in documents.items()
        if isinstance(key, str) and isinstance(value, dict)
    }


def save_state(path: Path, documents: Mapping[str, Mapping[str, Any]]) -> None:
    """Atomically write sync state so an interrupted run cannot corrupt it."""
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": STATE_VERSION,
        "documents": {key: dict(value) for key, value in sorted(documents.items())},
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    handle_fd, temp_name = tempfile.mkstemp(
        prefix=state_path.name + ".", suffix=".tmp", dir=str(state_path.parent)
    )
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp_name, state_path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def urllib_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout_s: float,
) -> TransportResponse:
    """Perform one HTTP request without hiding HTTP error responses."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return TransportResponse(response.status, response.read())
    except urllib.error.HTTPError as error:
        try:
            payload = error.read()
        finally:
            error.close()
        return TransportResponse(error.code, payload)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise LightRAGClientError(
            f"Could not reach LightRAG at {url}: {reason}. "
            "Start it with: python scripts/lightrag_server.py"
        ) from error


def _error_detail(decoded: Any) -> str:
    if isinstance(decoded, dict):
        detail = decoded.get("detail")
        if detail is None:
            detail = decoded.get("message")
        if isinstance(detail, str):
            return detail
        if detail is not None:
            return json.dumps(detail, ensure_ascii=False)[:400]
    if isinstance(decoded, str):
        return decoded[:400]
    return ""


class LightRAGClient:
    """Minimal HTTP client for the LightRAG document API."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        api_key: str = "",
        *,
        timeout_s: float = 60.0,
        transport: Transport | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not _clean(api_key):
            raise ValueError("A LightRAG API key is required")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self.timeout_s = timeout_s
        self._transport = transport or urllib_transport
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic

    def _request(
        self, method: str, path: str, payload: Mapping[str, Any] | None = None
    ) -> tuple[int, Any]:
        url = self.base_url + path
        body = (
            None
            if payload is None
            else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        headers = {"Accept": "application/json", "X-API-Key": self._api_key}
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        response = self._transport(method, url, headers, body, self.timeout_s)
        try:
            decoded = (
                json.loads(response.body.decode("utf-8")) if response.body else None
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            decoded = None
        return response.status, decoded

    def request_json(
        self, method: str, path: str, payload: Mapping[str, Any] | None = None
    ) -> Any:
        status, decoded = self._request(method, path, payload)
        if 200 <= status < 300:
            return decoded
        detail = _error_detail(decoded) or f"HTTP {status}"
        if status == 409:
            raise LightRAGConflictError(detail, status_code=status)
        if status in (401, 403):
            raise LightRAGClientError(
                "LightRAG rejected the API key "
                f"(HTTP {status}). Check LIGHTRAG_API_KEY in "
                ".lightrag/.env matches the running server.",
                status_code=status,
            )
        raise LightRAGClientError(
            f"LightRAG {method} {path} failed (HTTP {status}): {detail}",
            status_code=status,
        )

    def insert_text(self, text: str, file_source: str) -> str:
        payload = {"text": text, "file_source": file_source}
        data = self.request_json("POST", "/documents/text", payload)
        if not isinstance(data, dict) or data.get("status") not in {
            "success",
            "partial_success",
        }:
            raise LightRAGClientError(
                f"Unexpected LightRAG insert response: {str(data)[:200]}"
            )
        track_id = _clean(data.get("track_id"))
        if not track_id:
            raise LightRAGClientError("LightRAG insert response has no track_id")
        return track_id

    def track_status(self, track_id: str) -> dict[str, Any]:
        quoted = urllib.parse.quote(track_id, safe="")
        data = self.request_json("GET", f"/documents/track_status/{quoted}")
        if not isinstance(data, dict):
            raise LightRAGClientError("Unexpected LightRAG track_status response")
        return data

    def list_documents(self) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = []
        page = 1
        while page <= MAX_PAGES:
            data = self.request_json(
                "POST",
                "/documents/paginated",
                {
                    "page": page,
                    "page_size": PAGE_SIZE,
                    "sort_field": "id",
                    "sort_direction": "asc",
                },
            )
            if not isinstance(data, dict):
                raise LightRAGClientError(
                    "Unexpected LightRAG documents/paginated response"
                )
            documents.extend(
                document
                for document in data.get("documents") or []
                if isinstance(document, dict)
            )
            pagination = data.get("pagination") or {}
            if not isinstance(pagination, dict):
                break
            if pagination.get("has_next") is True:
                page += 1
                continue
            total_pages = pagination.get("total_pages")
            if isinstance(total_pages, int) and not isinstance(total_pages, bool):
                if page < total_pages:
                    page += 1
                    continue
            break
        else:
            raise LightRAGClientError(
                f"LightRAG document listing exceeded {MAX_PAGES} pages"
            )
        return documents

    def delete_documents(self, doc_ids: Sequence[str]) -> dict[str, Any]:
        data = self.request_json(
            "DELETE",
            "/documents/delete_document",
            {
                "doc_ids": [str(doc_id) for doc_id in doc_ids],
                "delete_file": False,
                "delete_llm_cache": False,
            },
        )
        if not isinstance(data, dict):
            raise LightRAGClientError("Unexpected LightRAG delete_document response")
        return data

    def wait_for_track(
        self,
        track_id: str,
        *,
        file_source: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    ) -> list[dict[str, Any]]:
        deadline = self._clock() + timeout_s
        target = file_source or track_id
        last_states: set[str] = set()
        while True:
            data = self.track_status(track_id)
            documents = [
                document
                for document in data.get("documents") or []
                if isinstance(document, dict)
            ]
            if documents:
                states = {normalize_status(doc.get("status")) for doc in documents}
                last_states = states
                failed = [
                    doc
                    for doc in documents
                    if normalize_status(doc.get("status")) in TERMINAL_FAILURE
                ]
                if failed:
                    error_text = "; ".join(
                        _clean(doc.get("error_msg")) or "no error detail"
                        for doc in failed
                    )
                    raise LightRAGSyncError(
                        f"LightRAG failed to process {target}: {error_text}"[:500]
                    )
                if states <= TERMINAL_SUCCESS:
                    return documents
            if self._clock() >= deadline:
                waited_states = ", ".join(
                    sorted(state for state in last_states if state)
                )
                raise LightRAGTimeoutError(
                    f"Timed out after {timeout_s:.0f}s waiting for LightRAG to "
                    f"process {target} (last status: {waited_states or 'not queued'})"
                )
            self._sleep(poll_interval_s)

    def wait_until_removed(
        self,
        *,
        doc_ids: Sequence[str] = (),
        file_source: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    ) -> None:
        wanted = {str(doc_id) for doc_id in doc_ids if doc_id}
        if not wanted and not file_source:
            return
        deadline = self._clock() + timeout_s
        while True:
            documents = self.list_documents()
            remaining = [
                document
                for document in documents
                if str(document.get("id") or "") in wanted
                or (file_source and document.get("file_path") == file_source)
            ]
            if not remaining:
                return
            if self._clock() >= deadline:
                raise LightRAGTimeoutError(
                    f"Timed out after {timeout_s:.0f}s waiting for LightRAG to "
                    f"delete {file_source or ', '.join(sorted(wanted))}"
                )
            self._sleep(poll_interval_s)

    def delete_and_wait(
        self,
        doc_ids: Sequence[str],
        *,
        file_source: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    ) -> None:
        ids = [str(doc_id) for doc_id in doc_ids if doc_id]
        if not ids:
            return
        deadline = self._clock() + timeout_s
        target = file_source or ", ".join(ids)
        while True:
            result = self.delete_documents(ids)
            status = _clean(result.get("status")).lower()
            if status == "deletion_started":
                break
            if status == "busy":
                if self._clock() >= deadline:
                    raise LightRAGTimeoutError(
                        f"LightRAG stayed busy while deleting {target}"
                    )
                self._sleep(poll_interval_s)
                continue
            message = _clean(result.get("message")) or status or "unknown status"
            raise LightRAGClientError(f"LightRAG refused to delete {target}: {message}")
        remaining = max(0.0, deadline - self._clock())
        self.wait_until_removed(
            doc_ids=ids,
            file_source=file_source,
            timeout_s=remaining,
            poll_interval_s=poll_interval_s,
        )

    def insert_and_wait(
        self,
        text: str,
        file_source: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
        max_conflict_retries: int = 3,
    ) -> list[dict[str, Any]]:
        deadline = self._clock() + timeout_s
        track_id: str | None = None
        last_conflict: LightRAGConflictError | None = None
        for _ in range(max_conflict_retries + 1):
            try:
                track_id = self.insert_text(text, file_source)
                break
            except LightRAGConflictError as error:
                last_conflict = error
                detail = str(error).lower()
                if "already contains" in detail:
                    existing = [
                        document
                        for document in self.list_documents()
                        if document.get("file_path") == file_source
                    ]
                    ids = [
                        str(document["id"])
                        for document in existing
                        if document.get("id")
                    ]
                    if ids:
                        remaining = max(0.0, deadline - self._clock())
                        self.delete_and_wait(
                            ids,
                            file_source=file_source,
                            timeout_s=remaining,
                            poll_interval_s=poll_interval_s,
                        )
                    else:
                        self._sleep(poll_interval_s)
                else:
                    self._sleep(poll_interval_s)
                if self._clock() >= deadline:
                    raise LightRAGTimeoutError(
                        f"Timed out after {timeout_s:.0f}s inserting {file_source} "
                        f"into LightRAG: {error}"
                    ) from error
        if track_id is None:
            if last_conflict is not None:
                raise last_conflict
            raise LightRAGClientError(f"Could not insert {file_source} into LightRAG")
        remaining = max(0.0, deadline - self._clock())
        return self.wait_for_track(
            track_id,
            file_source=file_source,
            timeout_s=remaining,
            poll_interval_s=poll_interval_s,
        )


def _doc_id_from_documents(
    documents: Sequence[Mapping[str, Any]], file_source: str
) -> str | None:
    for document in documents:
        if document.get("file_path") == file_source and document.get("id"):
            return str(document["id"])
    for document in documents:
        if document.get("id"):
            return str(document["id"])
    return None


def sync_documents(
    db_path: Path,
    state_path: Path,
    client: LightRAGClient | None,
    *,
    reel_ids: Sequence[int] | None = None,
    limit: int | None = None,
    full: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    now: Callable[[], str] = utc_now_iso,
    on_result: Callable[[SyncResult], None] | None = None,
) -> list[SyncResult]:
    """Sync indexable reels into LightRAG, or plan actions when client is None."""
    documents = load_reel_documents(db_path, reel_ids=reel_ids, limit=limit)
    state = load_state(state_path)
    results: list[SyncResult] = []

    if client is None:
        for document in documents:
            previous = state.get(document.file_source)
            if (
                not full
                and previous is not None
                and previous.get("content_hash") == document.content_hash
            ):
                action = "unchanged"
            elif previous is not None or full:
                action = "would_update"
            else:
                action = "would_insert"
            result = SyncResult(document.reel_id, document.file_source, action)
            results.append(result)
            if on_result is not None:
                on_result(result)
        return results

    server_documents = client.list_documents()
    by_source: dict[str, list[dict[str, Any]]] = {}
    for document in server_documents:
        file_path = document.get("file_path")
        if isinstance(file_path, str) and file_path:
            by_source.setdefault(file_path, []).append(document)

    for document in documents:
        existing = by_source.get(document.file_source, [])
        previous = state.get(document.file_source)
        unchanged = (
            not full
            and previous is not None
            and previous.get("content_hash") == document.content_hash
            and len(existing) == 1
            and normalize_status(existing[0].get("status")) in TERMINAL_SUCCESS
        )
        if unchanged:
            result = SyncResult(
                document.reel_id,
                document.file_source,
                "unchanged",
                doc_id=str(existing[0].get("id")) if existing[0].get("id") else None,
            )
            results.append(result)
            if on_result is not None:
                on_result(result)
            continue

        had_existing = bool(existing)
        if had_existing:
            ids = [str(item["id"]) for item in existing if item.get("id")]
            if not ids:
                raise LightRAGSyncError(
                    f"Existing LightRAG document for {document.file_source} has no id"
                )
            client.delete_and_wait(
                ids,
                file_source=document.file_source,
                timeout_s=timeout_s,
                poll_interval_s=poll_interval_s,
            )
            by_source.pop(document.file_source, None)

        processed = client.insert_and_wait(
            document.markdown,
            document.file_source,
            timeout_s=timeout_s,
            poll_interval_s=poll_interval_s,
        )
        doc_id = _doc_id_from_documents(processed, document.file_source)
        action = "updated" if had_existing else "inserted"
        state[document.file_source] = {
            "reel_id": document.reel_id,
            "content_hash": document.content_hash,
            "doc_id": doc_id,
            "status": "processed",
            "synced_at": now(),
        }
        save_state(state_path, state)
        result = SyncResult(
            document.reel_id, document.file_source, action, doc_id=doc_id
        )
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results
