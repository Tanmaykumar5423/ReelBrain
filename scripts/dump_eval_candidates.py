"""Export private enrichment evaluation candidates from the local database."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_eval import dump_eval_candidates


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=Path("data/reelbrain.db"))
    parser.add_argument(
        "--output", type=Path, default=Path("evals/private/golden_candidates.jsonl")
    )
    args = parser.parse_args()
    count = dump_eval_candidates(args.db, args.output)
    print(
        f"Wrote {count} candidates to {args.output}; label locally before evaluation."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
