from __future__ import annotations

import json
from pathlib import Path

import pytest

from reelbrain.__main__ import main as cli_main
from reelbrain.db.connection import connect
from reelbrain.db.jobs import JobsRepository
from reelbrain.db.reels import ReelsRepository
from reelbrain.importer import import_path, import_progress
from reelbrain.worker.main import Worker


@pytest.mark.integration
def test_200_url_import_completes_without_blocking_live_shares(tmp_path: Path) -> None:
    export_dir = tmp_path / "export" / "saved"
    export_dir.mkdir(parents=True)
    urls = [
        {"url": f"https://www.instagram.com/reel/BULK_{i:04d}/"} for i in range(200)
    ]
    (export_dir / "saved_posts.json").write_text(json.dumps({"items": urls}))

    db_path = tmp_path / "test.db"
    connection = connect(db_path, load_vector_extension=False)

    # 1. Import 200 URLs
    result = import_path(tmp_path / "export", connection)
    assert result.found == 200
    assert result.new == 200
    assert (
        connection.execute("SELECT COUNT(*) FROM jobs WHERE priority=0").fetchone()[0]
        == 200
    )

    processed_order: list[int] = []
    worker = Worker(
        connection,
        pipeline=lambda job: processed_order.append(job["id"]),
        import_min_interval_s=0,  # Fast in tests
    )

    # 2. Process first 10 import jobs
    for _ in range(10):
        assert worker.run_once() is True
    assert len(processed_order) == 10

    # 3. Live share arrives while 190 import jobs are still queued
    reels_repo = ReelsRepository(connection)
    jobs_repo = JobsRepository(connection)
    live_reel_id = reels_repo.insert(
        shortcode="LIVE_SHARE_NOW",
        url="https://www.instagram.com/reel/LIVE_SHARE_NOW/",
        source="telegram",
    )
    live_job_id = jobs_repo.enqueue(live_reel_id, priority=10)

    # 4. Next job claimed MUST be the live share (priority 10 overtakes priority 0)
    assert worker.run_once() is True
    assert processed_order[-1] == live_job_id

    # 5. Process remaining import jobs
    while worker.run_once():
        pass

    assert len(processed_order) == 201
    progress = import_progress(connection, result.batch_id)
    assert progress.total == 200
    assert progress.complete == 200
    assert progress.queued == 0
    assert progress.failed == 0


@pytest.mark.integration
def test_import_resumes_cleanly_after_worker_restart(tmp_path: Path) -> None:
    export_dir = tmp_path / "export" / "saved"
    export_dir.mkdir(parents=True)
    urls = [
        {"url": f"https://www.instagram.com/reel/RESUME_{i:04d}/"} for i in range(50)
    ]
    (export_dir / "saved_posts.json").write_text(json.dumps({"items": urls}))

    db_path = tmp_path / "test.db"
    connection = connect(db_path, load_vector_extension=False)

    result = import_path(tmp_path / "export", connection)
    assert result.new == 50

    processed: list[int] = []

    # First worker processes 20 jobs, then crashes/stops
    worker1 = Worker(
        connection,
        pipeline=lambda job: processed.append(job["id"]),
        import_min_interval_s=0,
    )
    for _ in range(20):
        worker1.run_once()
    assert len(processed) == 20

    # Simulate worker restart (new instance on the same database)
    worker2 = Worker(
        connection,
        pipeline=lambda job: processed.append(job["id"]),
        import_min_interval_s=0,
    )
    while worker2.run_once():
        pass

    # All 50 completed, no duplicates, no missing jobs
    assert len(processed) == 50
    assert len(set(processed)) == 50
    progress = import_progress(connection, result.batch_id)
    assert progress.complete == 50
    assert progress.queued == 0


@pytest.mark.integration
def test_cli_import_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    export_dir = tmp_path / "export" / "saved"
    export_dir.mkdir(parents=True)
    urls = [{"url": "https://www.instagram.com/reel/CLI_REEL_1/"}]
    (export_dir / "saved_posts.json").write_text(json.dumps({"items": urls}))

    data_dir = tmp_path / "data"
    data_dir.mkdir()

    from types import SimpleNamespace

    import reelbrain.__main__

    fake_settings = SimpleNamespace(app=SimpleNamespace(data_dir=data_dir))
    monkeypatch.setattr(reelbrain.__main__, "load_config", lambda: fake_settings)

    # Run CLI import
    cli_main(["import", str(tmp_path / "export")])

    captured = capsys.readouterr()
    assert "Import complete: found 1, new 1, already saved 0." in captured.out

    # Verify database was created and contains the reel
    conn = connect(data_dir / "reelbrain.db", load_vector_extension=False)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM reels WHERE shortcode='CLI_REEL_1'"
        ).fetchone()[0]
        == 1
    )
