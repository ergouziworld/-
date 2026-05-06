from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from openai import OpenAI

from build_12_reason_showcase import (
    HTML_OUTPUT,
    INPUT,
    OUTPUT_FIELDS,
    REASONS,
    REASON_BY_ID,
    SAMPLE_OUTPUT,
    render_html,
    reason_counts,
    verify_batch,
)
from common import load_env_file, read_csv, write_csv


def candidate_score(row: dict[str, str]) -> tuple[bool, bool, int]:
    text = row.get("comment_text", "")
    return (len(text) < 8, len(text) > 180, len(text))


def make_sample(source: dict[str, str], item: dict[str, Any], verified_at: str) -> dict[str, Any]:
    reason_id = source.get("reason_id", "")
    return {
        "reason_id": reason_id,
        "reason_name": REASON_BY_ID[reason_id]["name"],
        "comment_id": source.get("comment_id", ""),
        "platform": source.get("platform", ""),
        "post_context": source.get("post_context", ""),
        "comment_text": source.get("comment_text", ""),
        "verify_match": 1,
        "verify_confidence": float(item.get("confidence", 0.0) or 0.0),
        "verify_reason": str(item.get("reason", ""))[:80],
        "display_quote": str(item.get("display_quote", "") or source.get("comment_text", ""))[:180],
        "verified_at": verified_at,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair showcase samples so every class has 5 API-verified matches.")
    parser.add_argument("--classified-input", type=Path, default=INPUT)
    parser.add_argument("--samples-input", type=Path, default=SAMPLE_OUTPUT)
    parser.add_argument("--samples-output", type=Path, default=SAMPLE_OUTPUT)
    parser.add_argument("--html-output", type=Path, default=HTML_OUTPUT)
    parser.add_argument("--model", default="gpt-5-nano")
    args = parser.parse_args()

    load_env_file()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Missing OPENAI_API_KEY. Put it in xxti_research/.env or set the environment variable.")
    if not args.classified_input.exists():
        raise SystemExit(f"Missing input file: {args.classified_input}")
    if not args.samples_input.exists():
        raise SystemExit(f"Missing samples file: {args.samples_input}")

    all_rows = read_csv(args.classified_input)
    existing = [row for row in read_csv(args.samples_input) if str(row.get("verify_match", "")) == "1"]
    selected_by_reason: dict[str, list[dict[str, Any]]] = {reason_id: [] for reason_id, _, _ in REASONS}
    used_ids = set()
    for row in existing:
        reason_id = row.get("reason_id", "")
        if reason_id not in selected_by_reason or len(selected_by_reason[reason_id]) >= 5:
            continue
        selected_by_reason[reason_id].append(row)
        used_ids.add(row.get("comment_id", ""))

    client = OpenAI(timeout=60.0, max_retries=2)
    verified_at = datetime.now(timezone.utc).isoformat()

    for reason_id, _, _ in REASONS:
        if len(selected_by_reason[reason_id]) >= 5:
            continue
        candidates = [
            row
            for row in all_rows
            if row.get("reason_id") == reason_id and row.get("comment_id", "") not in used_ids
        ]
        candidates.sort(key=candidate_score)
        cursor = 0
        while len(selected_by_reason[reason_id]) < 5 and cursor < len(candidates):
            batch = candidates[cursor : cursor + 5]
            cursor += 5
            source_by_id = {row.get("comment_id", ""): row for row in batch}
            for item in verify_batch(client, args.model, batch):
                comment_id = str(item.get("comment_id", ""))
                source = source_by_id.get(comment_id)
                if source is None:
                    continue
                match = bool(item.get("match", False))
                confidence = float(item.get("confidence", 0.0) or 0.0)
                if not match or confidence < 0.65:
                    continue
                selected_by_reason[reason_id].append(make_sample(source, item, verified_at))
                used_ids.add(comment_id)
                if len(selected_by_reason[reason_id]) >= 5:
                    break

    missing = [
        f"{REASON_BY_ID[reason_id]['name']}={len(selected_by_reason[reason_id])}"
        for reason_id, _, _ in REASONS
        if len(selected_by_reason[reason_id]) < 5
    ]
    if missing:
        raise RuntimeError("Not enough verified samples: " + "; ".join(missing))

    output: list[dict[str, Any]] = []
    for reason_id, _, _ in REASONS:
        output.extend(selected_by_reason[reason_id][:5])

    write_csv(args.samples_output, output, OUTPUT_FIELDS)
    args.html_output.parent.mkdir(parents=True, exist_ok=True)
    args.html_output.write_text(
        render_html(output, reason_counts(all_rows), total_rows=len(all_rows)),
        encoding="utf-8",
    )

    counts = {reason_id: len(selected_by_reason[reason_id]) for reason_id, _, _ in REASONS}
    print(f"Wrote repaired samples: {args.samples_output}")
    print(f"Wrote showcase page: {args.html_output}")
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
