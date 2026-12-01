import sqlite3
import secrets

from pathlib import Path
from datetime import datetime, timezone

from flask import (
    Flask,
    render_template,
    redirect,
    request,
    g,
    make_response,
    abort,
)

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "news.db"

COOKIE_NAME = "newsflash_visitor"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365


# ========================================
# DATABASE
# ========================================

def get_db():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialise_tracking_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS visitors (
                visitor_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS article_clicks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                article_id INTEGER NOT NULL,
                clicked_at TEXT NOT NULL,

                FOREIGN KEY (visitor_id)
                    REFERENCES visitors(visitor_id),

                FOREIGN KEY (article_id)
                    REFERENCES articles(id)
            );

            CREATE TABLE IF NOT EXISTS visitor_articles (
                visitor_id TEXT NOT NULL,
                article_id INTEGER NOT NULL,
                first_clicked_at TEXT NOT NULL,

                PRIMARY KEY (visitor_id, article_id),

                FOREIGN KEY (visitor_id)
                    REFERENCES visitors(visitor_id),

                FOREIGN KEY (article_id)
                    REFERENCES articles(id)
            );

            CREATE INDEX IF NOT EXISTS idx_clicks_article
                ON article_clicks(article_id);

            CREATE INDEX IF NOT EXISTS idx_clicks_date
                ON article_clicks(clicked_at);

            CREATE INDEX IF NOT EXISTS idx_clicks_visitor
                ON article_clicks(visitor_id);
        """)


# ========================================
# ANONYMOUS VISITORS
# ========================================

@app.before_request
def identify_visitor():
    if request.endpoint == "static":
        return

    visitor_id = request.cookies.get(COOKIE_NAME)

    # Only accept IDs in the format we generate.
    if (
        not visitor_id
        or len(visitor_id) != 32
        or any(c not in "0123456789abcdef" for c in visitor_id)
    ):
        visitor_id = secrets.token_hex(16)
        g.new_visitor = True
    else:
        g.new_visitor = False

    g.visitor_id = visitor_id

    with get_db() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO visitors (visitor_id, created_at)
            VALUES (?, ?)
            """,
            (
                visitor_id,
                datetime.now(timezone.utc).isoformat(),
            ),
        )


@app.after_request
def save_visitor_cookie(response):
    if getattr(g, "new_visitor", False):
        response.set_cookie(
            COOKIE_NAME,
            g.visitor_id,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="Lax",
            secure=request.is_secure,
            path="/",
        )

    return response


# ========================================
# ARTICLE RETRIEVAL
# ========================================

def get_articles():
    if not DB_PATH.exists():
        return [], 0

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM articles"
        ).fetchone()[0]

        rows = conn.execute("""
            SELECT
                a.id,
                a.title,
                a.url,
                a.summary,
                a.author,
                a.published_at,
                a.first_seen_at,
                GROUP_CONCAT(DISTINCT s.name) AS sources
            FROM articles a
            LEFT JOIN article_sources x ON x.article_id = a.id
            LEFT JOIN sources s ON s.id = x.source_id
            GROUP BY a.id
        """).fetchall()

    articles = [dict(row) for row in rows]

    def sort_date(article):
        value = article["published_at"] or article["first_seen_at"]

        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except (ValueError, AttributeError):
            return 0

    articles.sort(key=sort_date, reverse=True)

    for article in articles:
        article["sources"] = article["sources"] or "Unknown source"

        value = article["published_at"] or article["first_seen_at"]

        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            article["date"] = dt.strftime("%d %b %Y")
        except (ValueError, AttributeError):
            article["date"] = "Date unavailable"

    return articles[:20], total


# ========================================
# HOMEPAGE
# ========================================

@app.route("/")
def index():
    articles, total = get_articles()

    visitor_id = g.visitor_id

    with get_db() as conn:
        articles_read = conn.execute(
            """
            SELECT COUNT(*)
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (visitor_id,),
        ).fetchone()[0]

    return render_template(
        "index.html",
        articles=articles,
        total=total,
        articles_read=articles_read,
    )


# ========================================
# OUTBOUND ARTICLE TRACKING
# ========================================

@app.route("/out/<int:article_id>")
def outbound(article_id):
    visitor_id = g.visitor_id
    now = datetime.now(timezone.utc).isoformat()

    with get_db() as conn:
        article = conn.execute(
            "SELECT url FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()

        if article is None:
            abort(404)

        # Record every click, including repeat clicks.
        conn.execute(
            """
            INSERT INTO article_clicks
                (visitor_id, article_id, clicked_at)
            VALUES (?, ?, ?)
            """,
            (visitor_id, article_id, now),
        )

        # Record the article only once per visitor.
        conn.execute(
            """
            INSERT OR IGNORE INTO visitor_articles
                (visitor_id, article_id, first_clicked_at)
            VALUES (?, ?, ?)
            """,
            (visitor_id, article_id, now),
        )

        destination = article["url"]

    return redirect(destination, code=302)

@app.route("/api/me/stats")
def my_stats():
    with get_db() as conn:
        count = conn.execute(
            """
            SELECT COUNT(*)
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

    return {"articles_read": count}


# ========================================
# START SERVER
# ========================================

if __name__ == "__main__":
    initialise_tracking_database()
    app.run(debug=True, port=5000)