from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import json
import re
import shutil
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from common import RAW_COMMENTS_CSV, RAW_FIELDS, ROOT, stable_hash, write_csv


TARGETS_CSV = ROOT / "data" / "raw" / "targets.csv"
RUN_LOG = ROOT / "data" / "exports" / "public_collect_log.csv"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)


def request_json(url: str, timeout: int = 15) -> dict:
    request = Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": "https://www.bilibili.com/",
            "Accept": "application/json,text/plain,*/*",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        payload = response.read().decode("utf-8", errors="replace")
    return json.loads(payload)


def extract_video_id(url: str) -> tuple[str, str]:
    bvid = re.search(r"(BV[0-9A-Za-z]+)", url)
    if bvid:
        return "bvid", bvid.group(1)
    avid = re.search(r"(?:av|/video/av)(\d+)", url)
    if avid:
        return "aid", avid.group(1)
    raise ValueError(f"Cannot find BV/av id in URL: {url}")


def get_video_info(url: str) -> dict:
    id_type, video_id = extract_video_id(url)
    params = urlencode({id_type: video_id})
    data = request_json(f"https://api.bilibili.com/x/web-interface/view?{params}")
    if data.get("code") != 0:
        raise RuntimeError(f"Video info failed: {data.get('message')}")
    info = data["data"]
    return {
        "aid": str(info["aid"]),
        "bvid": info.get("bvid", video_id),
        "title": info.get("title", ""),
    }


def fetch_reply_page(aid: str, page: int, page_size: int) -> dict:
    params = urlencode(
        {
            "type": 1,
            "oid": aid,
            "sort": 2,
            "pn": page,
            "ps": page_size,
        }
    )
    return request_json(f"https://api.bilibili.com/x/v2/reply?{params}")


def fetch_sub_reply_page(aid: str, root: str, page: int, page_size: int) -> dict:
    params = urlencode(
        {
            "type": 1,
            "oid": aid,
            "root": root,
            "pn": page,
            "ps": page_size,
        }
    )
    return request_json(f"https://api.bilibili.com/x/v2/reply/reply?{params}")


def format_time(timestamp: int | str | None) -> str:
    if not timestamp:
        return ""
    try:
        return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def reply_to_row(reply: dict, target: dict[str, str], info: dict) -> dict[str, str] | None:
    member = reply.get("member") or {}
    content = (reply.get("content") or {}).get("message", "")
    if not content:
        return None
    return {
        "platform": "bilibili",
        "country_group": target.get("country_group", "china") or "china",
        "language": target.get("language", "zh") or "zh",
        "post_id": info["bvid"],
        "post_context": target.get("post_context") or info["title"],
        "comment_text": content.replace("\r", " ").replace("\n", " ").strip(),
        "created_at": format_time(reply.get("ctime")),
        "like_count": str(reply.get("like", 0) or 0),
        "reply_count": str(reply.get("rcount", 0) or 0),
        "self_reported_age_group": "unknown",
        "life_stage": "unknown",
        "author_id": stable_hash(str(member.get("mid", "")), prefix="author"),
    }


def collect_sub_replies(
    aid: str,
    root: str,
    target: dict[str, str],
    info: dict,
    remaining: int,
    page_size: int,
    delay: float,
    seen_rpids: set[str],
) -> tuple[list[dict[str, str]], str]:
    rows: list[dict[str, str]] = []
    status = "ok"
    page = 1
    while len(rows) < remaining:
        data = fetch_sub_reply_page(aid, root, page, page_size)
        if data.get("code") != 0:
            status = f"sub replies stopped: {data.get('code')} {data.get('message')}"
            break
        replies = (data.get("data") or {}).get("replies") or []
        if not replies:
            break
        for reply in replies:
            rpid = str(reply.get("rpid", ""))
            if not rpid or rpid in seen_rpids:
                continue
            seen_rpids.add(rpid)
            row = reply_to_row(reply, target, info)
            if row is not None:
                rows.append(row)
            if len(rows) >= remaining:
                break
        page += 1
        time.sleep(delay)
    return rows, status


