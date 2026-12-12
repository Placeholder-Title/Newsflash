from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone, time as local_time
from pathlib import Path
from calendar import timegm
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import feedparser
import requests
from openai import OpenAI
from quiz_engine import generate_edition_quizzes
from retention import ensure_article_retention_schema

BASE_DIR = Path(__file__).resolve().parent
SOURCES_FILE = BASE_DIR / "sources.json"
DB_FILE = Path(os.environ.get("NEWSFLASH_DB_PATH", str(BASE_DIR / "data" / "news.db")))

USER_AGENT = "NEWSFLASH/1.0 (+https://github.com/Placeholder-Title/Newsflash)"
TIMEZONE = ZoneInfo("Asia/Kolkata")
EDITION_TIME = local_time(6, 0)
FETCH_INTERVAL_MINUTES = int(os.environ.get("RSS_INTERVAL_MINUTES", "30"))
MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
ARTICLES_PER_EDITION = 25
# Small batches keep structured responses comfortably below the output limit.
SCREENING_BATCH_SIZE = 20
MAX_SCREENING_PER_CYCLE = 1000
SCORING_BATCH_SIZE = 5
MAX_SCORING_PER_CYCLE = 150
MAX_DAILY_AI_INPUT_TOKENS = max(250_000, int(os.environ.get("MAX_DAILY_AI_INPUT_TOKENS", "3000000")))
MAX_DAILY_AI_OUTPUT_TOKENS = max(50_000, int(os.environ.get("MAX_DAILY_AI_OUTPUT_TOKENS", "500000")))
SELECTION_POOL_SIZE = 150
SCORING_RETRY_BASE_MINUTES = 10
SCORING_RETRY_MAX_MINUTES = 240
EDITION_RETRY_SECONDS = 900
# Keep this budget unavailable to routine screening/scoring so the final edition
# selection can still run. The publisher may use this reserve in addition to the
# normal daily scoring budget.
EDITION_INPUT_RESERVE = 200_000
# Protect enough output for the final editorial decision, including reasoning tokens.
EDITION_OUTPUT_RESERVE = 20_000

ARTICLE_SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "articles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "interest": {"type": "integer", "minimum": 1, "maximum": 10},
                    "novelty": {"type": "integer", "minimum": 1, "maximum": 10},
                    "significance": {"type": "integer", "minimum": 1, "maximum": 10},
                    "category": {"type": "string", "enum": [
                        "Nature", "Science", "Technology", "Foreign Affairs",
                        "India", "Business", "Health", "Art & Culture", "Oddities", "General"
                    ]},
                    "reason": {"type": "string"},
                    "summary": {"type": "string"},
                    "why_important": {"type": "string"},
                },
                "required": ["id", "interest", "novelty", "significance", "category", "reason", "summary", "why_important"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["articles"],
    "additionalProperties": False,
}

SCREENING_SCHEMA = {"type":"object","properties":{"articles":{"type":"array","items":{
"type":"object","properties":{"id":{"type":"integer"},"priority":{"type":"integer","minimum":1,"maximum":10}},
"required":["id","priority"],"additionalProperties":False}}},"required":["articles"],"additionalProperties":False}

EDITION_SCHEMA = {
    "type": "object",
    "properties": {
        "article_ids": {
            "type": "array",
            "items": {"type": "integer"},
            "minItems": ARTICLES_PER_EDITION,
            "maxItems": ARTICLES_PER_EDITION,
        },
        "lighthearted_article_ids": {
            "type": "array",
            "items": {"type": "integer"},
            "minItems": 2,
            "maxItems": 5,
        },
    },
    "required": ["article_ids", "lighthearted_article_ids"],
    "additionalProperties": False,
}


def configure_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None = None) -> str:
    return (value or now_utc()).astimezone(timezone.utc).isoformat()


def load_sources() -> list[dict]:
    with SOURCES_FILE.open("r", encoding="utf-8") as file:
        sources = json.load(file)
    if not isinstance(sources, list):
        raise ValueError("sources.json must contain a JSON list.")
    return sources


def canonicalise_url(url: str) -> str:
    parts = urlsplit(url.strip())
    tracking_names = {"fbclid", "gclid", "mc_cid", "mc_eid"}
    query = [
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in tracking_names and not key.lower().startswith("utm_")
    ]
    return urlunsplit((
        parts.scheme.lower(), parts.netloc.lower(),
        parts.path.rstrip("/") or "/", urlencode(query, doseq=True), "",
    ))


def connect_db() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def initialise_database(conn: sqlite3.Connection) -> None:
    # Preserve the existing NEWSFLASH tables and add only the AI/edition data.
    conn.executescript("""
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

        CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at);

        CREATE TABLE IF NOT EXISTS editions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            edition_date TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            model TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS edition_articles (
            edition_id INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            score REAL NOT NULL,
            reason TEXT,
            PRIMARY KEY (edition_id, article_id),
            UNIQUE (edition_id, position)
        );

        CREATE INDEX IF NOT EXISTS idx_edition_articles_article
            ON edition_articles(article_id);

        CREATE TABLE IF NOT EXISTS article_quizzes (
            article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
            quiz_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            quiz_version INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS ai_scoring_daily_usage (
            usage_date TEXT PRIMARY KEY,
            articles_attempted INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cached_input_tokens INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
    """)

    usage_columns = {row["name"] for row in conn.execute("PRAGMA table_info(ai_scoring_daily_usage)")}
    for name in ("reserved_input_tokens", "reserved_output_tokens"):
        if name not in usage_columns:
            conn.execute(f"ALTER TABLE ai_scoring_daily_usage ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(articles)")}
    additions = {
        "ai_interest": "REAL",
        "ai_novelty": "REAL",
        "ai_significance": "REAL",
        "ai_score": "REAL",
        "ai_category": "TEXT",
        "ai_reason": "TEXT",
        "ai_summary": "TEXT",
        "ai_why_important": "TEXT",
        "ai_scored_at": "TEXT",
        "ai_score_attempts": "INTEGER NOT NULL DEFAULT 0",
        "ai_score_retry_after": "TEXT",
        "ai_screen_score": "REAL",
        "ai_screened_at": "TEXT",
        "ai_screen_attempts": "INTEGER NOT NULL DEFAULT 0",
        "ai_screen_retry_after": "TEXT",
    }
    for name, sql_type in additions.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {name} {sql_type}")
    conn.commit()


