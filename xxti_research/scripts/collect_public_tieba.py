from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import html
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from common import RAW_COMMENTS_CSV, RAW_FIELDS, ROOT, stable_hash, write_csv


TARGETS_CSV = ROOT / "data" / "raw" / "targets_tieba.csv"
RUN_LOG = ROOT / "data" / "exports" / "public_collect_tieba_log.csv"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def fetch_text(url: str, timeout: int = 20) -> str:
    request = Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": "https://tieba.baidu.com/",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def read_targets(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_existing_raw(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def extract_tid(url: str) -> str:
    match = re.search(r"/p/(\d+)", url)
    if not match:
        raise ValueError(f"Cannot find tieba thread id in URL: {url}")
    return match.group(1)


def clean_text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"<img[^>]*class=\"BDE_Image\"[^>]*>", " Image ", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    text = html.unescape(fragment)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_total_pages(page_html: str) -> int:
    candidates = [int(value) for value in re.findall(r"pn=(\d+)", page_html)]
    if not candidates:
        return 1
    return max(1, min(max(candidates), 50))


def parse_posts(page_html: str, target: dict[str, str], tid: str) -> list[dict[str, str]]:
    rows = []
    blocks = re.findall(
        r"<div[^>]+class=\"[^\"]*\bl_post\b[^\"]*\"(?P<attrs>.*?)>(?P<body>.*?)(?=<div[^>]+class=\"[^\"]*\bl_post\b|</body>)",
        page_html,
        flags=re.S,
    )
    for attrs, body in blocks:
        data_field = ""
        data_match = re.search(r"data-field='([^']+)'", attrs)
        if data_match:
            data_field = html.unescape(data_match.group(1))

        post_id = ""
        author_key = ""
        try:
            data = json.loads(data_field) if data_field else {}
            post_id = str((data.get("content") or {}).get("post_id") or "")
            author_key = str((data.get("author") or {}).get("user_id") or "")
        except json.JSONDecodeError:
            pass

        content_match = re.search(
            r"<div[^>]+class=\"[^\"]*\bd_post_content\b[^\"]*\"[^>]*>(?P<content>.*?)</div>",
            body,
            flags=re.S,
        )
        if not content_match:
            continue
        text = clean_text(content_match.group("content"))
        if not text or text == "Image":
            continue

        date_match = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", body)
        created_at = date_match.group(1) if date_match else ""

        rows.append(
            {
                "platform": "tieba",
                "country_group": target.get("country_group", "china") or "china",
                "language": target.get("language", "zh") or "zh",
                "post_id": tid,
                "post_context": target.get("post_context", ""),
                "comment_text": text,
                "created_at": created_at,
                "like_count": "0",
                "reply_count": "0",
                "self_reported_age_group": "unknown",
                "life_stage": "unknown",
                "author_id": stable_hash(author_key or post_id, prefix="author"),
            }
        )
    return rows


def collect_target(target: dict[str, str], delay: float) -> tuple[list[dict[str, str]], str]:
    tid = extract_tid(target["url"])
    max_comments = int(target.get("max_comments") or 100)
    rows: list[dict[str, str]] = []
    first_url = f"https://tieba.baidu.com/p/{tid}?see_lz=0&pn=1"
    first_html = fetch_text(first_url)
    total_pages = extract_total_pages(first_html)

    for page in range(1, total_pages + 1):
        if len(rows) >= max_comments:
            break
        if page == 1:
            page_html = first_html
        else:
            params = urlencode({"see_lz": 0, "pn": page})
            page_html = fetch_text(f"https://tieba.baidu.com/p/{tid}?{params}")
        rows.extend(parse_posts(page_html, target, tid))
        rows = rows[:max_comments]
        time.sleep(delay)

    return rows, f"ok: {len(rows)} comments, pages={total_pages}"


def dedupe_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    output = []
    for row in rows:
        key = (row.get("platform", ""), row.get("post_id", ""), row.get("comment_text", ""), row.get("created_at", ""))
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", type=Path, default=TARGETS_CSV)
    parser.add_argument("--output", type=Path, default=RAW_COMMENTS_CSV)
    parser.add_argument("--append", action="store_true")
    parser.add_argument("--delay", type=float, default=2.0)
    parser.add_argument("--limit-targets", type=int, default=0)
    args = parser.parse_args()

    targets = read_targets(args.targets)
    if args.limit_targets > 0:
        targets = targets[: args.limit_targets]

    all_rows = read_existing_raw(args.output) if args.append else []
    logs = []
    for target in targets:
        started_at = datetime.now(timezone.utc).isoformat()
        try:
            rows, status = collect_target(target, args.delay)
            all_rows.extend(rows)
        except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            status = f"failed: {type(exc).__name__}: {exc}"
        logs.append(
            {
                "collected_at": started_at,
                "platform": target.get("platform", ""),
                "url": target.get("url", ""),
                "status": status,
            }
        )
        print(f"{target.get('url')} -> {status}")
        time.sleep(args.delay)

    all_rows = dedupe_rows(all_rows)
    write_csv(args.output, all_rows, RAW_FIELDS)
    write_csv(RUN_LOG, logs, ["collected_at", "platform", "url", "status"])
    print(f"Wrote {len(all_rows)} raw comments: {args.output}")
    print(f"Wrote log: {RUN_LOG}")


if __name__ == "__main__":
    main()
