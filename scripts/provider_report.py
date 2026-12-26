"""Report provider call and HTTP 429 counts without showing prompt content."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

from reelbrain.db.connection import connect


def collect_usage(
    connection: sqlite3.Connection,
    *,
    since: date,
    until: date | None = None,
) -> list[tuple[str, int, int]]:
    clauses = ["day >= ?"]
    parameters: list[str] = [since.isoformat()]
    if until is not None:
        clauses.append("day <= ?")
        parameters.append(until.isoformat())
    rows = connection.execute(
        "SELECT provider, COALESCE(SUM(attempts), 0), "
        "COALESCE(SUM(rate_limits), 0) FROM provider_usage WHERE "
        + " AND ".join(clauses)
        + " GROUP BY provider ORDER BY provider",
        parameters,
    )
    return [(row[0], int(row[1]), int(row[2])) for row in rows]


def render_report(rows: list[tuple[str, int, int]]) -> str:
    if not rows:
        return "No provider calls are recorded for that date range."
    lines = ["Provider calls (429 rate = rate-limited calls / all attempts):"]
    total_attempts = total_rate_limits = 0
    for provider, attempts, rate_limits in rows:
        percentage = 100 * rate_limits / attempts if attempts else 0.0
        lines.append(
            f"{provider}: {attempts} attempts, {rate_limits} rate-limited "
            f"({percentage:.1f}%)"
        )
        total_attempts += attempts
        total_rate_limits += rate_limits
    total_percentage = (
        100 * total_rate_limits / total_attempts if total_attempts else 0.0
    )
    lines.append(
        f"All providers: {total_attempts} attempts, {total_rate_limits} rate-limited "
        f"({total_percentage:.1f}%)"
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/reelbrain.db"))
    parser.add_argument(
        "--since", type=date.fromisoformat, default=datetime.now(UTC).date()
    )
    parser.add_argument("--until", type=date.fromisoformat, default=None)
    args = parser.parse_args()
    if not args.db.exists():
        parser.error(f"Database not found: {args.db}")
    connection = connect(args.db, load_vector_extension=False)
    try:
        rows = collect_usage(connection, since=args.since, until=args.until)
        print(render_report(rows))
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