def parse_published(entry: dict) -> str | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime.fromtimestamp(timegm(parsed), tz=timezone.utc).isoformat()
    return entry.get("published") or entry.get("updated")


def fetch_feed(source: dict) -> list[dict]:
    response = requests.get(
        source["feed_url"],
        headers={"User-Agent": USER_AGENT},
        timeout=25,
    )
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"Feed parse failed: {parsed.bozo_exception}")

    found = []
    for entry in parsed.entries:
        title = (entry.get("title") or "").strip()
        url = (entry.get("link") or "").strip()
        if not title or not url:
            continue
        # Some feeds expose a fuller article body in content:encoded / content,
        # separately from the short RSS summary. Prefer whichever field contains
        # the most usable text so quizzes have a better chance of using the story.
        raw_candidates = [
            entry.get("summary") or "",
            entry.get("description") or "",
        ]
        for content_item in (entry.get("content") or []):
            if isinstance(content_item, dict):
                raw_candidates.append(content_item.get("value") or "")

        text_candidates = []
        for candidate in raw_candidates:
            clean = re.sub(r"<[^>]+>", " ", candidate)
            clean = re.sub(r"\s+", " ", clean).strip()
            if clean:
                text_candidates.append(clean)
        summary = max(text_candidates, key=len, default="")
        found.append({
            "title": title,
            "url": url,
            "canonical_url": canonicalise_url(url),
            "summary": summary[:3500],
            "author": entry.get("author"),
            "published_at": parse_published(entry),
        })
    return found


def save_articles(conn: sqlite3.Connection, source: dict, articles: list[dict]) -> tuple[int, list[int]]:
    conn.execute("""
        INSERT INTO sources (name, feed_url, category)
        VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            feed_url = excluded.feed_url,
            category = excluded.category
    """, (source["name"], source["feed_url"], source.get("category")))
    source_id = conn.execute(
        "SELECT id FROM sources WHERE name = ?", (source["name"],)
    ).fetchone()["id"]

    inserted = 0
    new_ids = []
    for article in articles:
        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles
                (canonical_url, title, url, summary, author, published_at, first_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            article["canonical_url"], article["title"], article["url"],
            article["summary"], article["author"], article["published_at"], iso_utc(),
        ))
        if cursor.rowcount == 1:
            inserted += 1
            new_ids.append(cursor.lastrowid)
        elif article["summary"]:
            # Feeds can publish a short teaser first and a fuller content:encoded
            # body later. Upgrade the stored text, but never replace richer text
            # with a shorter refresh.
            conn.execute(
                """UPDATE articles SET summary = ?
                   WHERE canonical_url = ?
                     AND length(COALESCE(summary, '')) < length(?)""",
                (article["summary"], article["canonical_url"], article["summary"]),
            )

        row = conn.execute(
            "SELECT id FROM articles WHERE canonical_url = ?",
            (article["canonical_url"],),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT OR IGNORE INTO article_sources (article_id, source_id) VALUES (?, ?)",
                (row["id"], source_id),
            )
    conn.commit()
    return inserted, new_ids


def fetch_once(conn: sqlite3.Connection, sources: list[dict]) -> list[int]:
    total_seen = 0
    total_inserted = 0
    failures = 0
    new_ids: list[int] = []

    logging.info("Fetching %d RSS feeds", len(sources))
    for source in sources:
        try:
            entries = fetch_feed(source)
            inserted, ids = save_articles(conn, source, entries)
            total_seen += len(entries)
            total_inserted += inserted
            new_ids.extend(ids)
            logging.info("%s: %d entries, %d new", source["name"], len(entries), inserted)
        except Exception:
            failures += 1
            logging.exception("Feed failed: %s", source.get("name", "unknown"))

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logging.info(
        "RSS cycle complete | seen=%d new=%d failures=%d database_total=%d",
        total_seen, total_inserted, failures, total,
    )
    return new_ids


def get_openai_client() -> OpenAI:
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set.")
    return OpenAI()


def extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def call_json(
    client: OpenAI,
    prompt: str,
    schema: dict,
    schema_name: str,
    max_output_tokens: int = 3000,
    usage_callback=None,
    model: str | None = None,
) -> dict:
    """Request schema-constrained JSON and reject incomplete responses."""
    response = client.responses.create(
        model=model or MODEL,
        input=prompt,
        text={"format": {
            "type": "json_schema",
            "name": schema_name,
            "schema": schema,
            "strict": True,
        }},
        max_output_tokens=max_output_tokens,
    )
    if usage_callback is not None:
        try:
            usage_callback(getattr(response, "usage", None))
        except Exception:
            # Usage logging must never turn a successful API response into a retry.
            logging.exception("Could not persist OpenAI token usage")
    if response.status != "completed":
        details = getattr(response, "incomplete_details", None)
        raise RuntimeError(
            f"OpenAI response was not completed (status={response.status}, details={details})."
        )
    output_text = response.output_text
    if not output_text:
        raise RuntimeError("OpenAI returned an empty structured response.")
    return extract_json(output_text)


