from __future__ import annotations

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
from typing import Any

from openai import OpenAI

from common import PROCESSED_DIR, ROOT, load_env_file, read_csv, write_csv


INPUT = PROCESSED_DIR / "classified_12_reasons_full.csv"
SAMPLE_OUTPUT = PROCESSED_DIR / "verified_12_reasons_showcase_samples.csv"
REPORT_DIR = ROOT / "reports"
HTML_OUTPUT = REPORT_DIR / "12_reasons_showcase.html"

REASONS = [
    ("identity_display", "身份展示 / 晒类型", "把人格测试结果当作自我标签，直接表达“我是谁”。"),
    ("seek_similar", "寻找同类 / 归属", "寻找相同类型的人，获得被理解、被接住的感觉。"),
    ("invite_interaction", "邀请互动 / 求判断", "请别人测试、帮忙判断类型，或引发评论区讨论。"),
    ("self_understanding", "自我理解", "用测试解释自己的性格、行为、矛盾和经历。"),
    ("self_acceptance", "自我接纳", "借由分类结果接受自己的特点，形成和解感。"),
    ("self_mockery", "自嘲玩梗", "用人格标签自黑、调侃、缓解尴尬或压力。"),
    ("trend_entertainment", "跟风娱乐", "把测试当作热点、游戏或梗来参与。"),
    ("rarity_uniqueness", "稀有 / 特别感", "强调某类稀有、特别，或自己与众不同。"),
    ("skepticism_critique", "质疑批评", "质疑测试准确性、批评刻板印象或分类逻辑。"),
    ("relationship_social", "人际关系", "用人格类型解释朋友、恋爱、相处和社交偏好。"),
    ("emotion_help", "情绪倾诉 / 求助", "借人格类型表达困扰、焦虑、内耗或寻求建议。"),
    ("type_comparison", "类型比较 / 刻板印象", "比较不同类型，归纳类型特点或讨论刻板印象。"),
]

REASON_BY_ID = {reason_id: {"name": name, "definition": definition} for reason_id, name, definition in REASONS}

OUTPUT_FIELDS = [
    "reason_id",
    "reason_name",
    "comment_id",
    "platform",
    "post_context",
    "comment_text",
    "verify_match",
    "verify_confidence",
    "verify_reason",
    "display_quote",
    "verified_at",
]


def text_len(row: dict[str, str]) -> int:
    return len(row.get("comment_text", ""))


def choose_candidates(rows: list[dict[str, str]], per_reason: int) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    for reason_id, _, _ in REASONS:
        reason_rows = [row for row in rows if row.get("reason_id") == reason_id]
        reason_rows.sort(key=lambda row: (text_len(row) < 8, text_len(row) > 160, text_len(row)))
        candidates.extend(reason_rows[:per_reason])
    return candidates


def build_verify_prompt(rows: list[dict[str, str]]) -> str:
    items = []
    for row in rows:
        reason_id = row.get("reason_id", "")
        reason = REASON_BY_ID[reason_id]
        items.append(
            {
                "comment_id": row.get("comment_id", ""),
                "assigned_reason_id": reason_id,
                "assigned_reason_name": reason["name"],
                "assigned_reason_definition": reason["definition"],
                "post_context": row.get("post_context", ""),
                "comment_text": row.get("comment_text", ""),
            }
        )
    return json.dumps({"items": items}, ensure_ascii=False)


VERIFY_SYSTEM_PROMPT = """
You are verifying examples for a student presentation about why people comment on MBTI/SBTI/personality-test content.

For each item, judge whether the comment clearly matches the assigned reason category and is suitable as a public presentation example.
Reject comments that are unrelated, unreadable, mostly copied timestamps, too ambiguous, or a weak fit for the assigned category.

Return strict JSON only:
{
  "items": [
    {
      "comment_id": "string",
      "match": true,
      "confidence": 0.0,
      "reason": "Chinese, max 24 Chinese characters",
      "display_quote": "A short Chinese display quote copied or lightly shortened from the comment"
    }
  ]
}
""".strip()


