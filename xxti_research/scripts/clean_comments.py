from __future__ import annotations

import argparse
from datetime import datetime, timezone
import sqlite3

from common import (
    CLEANED_COMMENTS_CSV,
    CLEANED_FIELDS,
    DB_PATH,
    RAW_COMMENTS_CSV,
    build_comment_id,
    ensure_dirs,
    normalize_count,
    normalize_text,
    read_csv,
    stable_hash,
    write_csv,
)
from init_db import main as init_db


def clean_row(row: dict[str, str], collected_at: str) -> dict[str, object] | None:
    comment_text = normalize_text(row.get("comment_text"))
    if not comment_text:
        return None

    cleaned = {
        "comment_id": build_comment_id(row),
        "platform": normalize_text(row.get("platform")) or "unknown",
        "country_group": normalize_text(row.get("country_group")) or "unknown",
        "language": normalize_text(row.get("language")) or "unknown",
        "post_id": normalize_text(row.get("post_id")),
        "post_context": normalize_text(row.get("post_context")),
        "comment_text": comment_text,
        "created_at": normalize_text(row.get("created_at")),
        "like_count": normalize_count(row.get("like_count")),
        "reply_count": normalize_count(row.get("reply_count")),
        "self_reported_age_group": normalize_text(row.get("self_reported_age_group")) or "unknown",
        "life_stage": normalize_text(row.get("life_stage")) or "unknown",
        "author_id_hash": stable_hash(row.get("author_id"), prefix="author"),
        "collected_at": collected_at,
    }
    return cleaned


def upsert_comments(rows: list[dict[str, object]]) -> None:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO comments (
                comment_id, platform, country_group, language, post_id, post_context,
                comment_text, created_at, like_count, reply_count,
                self_reported_age_group, life_stage, author_id_hash, collected_at
            )
            VALUES (
                :comment_id, :platform, :country_group, :language, :post_id, :post_context,
                :comment_text, :created_at, :like_count, :reply_count,
                :self_reported_age_group, :life_stage, :author_id_hash, :collected_at
            )
            """,
            rows,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(RAW_COMMENTS_CSV))
    parser.add_argument("--output", default=str(CLEANED_COMMENTS_CSV))
    args = parser.parse_args()

    input_path = RAW_COMMENTS_CSV.parent / "__unused__"
    output_path = CLEANED_COMMENTS_CSV.parent / "__unused__"
    input_path = type(RAW_COMMENTS_CSV)(args.input)
    output_path = type(CLEANED_COMMENTS_CSV)(args.output)

    ensure_dirs()
    if not input_path.exists():
        raise SystemExit(f"Missing input file: {input_path}")

    collected_at = datetime.now(timezone.utc).isoformat()
    raw_rows = read_csv(input_path)
    by_id: dict[str, dict[str, object]] = {}
    for row in raw_rows:
        cleaned = clean_row(row, collected_at)
        if cleaned is not None:
            by_id[str(cleaned["comment_id"])] = cleaned

    rows = list(by_id.values())
    write_csv(output_path, rows, CLEANED_FIELDS)
    upsert_comments(rows)
    print(f"Cleaned {len(rows)} comments: {output_path}")


if __name__ == "__main__":
    main()
