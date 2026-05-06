from __future__ import annotations

import argparse
from pathlib import Path

from common import CLEANED_FIELDS, PROCESSED_DIR, read_csv, write_csv


DEFAULT_BASE = PROCESSED_DIR / "cleaned_comments_relevant.csv"
DEFAULT_JUDGMENTS = PROCESSED_DIR / "relevance_api_judgments.csv"
DEFAULT_OUTPUT = PROCESSED_DIR / "cleaned_comments_relevant_api_filtered.csv"
DEFAULT_REMOVED = PROCESSED_DIR / "removed_irrelevant_comments_api.csv"


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply API relevance judgments to a cleaned comments CSV.")
    parser.add_argument("--base", type=Path, default=DEFAULT_BASE)
    parser.add_argument("--judgments", type=Path, default=DEFAULT_JUDGMENTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--removed-output", type=Path, default=DEFAULT_REMOVED)
    parser.add_argument(
        "--drop",
        choices=["irrelevant", "irrelevant_and_uncertain"],
        default="irrelevant",
        help="Which API judgments should be removed from output.",
    )
    args = parser.parse_args()

    base_rows = read_csv(args.base)
    judgments = read_csv(args.judgments)
    drop_values = {"irrelevant"} if args.drop == "irrelevant" else {"irrelevant", "uncertain"}
    judgment_by_id = {row.get("comment_id", ""): row for row in judgments}
    drop_ids = {
        row.get("comment_id", "")
        for row in judgments
        if row.get("api_relevance", "").strip().lower() in drop_values
    }

    kept = [row for row in base_rows if row.get("comment_id", "") not in drop_ids]
    removed = []
    for row in base_rows:
        comment_id = row.get("comment_id", "")
        if comment_id not in drop_ids:
            continue
        judgment = judgment_by_id.get(comment_id, {})
        removed.append(
            {
                **row,
                "api_relevance": judgment.get("api_relevance", ""),
                "api_confidence": judgment.get("confidence", ""),
                "api_reason_short": judgment.get("reason_short", ""),
            }
        )

    write_csv(args.output, kept, CLEANED_FIELDS)
    write_csv(
        args.removed_output,
        removed,
        [*CLEANED_FIELDS, "api_relevance", "api_confidence", "api_reason_short"],
    )

    print(f"Base rows: {len(base_rows)}")
    print(f"Judgments: {len(judgments)}")
    print(f"Removed by API: {len(removed)}")
    print(f"Output rows: {len(kept)} ({args.output})")
    print(f"Removed rows: {args.removed_output}")


if __name__ == "__main__":
    main()
