"""Repository operations for reels."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping


class DuplicateReel(sqlite3.IntegrityError):
    """Raised when a reel shortcode already exists."""


class ReelsRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, shortcode: str, url: str, **fields: object) -> int:
        columns = ["shortcode", "url", *fields]
        values = [shortcode, url, *fields.values()]
        placeholders = ", ".join("?" for _ in values)
        try:
            cursor = self.connection.execute(
                f"INSERT INTO reels ({', '.join(columns)}) VALUES ({placeholders})",
                values,
            )
            self.connection.commit()
        except sqlite3.IntegrityError as error:
            if "shortcode" in str(error).lower():
                raise DuplicateReel(str(error)) from error
            raise
        return int(cursor.lastrowid)

    def get_by_id(self, reel_id: int) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM reels WHERE id = ?", (reel_id,)
        ).fetchone()

    def get_by_shortcode(self, shortcode: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM reels WHERE shortcode = ?", (shortcode,)
        ).fetchone()

    def update_fields(self, reel_id: int, fields: Mapping[str, object]) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{column} = ?" for column in fields)
        self.connection.execute(
            f"UPDATE reels SET {assignments} WHERE id = ?",
            [*fields.values(), reel_id],
        )
        self.connection.commit()

    def set_status(self, reel_id: int, status: str) -> None:
        self.connection.execute(
            "UPDATE reels SET status = ? WHERE id = ?", (status, reel_id)
        )
        self.connection.commit()
        if status in {"done", "archived"}:
            self.connection.execute(
                "UPDATE reminders SET cancelled = 1 "
                "WHERE reel_id = ? AND sent_at IS NULL",
                (reel_id,),
            )
            self.connection.commit()

    def set_category(
        self, reel_id: int, category: str, *, override: bool = True
    ) -> None:
        self.connection.execute(
            "UPDATE reels SET category = ?, category_overridden = ? WHERE id = ?",
            (category, int(override), reel_id),
        )
        self.connection.commit()

    def update_enrichment(self, reel_id: int, fields: Mapping[str, object]) -> None:
        """Update enrichment, preserving a manually overridden category."""
        values = dict(fields)
        if values.get("category") is not None:
            overridden = self.connection.execute(
                "SELECT category_overridden FROM reels WHERE id = ?", (reel_id,)
            ).fetchone()
            if overridden and overridden[0]:
                values.pop("category", None)
        self.update_fields(reel_id, values)

    def list_recent(self, limit: int = 5, offset: int = 0) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                "SELECT * FROM reels ORDER BY saved_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        )

    def list_by_category(
        self, category: str, limit: int = 5, offset: int = 0
    ) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                "SELECT * FROM reels WHERE category = ? "
                "ORDER BY saved_at DESC, id DESC LIMIT ? OFFSET ?",
                (category, limit, offset),
            )
        )

    def list_unseen(self, limit: int = 5, offset: int = 0) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                "SELECT * FROM reels WHERE status = 'new' "
                "ORDER BY saved_at ASC, id ASC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        )

    def delete(self, reel_id: int) -> None:
        self.connection.execute("DELETE FROM reels WHERE id = ?", (reel_id,))
        self.connection.commit()

    @staticmethod
    def json_field(value: object) -> str:
        return json.dumps(value, ensure_ascii=False)
