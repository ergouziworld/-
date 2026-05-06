from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from openai import OpenAI

from common import PROCESSED_DIR, SAMPLES_DIR, load_env_file, read_csv, write_csv


DEFAULT_INPUT = SAMPLES_DIR / "potentially_irrelevant_review.csv"
DEFAULT_OUTPUT = PROCESSED_DIR / "relevance_api_judgments.csv"

OUTPUT_FIELDS = [
    "comment_id",
    "platform",
    "post_context",
    "comment_text",
    "api_relevance",
    "confidence",
    "reason_short",
    "model",
    "judged_at",
]

SYSTEM_PROMPT = """
You are filtering public Bilibili comments for a research project about why people share or discuss
personality-test results and personality identities such as MBTI/SBTI/16 personalities.

Classify each comment as:
- relevant: about personality type, personality-test results, type identity, self-understanding,
  comparison between types, stereotypes of types, skepticism of tests, or social interaction around types.
- irrelevant: only about video production, UP主, BGM, pure laughter, pure emoji, pure check-in,
  unrelated chat, links, requests for likes/follows, or content with no usable connection to personality.
- uncertain: ambiguous or too context-dependent.

Be conservative: if a comment may reasonably contain personality-related meaning, choose relevant or uncertain,
not irrelevant.

Return strict JSON only:
{
  "items": [
    {
      "comment_id": "string",
      "api_relevance": "relevant|irrelevant|uncertain",
      "confidence": 0.0,
      "reason_short": "Chinese, max 20 characters"
    }
  ]
}
""".strip()


def build_user_prompt(rows: list[dict[str, str]]) -> str:
    items = [
        {
            "comment_id": row.get("comment_id", ""),
            "post_context": row.get("post_context", ""),
            "comment_text": row.get("comment_text", ""),
        }
        for row in rows
    ]
    return json.dumps({"comments": items}, ensure_ascii=False)


def parse_response(content: str) -> list[dict[str, Any]]:
    data = json.loads(content)
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Response JSON field 'items' must be a list")
    output = []
    for item in items:
        relevance = str(item.get("api_relevance", "uncertain")).strip().lower()
        if relevance not in {"relevant", "irrelevant", "uncertain"}:
            relevance = "uncertain"
        output.append(
            {
                "comment_id": str(item.get("comment_id", "")),
                "api_relevance": relevance,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
                "reason_short": str(item.get("reason_short", ""))[:40],
            }
        )
    return output


def load_existing(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def main() -> None:
    parser = argparse.ArgumentParser(description="Use OpenAI to judge comment relevance.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--model", default="gpt-5-nano")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    load_env_file()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Missing OPENAI_API_KEY. Put it in xxti_research/.env or set the environment variable.")

    rows = read_csv(args.input)
    existing = load_existing(args.output)
    if args.resume and existing:
        done = {row.get("comment_id", "") for row in existing}
        rows = [row for row in rows if row.get("comment_id", "") not in done]
    if args.limit > 0:
        rows = rows[: args.limit]
    if not rows:
        print("No rows to judge.")
        return

    client = OpenAI()
    response = client.chat.completions.create(
        model=args.model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(rows)},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    judgments = parse_response(content)
    by_id = {row.get("comment_id", ""): row for row in rows}
    judged_at = datetime.now(timezone.utc).isoformat()

    output_rows: list[dict[str, Any]] = []
    for item in judgments:
        source = by_id.get(item["comment_id"])
        if source is None:
            continue
        output_rows.append(
            {
                "comment_id": item["comment_id"],
                "platform": source.get("platform", ""),
                "post_context": source.get("post_context", ""),
                "comment_text": source.get("comment_text", ""),
                "api_relevance": item["api_relevance"],
                "confidence": item["confidence"],
                "reason_short": item["reason_short"],
                "model": args.model,
                "judged_at": judged_at,
            }
        )

    merged_by_id = {row.get("comment_id", ""): row for row in existing}
    for row in output_rows:
        merged_by_id[row["comment_id"]] = row
    write_csv(args.output, list(merged_by_id.values()), OUTPUT_FIELDS)
    counts: dict[str, int] = {}
    for row in output_rows:
        counts[str(row["api_relevance"])] = counts.get(str(row["api_relevance"]), 0) + 1
    print(f"Judged {len(output_rows)} rows: {args.output}")
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
