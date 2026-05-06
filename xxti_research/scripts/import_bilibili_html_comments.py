from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import re
from pathlib import Path

from bs4 import BeautifulSoup

from common import RAW_COMMENTS_CSV, RAW_FIELDS, ROOT, stable_hash, write_csv


DEFAULT_HTML_DIR = ROOT / "data" / "raw" / "html_pages"
LOCAL_TZ = datetime.now().astimezone().tzinfo


def read_existing(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def cell_text(node) -> str:
    if node is None:
        return ""
    if node.string:
        return str(node.string).strip()
    return "".join(str(item).strip() for item in node.contents if isinstance(item, str)).strip()


def rich_text(node) -> str:
    if node is None:
        return ""
    parts: list[str] = []
    for child in node.descendants:
        name = getattr(child, "name", None)
        if name == "img" and child.get("alt"):
            parts.append(str(child["alt"]))
        elif isinstance(child, str):
            text = str(child)
            if text.strip():
                parts.append(text)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def parse_created_at(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(value, fmt)
            return parsed.replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return value


def clean_title(path: Path, soup: BeautifulSoup) -> str:
    title_node = soup.find("title")
    title = cell_text(title_node) if title_node else path.stem
    title = re.sub(r"_哔哩哔哩_bilibili.*$", "", title)
    title = re.sub(r"\s*\(\d{4}_\d{1,2}_\d{1,2}.*\)$", "", title)
    return title.strip() or path.stem


def extract_bvid(html: str, fallback: str) -> str:
    match = re.search(r"(?:https?:)?//www\.bilibili\.com/video/(BV[0-9A-Za-z]+)", html)
    if match:
        return match.group(1)
    match = re.search(r"\b(BV[0-9A-Za-z]{10,})\b", html)
    if match:
        return match.group(1)
    return stable_hash(fallback, prefix="html_page")


def renderer_to_row(renderer, post_id: str, post_context: str) -> dict[str, str] | None:
    content = rich_text(renderer.find("p", id="contents"))
    if not content:
        return None

    author_node = renderer.find(attrs={"data-user-profile-id": True})
    author_id = author_node.get("data-user-profile-id", "") if author_node else ""
    like_node = renderer.find("div", id="like")
    like_count_node = like_node.find("span", id="count") if like_node else None

    return {
        "platform": "bilibili",
        "country_group": "china",
        "language": "zh",
        "post_id": post_id,
        "post_context": post_context,
        "comment_text": content,
        "created_at": parse_created_at(cell_text(renderer.find("div", id="pubdate"))),
        "like_count": cell_text(like_count_node) or "0",
        "reply_count": "0",
        "self_reported_age_group": "unknown",
        "life_stage": "unknown",
        "author_id": stable_hash(author_id, prefix="author"),
    }


def parse_file(path: Path) -> list[dict[str, str]]:
    html = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    post_context = clean_title(path, soup)
    post_id = extract_bvid(html, post_context)
    rows: list[dict[str, str]] = []

    for tag_name in ("bili-comment-renderer", "bili-comment-reply-renderer"):
        for renderer in soup.find_all(tag_name):
            row = renderer_to_row(renderer, post_id, post_context)
            if row is not None:
                rows.append(row)

    return rows


def dedupe_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str, str]] = set()
    output: list[dict[str, str]] = []
    for row in rows:
        key = (
            row.get("platform", ""),
            row.get("post_id", ""),
            row.get("comment_text", ""),
            row.get("created_at", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Import comments from saved Bilibili HTML pages.")
    parser.add_argument("--html-dir", type=Path, default=DEFAULT_HTML_DIR)
    parser.add_argument("--output", type=Path, default=RAW_COMMENTS_CSV)
    args = parser.parse_args()

    html_files = sorted(path for path in args.html_dir.glob("*.html") if path.is_file())
    if not html_files:
        raise SystemExit(f"No HTML files found in {args.html_dir}")

    imported: list[dict[str, str]] = []
    for html_file in html_files:
        rows = parse_file(html_file)
        imported.extend(rows)
        print(f"{html_file.name}: {len(rows)} comments")

    existing = read_existing(args.output)
    merged = dedupe_rows(existing + imported)
    write_csv(args.output, merged, RAW_FIELDS)
    print(f"Wrote {len(merged)} raw comments: {args.output}")
    print(f"Imported {len(imported)} comments, added {len(merged) - len(dedupe_rows(existing))} new rows")


if __name__ == "__main__":
    main()
