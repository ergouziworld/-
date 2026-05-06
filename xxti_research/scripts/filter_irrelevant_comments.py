from __future__ import annotations

import argparse
import re
from pathlib import Path

from common import CLEANED_COMMENTS_CSV, CLEANED_FIELDS, PROCESSED_DIR, SAMPLES_DIR, read_csv, write_csv


DEFAULT_RELEVANT = PROCESSED_DIR / "cleaned_comments_relevant.csv"
DEFAULT_REMOVED = PROCESSED_DIR / "removed_irrelevant_comments.csv"
DEFAULT_REVIEW = SAMPLES_DIR / "potentially_irrelevant_review.csv"

MBTI_TYPE_RE = re.compile(r"(?<![A-Za-z])[EI][NS][FT][JP](?:-[AT])?(?![A-Za-z])", re.IGNORECASE)

RELEVANT_PATTERNS = [
    r"mbti",
    r"sbti",
    r"人格",
    r"性格",
    r"十六型",
    r"16型",
    r"16人格",
    r"测",
    r"测试",
    r"类型",
    r"刻板印象",
    r"气质",
    r"荣格",
    r"八维",
    r"九型",
    r"i人",
    r"e人",
    r"ip人",
    r"ij人",
    r"ep人",
    r"ej人",
    r"ixxp",
    r"ixxj",
    r"exxp",
    r"exxj",
    r"紫人",
    r"绿人",
    r"蓝人",
    r"黄人",
    r"小蝴蝶",
    r"小狗",
    r"小画家",
    r"小护士",
    r"老头",
    r"本人",
    r"我是",
    r"我测",
    r"测出",
    r"准",
    r"不准",
    r"像我",
    r"不像",
    r"社恐",
    r"社牛",
    r"内向",
    r"外向",
    r"理性",
    r"感性",
]

OBVIOUS_IRRELEVANT_PATTERNS = [
    r"^第[一二三四五六七八九十0-9]+[!！。,.，]*$",
    r"^前排",
    r"^打卡",
    r"^来了",
    r"^路过",
    r"^占楼",
    r"^火钳刘明",
    r"^留名",
    r"^已投币",
    r"三连",
    r"一键三连",
    r"求置顶",
    r"求赞",
    r"求投币",
    r"求收藏",
    r"求关注",
    r"求转发",
    r"封面",
    r"标题",
    r"bgm",
    r"背景音乐",
    r"字幕",
    r"剪辑",
    r"画质",
    r"音量",
    r"up主加油",
    r"感谢你对up主",
    r"课代表",
    r"水印",
]

LAUGHTER_RE = re.compile(r"^(哈|哈哈|草|笑死|绷|乐|233|hhh|www|emmm|啊)+[!！。,.，~～]*$", re.IGNORECASE)
ONLY_MARKS_RE = re.compile(r"^[\W_]+$", re.UNICODE)


def normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def has_relevance_signal(text: str) -> bool:
    compact = normalize_for_match(text)
    if MBTI_TYPE_RE.search(text):
        return True
    return any(re.search(pattern, compact, re.IGNORECASE) for pattern in RELEVANT_PATTERNS)


def obvious_irrelevant_reason(text: str) -> str:
    compact = normalize_for_match(text)
    if not compact:
        return "empty"
    if len(compact) <= 1:
        return "too_short"
    if ONLY_MARKS_RE.match(compact):
        return "only_symbols_or_emoji"
    if LAUGHTER_RE.match(compact):
        return "laughter_only"
    for pattern in OBVIOUS_IRRELEVANT_PATTERNS:
        if re.search(pattern, compact, re.IGNORECASE):
            return f"matched:{pattern}"
    return ""


def classify(row: dict[str, str]) -> tuple[str, str]:
    text = row.get("comment_text", "")
    if has_relevance_signal(text):
        return "keep", "has_relevance_signal"
    reason = obvious_irrelevant_reason(text)
    if reason:
        return "remove", reason
    return "review", "no_relevance_signal"


def main() -> None:
    parser = argparse.ArgumentParser(description="Conservatively filter comments unrelated to personality topics.")
    parser.add_argument("--input", type=Path, default=CLEANED_COMMENTS_CSV)
    parser.add_argument("--relevant-output", type=Path, default=DEFAULT_RELEVANT)
    parser.add_argument("--removed-output", type=Path, default=DEFAULT_REMOVED)
    parser.add_argument("--review-output", type=Path, default=DEFAULT_REVIEW)
    parser.add_argument("--drop-review", action="store_true", help="Exclude review rows from the relevant output.")
    args = parser.parse_args()

    rows = read_csv(args.input)
    relevant: list[dict[str, str]] = []
    removed: list[dict[str, str]] = []
    review: list[dict[str, str]] = []

    for row in rows:
        status, reason = classify(row)
        annotated = {**row, "relevance_status": status, "relevance_reason": reason}
        if status == "remove":
            removed.append(annotated)
        elif status == "review":
            review.append(annotated)
            if not args.drop_review:
                relevant.append(row)
        else:
            relevant.append(row)

    write_csv(args.relevant_output, relevant, CLEANED_FIELDS)
    write_csv(args.removed_output, removed, [*CLEANED_FIELDS, "relevance_status", "relevance_reason"])
    write_csv(args.review_output, review, [*CLEANED_FIELDS, "relevance_status", "relevance_reason"])

    print(f"Input: {len(rows)}")
    print(f"Relevant output: {len(relevant)} ({args.relevant_output})")
    print(f"Removed obvious irrelevant: {len(removed)} ({args.removed_output})")
    print(f"Needs review: {len(review)} ({args.review_output})")


if __name__ == "__main__":
    main()
