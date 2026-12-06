import sqlite3
import secrets
import os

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
DB_PATH = Path(
    os.environ.get(
        "NEWSFLASH_DB_PATH",
        str(BASE_DIR / "data" / "news.db")
    )
)

COOKIE_NAME = "newsflash_visitor"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365

XP_PER_ARTICLE = 10

LEVELS = [
    (1, 0, "Newcomer"),
    (2, 100, "Curious"),
    (3, 300, "Explorer"),
    (4, 600, "Investigator"),
    (5, 1000, "News Junkie"),
    (6, 1600, "Informed"),
    (7, 2400, "World Watcher"),
    (8, 3500, "News Legend"),
]


def get_level_info(total_xp):
    current = LEVELS[0]

    for level in LEVELS:
        if total_xp >= level[1]:
            current = level
        else:
            break

    index = LEVELS.index(current)

    if index == len(LEVELS) - 1:
        return {
            "level": current[0],
            "level_title": current[2],
            "current_level_xp": current[1],
            "next_level_xp": current[1],
            "xp_into_level": total_xp - current[1],
            "xp_needed": 0,
            "progress_percent": 100,
            "max_level": True,
        }

    next_level = LEVELS[index + 1]
    xp_into_level = total_xp - current[1]
    xp_needed = next_level[1] - current[1]

    return {
        "level": current[0],
        "level_title": current[2],
        "current_level_xp": current[1],
        "next_level_xp": next_level[1],
        "xp_into_level": xp_into_level,
        "xp_needed": next_level[1] - total_xp,
        "progress_percent": round(xp_into_level / xp_needed * 100),
        "max_level": False,
    }

# ========================================
# RANDOM READER NAMES
# ========================================

VERB_LIST_FILES = [
    "movement.txt",
    "art.txt",
    "creation.txt",
    "music.txt",
    "sports.txt",
    "thought.txt",
    "cooking.txt",
    "communication.txt",
    "look.txt",
]

NOUN_LIST_FILES = [
    "birds.txt",
    "cats.txt",
    "dogs.txt",
    "fish.txt",
    "ghosts.txt",
    "monkeys.txt",
    "snakes.txt",
    "plants.txt",
    "fruit.txt",
    "astronomy.txt",
    "geography.txt",
    "history.txt",
    "music_instruments.txt",
    "gaming.txt",
    "travel.txt",
    "writing.txt",
]


def load_words(folder, filenames):
    words = set()

    for filename in filenames:
        path = BASE_DIR / "data" / "wordlists" / folder / filename

        with path.open("r", encoding="utf-8") as file:
            for line in file:
                word = line.strip().lower()

                if word.isalpha():
                    words.add(word)

    return sorted(words)


VERBS = load_words("verbs", VERB_LIST_FILES)
NOUNS = load_words("nouns", NOUN_LIST_FILES)


def make_gerund(verb):
    """Convert a base verb into a reasonably natural -ing form."""

    if verb.endswith("ie"):
        return verb[:-2] + "ying"

    if verb.endswith("ee"):
        return verb + "ing"

    if verb.endswith("e"):
        return verb[:-1] + "ing"

    # Double the final consonant in short consonant-vowel-consonant verbs.
    if (
        len(verb) <= 4
        and len(verb) >= 3
        and verb[-1] not in "aeiouwxy"
        and verb[-2] in "aeiou"
        and verb[-3] not in "aeiou"
    ):
        return verb + verb[-1] + "ing"

    return verb + "ing"


def generate_display_name():
    verb = secrets.choice(VERBS)
    noun = secrets.choice(NOUNS)
    number = secrets.randbelow(9000) + 1000

    return f"{make_gerund(verb).capitalize()}{noun.capitalize()}{number}"


def ensure_display_name(visitor_id):
    """Give a visitor one permanent, unique display name."""

    with get_db() as conn:
        existing = conn.execute(
            "SELECT display_name FROM visitors WHERE visitor_id = ?",
            (visitor_id,),
        ).fetchone()

        if existing and existing["display_name"]:
            return existing["display_name"]

        for _ in range(100):
            candidate = generate_display_name()

            # UPDATE OR IGNORE lets the unique index reject collisions safely.
            result = conn.execute(
                """
                UPDATE OR IGNORE visitors
                SET display_name = ?
                WHERE visitor_id = ?
                  AND display_name IS NULL
                """,
                (candidate, visitor_id),
            )

            if result.rowcount == 1:
                return candidate

            # Another visitor may already have claimed that name.
            existing = conn.execute(
                "SELECT display_name FROM visitors WHERE visitor_id = ?",
                (visitor_id,),
            ).fetchone()

            if existing and existing["display_name"]:
                return existing["display_name"]

    raise RuntimeError("Could not generate a unique reader name.")

# ========================================
# DATABASE
# ========================================

def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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

            CREATE TABLE IF NOT EXISTS xp_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                reason TEXT NOT NULL,
                reference_id TEXT NOT NULL,
                created_at TEXT NOT NULL,

            FOREIGN KEY (visitor_id)
                REFERENCES visitors(visitor_id),

            UNIQUE (visitor_id, reason, reference_id)
        );

CREATE INDEX IF NOT EXISTS idx_xp_transactions_visitor
ON xp_transactions(visitor_id);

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
        """)
                # Add display names to existing visitor databases.
        visitor_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(visitors)")
        }

        if "display_name" not in visitor_columns:
            conn.execute(
                "ALTER TABLE visitors ADD COLUMN display_name TEXT"
            )

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_visitors_display_name
            ON visitors(display_name)
            WHERE display_name IS NOT NULL
        """)

        # The worker owns article creation; add display fields when its table exists.
        article_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'"
        ).fetchone()
        if article_table:
            article_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(articles)")
            }
            for column in ("ai_summary", "ai_why_important"):
                if column not in article_columns:
                    conn.execute(f"ALTER TABLE articles ADD COLUMN {column} TEXT")

