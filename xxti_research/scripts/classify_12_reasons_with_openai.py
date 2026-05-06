from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any

from openai import OpenAI

from common import FILTERED_RELEVANT_COMMENTS_CSV, PROCESSED_DIR, load_env_file, read_csv, write_csv


DEFAULT_OUTPUT = PROCESSED_DIR / "classified_12_reasons_sample100.csv"
DEFAULT_DROPPED = PROCESSED_DIR / "dropped_12_reasons_sample100.csv"

REASONS = [
    ("identity_display", "身份展示/晒类型", "直接公布自己的类型、测试结果、人格标签，用来表达我是谁。"),
    ("seek_similar", "寻找同类/归属", "寻找相同类型、同类人、群体认同、被理解的感觉。"),
    ("invite_interaction", "邀请互动/求判断", "邀请别人测试、求别人判断类型、提问、求回复或讨论。"),
    ("self_understanding", "自我理解", "用测试解释自己的性格、行为、矛盾或生活经验。"),
    ("self_acceptance", "自我接纳", "因为类型结果而和自己和解，接受自己的特点或缺点。"),
    ("self_mockery", "自嘲玩梗", "用人格标签开玩笑、自黑、吐槽自己或缓解压力。"),
    ("trend_entertainment", "跟风娱乐", "只是参与热点、觉得好玩、玩梗、打卡、娱乐性尝试。"),
    ("rarity_uniqueness", "稀有/特别感", "强调稀有、特殊、与众不同、某类型很少见。"),
    ("skepticism_critique", "质疑批评", "质疑测试准确性、反对刻板印象、批评分类体系。"),
    ("relationship_social", "人际关系", "用人格类型谈朋友、恋爱、相处、择友、社交关系。"),
    ("emotion_help", "情绪倾诉/求助", "借人格类型表达焦虑、困扰、内耗、求安慰或求建议。"),
    ("type_comparison", "类型比较/刻板印象", "比较不同类型、总结类型特点、讨论类型刻板印象。"),
]

REASON_IDS = [reason_id for reason_id, _, _ in REASONS]

OUTPUT_FIELDS = [
    "comment_id",
    "platform",
    "country_group",
    "language",
    "post_context",
    "comment_text",
    "reason_id",
    "reason_name",
    "confidence",
    "reason_short",
    "model",
    "classified_at",
]

DROPPED_FIELDS = [
    "comment_id",
    "platform",
    "country_group",
    "language",
    "post_context",
    "comment_text",
    "drop_reason",
    "confidence",
    "reason_short",
    "model",
    "classified_at",
]

SYSTEM_PROMPT = f"""
You classify public comments about MBTI/SBTI/16-personality style tests for a student presentation.

Each kept comment must be assigned to exactly ONE of these 12 reason categories:
{json.dumps([{"id": reason_id, "name": name, "definition": definition} for reason_id, name, definition in REASONS], ensure_ascii=False)}

Drop a comment instead of forcing a category if:
- it is unrelated to personality tests or personality identities;
- it is only emoji, laughter, a timestamp list, link spam, video-production feedback, or empty filler;
- it does not clearly fit any of the 12 categories.

Return strict JSON only:
{{
  "items": [
    {{
      "comment_id": "string",
      "keep": true,
      "reason_id": "one_of_the_12_ids_or_empty_if_dropped",
      "confidence": 0.0,
      "reason_short": "Chinese, max 24 Chinese characters"
    }}
  ]
}}

Rules:
- If keep is true, reason_id must be exactly one of: {", ".join(REASON_IDS)}.
- If keep is false, reason_id must be empty.
- Do not invent new categories.
- Prefer dropping over forcing a weak match.
""".strip()


def build_user_prompt(rows: list[dict[str, str]]) -> str:
    comments = [
        {
            "comment_id": row.get("comment_id", ""),
            "platform": row.get("platform", ""),
            "post_context": row.get("post_context", ""),
            "comment_text": row.get("comment_text", ""),
        }
        for row in rows
    ]
    return json.dumps({"comments": comments}, ensure_ascii=False)


def parse_response(content: str) -> list[dict[str, Any]]:
    data = json.loads(content)
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Response JSON field 'items' must be a list")

    parsed = []
    for item in items:
        keep = bool(item.get("keep", False))
        reason_id = str(item.get("reason_id", "")).strip()
        if keep and reason_id not in REASON_IDS:
            keep = False
            reason_id = ""
        if not keep:
            reason_id = ""
        parsed.append(
            {
                "comment_id": str(item.get("comment_id", "")),
                "keep": keep,
                "reason_id": reason_id,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
                "reason_short": str(item.get("reason_short", ""))[:48],
            }
        )
    return parsed


