from __future__ import annotations

import csv
import hashlib
import os
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
SAMPLES_DIR = DATA_DIR / "samples"
EXPORTS_DIR = DATA_DIR / "exports"
DB_DIR = ROOT / "db"
DB_PATH = DB_DIR / "project.sqlite"
ENV_PATH = ROOT / ".env"

RAW_COMMENTS_CSV = RAW_DIR / "raw_comments.csv"
CLEANED_COMMENTS_CSV = PROCESSED_DIR / "cleaned_comments.csv"
FILTERED_RELEVANT_COMMENTS_CSV = PROCESSED_DIR / "cleaned_comments_relevant_api_filtered.csv"
CLASSIFIED_COMMENTS_CSV = PROCESSED_DIR / "classified_comments.csv"
API_OUTPUTS_JSONL = PROCESSED_DIR / "api_outputs.jsonl"
MANUAL_SAMPLE_CSV = SAMPLES_DIR / "sample_for_manual_label.csv"

RAW_FIELDS = [
    "platform",
    "country_group",
    "language",
    "post_id",
    "post_context",
    "comment_text",
    "created_at",
    "like_count",
    "reply_count",
    "self_reported_age_group",
    "life_stage",
    "author_id",
]

CLEANED_FIELDS = [
    "comment_id",
    "platform",
    "country_group",
    "language",
    "post_id",
    "post_context",
    "comment_text",
    "created_at",
    "like_count",
    "reply_count",
    "self_reported_age_group",
    "life_stage",
    "author_id_hash",
    "collected_at",
]

LABELS = [
    "self_display",
    "belonging",
    "interaction",
    "uniqueness",
    "self_acceptance",
    "self_mockery",
    "trend_following",
    "skepticism",
    "other",
]


def ensure_dirs() -> None:
    for path in [RAW_DIR, PROCESSED_DIR, SAMPLES_DIR, EXPORTS_DIR, DB_DIR]:
        path.mkdir(parents=True, exist_ok=True)


def load_env_file(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def normalize_text(value: str | None) -> str:
    if value is None:
        return ""
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value


def normalize_count(value: str | None) -> int:
    if value is None or str(value).strip() == "":
        return 0
    text = str(value).strip().lower().replace(",", "")
    multiplier = 1
    if text.endswith("k"):
        multiplier = 1000
        text = text[:-1]
    elif text.endswith("w") or text.endswith("万"):
        multiplier = 10000
        text = text[:-1]
    try:
        return int(float(text) * multiplier)
    except ValueError:
        return 0


def stable_hash(value: str | None, prefix: str = "hash") -> str:
    text = normalize_text(value)
    if not text:
        return ""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def build_comment_id(row: dict[str, str]) -> str:
    identity = "|".join(
        [
            normalize_text(row.get("platform")),
            normalize_text(row.get("post_id")),
            normalize_text(row.get("comment_text")),
            normalize_text(row.get("created_at")),
        ]
    )
    return stable_hash(identity, prefix="comment")