# Ensure tracking tables exist when Gunicorn starts the app.
initialise_tracking_database()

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
    ensure_display_name(visitor_id)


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
    """
    Return the 25 articles belonging to the latest published NEWSFLASH edition.

    The RSS database may contain thousands of articles, but the homepage should
    show only the curated daily edition shared by every visitor.
    """
    if not DB_PATH.exists():
        return [], 0, None

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM articles"
        ).fetchone()[0]

        edition = conn.execute("""
            SELECT id, edition_date
            FROM editions
            ORDER BY edition_date DESC
            LIMIT 1
        """).fetchone()

        if edition is None:
            return [], total, None

        rows = conn.execute("""
            SELECT
                a.id,
                a.title,
                a.url,
                a.summary,
                a.ai_summary,
                a.ai_why_important,
                a.author,
                a.published_at,
                a.first_seen_at,
                GROUP_CONCAT(DISTINCT s.name) AS sources
            FROM edition_articles ea
            JOIN articles a ON a.id = ea.article_id
            LEFT JOIN article_sources x ON x.article_id = a.id
            LEFT JOIN sources s ON s.id = x.source_id
            WHERE ea.edition_id = ?
            GROUP BY a.id, ea.position
            ORDER BY ea.position ASC
        """, (edition["id"],)).fetchall()

    articles = [dict(row) for row in rows]

    for article in articles:
        article["sources"] = article["sources"] or "Unknown source"
        value = article["published_at"] or article["first_seen_at"]

        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            article["date"] = dt.strftime("%d %b %Y")
        except (ValueError, AttributeError):
            article["date"] = "Date unavailable"

    return articles, total, edition["edition_date"]


# ========================================
# HOMEPAGE
# ========================================

@app.route("/")
def index():
    articles, total, edition_date = get_articles()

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
        edition_date=edition_date,
    )

# ========================================
# PROFILE PAGE
# ========================================

@app.route("/profile")
def profile():
    with get_db() as conn:
        articles_read = conn.execute(
            """
            SELECT COUNT(*)
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

        display_name = conn.execute(
            """
            SELECT display_name
            FROM visitors
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()["display_name"]

        total_xp = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM xp_transactions
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

    level_info = get_level_info(total_xp)

    return render_template(
        "profile.html",
        articles_read=articles_read,
        display_name=display_name,
        total_xp=total_xp,
        **level_info,
    )

# ========================================
# LEADERBOARD PAGE
# ========================================

@app.route("/leaderboard")
def leaderboard():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                v.visitor_id,
                v.display_name,
                SUM(x.amount) AS total_xp
            FROM visitors v
            JOIN xp_transactions x
                ON x.visitor_id = v.visitor_id
            GROUP BY v.visitor_id
            HAVING SUM(x.amount) > 0
            ORDER BY total_xp DESC, v.display_name ASC
            LIMIT 10
            """
        ).fetchall()

        current = conn.execute(
            """
            SELECT
                v.display_name,
                COALESCE(SUM(x.amount), 0) AS total_xp
            FROM visitors v
            LEFT JOIN xp_transactions x
                ON x.visitor_id = v.visitor_id
            WHERE v.visitor_id = ?
            GROUP BY v.visitor_id
            """,
            (g.visitor_id,),
        ).fetchone()

        current_xp = current["total_xp"]

        if current_xp > 0:
            current_rank = conn.execute(
                """
                SELECT COUNT(*) + 1
                FROM (
                    SELECT visitor_id, SUM(amount) AS total_xp
                    FROM xp_transactions
                    GROUP BY visitor_id
                    HAVING SUM(amount) > ?
                )
                """,
                (current_xp,),
            ).fetchone()[0]
        else:
            current_rank = None

    leaders = []
    previous_xp = None
    current_rank_position = 0

    for index, row in enumerate(rows, start=1):
        if row["total_xp"] != previous_xp:
            current_rank_position = index
            previous_xp = row["total_xp"]

        leader = dict(row)
        leader["rank"] = current_rank_position
        leader.update(get_level_info(leader["total_xp"]))
        leader["is_current"] = (
            leader["visitor_id"] == g.visitor_id
        )
        leaders.append(leader)

    current_in_top = any(
        leader["is_current"] for leader in leaders
    )

    return render_template(
        "leaderboard.html",
        leaders=leaders,
        current_name=current["display_name"],
        current_xp=current_xp,
        current_rank=current_rank,
        current_in_top=current_in_top,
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
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO visitor_articles
                (visitor_id, article_id, first_clicked_at)
            VALUES (?, ?, ?)
            """,
            (visitor_id, article_id, now),
        )

        # Only award XP if this was their first click.
        if cursor.rowcount == 1:
            conn.execute(
                """
                INSERT INTO xp_transactions
                    (visitor_id, amount, reason, reference_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    visitor_id,
                    XP_PER_ARTICLE,
                    "article_read",
                    str(article_id),
                    now,
                ),
            )

        destination = article["url"]

    return redirect(destination, code=302)

@app.route("/api/me/stats")
def my_stats():
    with get_db() as conn:
        articles_read = conn.execute(
            """
            SELECT COUNT(*)
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

        total_xp = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM xp_transactions
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

    level_info = get_level_info(total_xp)

    return {
        "articles_read": articles_read,
        "xp": total_xp,
        **level_info,
    }


# ========================================
# START SERVER
# ========================================

if __name__ == "__main__":
    initialise_tracking_database()
    app.run(debug=True, port=5000)