def collect_for_target(
    target: dict[str, str],
    page_size: int,
    delay: float,
    include_sub_replies: bool,
) -> tuple[list[dict[str, str]], str]:
    platform = target.get("platform", "").strip().lower()
    if platform not in {"bilibili", "b站", "bili"}:
        return [], "skipped: only bilibili public collection is implemented"

    info = get_video_info(target["url"])
    max_comments = int(target.get("max_comments") or 100)
    rows: list[dict[str, str]] = []
    notes: list[str] = []
    page = 1
    seen_rpids: set[str] = set()

    while len(rows) < max_comments:
        data = fetch_reply_page(info["aid"], page, page_size)
        if data.get("code") != 0:
            return rows, f"stopped: {data.get('message')}"

        replies = (data.get("data") or {}).get("replies") or []
        if not replies:
            break

        for reply in replies:
            rpid = str(reply.get("rpid", ""))
            if not rpid or rpid in seen_rpids:
                continue
            seen_rpids.add(rpid)
            row = reply_to_row(reply, target, info)
            if row is not None:
                rows.append(row)

            if include_sub_replies and len(rows) < max_comments and int(reply.get("rcount", 0) or 0) > 0:
                sub_rows, sub_status = collect_sub_replies(
                    info["aid"],
                    rpid,
                    target,
                    info,
                    max_comments - len(rows),
                    page_size,
                    delay,
                    seen_rpids,
                )
                rows.extend(sub_rows)
                if sub_status != "ok":
                    notes.append(sub_status)

            if len(rows) >= max_comments:
                break

        page += 1
        time.sleep(delay)

    suffix = f"; {'; '.join(notes[:3])}" if notes else ""
    return rows, f"ok: {len(rows)} comments{suffix}"


def read_targets(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def dedupe_targets(targets: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    output = []
    for target in targets:
        url = (target.get("url") or "").strip().rstrip("/")
        if not url or url in seen:
            continue
        seen.add(url)
        output.append(target)
    return output


def read_existing_raw(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def dedupe_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    output = []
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", type=Path, default=TARGETS_CSV)
    parser.add_argument("--output", type=Path, default=RAW_COMMENTS_CSV)
    parser.add_argument("--append", action="store_true")
    parser.add_argument("--page-size", type=int, default=20)
    parser.add_argument("--delay", type=float, default=1.2)
    parser.add_argument("--limit-targets", type=int, default=0)
    parser.add_argument("--no-sub-replies", action="store_true")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Bounded parallel workers. Values above 3 are capped.",
    )
    args = parser.parse_args()

    if not args.targets.exists():
        raise SystemExit(f"Missing targets file: {args.targets}")

    targets = dedupe_targets(read_targets(args.targets))
    if args.limit_targets > 0:
        targets = targets[: args.limit_targets]

    if args.output.exists() and not args.append:
        backup = args.output.with_name(
            f"{args.output.stem}.backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}{args.output.suffix}"
        )
        shutil.copy2(args.output, backup)
        print(f"Backed up existing output to: {backup}")

    workers = max(1, min(args.workers, 3))

    def run_target(target: dict[str, str]) -> tuple[dict[str, str], list[dict[str, str]], str, str]:
        started_at = datetime.now(timezone.utc).isoformat()
        try:
            rows, status = collect_for_target(
                target,
                args.page_size,
                args.delay,
                include_sub_replies=not args.no_sub_replies,
            )
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
            rows = []
            status = f"failed: {type(exc).__name__}: {exc}"
        return target, rows, status, started_at

    all_rows = read_existing_raw(args.output) if args.append else []
    logs = []
    if workers == 1:
        results = []
        for target in targets:
            results.append(run_target(target))
            time.sleep(args.delay)
    else:
        print(f"Running with {workers} workers")
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(run_target, target) for target in targets]
            results = [future.result() for future in as_completed(futures)]

    for target, rows, status, started_at in results:
        all_rows.extend(rows)
        logs.append(
            {
                "collected_at": started_at,
                "platform": target.get("platform", ""),
                "url": target.get("url", ""),
                "status": status,
            }
        )
        print(f"{target.get('platform')} {target.get('url')} -> {status}")

    all_rows = dedupe_rows(all_rows)
    write_csv(args.output, all_rows, RAW_FIELDS)
    write_csv(RUN_LOG, logs, ["collected_at", "platform", "url", "status"])
    print(f"Wrote {len(all_rows)} raw comments: {args.output}")
    print(f"Wrote collection log: {RUN_LOG}")


if __name__ == "__main__":
    main()