def classify_batch(client: OpenAI, model: str, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(rows)},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    return parse_response(content)


def process_batch(
    batch: list[dict[str, str]],
    model: str,
    classified_at: str,
    reason_name_by_id: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    client = OpenAI()
    source_by_id = {row.get("comment_id", ""): row for row in batch}
    result_by_id: dict[str, dict[str, Any]] = {}

    pending = batch
    for _ in range(3):
        if not pending:
            break
        batch_results: list[dict[str, Any]] = []
        for attempt in range(5):
            try:
                batch_results = classify_batch(client, model, pending)
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2**attempt)
        for result in batch_results:
            comment_id = result["comment_id"]
            if comment_id in source_by_id:
                result_by_id[comment_id] = result
        pending = [row for row in batch if row.get("comment_id", "") not in result_by_id]

    kept_rows: list[dict[str, Any]] = []
    dropped_rows: list[dict[str, Any]] = []

    for item in result_by_id.values():
        source = source_by_id.get(item["comment_id"])
        if source is None:
            continue
        base = {
            "comment_id": item["comment_id"],
            "platform": source.get("platform", ""),
            "country_group": source.get("country_group", ""),
            "language": source.get("language", ""),
            "post_context": source.get("post_context", ""),
            "comment_text": source.get("comment_text", ""),
            "confidence": item["confidence"],
            "reason_short": item["reason_short"],
            "model": model,
            "classified_at": classified_at,
        }
        if item["keep"]:
            kept_rows.append(
                {
                    **base,
                    "reason_id": item["reason_id"],
                    "reason_name": reason_name_by_id[item["reason_id"]],
                }
            )
        else:
            dropped_rows.append({**base, "drop_reason": "irrelevant_or_out_of_12"})

    for source in pending:
        dropped_rows.append(
            {
                "comment_id": source.get("comment_id", ""),
                "platform": source.get("platform", ""),
                "country_group": source.get("country_group", ""),
                "language": source.get("language", ""),
                "post_context": source.get("post_context", ""),
                "comment_text": source.get("comment_text", ""),
                "drop_reason": "missing_api_result",
                "confidence": 0.0,
                "reason_short": "API未返回该条",
                "model": model,
                "classified_at": classified_at,
            }
        )

    return kept_rows, dropped_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify comments into exactly 12 presentation reason categories.")
    parser.add_argument("--input", type=Path, default=FILTERED_RELEVANT_COMMENTS_CSV)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--dropped-output", type=Path, default=DEFAULT_DROPPED)
    parser.add_argument("--model", default="gpt-5-nano")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    load_env_file()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Missing OPENAI_API_KEY. Put it in xxti_research/.env or set the environment variable.")
    if not args.input.exists():
        raise SystemExit(f"Missing input file: {args.input}")

    source_rows = read_csv(args.input)
    if args.limit > 0:
        source_rows = source_rows[: args.limit]

    kept_rows: list[dict[str, Any]] = read_csv(args.output) if args.resume and args.output.exists() else []
    dropped_rows: list[dict[str, Any]] = (
        read_csv(args.dropped_output) if args.resume and args.dropped_output.exists() else []
    )
    if args.resume:
        done_ids = {row.get("comment_id", "") for row in [*kept_rows, *dropped_rows]}
        source_rows = [row for row in source_rows if row.get("comment_id", "") not in done_ids]

    reason_name_by_id = {reason_id: name for reason_id, name, _ in REASONS}
    classified_at = datetime.now(timezone.utc).isoformat()
    batches = [source_rows[start : start + args.batch_size] for start in range(0, len(source_rows), args.batch_size)]
    completed = 0

    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as executor:
        futures = [
            executor.submit(process_batch, batch, args.model, classified_at, reason_name_by_id)
            for batch in batches
        ]
        for future in as_completed(futures):
            batch_kept, batch_dropped = future.result()
            kept_rows.extend(batch_kept)
            dropped_rows.extend(batch_dropped)
            completed += len(batch_kept) + len(batch_dropped)
            write_csv(args.output, kept_rows, OUTPUT_FIELDS)
            write_csv(args.dropped_output, dropped_rows, DROPPED_FIELDS)
            print(f"Processed {min(completed, len(source_rows))}/{len(source_rows)}")

    counts: dict[str, int] = {}
    for row in kept_rows:
        key = str(row["reason_name"])
        counts[key] = counts.get(key, 0) + 1

    print(f"Kept: {len(kept_rows)} ({args.output})")
    print(f"Dropped: {len(dropped_rows)} ({args.dropped_output})")
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
