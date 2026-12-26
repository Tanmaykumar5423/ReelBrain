import json
from pathlib import Path

import pytest
from scripts.run_eval import (
    dump_eval_candidates,
    enrichment_metrics,
    load_queries,
    metrics,
)

from reelbrain.db.connection import connect


def test_search_metrics_compute_recall_and_mrr():
    report = metrics([[1, 4], [8, 2, 3]], [[4], [7]])

    assert report == {
        "recall_at_5": 0.5,
        "recall_at_10": 0.5,
        "mrr": 0.25,
    }


def test_enrichment_metrics_score_schema_category_flags_and_dates():
    records = [
        {
            "expected": {
                "category": "career",
                "time_sensitive": True,
                "deadline": "2026-10-20",
                "acceptable_categories": [],
            }
        },
        {
            "expected": {
                "category": "health",
                "time_sensitive": False,
                "deadline": None,
                "acceptable_categories": ["productivity"],
            }
        },
    ]
    outputs = [
        {"category": "career", "time_sensitive": True, "deadline": "2026-10-20"},
        {"category": "productivity", "time_sensitive": False, "deadline": None},
    ]
    report = enrichment_metrics(records, outputs)
    assert report["schema_validity"] == 1.0
    assert report["category_accuracy"] == 1.0
    assert report["time_sensitive_f1"] == 1.0
    assert report["deadline_precision"] == 1.0
    assert report["deadline_recall"] == 1.0
    assert report["false_deadline_rate"] == 0.0


def test_dump_candidates_exports_only_input_and_refuses_overwrite(tmp_path):
    database = tmp_path / "db.sqlite"
    connection = connect(database, load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode,url,caption,transcript,frame_text) "
        "VALUES('abc','url','caption','transcript','overlay')"
    )
    connection.commit()
    connection.close()
    output = tmp_path / "private" / "golden.jsonl"
    assert dump_eval_candidates(database, output) == 1
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["inputs"]["caption"] == "caption"
    assert "url" not in record["inputs"]
    assert record["expected"]["category"] == ""
    with pytest.raises(FileExistsError):
        dump_eval_candidates(database, output)


def test_committed_synthetic_golden_set_is_well_formed():
    records = load_queries(Path("evals/sample_golden.jsonl"))
    assert len(records) >= 5
    assert all(record["inputs"].get("caption") for record in records)
    assert all(record["expected"].get("category") for record in records)