def daily_scoring_usage(conn: sqlite3.Connection, day: str) -> dict:
    row=conn.execute("""SELECT input_tokens,output_tokens,cached_input_tokens,
        COALESCE(reserved_input_tokens,0) AS reserved_input_tokens,
        COALESCE(reserved_output_tokens,0) AS reserved_output_tokens
        FROM ai_scoring_daily_usage WHERE usage_date=?""",(day,)).fetchone()
    return dict(row) if row else {"input_tokens":0,"output_tokens":0,"cached_input_tokens":0,
        "reserved_input_tokens":0,"reserved_output_tokens":0}


def reserve_token_budget(
    conn: sqlite3.Connection, day: str, ri: int, ro: int, *, for_edition: bool = False
) -> bool:
    # Routine AI work must leave a protected reserve for final edition selection.
    input_limit = MAX_DAILY_AI_INPUT_TOKENS + (EDITION_INPUT_RESERVE if for_edition else -EDITION_INPUT_RESERVE)
    output_limit = MAX_DAILY_AI_OUTPUT_TOKENS + (EDITION_OUTPUT_RESERVE if for_edition else -EDITION_OUTPUT_RESERVE)
    try:
        conn.execute("BEGIN IMMEDIATE")
        u = daily_scoring_usage(conn, day)
        ok = (
            u["input_tokens"] + u["reserved_input_tokens"] + ri <= input_limit
            and u["output_tokens"] + u["reserved_output_tokens"] + ro <= output_limit
        )
        if ok:
            conn.execute("""INSERT INTO ai_scoring_daily_usage
                (usage_date,reserved_input_tokens,reserved_output_tokens,updated_at) VALUES (?,?,?,?)
                ON CONFLICT(usage_date) DO UPDATE SET
                reserved_input_tokens=reserved_input_tokens+excluded.reserved_input_tokens,
                reserved_output_tokens=reserved_output_tokens+excluded.reserved_output_tokens,
                updated_at=excluded.updated_at""", (day, ri, ro, iso_utc()))
        conn.commit()
        return ok
    except Exception:
        conn.rollback()
        raise


def release_token_reservation(conn: sqlite3.Connection, day: str, ri: int, ro: int) -> None:
    # Release unused reservations after transport/API/validation failures. If usage
    # was already recorded, MAX(0, ...) makes this safe and idempotent.
    with conn:
        conn.execute("""UPDATE ai_scoring_daily_usage
            SET reserved_input_tokens=MAX(0,reserved_input_tokens-?),
                reserved_output_tokens=MAX(0,reserved_output_tokens-?), updated_at=?
            WHERE usage_date=?""", (ri, ro, iso_utc(), day))


def record_scoring_usage(conn: sqlite3.Connection, day: str, usage, ri: int = 0, ro: int = 0) -> None:
    if usage is None: return
    it=int(getattr(usage,"input_tokens",0) or 0); ot=int(getattr(usage,"output_tokens",0) or 0)
    details=getattr(usage,"input_tokens_details",None); cached=int(getattr(details,"cached_tokens",0) or 0)
    with conn:
        conn.execute("""UPDATE ai_scoring_daily_usage SET input_tokens=input_tokens+?,
            output_tokens=output_tokens+?,cached_input_tokens=cached_input_tokens+?,
            reserved_input_tokens=MAX(0,reserved_input_tokens-?),
            reserved_output_tokens=MAX(0,reserved_output_tokens-?),updated_at=? WHERE usage_date=?""",
            (it,ot,cached,ri,ro,iso_utc(),day))


