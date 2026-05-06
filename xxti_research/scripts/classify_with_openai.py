from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sqlite3
from typing import Any

from openai import OpenAI

from common import (
    API_OUTPUTS_JSONL,
    CLASSIFIED_COMMENTS_CSV,
    CLEANED_COMMENTS_CSV,
    DB_PATH,
    FILTERED_RELEVANT_COMMENTS_CSV,
    LABELS,
    load_env_file,
    read_csv,
    write_csv,
)
from init_db import main as init_db


OUTPUT_FIELDS = [
    "comment_id",
    "platform",
    "country_group",
    "language",
    "post_context",
    "comment_text",
    *[f"label_{label}" for label in LABELS],
    "confidence",
    "reason_short",
    "model",
    "classified_at",
]


SYSTEM_PROMPT = f"""
You classify public social-media comments about personality tests.

Use multi-label classification. A comment can have zero, one, or several motivation labels.

Allowed labels:
- self_display: self-presentation, showing off, performing an identity
- belonging: looking for recognition, similar people, or emotional resonance
- interaction: inviting replies, asking others to test, seeking social engagement
- uniqueness: emphasizing rarity, specialness, or being different
- self_acceptance: self-understanding, self-reconciliation, accepting traits
- self_mockery: self-deprecating humor, stress release, joking about flaws
- trend_following: joining a trend, entertainment, meme participation
- skepticism: doubt, criticism, irony, or rejection of the test
- other: relevant but not covered above

Return strict JSON with this shape:
{{
  "items": [
    {{
      "comment_id": "string",
      "labels": ["one_or_more_allowed_labels"],
      "confidence": 0.0,
      "reason_short": "short reason in Chinese, max 30 Chinese characters"
    }}
  ]
}}

Do not include labels outside this list: {", ".join(LABELS)}.
""".strip()


def build_user_prompt(batch: list[dict[str, str]]) -> str:
    items = []
    for row in batch:
        items.append(
            {
                "comment_id": row["comment_id"],
                "platform": row.get("platform", ""),
                "country_group": row.get("country_group", ""),
                "language": row.get("language", ""),
                "post_context": row.get("post_context", ""),
                "comment_text": row.get("comment_text", ""),
            }
        )
    return json.dumps({"comments": items}, ensure_ascii=False)


def parse_response(content: str) -> list[dict[str, Any]]:
    data = json.loads(content)
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Response JSON field 'items' must be a list")
    cleaned = []
    for item in items:
        labels = [label for label in item.get("labels", []) if label in LABELS]
        if not labels:
            labels = ["other"]
        cleaned.append(
            {
                "comment_id": str(item.get("comment_id", "")),
                "labels": labels,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
                "reason_short": str(item.get("reason_short", ""))[:80],
            }
        )
    return cleaned


def classify_batch(client: OpenAI, model: str, batch: list[dict[str, str]]) -> tuple[list[dict[str, Any]], str]:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(batch)},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    return parse_response(content), content


def load_already_classified() -> set[str]:
    if not CLASSIFIED_COMMENTS_CSV.exists():
        return set()
    return {row["comment_id"] for row in read_csv(CLASSIFIED_COMMENTS_CSV) if row.get("comment_id")}


def load_existing_classified_rows() -> list[dict[str, str]]:
    if not CLASSIFIED_COMMENTS_CSV.exists():
        return []
    return read_csv(CLASSIFIED_COMMENTS_CSV)


def upsert_classifications(rows: list[dict[str, Any]], raw_by_id: dict[str, str]) -> None:
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO classifications (
                comment_id, labels_json, confidence, reason_short, model,
                classified_at, raw_response_json
            )
            VALUES (
                :comment_id, :labels_json, :confidence, :reason_short, :model,
                :classified_at, :raw_response_json
            )
            """,
            [
                {
                    "comment_id": row["comment_id"],
                    "labels_json": json.dumps(row["labels"], ensure_ascii=False),
                    "confidence": row["confidence"],
                    "reason_short": row["reason_short"],
                    "model": row["model"],
                    "classified_at": row["classified_at"],
                    "raw_response_json": raw_by_id.get(row["comment_id"], ""),
                }
                for row in rows
            ],
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    default_input = FILTERED_RELEVANT_COMMENTS_CSV if FILTERED_RELEVANT_COMMENTS_CSV.exists() else CLEANED_COMMENTS_CSV
    parser.add_argument("--input", default=str(default_input))
    parser.add_argument("--model", default="gpt-5-nano")
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    load_env_file()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Missing OPENAI_API_KEY. Put it in xxti_research/.env or set the environment variable.")

    input_path = type(CLEANED_COMMENTS_CSV)(args.input)
    if not input_path.exists():
        raise SystemExit(f"Missing input file: {input_path}")

    source_rows = read_csv(input_path)
    if args.resume:
        done = load_already_classified()
        source_rows = [row for row in source_rows if row["comment_id"] not in done]
    if args.limit > 0:
        source_rows = source_rows[: args.limit]

    client = OpenAI()
    existing_rows = load_existing_classified_rows() if args.resume else []
    classified_rows: list[dict[str, Any]] = []
    raw_by_id: dict[str, str] = {}
    API_OUTPUTS_JSONL.parent.mkdir(parents=True, exist_ok=True)

    with API_OUTPUTS_JSONL.open("a", encoding="utf-8") as log_file:
        for start in range(0, len(source_rows), args.batch_size):
            batch = source_rows[start : start + args.batch_size]
            items, raw_response = classify_batch(client, args.model, batch)
            classified_at = datetime.now(timezone.utc).isoformat()

            batch_by_id = {row["comment_id"]: row for row in batch}
            for item in items:
                row = batch_by_id.get(item["comment_id"])
                if row is None:
                    continue
                output = {
                    "comment_id": item["comment_id"],
                    "platform": row.get("platform", ""),
                    "country_group": row.get("country_group", ""),
                    "language": row.get("language", ""),
                    "post_context": row.get("post_context", ""),
                    "comment_text": row.get("comment_text", ""),
                    **{f"label_{label}": int(label in item["labels"]) for label in LABELS},
                    "labels": item["labels"],
                    "confidence": item["confidence"],
                    "reason_short": item["reason_short"],
                    "model": args.model,
                    "classified_at": classified_at,
                }
                classified_rows.append(output)
                raw_by_id[item["comment_id"]] = raw_response

            log_file.write(
                json.dumps(
                    {"classified_at": classified_at, "model": args.model, "response": json.loads(raw_response)},
                    ensure_ascii=False,
                )
                + "\n"
            )
            print(f"Classified {min(start + len(batch), len(source_rows))}/{len(source_rows)}")

    merged_by_id: dict[str, dict[str, Any]] = {row["comment_id"]: row for row in existing_rows}
    for row in classified_rows:
        merged_by_id[row["comment_id"]] = row

    write_csv(CLASSIFIED_COMMENTS_CSV, list(merged_by_id.values()), OUTPUT_FIELDS)
    upsert_classifications(classified_rows, raw_by_id)
    print(f"Wrote classifications: {CLASSIFIED_COMMENTS_CSV}")


if __name__ == "__main__":
    main()