def verify_batch(client: OpenAI, model: str, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": VERIFY_SYSTEM_PROMPT},
            {"role": "user", "content": build_verify_prompt(rows)},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    data = json.loads(content)
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("Response JSON field 'items' must be a list")
    return items


def verified_samples(model: str, rows: list[dict[str, str]], concurrency: int) -> list[dict[str, Any]]:
    verified_at = datetime.now(timezone.utc).isoformat()
    selected_rows = choose_candidates(rows, per_reason=24)
    matched_by_reason: dict[str, list[dict[str, Any]]] = {reason_id: [] for reason_id, _, _ in REASONS}
    batches = [selected_rows[start : start + 12] for start in range(0, len(selected_rows), 12)]

    def verify_one_batch(batch: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
        client = OpenAI(timeout=60.0, max_retries=2)
        return batch, verify_batch(client, model, batch)

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as executor:
        futures = [executor.submit(verify_one_batch, batch) for batch in batches]
        for future in as_completed(futures):
            batch, verified_items = future.result()
            source_by_id = {row.get("comment_id", ""): row for row in batch}
            for item in verified_items:
                comment_id = str(item.get("comment_id", ""))
                source = source_by_id.get(comment_id)
                if source is None:
                    continue
                reason_id = source.get("reason_id", "")
                match = bool(item.get("match", False))
                confidence = float(item.get("confidence", 0.0) or 0.0)
                if not match or confidence < 0.65:
                    continue
                matched_by_reason[reason_id].append(
                    {
                        "reason_id": reason_id,
                        "reason_name": REASON_BY_ID[reason_id]["name"],
                        "comment_id": source.get("comment_id", ""),
                        "platform": source.get("platform", ""),
                        "post_context": source.get("post_context", ""),
                        "comment_text": source.get("comment_text", ""),
                        "verify_match": 1,
                        "verify_confidence": confidence,
                        "verify_reason": str(item.get("reason", ""))[:80],
                        "display_quote": str(item.get("display_quote", "") or source.get("comment_text", ""))[:180],
                        "verified_at": verified_at,
                    }
                )

    output: list[dict[str, Any]] = []
    missing = []
    for reason_id, _, _ in REASONS:
        samples = sorted(matched_by_reason[reason_id], key=lambda row: float(row["verify_confidence"]), reverse=True)
        output.extend(samples[:5])
        if len(samples) < 5:
            missing.append(f"{REASON_BY_ID[reason_id]['name']} only has {len(samples)} verified matches")
    if missing:
        raise RuntimeError("; ".join(missing))
    return output


def reason_counts(rows: list[dict[str, str]]) -> dict[str, int]:
    counts = {reason_id: 0 for reason_id, _, _ in REASONS}
    for row in rows:
        reason_id = row.get("reason_id", "")
        if reason_id in counts:
            counts[reason_id] += 1
    return counts


def render_html(samples: list[dict[str, Any]], counts: dict[str, int], total_rows: int) -> str:
    max_count = max(counts.values()) if counts else 1
    sample_by_reason: dict[str, list[dict[str, Any]]] = {reason_id: [] for reason_id, _, _ in REASONS}
    for row in samples:
        sample_by_reason[str(row["reason_id"])].append(row)

    palette = [
        "#2563eb",
        "#059669",
        "#dc2626",
        "#7c3aed",
        "#ca8a04",
        "#0891b2",
        "#db2777",
        "#4f46e5",
        "#16a34a",
        "#ea580c",
        "#0f766e",
        "#9333ea",
    ]

    nav = []
    sections = []
    bars = []
    for index, (reason_id, name, definition) in enumerate(REASONS):
        color = palette[index % len(palette)]
        count = counts.get(reason_id, 0)
        pct = count / total_rows * 100 if total_rows else 0
        width = max(4, count / max_count * 100)
        nav.append(
            f'<a class="nav-pill" href="#{reason_id}" style="--accent:{color}">'
            f"<span>{html.escape(name)}</span><strong>{count}</strong></a>"
        )
        bars.append(
            f'<div class="bar-row"><div class="bar-label">{html.escape(name)}</div>'
            f'<div class="bar-track"><span style="width:{width:.1f}%;background:{color}"></span></div>'
            f'<div class="bar-value">{count}<small>{pct:.1f}%</small></div></div>'
        )

        cards = []
        for sample in sample_by_reason[reason_id]:
            quote = sample.get("display_quote") or sample.get("comment_text", "")
            cards.append(
                '<article class="quote-card">'
                f'<p class="quote">{html.escape(str(quote))}</p>'
                '<div class="meta">'
                f'<span>{html.escape(str(sample.get("platform", "")))}</span>'
                '</div>'
                '</article>'
            )
        sections.append(
            f'<section class="reason-section" id="{reason_id}" style="--accent:{color}">'
            '<div class="section-head">'
            f'<div><p class="index">{index + 1:02d}</p><h2>{html.escape(name)}</h2></div>'
            f'<p>{html.escape(definition)}</p>'
            f'<strong>{count} 条</strong>'
            '</div>'
            f'<div class="quote-list">{"".join(cards)}</div>'
            '</section>'
        )

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    kept_total = sum(counts.values())
    sample_total = len(samples)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>人格测试评论动机 12 类展示</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #1f2937;
      --muted: #64748b;
      --line: #dbe3ee;
      --paper: #f8fafc;
      --panel: #ffffff;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
      color: var(--ink);
      background: var(--paper);
      letter-spacing: 0;
    }}
    header {{
      min-height: 0;
      display: grid;
      grid-template-columns: minmax(280px, 0.86fr) minmax(420px, 1.14fr);
      gap: 18px;
      align-items: center;
      padding: 20px clamp(16px, 3vw, 42px) 18px;
      background:
        linear-gradient(135deg, rgba(37,99,235,.12), transparent 32%),
        linear-gradient(315deg, rgba(5,150,105,.13), transparent 36%),
        #eef4f8;
      border-bottom: 1px solid var(--line);
    }}
    h1 {{
      margin: 0 0 10px;
      font-size: clamp(28px, 3.4vw, 46px);
      line-height: 1.08;
      letter-spacing: 0;
    }}
    .lead {{
      margin: 0 0 14px;
      max-width: 680px;
      color: #334155;
      font-size: 15px;
      line-height: 1.55;
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      max-width: 680px;
    }}
    .stat {{
      background: rgba(255,255,255,.78);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px 12px;
    }}
    .stat b {{ display:block; font-size: 22px; }}
    .stat span {{ color: var(--muted); font-size: 12px; }}
    .chart {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
      box-shadow: 0 12px 34px rgba(15, 23, 42, .08);
    }}
    .chart h2 {{ margin: 0 0 10px; font-size: 17px; }}
    .bar-row {{
      display: grid;
      grid-template-columns: 132px minmax(80px, 1fr) 64px;
      gap: 8px;
      align-items: center;
      margin: 6px 0;
      font-size: 12px;
    }}
    .bar-track {{
      height: 12px;
      background: #e8eef5;
      border-radius: 999px;
      overflow: hidden;
    }}
    .bar-track span {{ display:block; height:100%; border-radius: 999px; }}
    .bar-value {{ text-align: right; font-weight: 700; }}
    .bar-value small {{ display:block; color: var(--muted); font-weight: 400; }}
    main {{ padding: 14px clamp(14px, 3vw, 42px) 34px; }}
    .nav {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 7px;
      margin-bottom: 16px;
    }}
    .nav-pill {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      text-decoration: none;
      color: var(--ink);
      background: var(--panel);
      border: 1px solid var(--line);
      border-left: 4px solid var(--accent);
      border-radius: 8px;
      padding: 8px 9px;
      min-height: 44px;
      font-size: 12px;
    }}
    .nav-pill span {{ line-height: 1.25; }}
    .nav-pill strong {{ color: var(--accent); }}
    .reason-section {{
      border-top: 3px solid var(--accent);
      padding: 13px 0 17px;
    }}
    .section-head {{
      display: grid;
      grid-template-columns: minmax(210px, 300px) minmax(280px, 1fr) 78px;
      gap: 12px;
      align-items: start;
      margin-bottom: 8px;
    }}
    .index {{ margin: 0 0 2px; color: var(--accent); font-weight: 800; font-size: 12px; }}
    h2 {{ margin: 0; font-size: 19px; letter-spacing: 0; }}
    .section-head p:not(.index) {{ margin: 0; color: #475569; line-height: 1.45; font-size: 13px; }}
    .section-head strong {{ color: var(--accent); font-size: 18px; text-align: right; }}
    .quote-list {{
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 7px;
    }}
    .quote-card {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      min-height: 120px;
      padding: 10px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .quote {{
      margin: 0;
      font-size: 12.5px;
      line-height: 1.45;
      overflow-wrap: anywhere;
    }}
    .meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-top: 8px;
    }}
    .meta span {{
      border: 1px solid #d7e1ec;
      border-radius: 999px;
      padding: 2px 6px;
      color: #475569;
      font-size: 11px;
      background: #f8fafc;
    }}
    footer {{
      padding: 14px clamp(14px, 3vw, 42px);
      border-top: 1px solid var(--line);
      color: var(--muted);
      background: #fff;
      font-size: 12px;
    }}
    @media (max-width: 1100px) {{
      header {{ grid-template-columns: 1fr; }}
      .quote-list {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .nav {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    }}
    @media (max-width: 720px) {{
      header {{ padding-top: 24px; }}
      .stats {{ grid-template-columns: 1fr; }}
      .bar-row {{ grid-template-columns: 1fr; gap: 6px; }}
      .bar-value {{ text-align: left; }}
      .nav {{ grid-template-columns: 1fr; }}
      .section-head {{ grid-template-columns: 1fr; }}
      .section-head strong {{ text-align: left; }}
      .quote-list {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>人格测试评论动机的 12 种类型</h1>
      <p class="lead">基于公开评论的全量分类结果，每一类选取 5 条代表性评论，用来展示人格测试内容下常见的评论动机。</p>
      <div class="stats">
        <div class="stat"><b>{total_rows}</b><span>进入全量处理的评论</span></div>
        <div class="stat"><b>{kept_total}</b><span>保留进 12 类的评论</span></div>
        <div class="stat"><b>{sample_total}</b><span>课堂展示样本</span></div>
      </div>
    </div>
    <div class="chart">
      <h2>全量类别分布</h2>
      {"".join(bars)}
    </div>
  </header>
  <main>
    <nav class="nav">{"".join(nav)}</nav>
    {"".join(sections)}
  </main>
  <footer>Generated {generated_at}. Source: classified_12_reasons_full.csv.</footer>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a verified 12-reason HTML showcase page.")
    parser.add_argument("--input", type=Path, default=INPUT)
    parser.add_argument("--samples-output", type=Path, default=SAMPLE_OUTPUT)
    parser.add_argument("--html-output", type=Path, default=HTML_OUTPUT)
    parser.add_argument("--model", default="gpt-5-nano")
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()

    load_env_file()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Missing OPENAI_API_KEY. Put it in xxti_research/.env or set the environment variable.")
    if not args.input.exists():
        raise SystemExit(f"Missing input file: {args.input}")

    rows = read_csv(args.input)
    samples = verified_samples(args.model, rows, args.concurrency)
    write_csv(args.samples_output, samples, OUTPUT_FIELDS)

    counts = reason_counts(rows)
    args.html_output.parent.mkdir(parents=True, exist_ok=True)
    args.html_output.write_text(render_html(samples, counts, total_rows=len(rows)), encoding="utf-8")

    print(f"Wrote verified samples: {args.samples_output}")
    print(f"Wrote showcase page: {args.html_output}")


if __name__ == "__main__":
    main()
