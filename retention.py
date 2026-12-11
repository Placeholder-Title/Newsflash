"""Database helpers for daily article retention.

Reader activity and XP are historical records; article content is a daily snapshot.
"""
import sqlite3


def ensure_article_retention_schema(conn: sqlite3.Connection) -> None:
    """Keep visitor read/click history after daily article rows are purged.

    Existing databases had foreign keys from tracking tables to articles. Rebuild
    those tables without the article FK, and rebuild articles with AUTOINCREMENT
    so IDs from purged editions can never be reused.
    """
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        article_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='articles'"
        ).fetchone()
        if article_sql_row and "AUTOINCREMENT" not in (article_sql_row[0] or "").upper():
            old_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(articles)")
            }
            conn.execute("""
                CREATE TABLE articles_retention_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    canonical_url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    summary TEXT,
                    author TEXT,
                    published_at TEXT,
                    first_seen_at TEXT NOT NULL,
                    ai_interest REAL,
                    ai_novelty REAL,
                    ai_significance REAL,
                    ai_score REAL,
                    ai_category TEXT,
                    ai_reason TEXT,
                    ai_summary TEXT,
                    ai_why_important TEXT,
                    ai_scored_at TEXT,
                    ai_score_attempts INTEGER NOT NULL DEFAULT 0,
                    ai_score_retry_after TEXT,
                    ai_screen_score REAL,
                    ai_screened_at TEXT,
                    ai_screen_attempts INTEGER NOT NULL DEFAULT 0,
                    ai_screen_retry_after TEXT
                )
            """)
            columns = [
                "id", "canonical_url", "title", "url", "summary", "author",
                "published_at", "first_seen_at", "ai_interest", "ai_novelty",
                "ai_significance", "ai_score", "ai_category", "ai_reason",
                "ai_summary", "ai_why_important", "ai_scored_at",
                "ai_score_attempts", "ai_score_retry_after", "ai_screen_score",
                "ai_screened_at", "ai_screen_attempts", "ai_screen_retry_after",
            ]
            present = [name for name in columns if name in old_columns]
            names = ", ".join(present)
            conn.execute(
                f"INSERT INTO articles_retention_new ({names}) SELECT {names} FROM articles"
            )
            conn.execute("DROP TABLE articles")
            conn.execute("ALTER TABLE articles_retention_new RENAME TO articles")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at)")

        # Rebuild only if the old article foreign key is present.
        for table in ("visitor_articles", "article_clicks"):
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                continue
            foreign_tables = {
                row[2] for row in conn.execute(f"PRAGMA foreign_key_list({table})")
            }
            if "articles" not in foreign_tables:
                continue

            if table == "visitor_articles":
                conn.execute("""
                    CREATE TABLE visitor_articles_retention_new (
                        visitor_id TEXT NOT NULL,
                        article_id INTEGER NOT NULL,
                        first_clicked_at TEXT NOT NULL,
                        PRIMARY KEY (visitor_id, article_id),
                        FOREIGN KEY (visitor_id) REFERENCES visitors(visitor_id)
                    )
                """)
                conn.execute("""
                    INSERT INTO visitor_articles_retention_new
                    (visitor_id, article_id, first_clicked_at)
                    SELECT visitor_id, article_id, first_clicked_at FROM visitor_articles
                """)
                conn.execute("DROP TABLE visitor_articles")
                conn.execute(
                    "ALTER TABLE visitor_articles_retention_new RENAME TO visitor_articles"
                )
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_visitor_articles_visitor_date
                    ON visitor_articles(visitor_id, first_clicked_at)
                """)
            else:
                conn.execute("""
                    CREATE TABLE article_clicks_retention_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        visitor_id TEXT NOT NULL,
                        article_id INTEGER NOT NULL,
                        clicked_at TEXT NOT NULL,
                        FOREIGN KEY (visitor_id) REFERENCES visitors(visitor_id)
                    )
                """)
                conn.execute("""
                    INSERT INTO article_clicks_retention_new
                    (id, visitor_id, article_id, clicked_at)
                    SELECT id, visitor_id, article_id, clicked_at FROM article_clicks
                """)
                conn.execute("DROP TABLE article_clicks")
                conn.execute(
                    "ALTER TABLE article_clicks_retention_new RENAME TO article_clicks"
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_clicks_article ON article_clicks(article_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_clicks_date ON article_clicks(clicked_at)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_clicks_visitor ON article_clicks(visitor_id)")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
