from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import os
import sys
from datetime import datetime, timezone
from calendar import timegm
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import requests

BASE_DIR = Path(__file__).resolve().parent
SOURCES_FILE = BASE_DIR / "sources.json"
DB_FILE = Path(
    os.environ.get(
        "NEWSFLASH_DB_PATH",
        str(BASE_DIR / "data" / "news.db")
    )
)
USER_AGENT = "DailyNewsCurator/0.1 (+https://github.com/your-username/news-curator)"


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def load_sources() -> list[dict]:
    with SOURCES_FILE.open("r", encoding="utf-8") as file:
        sources = json.load(file)
    if not isinstance(sources, list):
        raise ValueError("sources.json must contain a JSON list.")
    return sources


def canonicalise_url(url: str) -> str:
    """Remove fragments and common tracking parameters for URL deduplication."""
    parts = urlsplit(url.strip())
    tracking_prefixes = ("utm_",)
    tracking_names = {"fbclid", "gclid", "mc_cid", "mc_eid"}
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in tracking_names
        and not key.lower().startswith(tracking_prefixes)
    ]
    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/") or "/",
        urlencode(query, doseq=True),
        "",
    ))


def connect_db() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_FILE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialise_database(connection: sqlite3.Connection) -> None:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            feed_url TEXT NOT NULL,
            category TEXT
        );

        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY,
            canonical_url TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            summary TEXT,
            author TEXT,
            published_at TEXT,
            first_seen_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS article_sources (
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            PRIMARY KEY (article_id, source_id)
        );

        CREATE INDEX IF NOT EXISTS idx_articles_published
            ON articles(published_at);
    """)
    connection.commit()


def parse_published(entry: dict) -> str | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime.fromtimestamp(timegm(parsed), tz=timezone.utc).isoformat()
    return entry.get("published") or entry.get("updated")


def fetch_feed(source: dict) -> list[dict]:
    response = requests.get(
        source["feed_url"],
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"Feed could not be parsed: {parsed.bozo_exception}")

    articles = []
    for entry in parsed.entries:
        title = (entry.get("title") or "").strip()
        url = (entry.get("link") or "").strip()
        if not title or not url:
            continue

        # RSS descriptions can contain HTML; feedparser exposes a useful
        # plain-text summary in many feeds, but we keep it short for now.
        summary = entry.get("summary") or entry.get("description") or ""
        summary = re.sub(r"<[^>]+>", " ", summary)
        summary = re.sub(r"\s+", " ", summary).strip()

        articles.append({
            "title": title,
            "url": url,
            "canonical_url": canonicalise_url(url),
            "summary": summary[:5000],
            "author": entry.get("author"),
            "published_at": parse_published(entry),
        })
    return articles


def save_articles(connection: sqlite3.Connection, source: dict, articles: list[dict]) -> tuple[int, int]:
    now = datetime.now(timezone.utc).isoformat()
    connection.execute(
        """
        INSERT INTO sources (name, feed_url, category)
        VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            feed_url = excluded.feed_url,
            category = excluded.category
        """,
        (source["name"], source["feed_url"], source.get("category")),
    )
    source_id = connection.execute(
        "SELECT id FROM sources WHERE name = ?", (source["name"],)
    ).fetchone()["id"]

    inserted = 0
    linked = 0
    for article in articles:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO articles
                (canonical_url, title, url, summary, author, published_at, first_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                article["canonical_url"],
                article["title"],
                article["url"],
                article["summary"],
                article["author"],
                article["published_at"],
                now,
            ),
        )
        inserted += cursor.rowcount
        article_row = connection.execute(
            "SELECT id FROM articles WHERE canonical_url = ?",
            (article["canonical_url"],),
        ).fetchone()
        if article_row:
            link_cursor = connection.execute(
                """
                INSERT OR IGNORE INTO article_sources (article_id, source_id)
                VALUES (?, ?)
                """,
                (article_row["id"], source_id),
            )
            linked += link_cursor.rowcount

    connection.commit()
    return inserted, linked


def show_recent(connection: sqlite3.Connection, limit: int) -> None:
    rows = connection.execute(
        """
        SELECT a.title, a.url, a.published_at,
               GROUP_CONCAT(s.name, ', ') AS sources
        FROM articles a
        LEFT JOIN article_sources x ON x.article_id = a.id
        LEFT JOIN sources s ON s.id = x.source_id
        GROUP BY a.id
        ORDER BY COALESCE(a.published_at, a.first_seen_at) DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    print(f"\nLatest {len(rows)} articles in the database:\n")
    for index, row in enumerate(rows, start=1):
        print(f"{index:>2}. {row['title']}")
        print(f"    Source: {row['sources'] or 'Unknown'}")
        print(f"    Published: {row['published_at'] or 'Date unavailable'}")
        print(f"    {row['url']}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch articles from configured RSS feeds.")
    parser.add_argument("--limit", type=int, default=10, help="Number of recent articles to display.")
    parser.add_argument("--list-only", action="store_true", help="Only display articles already in the database.")
    args = parser.parse_args()

    configure_logging()
    connection = connect_db()
    initialise_database(connection)

    if args.list_only:
        show_recent(connection, args.limit)
        connection.close()
        return 0

    sources = load_sources()
    total_seen = 0
    total_inserted = 0
    failures = 0

    print(f"Fetching from {len(sources)} configured feeds...\n")
    for source in sources:
        try:
            articles = fetch_feed(source)
            inserted, linked = save_articles(connection, source, articles)
            total_seen += len(articles)
            total_inserted += inserted
            logging.info(
                "%s: fetched %d entries, added %d new articles",
                source["name"], len(articles), inserted
            )
        except (requests.RequestException, ValueError, KeyError) as error:
            failures += 1
            logging.error("%s: %s", source.get("name", "Unknown source"), error)

    total_articles = connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print("\nFetch complete.")
    print(f"Entries received: {total_seen}")
    print(f"New unique articles: {total_inserted}")
    print(f"Feed failures: {failures}")
    print(f"Total articles stored: {total_articles}")
    print(f"Database: {DB_FILE}")

    show_recent(connection, args.limit)
    connection.close()
    return 1 if failures == len(sources) and sources else 0


if __name__ == "__main__":
    sys.exit(main())