def screen_unscored_articles(conn: sqlite3.Connection, force: bool = False, limit: int = MAX_SCREENING_PER_CYCLE) -> int:
    day=datetime.now(TIMEZONE).date().isoformat()
    if edition_exists(conn,day) and not force: return 0
    rows=conn.execute("""SELECT a.id,a.title,a.summary,a.published_at,
        GROUP_CONCAT(DISTINCT s.name) AS source_names,GROUP_CONCAT(DISTINCT s.category) AS source_categories
        FROM articles a LEFT JOIN article_sources x ON x.article_id=a.id
        LEFT JOIN sources s ON s.id=x.source_id
        WHERE a.ai_screened_at IS NULL AND a.first_seen_at>=?
        AND (a.ai_screen_retry_after IS NULL OR a.ai_screen_retry_after<=?)
        GROUP BY a.id ORDER BY a.first_seen_at DESC LIMIT ?""",
        (iso_utc(now_utc()-timedelta(hours=36)),iso_utc(),max(0,limit))).fetchall()
    if not rows: return 0
    client=get_openai_client(); count=0
    for pos in range(0,len(rows),SCREENING_BATCH_SIZE):
        batch=rows[pos:pos+SCREENING_BATCH_SIZE]
        payload=[{"id":r["id"],"headline":r["title"],"snippet":(r["summary"] or "")[:420],
            "source":r["source_names"] or "Unknown","category":r["source_categories"] or "general"} for r in batch]
        prompt=f"""You are NEWSFLASH's first-pass editorial screener. Rank stories for a high-quality daily edition.
Prioritise public significance, discovery, novelty, strong reporting, science, technology, environment,
international affairs, India, culture and overlooked stories. Reject clickbait, outrage, sensationalism,
celebrity gossip and repetition. Do not favour a publisher merely because it appears often. Use only supplied text.
Give every ID one priority integer from 1 (low value) to 10 (exceptional). Return exactly one result per ID.
Stories: {json.dumps(payload,ensure_ascii=False)}"""
        ri=max(3000,(len(prompt)+1)//2); ro=1500
        if not reserve_token_budget(conn,day,ri,ro):
            logging.warning("Daily AI token budget reached during screening."); break
        try:
            result=call_json(client,prompt,SCREENING_SCHEMA,"newsflash_article_screen",max_output_tokens=1500,
                usage_callback=lambda usage,ri=ri,ro=ro:record_scoring_usage(conn,day,usage,ri,ro))
            found={int(x["id"]):int(x["priority"]) for x in result.get("articles",[])}
            if set(found)!={r["id"] for r in batch} or any(v<1 or v>10 for v in found.values()):
                raise ValueError("Screening response did not match IDs or priority range.")
            with conn:
                for r in batch:
                    conn.execute("""UPDATE articles SET ai_screen_score=?,ai_screened_at=?,ai_screen_retry_after=NULL
                        WHERE id=? AND ai_screened_at IS NULL""",(found[r["id"]],iso_utc(),r["id"]))
                    count+=1
            logging.info("Screened %d articles",len(batch))
        except Exception:
            logging.exception("Screening batch failed; releasing unused token reservation")
            release_token_reservation(conn, day, ri, ro)
            with conn:
                for r in batch:
                    old=conn.execute("SELECT ai_screen_attempts FROM articles WHERE id=?",(r["id"],)).fetchone()
                    tries=(old["ai_screen_attempts"] or 0)+1
                    conn.execute("UPDATE articles SET ai_screen_attempts=?,ai_screen_retry_after=? WHERE id=?",
                        (tries,iso_utc(now_utc()+timedelta(minutes=min(240,10*2**min(tries-1,5)))),r["id"]))
    logging.info("Broad screening completed: %d of %d",count,len(rows)); return count


def score_unscored_articles(conn: sqlite3.Connection, limit: int = MAX_SCORING_PER_CYCLE,
                            force: bool = False, screen_limit: int = MAX_SCREENING_PER_CYCLE) -> int:
    day=datetime.now(TIMEZONE).date().isoformat()
    if edition_exists(conn,day) and not force: return 0
    screened=screen_unscored_articles(conn,force=force,limit=screen_limit)
    logging.info("Broad screening added %d articles",screened)
    rows=conn.execute("""SELECT a.id,a.title,a.summary,a.published_at,a.ai_screen_score,
        GROUP_CONCAT(DISTINCT s.name) AS source_names,GROUP_CONCAT(DISTINCT s.category) AS source_categories
        FROM articles a LEFT JOIN article_sources x ON x.article_id=a.id LEFT JOIN sources s ON s.id=x.source_id
        WHERE a.ai_scored_at IS NULL AND a.ai_screened_at IS NOT NULL
        AND (a.ai_score_retry_after IS NULL OR a.ai_score_retry_after<=?)
        GROUP BY a.id ORDER BY a.ai_screen_score DESC,a.first_seen_at DESC LIMIT ?""",
        (iso_utc(),max(0,limit))).fetchall()
    if not rows: logging.info("No screened finalists await detailed scoring."); return 0
    client=get_openai_client(); scored=0
    for pos in range(0,len(rows),SCORING_BATCH_SIZE):
        batch=rows[pos:pos+SCORING_BATCH_SIZE]
        payload=[{"id":r["id"],"title":r["title"],"summary":(r["summary"] or "")[:1800],
            "published_at":r["published_at"],"sources":r["source_names"] or "Unknown",
            "categories":r["source_categories"] or "general","screen_priority":r["ai_screen_score"]} for r in batch]
        prompt=f"""You are NEWSFLASH's detailed editorial evaluator. Use only each headline, RSS summary and source metadata.
Value genuine interest, consequence, novelty, underreporting and usefulness. Reject sensationalism, outrage,
celebrity gossip and clickbait. Do not penalise Indian or less famous outlets.
Assign one category: Nature, Science, Technology, Foreign Affairs, India, Business, Health, Art & Culture, Oddities, General.
Score interest, novelty and significance as integers 1-10. Include exactly one result per ID.
Write an editorial reason (max 18 words), neutral factual summary (two short sentences, max 45 words),
and exactly two concise why-important lines separated by newline. Never guess missing facts.
Articles: {json.dumps(payload,ensure_ascii=False)}"""
        ri=max(4000,(len(prompt)+1)//2); ro=5000
        if not reserve_token_budget(conn,day,ri,ro):
            logging.warning("Daily token budget reached during deep scoring; candidates queued."); break
        try:
            result=call_json(client,prompt,ARTICLE_SCORE_SCHEMA,"newsflash_article_scores",max_output_tokens=5000,
                usage_callback=lambda usage,ri=ri,ro=ro:record_scoring_usage(conn,day,usage,ri,ro))
            items=result.get("articles")
            if not isinstance(items,list) or len(items)!=len(batch): raise ValueError("Wrong detailed result count.")
            byid={int(x["id"]):x for x in items}
            if set(byid)!={r["id"] for r in batch}: raise ValueError("Unexpected detailed IDs.")
            for r in batch:
                vals=[int(byid[r["id"]][k]) for k in ("interest","novelty","significance")]
                if any(v<1 or v>10 for v in vals): raise ValueError("Score out of range.")
            with conn:
                for r in batch:
                    x=byid[r["id"]]; interest,novelty,significance=[int(x[k]) for k in ("interest","novelty","significance")]
                    score=round(interest*.5+novelty*.3+significance*.2,2)
                    conn.execute("""UPDATE articles SET ai_interest=?,ai_novelty=?,ai_significance=?,ai_score=?,
                        ai_category=?,ai_reason=?,ai_summary=?,ai_why_important=?,ai_scored_at=?,ai_score_retry_after=NULL
                        WHERE id=? AND ai_scored_at IS NULL""",
                        (interest,novelty,significance,score,str(x.get("category") or "General")[:40],
                         str(x.get("reason") or "")[:300],str(x.get("summary") or "")[:500],
                         str(x.get("why_important") or "")[:500],iso_utc(),r["id"]))
                    scored+=1
            logging.info("Deep-scored %d articles",len(batch))
        except Exception:
            logging.exception("Deep-scoring batch failed; releasing unused token reservation")
            release_token_reservation(conn, day, ri, ro)
            with conn:
                for r in batch:
                    old=conn.execute("SELECT ai_score_attempts FROM articles WHERE id=?",(r["id"],)).fetchone()
                    tries=(old["ai_score_attempts"] or 0)+1
                    delay=min(SCORING_RETRY_MAX_MINUTES,SCORING_RETRY_BASE_MINUTES*2**min(tries-1,5))
                    conn.execute("UPDATE articles SET ai_score_attempts=?,ai_score_retry_after=? WHERE id=?",
                        (tries,iso_utc(now_utc()+timedelta(minutes=delay)),r["id"]))
    u=daily_scoring_usage(conn,day)
    logging.info("AI tokens used/reserved: input %d/%d; output %d/%d; deep-scored %d",
        u["input_tokens"]+u["reserved_input_tokens"],MAX_DAILY_AI_INPUT_TOKENS,
        u["output_tokens"]+u["reserved_output_tokens"],MAX_DAILY_AI_OUTPUT_TOKENS,scored)
    return scored


def get_candidates(conn: sqlite3.Connection, edition_date: str) -> list[sqlite3.Row]:
    cutoff = iso_utc(now_utc() - timedelta(hours=36))
    return conn.execute("""
        SELECT a.id, a.title, a.summary, a.url,
               COALESCE(a.ai_score, a.ai_screen_score, 5.0) AS ai_score,
               a.ai_interest, a.ai_novelty, a.ai_significance,
               a.ai_category, a.ai_reason, a.ai_scored_at, a.ai_screen_score,
               GROUP_CONCAT(DISTINCT s.name) AS source_names,
               GROUP_CONCAT(DISTINCT s.category) AS source_categories
        FROM articles a
        LEFT JOIN article_sources x ON x.article_id = a.id
        LEFT JOIN sources s ON s.id = x.source_id
        WHERE a.first_seen_at >= ?
          AND NOT EXISTS (
              SELECT 1
              FROM edition_articles ea
              JOIN editions e ON e.id = ea.edition_id
              WHERE ea.article_id = a.id
                AND e.edition_date >= date(?, '-7 days')
          )
        GROUP BY a.id
        ORDER BY (a.ai_scored_at IS NOT NULL) DESC,
                 COALESCE(a.ai_score, a.ai_screen_score, 5.0) DESC,
                 a.first_seen_at DESC
        LIMIT ?
    """, (cutoff, edition_date, SELECTION_POOL_SIZE)).fetchall()


def fallback_choose_edition_articles(candidates: list[sqlite3.Row], target_count: int = ARTICLES_PER_EDITION) -> list[dict]:
    """Build a safe 25-story edition without relying on a live AI response.

    Prefer high-scoring, recently evaluated stories while rewarding category and
    publisher diversity. A light headline-overlap check avoids obvious duplicates.
    """
    if len(candidates) < target_count:
        raise RuntimeError(
            f"Only {len(candidates)} eligible stories available; need {target_count}."
        )

    def words(value: str) -> set[str]:
        return {
            token for token in re.findall(r"[a-z0-9]{3,}", (value or "").lower())
            if token not in {"with", "from", "that", "this", "after", "over", "into", "about"}
        }

    remaining = list(candidates)
    chosen: list[dict] = []
    category_counts: dict[str, int] = {}
    source_counts: dict[str, int] = {}
    chosen_titles: list[set[str]] = []

    while remaining and len(chosen) < target_count:
        best = None
        best_value = float("-inf")
        for row in remaining:
            category = (row["ai_category"] or row["source_categories"] or "General").split(",")[0].strip()
            category_key = category.casefold() or "general"
            sources = [part.strip() for part in (row["source_names"] or "Unknown").split(",") if part.strip()]
            primary_source = sources[0] if sources else "Unknown"
            title_words = words(row["title"])
            if title_words and any(
                len(title_words & old) / max(1, len(title_words | old)) >= 0.78
                for old in chosen_titles
            ):
                continue

            score = float(row["ai_score"] or row["ai_screen_score"] or 5.0)
            value = score + max(0, 3 - category_counts.get(category_key, 0)) * 1.15
            value -= source_counts.get(primary_source, 0) * 0.9
            if row["ai_scored_at"]:
                value += 0.35
            if value > best_value:
                best, best_value = (row, category_key, primary_source, title_words), value

        if best is None:
            break
        row, category_key, primary_source, title_words = best
        chosen.append({
            "id": row["id"],
            "score": float(row["ai_score"] or row["ai_screen_score"] or 5.0),
            "reason": row["ai_reason"] or "Selected for relevance, recency and edition balance.",
        })
        category_counts[category_key] = category_counts.get(category_key, 0) + 1
        source_counts[primary_source] = source_counts.get(primary_source, 0) + 1
        chosen_titles.append(title_words)
        remaining = [item for item in remaining if item["id"] != row["id"]]

    if len(chosen) != target_count:
        used = {item["id"] for item in chosen}
        for row in candidates:
            if row["id"] in used:
                continue
            chosen.append({
                "id": row["id"],
                "score": float(row["ai_score"] or row["ai_screen_score"] or 5.0),
                "reason": row["ai_reason"] or "Selected for relevance and recency.",
            })
            used.add(row["id"])
            if len(chosen) == target_count:
                break

    if len(chosen) != target_count:
        raise RuntimeError(f"Fallback could select only {len(chosen)} of {target_count} stories.")
    logging.warning("Published edition using deterministic editorial fallback.")
    return chosen


def choose_edition_articles(conn: sqlite3.Connection, edition_date: str) -> list[dict]:
    candidates = get_candidates(conn, edition_date)
    # Give the editor yesterday's published headlines as explicit context. Keep
    # these separate from candidates: a genuinely new development may still win.
    previous_day = conn.execute("""
        SELECT a.title, COALESCE(a.ai_summary, a.summary, '') AS summary
        FROM editions e
        JOIN edition_articles ea ON ea.edition_id = e.id
        JOIN articles a ON a.id = ea.article_id
        WHERE e.edition_date = date(?, '-1 day')
        ORDER BY ea.position
    """, (edition_date,)).fetchall()
    previous_day_context = [
        {"title": row["title"], "summary": (row["summary"] or "")[:350]}
        for row in previous_day
    ]
    if len(candidates) < ARTICLES_PER_EDITION:
        raise RuntimeError(
            f"Only {len(candidates)} scored candidates available; need {ARTICLES_PER_EDITION}."
        )

    payload = [{
        "id": row["id"],
        "title": row["title"],
        "summary": (row["summary"] or "")[:900],
        "sources": row["source_names"] or "Unknown",
        "category": row["ai_category"] or row["source_categories"] or "general",
        "score": row["ai_score"],
        "editorial_evaluation": "AI scored" if row["ai_scored_at"] else "RSS candidate; not yet deeply scored",
        "reason": row["ai_reason"] or "",
    } for row in candidates]

    prompt = f"""
You are the editor assembling NEWSFLASH's daily edition for {edition_date}.
Choose exactly {ARTICLES_PER_EDITION} article IDs from the candidate list.

Yesterday's published edition (for repetition checking; NOT eligible for selection):
{json.dumps(previous_day_context, ensure_ascii=False)}

Cross-check every candidate against yesterday's stories by underlying event, people,
place, announcement and development, not merely headline wording. Avoid repeating
the same story even if a different publisher rewrites the headline. A candidate is
acceptable when it reports a material new development, a distinct consequence,
a new investigation, or substantially new information; explain this distinction
internally and do not reject it just because the topic is recurring.

Editorial goals:
- Maximise genuine reader interest, discovery, novelty and public significance.
- Prefer a varied edition: world affairs, India, science, technology, environment,
  culture and other meaningful topics where available.
- Include a balance of serious consequential reporting and surprising/overlooked stories.
- At least TWO of the 25 selected stories MUST be genuinely fun and lighthearted: uplifting, amusing, whimsical, quirky, delightful human-interest, animal stories, playful science, or charming cultural discoveries. These should feel like a refreshing break from heavy news, not merely stories with an unusual headline.
- Do not count celebrity gossip, clickbait, tragedy, outrage, or sensationalism as lighthearted. Do not force a story to qualify if its supplied facts do not support that classification.
- Return 2–5 IDs from the selected edition in lighthearted_article_ids to explicitly identify the fun stories. Every ID in that list must also appear in article_ids.
- Avoid selecting multiple articles about the same event, announcement or underlying story.
- Avoid near-duplicate headlines even when they come from different publishers.
- Do not select an article solely because its numeric score is high.
- Do not overfill the edition with one category or one publisher.
- Do not invent stories or IDs.

Return ONLY JSON with exactly these two fields:
{{"article_ids": [exactly 25 distinct IDs], "lighthearted_article_ids": [2 to 5 IDs from article_ids]}}
Return exactly {ARTICLES_PER_EDITION} distinct article_ids, all from the supplied candidates. At least two selected stories must genuinely satisfy the lighthearted criteria above.
Candidates:
{json.dumps(payload, ensure_ascii=False)}
"""
    day = edition_date
    reserve_input = max(50_000, (len(prompt) + 1) // 2)
    reserve_output = 16_000
    if not reserve_token_budget(conn, day, reserve_input, reserve_output, for_edition=True):
        usage = daily_scoring_usage(conn, day)
        logging.warning(
            "AI edition-selection reserve unavailable (input=%d, output=%d); using fallback.",
            usage["input_tokens"] + usage["reserved_input_tokens"],
            usage["output_tokens"] + usage["reserved_output_tokens"],
        )
        return fallback_choose_edition_articles(candidates)

    try:
        client = get_openai_client()
        result = call_json(
            client, prompt,
            schema=EDITION_SCHEMA,
            schema_name="newsflash_daily_edition",
            max_output_tokens=16_000,
            usage_callback=lambda usage: record_scoring_usage(
                conn, day, usage, reserve_input, reserve_output
            ),
        )
    except Exception:
        release_token_reservation(conn, day, reserve_input, reserve_output)
        logging.exception("AI edition selection failed; using deterministic fallback.")
        return fallback_choose_edition_articles(candidates)
    ids = result.get("article_ids", [])
    lighthearted_ids = result.get("lighthearted_article_ids", [])
    valid_ids = {row["id"] for row in candidates}
    chosen = []
    for value in ids:
        try:
            article_id = int(value)
        except (TypeError, ValueError):
            continue
        if article_id in valid_ids and article_id not in chosen:
            chosen.append(article_id)
    valid_lighthearted_ids = []
    for value in lighthearted_ids:
        try:
            article_id = int(value)
        except (TypeError, ValueError):
            continue
        if article_id in chosen and article_id not in valid_lighthearted_ids:
            valid_lighthearted_ids.append(article_id)
    if len(valid_lighthearted_ids) < 2:
        logging.warning("AI selected fewer than two valid lighthearted stories; using deterministic fallback.")
        return fallback_choose_edition_articles(candidates)

    if len(chosen) != ARTICLES_PER_EDITION:
        logging.warning(
            "AI returned %d valid unique stories; expected %d. Using deterministic fallback.",
            len(chosen), ARTICLES_PER_EDITION,
        )
        return fallback_choose_edition_articles(candidates)

    by_id = {row["id"]: row for row in candidates}
    return [{
        "id": article_id,
        "score": float(by_id[article_id]["ai_score"]),
        "reason": by_id[article_id]["ai_reason"] or "",
    } for article_id in chosen]


def purge_articles_older_than_fourteen_days(conn: sqlite3.Connection, reference_date: str) -> int:
    """Retain today's edition and the previous 14 days; purge anything older."""
    cutoff = (datetime.fromisoformat(reference_date).date() - timedelta(days=14)).isoformat()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        with conn:
            # Remove article-dependent editorial/cache rows explicitly. Reader
            # activity tables intentionally retain their historical article IDs.
            old_ids = [row[0] for row in conn.execute(
                """SELECT id FROM articles
                   WHERE (CASE
                       WHEN date(published_at) IS NOT NULL THEN date(published_at)
                       ELSE date(first_seen_at)
                   END) < ?""",
                (cutoff,),
            ).fetchall()]
            if old_ids:
                conn.executemany("DELETE FROM article_quizzes WHERE article_id = ?", [(i,) for i in old_ids])
                conn.executemany("DELETE FROM article_sources WHERE article_id = ?", [(i,) for i in old_ids])
                conn.executemany("DELETE FROM edition_articles WHERE article_id = ?", [(i,) for i in old_ids])
                conn.executemany("DELETE FROM articles WHERE id = ?", [(i,) for i in old_ids])
            conn.execute("DELETE FROM editions WHERE edition_date < ?", (cutoff,))
        logging.info("Retention cleanup removed %d articles older than %s", len(old_ids), cutoff)
        return len(old_ids)
    finally:
        conn.execute("PRAGMA foreign_keys = ON")



def top_up_daily_edition(conn: sqlite3.Connection, edition_date: str) -> int:
    """Fill a published edition back to exactly 25 stories from fresh RSS candidates."""
    edition = conn.execute(
        "SELECT id FROM editions WHERE edition_date = ?", (edition_date,)
    ).fetchone()
    if not edition:
        return 0
    edition_id = edition["id"]
    current = conn.execute(
        "SELECT COUNT(*) FROM edition_articles WHERE edition_id = ?", (edition_id,)
    ).fetchone()[0]
    missing = ARTICLES_PER_EDITION - current
    if missing <= 0:
        return 0

    # RSS ingestion happens before this function. Score the backlog even though
    # today's edition already exists, then select only stories not used recently.
    score_unscored_articles(conn, limit=30, force=True, screen_limit=30)
    candidates = get_candidates(conn, edition_date)
    if len(candidates) < missing:
        logging.warning(
            "Edition %s is short by %d stories; only %d fresh candidates are available.",
            edition_date, missing, len(candidates),
        )
        return 0

    additions = fallback_choose_edition_articles(candidates, target_count=missing)
    next_position = conn.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM edition_articles WHERE edition_id = ?",
        (edition_id,),
    ).fetchone()[0]
    with conn:
        for offset, item in enumerate(additions):
            conn.execute(
                """INSERT OR IGNORE INTO edition_articles
                   (edition_id, article_id, position, score, reason)
                   VALUES (?, ?, ?, ?, ?)""",
                (edition_id, item["id"], next_position + offset, item["score"], item["reason"]),
            )
    final_count = conn.execute(
        "SELECT COUNT(*) FROM edition_articles WHERE edition_id = ?", (edition_id,)
    ).fetchone()[0]
    logging.info(
        "Topped up NEWSFLASH edition %s: added %d stories; now %d/%d.",
        edition_date, final_count - current, final_count, ARTICLES_PER_EDITION,
    )
    return final_count - current


def publish_daily_edition(conn: sqlite3.Connection, now_local: datetime | None = None, replace_existing: bool = False) -> bool:
    now_local = now_local or datetime.now(TIMEZONE)
    edition_date = now_local.date().isoformat()

    existing = conn.execute(
        "SELECT id FROM editions WHERE edition_date = ?", (edition_date,)
    ).fetchone()
    if existing and not replace_existing:
        logging.info("Edition %s already exists; skipping", edition_date)
        return True

    selected = choose_edition_articles(conn, edition_date)

    # Insert the edition and all 25 articles atomically. A failure leaves no partial edition.
    try:
        conn.execute("BEGIN IMMEDIATE")
        if existing:
            conn.execute("DELETE FROM edition_articles WHERE edition_id = ?", (existing["id"],))
            conn.execute("DELETE FROM editions WHERE id = ?", (existing["id"],))
        cursor = conn.execute(
            "INSERT INTO editions (edition_date, created_at, model) VALUES (?, ?, ?)",
            (edition_date, iso_utc(), MODEL),
        )
        edition_id = cursor.lastrowid
        for position, item in enumerate(selected, start=1):
            conn.execute("""
                INSERT INTO edition_articles (edition_id, article_id, position, score, reason)
                VALUES (?, ?, ?, ?, ?)
            """, (edition_id, item["id"], position, item["score"], item["reason"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    logging.info("Published NEWSFLASH edition %s with exactly %d articles",
                 edition_date, len(selected))

    # Keep a rolling two-day article-content window. retention.py removes the
    # article FK from reader activity tables so lifetime reads/XP survive.
    purge_articles_older_than_fourteen_days(conn, edition_date)

    # Quiz creation runs in the background worker, after the edition is committed.
    # It is sequential and isolated from Gunicorn; failures remain available for
    # the existing on-demand quiz endpoint to retry later.
    try:
        generate_edition_quizzes(conn, edition_date)
    except Exception:
        logging.exception("Edition %s published, but quiz pre-generation failed", edition_date)
    return True


def edition_exists(conn: sqlite3.Connection, date_string: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM editions WHERE edition_date = ?", (date_string,)
    ).fetchone() is not None


def show_edition(conn: sqlite3.Connection, date_string: str | None = None) -> None:
    if date_string is None:
        row = conn.execute("SELECT edition_date FROM editions ORDER BY edition_date DESC LIMIT 1").fetchone()
        if not row:
            print("No editions have been published yet.")
            return
        date_string = row["edition_date"]

    rows = conn.execute("""
        SELECT ea.position, a.title, a.url, ea.score, ea.reason
        FROM editions e
        JOIN edition_articles ea ON ea.edition_id = e.id
        JOIN articles a ON a.id = ea.article_id
        WHERE e.edition_date = ?
        ORDER BY ea.position
    """, (date_string,)).fetchall()

    print(f"\nNEWSFLASH edition: {date_string} ({len(rows)} articles)\n")
    for row in rows:
        print(f"{row['position']:02}. [{row['score']:.2f}] {row['title']}")
        print(f"    {row['url']}\n")


def run_cycle(conn: sqlite3.Connection) -> None:
    sources = load_sources()
    # RSS ingestion continues every cycle, even after the edition is complete.
    fetch_once(conn, sources)

    edition_date = datetime.now(TIMEZONE).date().isoformat()
    if edition_exists(conn, edition_date):
        added = top_up_daily_edition(conn, edition_date)
        if added:
            logging.info("Today's edition repaired with %d additional stories.", added)
        else:
            logging.info("Today's edition already has 25 stories or is waiting for more fresh candidates.")
        return

    scored = score_unscored_articles(conn)
    logging.info("AI scoring cycle finished; newly scored: %d", scored)


def run_worker(conn: sqlite3.Connection, interval_minutes: int) -> None:
    logging.info(
        "NEWSFLASH worker started | model=%s | RSS interval=%dm | edition=%s IST",
        MODEL, interval_minutes, EDITION_TIME.strftime("%H:%M"),
    )
    next_fetch = 0.0
    last_edition_attempt = 0.0

    while True:
        monotonic_now = time.monotonic()
        if monotonic_now >= next_fetch:
            try:
                run_cycle(conn)
            except Exception:
                logging.exception("RSS/AI cycle failed")
            next_fetch = time.monotonic() + interval_minutes * 60

        local_now = datetime.now(TIMEZONE)
        today = local_now.date().isoformat()
        seconds_since_attempt = monotonic_now - last_edition_attempt
        if (
            local_now.time() >= EDITION_TIME
            and not edition_exists(conn, today)
            and seconds_since_attempt >= EDITION_RETRY_SECONDS
        ):
            try:
                # Catch up on pending articles only while today's edition is absent.
                # score_unscored_articles also enforces this cutoff internally.
                if not edition_exists(conn, today):
                    score_unscored_articles(conn)
                publish_daily_edition(conn, local_now)
            except Exception:
                logging.exception(
                    "Could not publish edition %s; will retry in %d seconds",
                    today, EDITION_RETRY_SECONDS
                )
            last_edition_attempt = time.monotonic()

        time.sleep(20)


def main() -> int:
    parser = argparse.ArgumentParser(description="NEWSFLASH RSS + AI daily edition worker")
    parser.add_argument("--worker", action="store_true",
                        help="Continuously fetch RSS and publish the 6 AM IST edition.")
    parser.add_argument("--fetch-once", action="store_true",
                        help="Fetch RSS once and score newly collected articles.")
    parser.add_argument("--publish-now", action="store_true",
                        help="Create today's 25-article edition immediately.")
    parser.add_argument("--list-edition", action="store_true",
                        help="Display the latest published edition.")
    parser.add_argument("--interval", type=int, default=FETCH_INTERVAL_MINUTES,
                        help="Minutes between RSS fetches (default: 30).")
    args = parser.parse_args()

    configure_logging()
    if args.interval < 1:
        parser.error("--interval must be at least one minute.")

    conn = connect_db()
    initialise_database(conn)
    ensure_article_retention_schema(conn)
    try:
        if args.list_edition:
            show_edition(conn)
            return 0
        if args.fetch_once:
            run_cycle(conn)
            return 0
        if args.publish_now:
            fetch_once(conn, load_sources())
            score_unscored_articles(conn, force=True)
            publish_daily_edition(conn, replace_existing=True)
            show_edition(conn, datetime.now(TIMEZONE).date().isoformat())
            return 0
        # Default to the worker so the deployment start command can simply run main.py.
        run_worker(conn, args.interval)
    except KeyboardInterrupt:
        logging.info("NEWSFLASH worker stopped.")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
