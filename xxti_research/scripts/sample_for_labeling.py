from __future__ import annotations

import argparse
import random

from common import CLEANED_COMMENTS_CSV, MANUAL_SAMPLE_CSV, read_csv, write_csv


MANUAL_FIELDS = [
    "comment_id",
    "platform",
    "country_group",
    "language",
    "post_context",
    "comment_text",
    "manual_labels",
    "manual_note",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if not CLEANED_COMMENTS_CSV.exists():
        raise SystemExit(f"Missing cleaned file: {CLEANED_COMMENTS_CSV}")

    rows = read_csv(CLEANED_COMMENTS_CSV)
    random.seed(args.seed)
    sample = random.sample(rows, min(args.n, len(rows)))
    output = []
    for row in sample:
        output.append(
            {
                "comment_id": row.get("comment_id", ""),
                "platform": row.get("platform", ""),
                "country_group": row.get("country_group", ""),
                "language": row.get("language", ""),
                "post_context": row.get("post_context", ""),
                "comment_text": row.get("comment_text", ""),
                "manual_labels": "",
                "manual_note": "",
            }
        )

    write_csv(MANUAL_SAMPLE_CSV, output, MANUAL_FIELDS)
    print(f"Wrote manual sample ({len(output)} rows): {MANUAL_SAMPLE_CSV}")


if __name__ == "__main__":
    main()
