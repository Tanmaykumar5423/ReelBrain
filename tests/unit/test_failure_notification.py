from __future__ import annotations

from reelbrain.db.connection import connect
from reelbrain.worker.failure import make_failure_notifier


def test_failure_notice_is_sent_once_per_reel_across_jobs():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode,url) VALUES('abc','https://instagram.test/abc')"
    )
    connection.execute("INSERT INTO jobs(reel_id, attempts) VALUES(1, 6)")
    connection.commit()
    job = connection.execute("SELECT * FROM jobs WHERE id=1").fetchone()
    sent = []
    notify = make_failure_notifier(connection, sent.append)
    notify(job, "extract failed")
    notify(job, "extract failed")
    assert len(sent) == 1
    assert "after 6 tries" in sent[0]
