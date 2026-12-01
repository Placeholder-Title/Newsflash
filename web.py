
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

from flask import Flask, render_template

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "news.db"


def get_articles():
    if not DB_PATH.exists():
        return [], 0

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    total = conn.execute(
        "SELECT COUNT(*) FROM articles"
    ).fetchone()[0]

    rows = conn.execute("""
        SELECT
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

    conn.close()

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


@app.route("/")
def index():
    articles, total = get_articles()
    return render_template(
        "index.html",
        articles=articles,
        total=total
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
