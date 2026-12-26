"""Run enrichment or search evaluations without exporting private data."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any

from reelbrain.config import load_config
from reelbrain.llm.prompt import build_prompt
from reelbrain.llm.providers import LLMProviderClient
from reelbrain.llm.schema import parse_enrichment
from reelbrain.search.embed import Embedder
from reelbrain.search.fts import search as keyword_search
from reelbrain.search.hybrid import search as hybrid_search
from reelbrain.search.vector import create_backend


def load_queries(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def metrics(results: list[list[int]], expected: list[list[int]]) -> dict[str, float]:
    if not expected:
        return {"recall_at_5": 0.0, "recall_at_10": 0.0, "mrr": 0.0}
    recall5 = recall10 = reciprocal = 0.0
    for returned, relevant in zip(results, expected, strict=True):
        positions = [returned.index(item) + 1 for item in relevant if item in returned]
        if positions:
            best = min(positions)
            recall5 += best <= 5
            recall10 += best <= 10
            reciprocal += 1 / best
    count = len(expected)
    return {
        "recall_at_5": recall5 / count,
        "recall_at_10": recall10 / count,
        "mrr": reciprocal / count,
    }


def run_search(connection: sqlite3.Connection, queries: list[dict[str, Any]]) -> None:
    embedder = Embedder()
    backend = create_backend(connection)

    def vectors(query: str, *, limit: int) -> list[tuple[int, float]]:
        return backend.knn(embedder.embed({"title": query}), limit)

    modes = {
        "keyword": lambda query: [
            row["id"] for row in keyword_search(connection, query, limit=10)
        ],
        "vector": lambda query: [item[0] for item in vectors(query, limit=10)],
        "hybrid": lambda query: [
            row["id"]
            for row in hybrid_search(connection, query, vectors=vectors, limit=10)
        ],
    }
    expected = [item["relevant_ids"] for item in queries]
    for name, runner in modes.items():
        returned = [runner(item["query"]) for item in queries]
        report = metrics(returned, expected)
        print(
            f"{name}: Recall@5={report['recall_at_5']:.3f} "
            f"Recall@10={report['recall_at_10']:.3f} MRR={report['mrr']:.3f}"
        )
        for index, (item, ids) in enumerate(zip(queries, returned, strict=True), 1):
            if not set(ids[:5]).intersection(item["relevant_ids"]):
                print(f"  MISS query #{index}: top5={ids[:5]}")


def enrichment_metrics(
    records: list[dict[str, Any]], outputs: list[dict[str, Any] | None]
) -> dict[str, float]:
    """Calculate aggregate golden-set metrics without exposing input text."""
    count = len(records)
    valid = [output for output in outputs if output is not None]
    categories = sum(
        output["category"] == item["expected"]["category"]
        or output["category"] in item["expected"].get("acceptable_categories", [])
        for item, output in zip(records, outputs, strict=True)
        if output is not None
    )
    tp = fp = fn = false_deadlines = 0
    exact_deadline = generated_deadlines = expected_deadlines = found_deadlines = 0
    for item, output in zip(records, outputs, strict=True):
        expected = item["expected"]
        expected_flag = bool(expected["time_sensitive"])
        actual_flag = bool(output and output.get("time_sensitive"))
        tp += expected_flag and actual_flag
        fp += not expected_flag and actual_flag
        fn += expected_flag and not actual_flag
        expected_deadline = expected.get("deadline")
        actual_deadline = output.get("deadline") if output else None
        if expected_deadline:
            expected_deadlines += 1
            found_deadlines += actual_deadline == expected_deadline
        if actual_deadline:
            generated_deadlines += 1
            exact_deadline += actual_deadline == expected_deadline
            false_deadlines += expected_deadline is None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 1.0
    return {
        "schema_validity": len(valid) / count if count else 0.0,
        "category_accuracy": categories / count if count else 0.0,
        "time_sensitive_f1": f1,
        "deadline_precision": exact_deadline / generated_deadlines
        if generated_deadlines
        else 1.0,
        "deadline_recall": found_deadlines / expected_deadlines
        if expected_deadlines
        else 1.0,
        "false_deadline_rate": false_deadlines / count if count else 0.0,
    }


async def run_enrichment(
    records: list[dict[str, Any]], provider_name: str
) -> dict[str, float]:
    settings = load_config()
    provider_config = settings.llm.providers.get(provider_name)
    if provider_config is None:
        raise ValueError(f"Provider {provider_name!r} is not configured")
    api_key = os.getenv(provider_config.key_env or "", "").strip()
    if not api_key or api_key.startswith("<"):
        raise ValueError(f"No usable local key is configured for {provider_name}")
    client = LLMProviderClient(
        provider_name,
        provider_config.model,
        api_key=api_key,
        base_url=provider_config.base_url,
        fallback_models=provider_config.fallback_models,
        extra_body=provider_config.extra_body,
    )
    outputs = []
    latencies = []
    for record in records:
        inputs = {"duration_s": None, **record["inputs"]}
        system, user = build_prompt(
            categories=[
                {"key": category.key, "description": category.description}
                for category in settings.categories
            ],
            today=date.today().isoformat(),
            **inputs,
        )
        started = time.perf_counter()
        try:
            result = await client.complete(
                system,
                user,
                json_mode=provider_config.json_mode,
                max_tokens=settings.llm.max_output_tokens,
                temperature=settings.llm.temperature,
            )
            outputs.append(parse_enrichment(result.text).model_dump())
        except Exception:
            outputs.append(None)
        latencies.append(time.perf_counter() - started)
    report = enrichment_metrics(records, outputs)
    report["latency_p95_s"] = (
        sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)]
        if latencies
        else 0.0
    )
    return report


def dump_eval_candidates(db_path: Path, output_path: Path) -> int:
    """Export local input fields only, refusing to overwrite a personal file."""
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite {output_path}")
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT caption, transcript, frame_text, upload_date, author "
            "FROM reels ORDER BY id"
        ).fetchall()
    finally:
        connection.close()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("x", encoding="utf-8") as handle:
        for index, row in enumerate(rows, 1):
            value = {
                "id": f"g{index:03}",
                "inputs": {
                    key: row[key]
                    for key in (
                        "caption",
                        "transcript",
                        "frame_text",
                        "upload_date",
                        "author",
                    )
                },
                "expected": {
                    "category": "",
                    "time_sensitive": False,
                    "deadline": None,
                    "must_mention": [],
                },
            }
            handle.write(json.dumps(value, ensure_ascii=False) + "\n")
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("search", "enrich"), required=True)
    parser.add_argument("--provider", choices=("groq", "gemini", "openrouter"))
    parser.add_argument(
        "--golden", type=Path, default=Path("evals/private/golden.jsonl")
    )
    parser.add_argument("--db", type=Path, default=Path("data/reelbrain.db"))
    parser.add_argument(
        "--queries", type=Path, default=Path("evals/private/search_queries.jsonl")
    )
    args = parser.parse_args()
    if args.mode == "enrich":
        if not args.provider:
            parser.error("--provider is required for enrichment evaluation")
        if not args.golden.exists():
            parser.error(f"golden file not found: {args.golden}")
        records = load_queries(args.golden)
        report = asyncio.run(run_enrichment(records, args.provider))
        result_path = (
            Path("evals/results") / f"{date.today().isoformat()}-{args.provider}.json"
        )
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        for name, value in report.items():
            print(f"{name}: {value:.3f}")
        print(f"Aggregate report: {result_path}")
        return 0
    if not args.queries.exists():
        parser.error(f"query file not found: {args.queries}")
    if not args.db.exists():
        parser.error(f"database not found: {args.db}")
    connection = sqlite3.connect(args.db)
    connection.row_factory = sqlite3.Row
    run_search(connection, load_queries(args.queries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
