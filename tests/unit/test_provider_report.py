from __future__ import annotations

from datetime import date

from scripts.provider_report import collect_usage, render_report

from reelbrain.db.connection import connect


def test_provider_report_counts_429s_over_attempts_and_filters_dates() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.executemany(
        "INSERT INTO provider_usage(provider,day,attempts,rate_limits) VALUES(?,?,?,?)",
        [
            ("groq", "2026-10-24", 10, 1),
            ("groq", "2026-10-25", 5, 1),
            ("gemini", "2026-10-25", 5, 0),
        ],
    )

    rows = collect_usage(
        connection,
        since=date(2026, 10, 25),
        until=date(2026, 10, 25),
    )

    assert rows == [("gemini", 5, 0), ("groq", 5, 1)]
    report = render_report(rows)
    assert "groq: 5 attempts, 1 rate-limited (20.0%)" in report
    assert "All providers: 10 attempts, 1 rate-limited (10.0%)" in report
