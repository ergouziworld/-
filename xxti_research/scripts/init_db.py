from __future__ import annotations

import sqlite3

from common import DB_PATH, ensure_dirs


def main() -> None:
    ensure_dirs()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                comment_id TEXT PRIMARY KEY,
                platform TEXT,
                country_group TEXT,
                language TEXT,
                post_id TEXT,
                post_context TEXT,
                comment_text TEXT NOT NULL,
                created_at TEXT,
                like_count INTEGER DEFAULT 0,
                reply_count INTEGER DEFAULT 0,
                self_reported_age_group TEXT,
                life_stage TEXT,
                author_id_hash TEXT,
                collected_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS classifications (
                comment_id TEXT PRIMARY KEY,
                labels_json TEXT NOT NULL,
                confidence REAL,
                reason_short TEXT,
                model TEXT,
                classified_at TEXT,
                raw_response_json TEXT,
                FOREIGN KEY(comment_id) REFERENCES comments(comment_id)
            )
            """
        )
    print(f"Initialized database: {DB_PATH}")


if __name__ == "__main__":
    main()
