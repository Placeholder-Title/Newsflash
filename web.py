import re
import sqlite3
import secrets
import os
import hashlib
import json
from io import BytesIO
from email.utils import parsedate_to_datetime
import requests
from PIL import Image, ImageDraw, ImageFont
import trafilatura
import random
from openai import OpenAI
from achievements import ACHIEVEMENTS
from quiz_engine import generate_article_quiz, QUIZ_VERSION
from retention import ensure_article_retention_schema

from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from werkzeug.security import generate_password_hash, check_password_hash

from flask import (
    Flask,
    render_template,
    redirect,
    request,
    g,
    make_response,
    abort,
    session,
    flash,
    url_for,
    jsonify,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_NAME="newsflash_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "true").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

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
DOPAMINE_ENABLED = os.environ.get("NEWSFLASH_DOPAMINE_ENABLED", "1").strip().lower() not in {"0", "false", "off", "no"}

QUIZ_XP_REWARDS = {0: 0, 1: 5, 2: 10, 3: 20}
QUIZ_CATEGORIES = (
    "Nature", "Science", "Technology", "Foreign Affairs", "India",
    "Business", "Health", "Art & Culture", "Oddities", "General",
)


# Stage 2: sequential daily goals. Counts are incremental: 3, then 5 more,
# then 10 more (cumulative thresholds 3, 8, and 18).
IST = ZoneInfo("Asia/Kolkata")
DAILY_GOALS = (
    {"key": "goal_3", "target": 3, "reward": 10, "label": "Getting Started"},
    {"key": "goal_5", "target": 5, "reward": 20, "label": "Curious Reader"},
    {"key": "goal_10", "target": 10, "reward": 40, "label": "News Enthusiast"},
)
DAILY_GOAL_THRESHOLDS = (3, 8, 18)
QUIZ_DAILY_GOALS = (
    {"key": "quiz_1", "target": 1, "reward": 5, "label": "Quiz Rookie"},
    {"key": "quiz_3", "target": 3, "reward": 15, "label": "Quiz Whiz"},
)

# Keep these XP thresholds stable: existing readers retain their progress.
# Each level has a distinct, locally-rendered SVG emblem in profile.html.
LEVELS = [
    # Existing thresholds are preserved so current readers keep their progress.
    (1, 0, "Page Turner", "page-turner"),
    (2, 100, "Curious Cat", "curious-cat"),
    (3, 300, "Story Scout", "story-scout"),
    (4, 600, "Fact Finder", "fact-finder"),
    (5, 1000, "Headline Hunter", "headline-hunter"),
    (6, 1600, "World Watcher", "world-watcher"),
    (7, 2400, "Press Maverick", "press-maverick"),
    (8, 3500, "Newsflash Legend", "newsflash-legend"),
    (9, 4500, "News Sleuth", "news-sleuth"),
    (10, 5600, "Context Collector", "context-collector"),
    (11, 6800, "Truth Tracker", "truth-tracker"),
    (12, 8100, "Global Observer", "global-observer"),
    (13, 9500, "Media Maven", "media-maven"),
    (14, 11000, "Story Analyst", "story-analyst"),
    (15, 12600, "Newsroom Insider", "newsroom-insider"),
    (16, 14300, "Information Architect", "information-architect"),
    (17, 16100, "The Explainer", "the-explainer"),
    (18, 18000, "Knowledge Keeper", "knowledge-keeper"),
    (19, 20000, "Current Affairs Ace", "current-affairs-ace"),
    (20, 22100, "Editorial Authority", "editorial-authority"),
    (21, 24300, "Worldly Oracle", "worldly-oracle"),
    (22, 26600, "The Fourth Estate", "the-fourth-estate"),
    (23, 29000, "Press Royalty", "press-royalty"),
    (24, 31500, "Big Picture Thinker", "big-picture-thinker"),
    (25, 34100, "NEWSFLASH Icon", "newsflash-icon"),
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
            "level_icon": current[3],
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
        "level_icon": current[3],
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


RESERVED_USERNAMES = {"staff", "admin", "administrator", "newsflash", "news", "support", "moderator", "mod", "official", "system", "root"}
# Deliberately conservative blocklist; usernames are checked case-insensitively.
BLOCKED_USERNAME_TERMS = {
    "fuck", "shit", "bitch", "bastard", "asshole", "cunt", "dick", "piss",
    "porn", "porno", "xxx", "sex", "nude", "nudes", "hentai", "rape",
    "nazi", "hitler", "kys", "retard", "slut", "whore", "motherfucker",
    "boob", "tits", "cock", "pussy", "dildo", "cum", "orgasm", "naked",
    "onlyfans", "blowjob", "handjob", "anal", "arse", "twat", "fag",
}

def normalise_username(value):
    return re.sub(r"\\s+", "", (value or "").strip()).lower()

def validate_username(value, conn, *, exclude_user_id=None):
    username = normalise_username(value)
    if not re.fullmatch(r"[a-z0-9_]{3,20}", username):
        return None, "Usernames must be 3–20 characters and use only letters, numbers, or underscores."
    if username in RESERVED_USERNAMES or re.fullmatch(r"(staff|admin|administrator|newsflash|support|moderator|mod|official|system|root)(?:[_0-9]+)?", username):
        return None, "That username is reserved. Please choose another."
    if any(term in username for term in BLOCKED_USERNAME_TERMS):
        return None, "That username is not allowed. Please choose another."
    query = "SELECT id FROM users WHERE username = ? COLLATE NOCASE"
    params = [username]
    if exclude_user_id is not None:
        query += " AND id != ?"
        params.append(exclude_user_id)
    if conn.execute(query, params).fetchone():
        return None, "That username is already taken."
    return username, None

@app.get("/api/username/suggestion")
def suggest_username():
    try:
        with get_db() as conn:
            username = generate_unique_username(conn)
        response = jsonify({"username": username})
        response.headers["Cache-Control"] = "no-store"
        return response
    except RuntimeError:
        return jsonify({"error": "Could not generate a username. Please try again."}), 503
    except Exception:
        app.logger.exception("Username suggestion endpoint failed")
        return jsonify({"error": "The username generator encountered a server error. Please try again."}), 500


def generate_unique_username(conn):
    for _ in range(200):
        candidate = normalise_username(generate_display_name())
        valid, error = validate_username(candidate, conn)
        if valid:
            return valid
    raise RuntimeError("Could not generate a unique username.")

# ========================================
# DAILY GOALS, STREAKS AND CALENDAR
# ========================================

def parse_read_timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)

def newsflash_day(value):
    """Return the NEWSFLASH day (06:00–05:59 IST) for a timestamp or date."""
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (parsed.astimezone(IST) - timedelta(hours=6)).date()


def current_newsflash_day():
    """Current NEWSFLASH day, resetting at 06:00 IST rather than midnight."""
    return newsflash_day(datetime.now(IST))


def get_daily_read_counts(conn, visitor_id):
    """Count unique Read More opens per IST calendar day."""
    rows = conn.execute(
        """
        SELECT first_clicked_at
        FROM visitor_articles
        WHERE visitor_id = ?
        """,
        (visitor_id,),
    ).fetchall()

    counts = {}
    for row in rows:
        day_key = newsflash_day(parse_read_timestamp(row["first_clicked_at"])).isoformat()
        counts[day_key] = counts.get(day_key, 0) + 1
    return counts


def get_daily_goal_state(conn, visitor_id, article_count, day_key):
    """Return sequential progress plus claim/claimed state for today's rewards."""
    count = max(0, int(article_count))

    if count < 3:
        active_index, progress, target = 0, count, 3
    elif count < 8:
        active_index, progress, target = 1, count - 3, 5
    elif count < 18:
        active_index, progress, target = 2, count - 8, 10
    else:
        active_index, progress, target = None, 0, 10

    claimed_rows = conn.execute(
        """
        SELECT reference_id
        FROM xp_transactions
        WHERE visitor_id = ?
          AND reason = 'daily_goal'
          AND reference_id LIKE ?
        """,
        (visitor_id, f"{day_key}:%"),
    ).fetchall()
    claimed_refs = {row["reference_id"] for row in claimed_rows}

    goals = []
    for goal, threshold in zip(DAILY_GOALS, DAILY_GOAL_THRESHOLDS):
        claimed = f"{day_key}:{goal['key']}" in claimed_refs
        completed = count >= threshold
        goals.append({
            **goal,
            "completed": completed,
            "claimed": claimed,
            "claimable": completed and not claimed,
            # Backwards-compatible meaning: bonus XP has actually been credited.
            "earned": claimed,
        })

    active_goal = None
    if active_index is not None:
        active_goal = {
            **DAILY_GOALS[active_index],
            "progress": progress,
            "remaining": max(0, target - progress),
        }

    claimed_xp = sum(goal["reward"] for goal in goals if goal["claimed"])
    claimable_xp = sum(goal["reward"] for goal in goals if goal["claimable"])

    return {
        "articles_read_today": count,
        "daily_bonus_xp_earned": claimed_xp,
        "daily_bonus_xp_claimable": claimable_xp,
        "goals": goals,
        "active_goal": active_goal,
        "all_goals_completed": count >= 18,
    }


def calculate_reading_streaks(day_counts, today):
    """A streak day requires completing the first daily goal (3 unique reads)."""
    qualifying_days = {
        date.fromisoformat(day_key)
        for day_key, count in day_counts.items()
        if count >= 3
    }

    # Today's unfinished goal does not break a streak until the day ends.
    anchor = today if today in qualifying_days else today - timedelta(days=1)
    current = 0
    cursor = anchor
    while cursor in qualifying_days:
        current += 1
        cursor -= timedelta(days=1)

    longest = 0
    run = 0
    previous = None
    for completed_day in sorted(qualifying_days):
        run = run + 1 if previous and completed_day == previous + timedelta(days=1) else 1
        longest = max(longest, run)
        previous = completed_day

    return {"current_streak": current, "longest_streak": longest}



def _max_consecutive_days(day_keys):
    dates = sorted(date.fromisoformat(key) for key in day_keys)
    longest = run = 0
    previous = None
    for current in dates:
        run = run + 1 if previous and current == previous + timedelta(days=1) else 1
        longest = max(longest, run)
        previous = current
    return longest


def get_achievement_metrics(conn, visitor_id):
    """Aggregate lifetime reading, source, category and quiz activity."""
    # Reader activity is permanent; article content is intentionally retained
    # for only 14 days. Count lifetime reads independently of the content join.
    articles = conn.execute(
        "SELECT COUNT(*) FROM visitor_articles WHERE visitor_id = ?",
        (visitor_id,),
    ).fetchone()[0]
    article_rows = conn.execute(
        """SELECT va.article_id, va.first_clicked_at, a.ai_category, a.published_at
           FROM visitor_articles va
           LEFT JOIN articles a ON a.id = va.article_id
           WHERE va.visitor_id = ?
           ORDER BY va.first_clicked_at, va.article_id""",
        (visitor_id,),
    ).fetchall()

    def normalise_category(value):
        if not value:
            return None
        value = value.strip().lower()
        aliases = {"foreign affairs": "foreign_affairs", "art & culture": "art_culture"}
        key = aliases.get(value, value.replace(" ", "_").replace("&", "").strip("_"))
        known = {
            "nature", "science", "technology", "foreign_affairs", "india",
            "business", "health", "art_culture", "oddities", "general",
        }
        return key if key in known else None

    known_categories = {
        "nature", "science", "technology", "foreign_affairs", "india",
        "business", "health", "art_culture", "oddities", "general",
    }
    category_counts = {}
    source_ids_by_article = {}
    source_rows = conn.execute(
        """SELECT ax.article_id, s.id AS source_id, s.name AS source_name
           FROM visitor_articles va
           JOIN article_sources ax ON ax.article_id = va.article_id
           JOIN sources s ON s.id = ax.source_id
           WHERE va.visitor_id = ?""",
        (visitor_id,),
    ).fetchall()
    for row in source_rows:
        source_ids_by_article.setdefault(row["article_id"], set()).add(row["source_id"])

    all_sources = set()
    source_article_counts = {}
    category_source_articles = {}
    daily_reads = get_daily_read_counts(conn, visitor_id)
    daily_categories = {}
    daily_sources = {}
    daily_category_counts = {}
    daily_oddities = {}
    daily_sequences = {}

    night_owl = early_bird = breaking_read = lunch_break = False
    commuter_days = set()
    midnight_days = set()
    archive_articles = week_old_articles = breaking_24h = 0

    for row in article_rows:
        article_id = row["article_id"]
        clicked = parse_read_timestamp(row["first_clicked_at"])
        local_clicked = clicked.astimezone(IST)
        day_key = local_clicked.date().isoformat()
        category = normalise_category(row["ai_category"])

        if category:
            category_counts[category] = category_counts.get(category, 0) + 1
            daily_categories.setdefault(day_key, set()).add(category)
            for source_id in source_ids_by_article.get(article_id, set()):
                category_source_articles.setdefault(category, {}).setdefault(source_id, set()).add(article_id)
            counts_for_day = daily_category_counts.setdefault(day_key, {})
            counts_for_day[category] = counts_for_day.get(category, 0) + 1
            daily_sequences.setdefault(day_key, []).append(category)
            if category == "oddities":
                daily_oddities[day_key] = daily_oddities.get(day_key, 0) + 1

        if 0 <= local_clicked.hour < 4:
            night_owl = True
            midnight_days.add(day_key)
        if local_clicked.hour < 6:
            early_bird = True
        if 12 <= local_clicked.hour < 14:
            lunch_break = True
        if 7 <= local_clicked.hour < 10:
            commuter_days.add(day_key)

        article_sources = source_ids_by_article.get(article_id, set())
        if article_sources:
            all_sources.update(article_sources)
            daily_sources.setdefault(day_key, set()).update(article_sources)
            for source_id in article_sources:
                source_article_counts[source_id] = source_article_counts.get(source_id, 0) + 1

        published_value = row["published_at"]
        if published_value:
            try:
                try:
                    published = parse_read_timestamp(published_value)
                except (ValueError, TypeError, AttributeError):
                    published = parsedate_to_datetime(published_value)
                    if published.tzinfo is None:
                        published = published.replace(tzinfo=timezone.utc)
                    published = published.astimezone(timezone.utc)
                age_seconds = (clicked - published).total_seconds()
                if age_seconds >= 30 * 86400:
                    archive_articles += 1
                elif age_seconds >= 7 * 86400:
                    week_old_articles += 1
                if 0 <= age_seconds <= 86400:
                    breaking_24h += 1
                if 0 <= age_seconds <= 300:
                    breaking_read = True
            except (TypeError, ValueError, AttributeError, OverflowError, IndexError):
                pass

    categories_read = len(known_categories.intersection(category_counts))
    max_category_reads = max(category_counts.values(), default=0)
    categories_10plus = sum(1 for amount in category_counts.values() if amount >= 10)
    max_sources_per_category = 0
    category_with_multiple_sources = 0
    for source_map in category_source_articles.values():
        source_ids = list(source_map)
        distinct_article_count = len(set().union(*source_map.values())) if source_map else 0
        if distinct_article_count >= 2:
            max_sources_per_category = max(max_sources_per_category, len(source_ids))
        for first_index, first_source in enumerate(source_ids):
            for second_source in source_ids[first_index + 1:]:
                if any(a != b for a in source_map[first_source] for b in source_map[second_source]):
                    category_with_multiple_sources = 1
                    break
            if category_with_multiple_sources:
                break
    max_source_articles = max(source_article_counts.values(), default=0)
    max_daily_categories = max((len(items) for items in daily_categories.values()), default=0)
    max_daily_sources = max((len(items) for items in daily_sources.values()), default=0)
    max_daily_oddities = max(daily_oddities.values(), default=0)
    max_daily_category_reads = max(
        (max(counts.values(), default=0) for counts in daily_category_counts.values()),
        default=0,
    )
    days_five_categories = sum(1 for items in daily_categories.values() if len(items) >= 5)
    days_all_categories = sum(1 for items in daily_categories.values() if len(items) >= 10)

    science_tech_nature_day = 0
    culture_india_foreign_day = 0
    newsroom_day = 0
    reverse_alpha_categories = 0
    for day_key, categories in daily_categories.items():
        if {"science", "technology", "nature"}.issubset(categories):
            science_tech_nature_day = 1
        if {"art_culture", "india", "foreign_affairs"}.issubset(categories):
            culture_india_foreign_day = 1
    for day_key, source_set in daily_sources.items():
        if daily_reads.get(day_key, 0) >= 10 and len(source_set) >= 5:
            newsroom_day = 1
            break

    # The Contrarian condition looks for five consecutive, distinct category
    # appearances in descending alphabetical order on a single IST day.
    for sequence in daily_sequences.values():
        collapsed = []
        for category in sequence:
            if not collapsed or collapsed[-1] != category:
                collapsed.append(category)
        for start in range(max(0, len(collapsed) - 4)):
            candidate = collapsed[start:start + 5]
            if len(candidate) == 5 and all(candidate[i] > candidate[i + 1] for i in range(4)):
                reverse_alpha_categories = 1
                break
        if reverse_alpha_categories:
            break

    # Calendar and streak metrics.
    read_days = len(daily_reads)
    longest_streak = _max_consecutive_days([key for key, count in daily_reads.items() if count >= 1])
    three_read_streak = _max_consecutive_days([key for key, count in daily_reads.items() if count >= 3])
    days_five_reads = sum(1 for count in daily_reads.values() if count >= 5)
    month_day_counts = {}
    sunday_reads = {}
    weekend_weeks = set()
    for day_key, count in daily_reads.items():
        day = date.fromisoformat(day_key)
        month_key = day.strftime("%Y-%m")
        month_day_counts[month_key] = month_day_counts.get(month_key, 0) + 1
        if day.weekday() == 6:
            sunday_reads[day_key] = count
        if day.weekday() >= 5:
            monday = day - timedelta(days=day.weekday())
            weekend_weeks.add(monday.isoformat())
    max_month_read_days = max(month_day_counts.values(), default=0)
    max_sunday_reads = max(sunday_reads.values(), default=0)
    consecutive_weekends = _max_consecutive_days(weekend_weeks)

    # Quiz performance and quiz-category coverage.
    quiz_rows = conn.execute(
        """SELECT qa.score, qa.total, qa.completed_at, a.ai_category
           FROM quiz_attempts qa
           LEFT JOIN articles a ON a.id = qa.article_id
           WHERE qa.visitor_id = ?
           ORDER BY qa.completed_at, qa.id""",
        (visitor_id,),
    ).fetchall()
    quizzes = len(quiz_rows)
    perfect_quizzes = 0
    zero_quiz = False
    perfect_after_zero = False
    zero_seen = False
    quiz_categories = set()
    daily_quizzes = {}
    two_plus_quiz_streak = perfect_quiz_streak = 0
    current_two_plus = current_perfect = 0
    for quiz in quiz_rows:
        score = int(quiz["score"])
        total = int(quiz["total"])
        quiz_day = newsflash_day(parse_read_timestamp(quiz["completed_at"])).isoformat()
        daily_quizzes[quiz_day] = daily_quizzes.get(quiz_day, 0) + 1
        quiz_category = normalise_category(quiz["ai_category"])
        if quiz_category:
            quiz_categories.add(quiz_category)
        is_perfect = total > 0 and score == total
        is_two_plus = total == 3 and score >= 2
        if is_perfect:
            perfect_quizzes += 1
            if zero_seen:
                perfect_after_zero = True
            current_perfect += 1
        else:
            current_perfect = 0
        if score == 0:
            zero_quiz = True
            zero_seen = True
        if is_two_plus:
            current_two_plus += 1
        else:
            current_two_plus = 0
        perfect_quiz_streak = max(perfect_quiz_streak, current_perfect)
        two_plus_quiz_streak = max(two_plus_quiz_streak, current_two_plus)

    max_daily_reads = max(daily_reads.values(), default=0)
    max_daily_quizzes = max(daily_quizzes.values(), default=0)
    days_all_read_goals = sum(1 for count in daily_reads.values() if count >= 18)
    days_any_goal = sum(
        1 for day_key in set(daily_reads) | set(daily_quizzes)
        if daily_reads.get(day_key, 0) >= 3 or daily_quizzes.get(day_key, 0) >= 1
    )
    double_duty_days = sum(
        1 for day_key in set(daily_reads) | set(daily_quizzes)
        if daily_reads.get(day_key, 0) >= 18 and daily_quizzes.get(day_key, 0) >= 3
    )
    human_index = int(articles >= 100 and len(all_sources) >= 10)

    unlocked_count = conn.execute(
        "SELECT COUNT(*) FROM achievement_unlocks WHERE visitor_id = ?", (visitor_id,)
    ).fetchone()[0]

    return {
        "articles": articles,
        "quizzes": quizzes,
        "perfect_quizzes": perfect_quizzes,
        "zero_quiz": int(zero_quiz),
        "perfect_after_zero": int(perfect_after_zero),
        "two_plus_quiz_streak": two_plus_quiz_streak,
        "perfect_quiz_streak": perfect_quiz_streak,
        "quiz_categories": len(quiz_categories),
        "categories": categories_read,
        "foreign_affairs": category_counts.get("foreign_affairs", 0),
        "india": category_counts.get("india", 0),
        "science": category_counts.get("science", 0),
        "technology": category_counts.get("technology", 0),
        "art_culture": category_counts.get("art_culture", 0),
        "oddities": category_counts.get("oddities", 0),
        "sources": len(all_sources),
        "max_source_articles": max_source_articles,
        "category_with_multiple_sources": category_with_multiple_sources,
        "max_sources_per_category": max_sources_per_category,
        "max_category_reads": max_category_reads,
        "categories_10plus": categories_10plus,
        "streak": longest_streak,
        "three_read_streak": three_read_streak,
        "max_daily_reads": max_daily_reads,
        "max_daily_quizzes": max_daily_quizzes,
        "max_daily_categories": max_daily_categories,
        "max_daily_sources": max_daily_sources,
        "max_daily_oddities": max_daily_oddities,
        "max_daily_category_reads": max_daily_category_reads,
        "days_five_categories": days_five_categories,
        "days_all_categories": days_all_categories,
        "science_tech_nature_day": science_tech_nature_day,
        "culture_india_foreign_day": culture_india_foreign_day,
        "days_all_read_goals": days_all_read_goals,
        "double_duty_days": double_duty_days,
        "days_any_goal": days_any_goal,
        "night_owl": int(night_owl),
        "early_bird": int(early_bird),
        "breaking_read": int(breaking_read),
        "lunch_break": int(lunch_break),
        "commuter_days": len(commuter_days),
        "midnight_days": len(midnight_days),
        "consecutive_weekends": consecutive_weekends,
        "max_sunday_reads": max_sunday_reads,
        "max_month_read_days": max_month_read_days,
        "read_days": read_days,
        "days_five_reads": days_five_reads,
        "archive_articles": archive_articles,
        "week_old_articles": week_old_articles,
        "breaking_24h": breaking_24h,
        "reverse_alpha_categories": reverse_alpha_categories,
        "newsroom_day": newsroom_day,
        "human_index": human_index,
        "unlocked_others": unlocked_count,
    }


def evaluate_achievements(conn, visitor_id):
    """Unlock earned achievements and award their configured XP exactly once."""
    # A legacy Final Piece unlock may have been earned against the old 50-sticker
    # collection. Keep it only if all 100 other achievements are now unlocked.
    legacy_final_piece = conn.execute(
        "SELECT 1 FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id = 'the-final-piece'",
        (visitor_id,),
    ).fetchone()
    if legacy_final_piece:
        other_unlocks = conn.execute(
            "SELECT COUNT(*) FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id <> 'the-final-piece'",
            (visitor_id,),
        ).fetchone()[0]
        if other_unlocks < 100:
            conn.execute(
                "DELETE FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id = 'the-final-piece'",
                (visitor_id,),
            )
            conn.execute(
                "DELETE FROM xp_transactions WHERE visitor_id = ? AND reason = 'achievement' AND reference_id = 'the-final-piece'",
                (visitor_id,),
            )
    metrics = get_achievement_metrics(conn, visitor_id)
    now = datetime.now(timezone.utc).isoformat()
    # First unlock every achievement driven directly by reading/quiz metrics.
    for achievement in ACHIEVEMENTS:
        metric = achievement['metric']
        if metric == 'unlocked_others':
            continue
        if metrics.get(metric, 0) >= achievement['target']:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO achievement_unlocks
                   (visitor_id, achievement_id, unlocked_at) VALUES (?, ?, ?)""",
                (visitor_id, achievement['id'], now),
            )
            if cursor.rowcount == 1:
                conn.execute(
                    """INSERT OR IGNORE INTO xp_transactions
                       (visitor_id, amount, reason, reference_id, created_at)
                       VALUES (?, ?, 'achievement', ?, ?)""",
                    (visitor_id, achievement['xp'], achievement['id'], now),
                )

    # Then evaluate collection milestones after the other stickers have been
    # unlocked. Two passes handle the dependency between The Final Piece and
    # The Collector's Collector without making readers refresh the page twice.
    for _ in range(2):
        for achievement in ACHIEVEMENTS:
            if achievement['metric'] != 'unlocked_others':
                continue
            unlocked_count = conn.execute(
                "SELECT COUNT(*) FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id <> ?",
                (visitor_id, achievement['id']),
            ).fetchone()[0]
            if unlocked_count >= achievement['target']:
                cursor = conn.execute(
                    """INSERT OR IGNORE INTO achievement_unlocks
                       (visitor_id, achievement_id, unlocked_at) VALUES (?, ?, ?)""",
                    (visitor_id, achievement['id'], now),
                )
                if cursor.rowcount == 1:
                    conn.execute(
                        """INSERT OR IGNORE INTO xp_transactions
                           (visitor_id, amount, reason, reference_id, created_at)
                           VALUES (?, ?, 'achievement', ?, ?)""",
                        (visitor_id, achievement['xp'], achievement['id'], now),
                    )

    unlocked_rows = conn.execute(
        "SELECT achievement_id, unlocked_at FROM achievement_unlocks WHERE visitor_id = ?",
        (visitor_id,),
    ).fetchall()
    unlocked = {row['achievement_id']: row['unlocked_at'] for row in unlocked_rows}
    # Refresh the aggregate so the completionist achievements can display current progress.
    metrics['unlocked_others'] = len(unlocked)
    cards = []
    for achievement in ACHIEVEMENTS:
        is_unlocked = achievement['id'] in unlocked
        metric = achievement['metric']
        current = metrics.get(metric, 0)
        if metric == 'unlocked_others':
            current = sum(1 for key in unlocked if key != achievement['id'])
        secret_locked = achievement.get('secret', False) and not is_unlocked
        cards.append({
            **achievement,
            'unlocked': is_unlocked,
            'unlocked_at': unlocked.get(achievement['id']),
            'display_name': '???' if secret_locked else achievement['name'],
            'display_description': achievement.get('hint', 'A secret achievement. Keep exploring!') if secret_locked else achievement['description'],
            'is_secret_locked': secret_locked,
            'progress': min(int(current), int(achievement['target'])) if not secret_locked else None,
            'progress_target': achievement['target'] if not secret_locked else None,
        })
    total_xp = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM xp_transactions WHERE visitor_id = ?",
        (visitor_id,),
    ).fetchone()[0]
    return cards, len(unlocked), total_xp


def get_current_edition_goal_period(conn):
    """Return the latest edition's stable reset key and publication timestamp."""
    edition = conn.execute(
        """SELECT id, edition_date, created_at
           FROM editions
           ORDER BY edition_date DESC
           LIMIT 1"""
    ).fetchone()
    if edition is None:
        # Keep the goals usable before the first edition has been published.
        today = current_newsflash_day().isoformat()
        return {"key": f"unpublished:{today}", "created_at": None, "edition_date": today}
    return {
        "key": f"edition:{edition['id']}",
        "created_at": edition["created_at"],
        "edition_date": edition["edition_date"],
    }


def get_edition_read_count(conn, visitor_id, edition_period):
    """Count distinct stories first opened from the currently published edition."""
    if not edition_period["created_at"]:
        return 0
    return conn.execute(
        """SELECT COUNT(DISTINCT ea.article_id)
           FROM edition_articles ea
           JOIN visitor_articles va
             ON va.article_id = ea.article_id AND va.visitor_id = ?
           WHERE ea.edition_id = (
               SELECT id FROM editions ORDER BY edition_date DESC LIMIT 1
           )
             AND va.first_clicked_at >= ?""",
        (visitor_id, edition_period["created_at"]),
    ).fetchone()[0]


def get_edition_quiz_count(conn, visitor_id, edition_period):
    """Count quizzes completed for stories in the current edition after publication."""
    if not edition_period["created_at"]:
        return 0
    return conn.execute(
        """SELECT COUNT(DISTINCT qa.article_id)
           FROM quiz_attempts qa
           JOIN edition_articles ea ON ea.article_id = qa.article_id
           WHERE qa.visitor_id = ?
             AND ea.edition_id = (
                 SELECT id FROM editions ORDER BY edition_date DESC LIMIT 1
             )
             AND qa.completed_at >= ?""",
        (visitor_id, edition_period["created_at"]),
    ).fetchone()[0]


def build_daily_missions(conn, visitor_id, period):
    """Build five edition-stable missions from current-edition reads and quiz attempts."""
    if not period["key"].startswith("edition:"):
        return []
    edition_id = int(period["key"].split(":")[1])
    aliases = {"art & culture":"art_culture", "art and culture":"art_culture", "foreign affairs":"foreign_affairs", "world":"foreign_affairs"}
    display = {"art_culture":"Art & Culture", "foreign_affairs":"World", "india":"India", "science":"Science", "technology":"Technology", "business":"Business", "health":"Health", "nature":"Nature", "oddities":"Oddities", "general":"General"}
    rows = conn.execute("SELECT LOWER(TRIM(COALESCE(a.ai_category,''))) AS category, COUNT(*) AS amount FROM edition_articles ea JOIN articles a ON a.id=ea.article_id WHERE ea.edition_id=? GROUP BY category", (edition_id,)).fetchall()
    categories = {}
    for row in rows:
        raw = row["category"]
        key = aliases.get(raw, raw.replace(" ", "_").replace("&", "and"))
        if key and raw: categories[key] = categories.get(key, 0) + int(row["amount"])
    eligible = sorted(key for key, amount in categories.items() if amount >= 2)
    rng = random.Random(edition_id * 7919 + 20261209)
    focus = rng.choice(eligible) if eligible else None
    variety_target = min(3, len(categories))
    selected = [
        {"key":"mission_read_3", "label":"Morning Briefing", "description":"Read 3 articles", "kind":"read", "target":3, "reward":25, "unit":"articles"},
        {"key":"mission_variety_3", "label":"Variety Pack", "description":"Read articles from " + str(variety_target) + " different categories", "kind":"variety", "target":max(1, variety_target), "reward":30, "unit":"categories"},
        {"key":"mission_quiz_1", "label":"Fact Checker", "description":"Complete an article quiz", "kind":"quiz", "target":1, "reward":25, "unit":"quizzes"}
    ]
    wildcard = [
        {"key":"mission_read_5", "label":"News Junkie", "description":"Read 5 articles", "kind":"read", "target":5, "reward":35, "unit":"articles"},
        {"key":"mission_quiz_2", "label":"Quiz Whiz", "description":"Complete 2 article quizzes", "kind":"quiz", "target":2, "reward":35, "unit":"quizzes"}
    ]
    if focus:
        name = display.get(focus, focus.replace("_", " ").title())
        wildcard.append({"key":"mission_category_"+focus, "label":name+" Special", "description":"Read 2 "+name+" articles", "kind":"category", "category":focus, "target":2, "reward":30, "unit":"articles"})
    rng.shuffle(wildcard)
    selected.extend(wildcard[:2])
    read_rows = conn.execute("SELECT a.ai_category FROM edition_articles ea JOIN visitor_articles va ON va.article_id=ea.article_id AND va.visitor_id=? JOIN articles a ON a.id=ea.article_id WHERE ea.edition_id=? AND va.first_clicked_at>=?", (visitor_id, edition_id, period["created_at"])).fetchall() if period.get("created_at") else []
    read_categories, category_reads = set(), {}
    for row in read_rows:
        raw = (row["ai_category"] or "").strip().casefold()
        key = aliases.get(raw, raw.replace(" ", "_").replace("&", "and"))
        if key:
            read_categories.add(key)
            category_reads[key] = category_reads.get(key, 0) + 1
    read_count = len(read_rows)
    quiz_count = get_edition_quiz_count(conn, visitor_id, period)
    claimed_rows = conn.execute("SELECT reference_id FROM xp_transactions WHERE visitor_id=? AND reason='daily_goal' AND reference_id LIKE ?", (visitor_id, period["key"]+":mission_%")).fetchall()
    claimed = {row["reference_id"] for row in claimed_rows}
    result = []
    for goal in selected:
        if goal["kind"] == "read": progress = read_count
        elif goal["kind"] == "variety": progress = len(read_categories)
        elif goal["kind"] == "quiz": progress = quiz_count
        else: progress = category_reads.get(goal["category"], 0)
        is_claimed = period["key"]+":"+goal["key"] in claimed
        result.append({**goal, "progress":min(progress,goal["target"]), "completed":progress>=goal["target"], "claimed":is_claimed, "claimable":progress>=goal["target"] and not is_claimed})
    return result

def build_daily_stats(conn, visitor_id, requested_month=None):
    """Build edition-based goals plus calendar-based reading history and streaks."""
    now = datetime.now(IST)
    today = now.date()
    period = get_current_edition_goal_period(conn)
    period_key = period["key"]

    month_start = today.replace(day=1)
    if requested_month:
        try:
            year_text, month_text = requested_month.split("-", 1)
            requested = date(int(year_text), int(month_text), 1)
            # Do not expose future months as reading history.
            if requested <= month_start:
                month_start = requested
        except (TypeError, ValueError):
            pass

    next_month = (
        date(month_start.year + 1, 1, 1)
        if month_start.month == 12
        else date(month_start.year, month_start.month + 1, 1)
    )
    month_end = next_month - timedelta(days=1)

    # Keep the calendar and streaks tied to IST dates; only the goal meter
    # follows the currently published edition.
    day_counts = get_daily_read_counts(conn, visitor_id)
    today_count = get_edition_read_count(conn, visitor_id, period)

    calendar_days = []
    calendar_day = month_start
    while calendar_day <= month_end:
        count = day_counts.get(calendar_day.isoformat(), 0)
        calendar_days.append({
            "date": calendar_day.isoformat(),
            "articles_read": count,
            "goal_completed": count >= 3,
            "all_goals_completed": count >= 18,
            "is_today": calendar_day == today,
        })
        calendar_day += timedelta(days=1)

    quizzes_today = get_edition_quiz_count(conn, visitor_id, period)
    quiz_claim_rows = conn.execute(
        "SELECT reference_id FROM xp_transactions WHERE visitor_id = ? AND reason = 'daily_goal' AND reference_id LIKE ?",
        (visitor_id, f"{period_key}:quiz_%"),
    ).fetchall()
    quiz_claimed = {row["reference_id"] for row in quiz_claim_rows}
    quiz_goals = []
    for goal in QUIZ_DAILY_GOALS:
        completed = quizzes_today >= goal["target"]
        claimed = f"{period_key}:{goal['key']}" in quiz_claimed
        quiz_goals.append({**goal, "completed": completed, "claimed": claimed, "claimable": completed and not claimed})

    missions = build_daily_missions(conn, visitor_id, period)

    return {
        "timezone": "Asia/Kolkata",
        "today": today.isoformat(),
        "edition_key": period_key,
        "edition_date": period["edition_date"],
        "quizzes_completed_today": quizzes_today,
        "mission_goals": missions,
        "missions_completed": sum(1 for mission in missions if mission["completed"]),
        "missions_total": len(missions),
        **get_daily_goal_state(conn, visitor_id, today_count, period_key),
        **calculate_reading_streaks(day_counts, today),
        "calendar": {
            "month": month_start.strftime("%Y-%m"),
            "days": calendar_days,
        },
    }


# ========================================
# ACCOUNT AUTHENTICATION
# ========================================

AUTH_TOKEN_LIFETIME = timedelta(hours=24)


def hash_auth_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def send_account_email(recipient, subject, html):
    """Send transactional email through Resend; credentials stay in Railway variables."""
    api_key = os.environ.get("RESEND_API_KEY")
    sender = os.environ.get("MAIL_FROM")
    if not api_key or not sender:
        app.logger.error("Email is not configured: set RESEND_API_KEY and MAIL_FROM.")
        return False
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"from": sender, "to": [recipient], "subject": subject, "html": html},
            timeout=15,
        )
        response.raise_for_status()
        return True
    except requests.RequestException:
        app.logger.exception("Could not send NEWSFLASH account email")
        return False


def build_streak_email(email_type, username, current_streak=0, articles_remaining=1):
    """Render one of the NEWSFLASH streak email designs."""
    templates = {
        "at_risk": {
            "subject": "Your NEWSFLASH streak is waiting",
            "eyebrow": "A LITTLE NUDGE FROM THE NEWSROOM",
            "headline": "DON'T LET THE STREAK GO COLD.",
            "message": "You've built a reading streak. Give it a little attention today to keep it going.",
            "detail": f"You're on a <strong>{current_streak}-day streak</strong>. Read {articles_remaining} more unique {'story' if articles_remaining == 1 else 'stories'} today to keep it alive.",
            "button": "OPEN TODAY'S EDITION",
        },
        "one_away": {
            "subject": "One more story. Keep your streak alive.",
            "eyebrow": "YOU'RE SO CLOSE",
            "headline": "ONE MORE STORY!",
            "message": "The finish line is practically waving at you. You're nearly done with today's reading goal.",
            "detail": f"Just <strong>{articles_remaining} more {'story' if articles_remaining == 1 else 'stories'}</strong> to keep your {current_streak}-day streak alive.",
            "button": "READ ONE MORE",
        },
        "milestone": {
            "subject": f"{current_streak} days informed. That's a streak!",
            "eyebrow": "EXTRA! EXTRA! READ ALL ABOUT IT!",
            "headline": f"{current_streak} DAYS INFORMED!",
            "message": "That's a whole run of showing up, staying curious, and keeping up with a wonderfully weird world.",
            "detail": "Your next edition is waiting. Here's to the next milestone.",
            "button": "BACK TO NEWSFLASH",
        },
    }
    config = templates.get(email_type)
    if not config:
        raise ValueError("Unknown streak email type")
    return config, render_template(
        "emails/streak.html",
        username=username,
        current_streak=current_streak,
        email_type=email_type,
        **config,
    )


@app.get("/email/streak-headline.png")
def streak_email_headline():
    """Serve a Gmail-compatible PNG headline rendered with the NEWSFLASH display font."""
    email_type = request.args.get("type", "milestone")
    if email_type not in {"at_risk", "one_away", "milestone"}:
        abort(404)
    try:
        streak = max(0, min(9999, int(request.args.get("streak", "0"))))
    except (TypeError, ValueError):
        abort(400)

    lines = {
        "at_risk": ("DON'T LET THE", "STREAK GO COLD."),
        "one_away": ("ONE MORE", "STORY!"),
        "milestone": (f"{streak} DAYS", "INFORMED!"),
    }[email_type]

    # Lilita One is open-licensed. Cache its TTF in-process after the first request.
    global _STREAK_EMAIL_FONT_BYTES
    if "_STREAK_EMAIL_FONT_BYTES" not in globals() or _STREAK_EMAIL_FONT_BYTES is None:
        font_url = "https://raw.githubusercontent.com/google/fonts/main/ofl/lilitaone/LilitaOne-Regular.ttf"
        try:
            response = requests.get(font_url, timeout=8)
            response.raise_for_status()
            _STREAK_EMAIL_FONT_BYTES = response.content
        except requests.RequestException:
            # Keep the image available if the font host is temporarily unreachable.
            _STREAK_EMAIL_FONT_BYTES = (BASE_DIR / "static" / "fonts" / "futura.ttf").read_bytes()

    image = Image.new("RGB", (1040, 270), "#fffaf0")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(BytesIO(_STREAK_EMAIL_FONT_BYTES), 108)
    while max(draw.textbbox((0, 0), line, font=font)[2] for line in lines) > 990:
        font = ImageFont.truetype(BytesIO(_STREAK_EMAIL_FONT_BYTES), font.size - 4)

    line_height = 116
    total_height = line_height * 2
    top = (270 - total_height) // 2
    for index, line in enumerate(lines):
        bounds = draw.textbbox((0, 0), line, font=font, stroke_width=1)
        x = (1040 - (bounds[2] - bounds[0])) // 2
        y = top + index * line_height - bounds[1]
        draw.text((x + 5, y + 6), line, font=font, fill="#d7c8b2", stroke_width=2, stroke_fill="#d7c8b2")
        draw.text((x, y), line, font=font, fill="#171717", stroke_width=1, stroke_fill="#171717")

    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "image/png"
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


@app.get("/email/streak-brand.png")
def streak_email_brand():
    """Serve the NEWSFLASH masthead as a Gmail-compatible image."""
    global _STREAK_EMAIL_LILITA_BYTES, _STREAK_EMAIL_FREDOKA_BYTES
    if "_STREAK_EMAIL_LILITA_BYTES" not in globals() or _STREAK_EMAIL_LILITA_BYTES is None:
        try:
            response = requests.get(
                "https://raw.githubusercontent.com/google/fonts/main/ofl/lilitaone/LilitaOne-Regular.ttf",
                timeout=8,
            )
            response.raise_for_status()
            _STREAK_EMAIL_LILITA_BYTES = response.content
        except requests.RequestException:
            _STREAK_EMAIL_LILITA_BYTES = (BASE_DIR / "static" / "fonts" / "futura.ttf").read_bytes()
    if "_STREAK_EMAIL_FREDOKA_BYTES" not in globals() or _STREAK_EMAIL_FREDOKA_BYTES is None:
        try:
            response = requests.get(
                "https://raw.githubusercontent.com/google/fonts/main/ofl/fredoka/Fredoka%5Bwdth%2Cwght%5D.ttf",
                timeout=8,
            )
            response.raise_for_status()
            _STREAK_EMAIL_FREDOKA_BYTES = response.content
        except requests.RequestException:
            _STREAK_EMAIL_FREDOKA_BYTES = (BASE_DIR / "static" / "fonts" / "futura.ttf").read_bytes()

    image = Image.new("RGB", (1040, 300), "#fffaf0")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((110, 8, 930, 190), radius=92, fill="#ff9b45",
                           outline="#171717", width=8)

    logo_font = ImageFont.truetype(BytesIO(_STREAK_EMAIL_LILITA_BYTES), 132)
    logo = "NEWSFLASH"
    bounds = draw.textbbox((0, 0), logo, font=logo_font)
    logo_x = (1040 - (bounds[2] - bounds[0])) // 2
    logo_y = 91 - (bounds[1] + bounds[3]) // 2
    draw.text((logo_x, logo_y), logo, font=logo_font, fill="#171717")

    tagline_font = ImageFont.truetype(BytesIO(_STREAK_EMAIL_FREDOKA_BYTES), 39)
    try:
        axes = tagline_font.get_variation_axes()
        values = [axis.get("default", 100) for axis in axes]
        for index, axis in enumerate(axes):
            if axis.get("name", "").lower() in {"weight", "wght"}:
                values[index] = 600
        tagline_font.set_variation_by_axes(values)
    except (AttributeError, OSError, ValueError):
        pass
    tagline = "THE WORLD IS WEIRD. STAY INFORMED."
    tracking = 5
    widths = [draw.textlength(char, font=tagline_font) for char in tagline]
    total_width = sum(widths) + tracking * (len(tagline) - 1)
    x = (1040 - total_width) / 2
    y_bounds = draw.textbbox((0, 0), tagline, font=tagline_font)
    y = 238 - (y_bounds[1] + y_bounds[3]) / 2
    for char, char_width in zip(tagline, widths):
        draw.text((round(x), round(y)), char, font=tagline_font, fill="#171717")
        x += char_width + tracking

    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "image/png"
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


def create_auth_token(conn, user_id, purpose):
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    conn.execute(
        "DELETE FROM account_tokens WHERE user_id = ? AND purpose = ?",
        (user_id, purpose),
    )
    conn.execute(
        "INSERT INTO account_tokens (token_hash, user_id, purpose, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
        (hash_auth_token(token), user_id, purpose,
         (now + AUTH_TOKEN_LIFETIME).isoformat(), now.isoformat()),
    )
    return token


def account_email_link(endpoint, token):
    base = os.environ.get("PUBLIC_BASE_URL", request.url_root.rstrip("/"))
    return base.rstrip("/") + url_for(endpoint, token=token)


def merge_guest_progress(conn, guest_id, account_visitor_id):
    """Merge a device's anonymous history into the account's canonical visitor row."""
    if not guest_id or guest_id == account_visitor_id:
        return
    guest = conn.execute(
        "SELECT visitor_id FROM visitors WHERE visitor_id = ?", (guest_id,)
    ).fetchone()
    if not guest:
        return

    conn.execute("""
        INSERT INTO article_clicks (visitor_id, article_id, clicked_at)
        SELECT ?, article_id, clicked_at FROM article_clicks WHERE visitor_id = ?
    """, (account_visitor_id, guest_id))
    conn.execute("""
        INSERT OR IGNORE INTO visitor_articles (visitor_id, article_id, first_clicked_at)
        SELECT ?, article_id, first_clicked_at FROM visitor_articles WHERE visitor_id = ?
    """, (account_visitor_id, guest_id))
    conn.execute("""
        INSERT OR IGNORE INTO xp_transactions (visitor_id, amount, reason, reference_id, created_at)
        SELECT ?, amount, reason, reference_id, created_at FROM xp_transactions WHERE visitor_id = ?
    """, (account_visitor_id, guest_id))
    conn.execute("""
        INSERT OR IGNORE INTO quiz_attempts
            (visitor_id, article_id, score, total, completed_at)
        SELECT ?, article_id, score, total, completed_at
        FROM quiz_attempts WHERE visitor_id = ?
    """, (account_visitor_id, guest_id))
    conn.execute("""
        INSERT OR IGNORE INTO achievement_unlocks (visitor_id, achievement_id, unlocked_at)
        SELECT ?, achievement_id, unlocked_at
        FROM achievement_unlocks WHERE visitor_id = ?
    """, (account_visitor_id, guest_id))
    conn.execute("""
        INSERT INTO quiz_generation_usage (visitor_id, usage_date, count)
        SELECT ?, usage_date, count FROM quiz_generation_usage WHERE visitor_id = ?
        ON CONFLICT(visitor_id, usage_date) DO UPDATE
        SET count = MIN(10, quiz_generation_usage.count + excluded.count)
    """, (account_visitor_id, guest_id))

    # A guest who signs in is no longer an anonymous visitor in impact
    # statistics. Preserve their historical page hits, but reclassify them.
    conn.execute(
        "UPDATE site_page_visits SET is_registered = 1 WHERE visitor_id = ?",
        (guest_id,),
    )

    conn.execute("DELETE FROM achievement_unlocks WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM quiz_attempts WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM quiz_generation_usage WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM article_clicks WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM visitor_articles WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM xp_transactions WHERE visitor_id = ?", (guest_id,))
    conn.execute("DELETE FROM visitors WHERE visitor_id = ?", (guest_id,))


def auth_csrf_token():
    if "auth_csrf" not in session:
        session["auth_csrf"] = secrets.token_urlsafe(24)
    return session["auth_csrf"]


def valid_auth_csrf():
    supplied = request.form.get("csrf_token", "")
    expected = session.get("auth_csrf", "")
    return bool(supplied and expected and secrets.compare_digest(supplied, expected))


@app.context_processor
def inject_account_context():
    return {
        "authenticated_user": getattr(g, "authenticated_user", None),
        "auth_csrf_token": auth_csrf_token,
        "dopamine_enabled": DOPAMINE_ENABLED,
    }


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

            CREATE TABLE IF NOT EXISTS site_page_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                is_registered INTEGER NOT NULL DEFAULT 0,
                visited_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS visitor_cosmetics (
                visitor_id TEXT PRIMARY KEY REFERENCES visitors(visitor_id) ON DELETE CASCADE,
                nameplate_id TEXT NOT NULL DEFAULT 'classic-gold',
                name_color_id TEXT NOT NULL DEFAULT 'gold',
                avatar_id TEXT NOT NULL DEFAULT 'default',
                profile_icon_id TEXT NOT NULL DEFAULT 'none',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                username TEXT COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                primary_visitor_id TEXT NOT NULL UNIQUE,
                email_verified_at TEXT,
                auth_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                FOREIGN KEY (primary_visitor_id) REFERENCES visitors(visitor_id)
            );

            CREATE TABLE IF NOT EXISTS account_tokens (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                purpose TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reader_suggestions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL,
                submission_hash TEXT NOT NULL,
                article_url TEXT,
                verdict TEXT NOT NULL,
                explanation TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(visitor_id, submission_hash)
            );
            CREATE INDEX IF NOT EXISTS idx_reader_suggestions_visitor_date
                ON reader_suggestions(visitor_id, created_at);

            CREATE TABLE IF NOT EXISTS streak_milestone_emails (
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id) ON DELETE CASCADE,
                milestone_days INTEGER NOT NULL,
                sent_at TEXT NOT NULL,
                PRIMARY KEY (visitor_id, milestone_days)
            );

            CREATE TABLE IF NOT EXISTS streak_daily_emails (
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id) ON DELETE CASCADE,
                email_date TEXT NOT NULL,
                email_type TEXT NOT NULL CHECK (email_type IN ('at_risk', 'one_away')),
                sent_at TEXT NOT NULL,
                PRIMARY KEY (visitor_id, email_date, email_type)
            );
            CREATE INDEX IF NOT EXISTS idx_account_tokens_user_purpose
                ON account_tokens(user_id, purpose);

            CREATE TABLE IF NOT EXISTS article_quizzes (
                article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
                quiz_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                quiz_version INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS quiz_generation_usage (
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id),
                usage_date TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(visitor_id, usage_date)
            );

            CREATE TABLE IF NOT EXISTS quiz_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id),
                article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
                score INTEGER NOT NULL,
                total INTEGER NOT NULL,
                completed_at TEXT NOT NULL,
                UNIQUE(visitor_id, article_id)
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

            CREATE INDEX IF NOT EXISTS idx_visitor_articles_visitor_date
                ON visitor_articles(visitor_id, first_clicked_at);

            CREATE INDEX IF NOT EXISTS idx_clicks_article
                ON article_clicks(article_id);

            CREATE INDEX IF NOT EXISTS idx_clicks_date
                ON article_clicks(clicked_at);

            CREATE INDEX IF NOT EXISTS idx_clicks_visitor
                ON article_clicks(visitor_id);

            CREATE TABLE IF NOT EXISTS achievement_unlocks (
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id) ON DELETE CASCADE,
                achievement_id TEXT NOT NULL,
                unlocked_at TEXT NOT NULL,
                PRIMARY KEY (visitor_id, achievement_id)
            );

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
        # Upgrade existing databases: CREATE TABLE IF NOT EXISTS does not add
        # columns to an article_quizzes table that was created by an older release.
        quiz_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(article_quizzes)")
        }
        if "quiz_version" not in quiz_columns:
            conn.execute(
                "ALTER TABLE article_quizzes ADD COLUMN quiz_version INTEGER NOT NULL DEFAULT 1"
            )

        user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "username" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN username TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username COLLATE NOCASE) WHERE username IS NOT NULL")
        if "username_changed_at" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN username_changed_at TEXT")

        # One-time reset for the account-system relaunch: clear all old profiles,
        # XP, achievements and cosmetic state while preserving articles and sources.
        conn.execute("CREATE TABLE IF NOT EXISTS app_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        if not conn.execute("SELECT 1 FROM app_migrations WHERE name = 'account_system_reset_2026_12'").fetchone():
            for table in ("quiz_attempts", "quiz_generation_usage", "achievement_unlocks", "xp_transactions", "visitor_articles", "visitor_cosmetics", "article_clicks"):
                conn.execute(f"DELETE FROM {table}")
            conn.execute("DELETE FROM account_tokens")
            conn.execute("DELETE FROM users")
            conn.execute("UPDATE visitors SET display_name = NULL")
            conn.execute("INSERT INTO app_migrations(name, applied_at) VALUES (?, ?)", ("account_system_reset_2026_12", datetime.now(timezone.utc).isoformat()))

        # Saved stories deliberately store a metadata snapshot and have no
        # foreign key to articles: daily editions may purge old article rows.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS saved_articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_id TEXT NOT NULL REFERENCES visitors(visitor_id) ON DELETE CASCADE,
                article_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                source_names TEXT,
                summary TEXT,
                why_important TEXT,
                category TEXT,
                published_at TEXT,
                saved_at TEXT NOT NULL,
                UNIQUE(visitor_id, article_id)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_saved_articles_visitor_date
            ON saved_articles(visitor_id, saved_at DESC)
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

        # The Final Piece now represents completing the 100-sticker collection.
        # Revoke an old unlock if it was earned under the previous 50-sticker threshold.
        old_final_piece_rows = conn.execute(
            "SELECT visitor_id FROM achievement_unlocks WHERE achievement_id = 'the-final-piece'"
        ).fetchall()
        for row in old_final_piece_rows:
            other_unlocks = conn.execute(
                "SELECT COUNT(*) FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id <> 'the-final-piece'",
                (row["visitor_id"],),
            ).fetchone()[0]
            if other_unlocks < 100:
                conn.execute(
                    "DELETE FROM achievement_unlocks WHERE visitor_id = ? AND achievement_id = 'the-final-piece'",
                    (row["visitor_id"],),
                )
                conn.execute(
                    "DELETE FROM xp_transactions WHERE visitor_id = ? AND reason = 'achievement' AND reference_id = 'the-final-piece'",
                    (row["visitor_id"],),
                )

        # Keep previously awarded XP aligned with the current reward schedule.
        # This is safe to run at every startup and does not create new transactions.
        for achievement in ACHIEVEMENTS:
            conn.execute(
                "UPDATE xp_transactions SET amount = ? WHERE reason = 'achievement' AND reference_id = ?",
                (achievement["xp"], achievement["id"]),
            )

        # Earlier versions awarded a flat 5 XP for every quiz. Recalculate existing
        # quiz transactions from the server-recorded score so old progress is fair.
        conn.execute(
            """
            UPDATE xp_transactions
            SET amount = CASE (
                SELECT score FROM quiz_attempts
                WHERE quiz_attempts.visitor_id = xp_transactions.visitor_id
                  AND CAST(quiz_attempts.article_id AS TEXT) = xp_transactions.reference_id
            )
                WHEN 0 THEN 0
                WHEN 1 THEN 5
                WHEN 2 THEN 10
                WHEN 3 THEN 20
                ELSE 0
            END
            WHERE reason = 'article_quiz'
              AND EXISTS (
                SELECT 1 FROM quiz_attempts
                WHERE quiz_attempts.visitor_id = xp_transactions.visitor_id
                  AND CAST(quiz_attempts.article_id AS TEXT) = xp_transactions.reference_id
              )
            """
        )
        ensure_article_retention_schema(conn)

        # One-time launch boost: existing accounts below 500 XP receive
        # an additional 500 XP. The migration marker prevents repeat awards.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_migrations (
                migration_key TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)
        bonus_migration = conn.execute(
            "INSERT OR IGNORE INTO app_migrations (migration_key, applied_at) VALUES (?, ?)",
            ("launch_bonus_500_v1", datetime.now(timezone.utc).isoformat()),
        )
        if bonus_migration.rowcount == 1:
            conn.execute("""
                INSERT OR IGNORE INTO xp_transactions
                    (visitor_id, amount, reason, reference_id, created_at)
                SELECT u.primary_visitor_id, 500, 'welcome_bonus', 'launch_bonus_500_v1', ?
                FROM users u
                LEFT JOIN xp_transactions x ON x.visitor_id = u.primary_visitor_id
                GROUP BY u.id, u.primary_visitor_id
                HAVING COALESCE(SUM(x.amount), 0) < 500
            """, (datetime.now(timezone.utc).isoformat(),))

# Ensure tracking tables exist when Gunicorn starts the app.
initialise_tracking_database()



@app.context_processor
def inject_account_state():
    if getattr(g, "authenticated_user", None):
        has_account = True
    else:
        with get_db() as conn:
            has_account = conn.execute(
                "SELECT 1 FROM users WHERE primary_visitor_id = ?",
                (getattr(g, "visitor_id", ""),),
            ).fetchone() is not None
    return {"has_newsflash_account": has_account}


# ========================================
# ANONYMOUS VISITORS
# ========================================

@app.before_request
def identify_visitor():
    if request.endpoint == "static":
        return

    cookie_visitor_id = request.cookies.get(COOKIE_NAME)
    valid_cookie = bool(
        cookie_visitor_id
        and len(cookie_visitor_id) == 32
        and not any(c not in "0123456789abcdef" for c in cookie_visitor_id)
    )
    visitor_id = cookie_visitor_id if valid_cookie else secrets.token_hex(16)
    g.new_visitor = not valid_cookie
    g.force_visitor_cookie = not valid_cookie
    g.authenticated_user = None

    user_id = session.get("user_id")
    if user_id:
        with get_db() as conn:
            user = conn.execute(
                "SELECT id, email, username, primary_visitor_id, auth_version, email_verified_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if (not user or not user["email_verified_at"]
                    or user["auth_version"] != session.get("auth_version")):
                session.clear()
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO visitors (visitor_id, created_at) VALUES (?, ?)",
                    (visitor_id, datetime.now(timezone.utc).isoformat()),
                )
                merge_guest_progress(conn, visitor_id, user["primary_visitor_id"])
                visitor_id = user["primary_visitor_id"]
                g.force_visitor_cookie = cookie_visitor_id != visitor_id
                g.authenticated_user = {"id": user["id"], "email": user["email"], "username": user["username"]}

    g.visitor_id = visitor_id
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO visitors (visitor_id, created_at) VALUES (?, ?)",
            (visitor_id, datetime.now(timezone.utc).isoformat()),
        )
        if request.method == "GET" and request.endpoint not in {"static"} and not request.path.startswith("/api/"):
            conn.execute("INSERT INTO site_page_visits(visitor_id, is_registered, visited_at) VALUES (?, ?, ?)",
                         (visitor_id, int(bool(g.authenticated_user)), datetime.now(timezone.utc).isoformat()))
    # Anonymous visitors have no profile or public username.


@app.after_request
def save_visitor_cookie(response):
    if getattr(g, "new_visitor", False) or getattr(g, "force_visitor_cookie", False):
        response.set_cookie(
            COOKIE_NAME,
            g.visitor_id,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="Lax",
            secure=app.config["SESSION_COOKIE_SECURE"],
            path="/",
        )

    return response


# ========================================
# ACCOUNT ROUTES
# ========================================

@app.route("/account", methods=["GET", "POST"])
def account():
    if request.method == "GET":
        change_available, change_date = True, None
        if g.authenticated_user:
            with get_db() as conn:
                row = conn.execute("SELECT username_changed_at FROM users WHERE id = ?", (g.authenticated_user["id"],)).fetchone()
            if row and row["username_changed_at"]:
                last_change = datetime.fromisoformat(row["username_changed_at"])
                if last_change.tzinfo is None: last_change = last_change.replace(tzinfo=timezone.utc)
                next_change = last_change + timedelta(days=30)
                change_available = datetime.now(timezone.utc) >= next_change
                if not change_available: change_date = next_change.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
        return render_template("account.html", mode=request.args.get("mode", "login"), username_change_available=change_available, username_change_date=change_date)
    if not valid_auth_csrf():
        abort(400)

    action = request.form.get("action")
    if g.authenticated_user and action == "change_username":
        requested = normalise_username(request.form.get("username", ""))
        with get_db() as conn:
            row = conn.execute("SELECT username_changed_at FROM users WHERE id = ?", (g.authenticated_user["id"],)).fetchone()
            now_dt = datetime.now(timezone.utc)
            if row and row["username_changed_at"]:
                last_change = datetime.fromisoformat(row["username_changed_at"])
                if last_change.tzinfo is None: last_change = last_change.replace(tzinfo=timezone.utc)
                if now_dt < last_change + timedelta(days=30):
                    next_date = (last_change + timedelta(days=30)).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
                    flash(f"You can change your username again on {next_date}.", "error")
                    return redirect(url_for("account"))
            username, error = validate_username(requested, conn, exclude_user_id=g.authenticated_user["id"])
            if error:
                flash(error, "error")
                return redirect(url_for("account"))
            conn.execute("UPDATE users SET username = ?, username_changed_at = ? WHERE id = ?", (username, now_dt.isoformat(), g.authenticated_user["id"]))
        g.authenticated_user["username"] = username
        flash("Username updated! You can change it again in 30 days.", "success")
        return redirect(url_for("account"))

    if g.authenticated_user:
        flash("You are already signed in. Sign out before switching accounts.", "error")
        return redirect(url_for("account"))
    if action == "register":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        auto_username = request.form.get("username_mode", "auto") == "auto"
        requested_username = request.form.get("username", "")
        if len(email) > 254 or "@" not in email:
            flash("Enter a valid email address.", "error")
            return redirect(url_for("account", mode="register"))
        if len(password) < 10:
            flash("Your password must be at least 10 characters long.", "error")
            return redirect(url_for("account", mode="register"))
        if password != confirm:
            flash("Those passwords don't match.", "error")
            return redirect(url_for("account", mode="register"))

        now = datetime.now(timezone.utc).isoformat()
        with get_db() as conn:
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                flash("An account with that email already exists. Try signing in or resetting your password.", "error")
                return redirect(url_for("account"))
            username = generate_unique_username(conn) if auto_username else normalise_username(requested_username)
            if not auto_username:
                username, username_error = validate_username(username, conn)
                if username_error:
                    flash(username_error, "error")
                    return redirect(url_for("account", mode="register"))
            cursor = conn.execute(
                "INSERT INTO users (email, username, password_hash, primary_visitor_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (email, username, generate_password_hash(password, method="scrypt"), g.visitor_id, now),
            )
            user_id = cursor.lastrowid
            token = create_auth_token(conn, user_id, "verify_email")

        link = account_email_link("verify_email", token)
        sent = send_account_email(
            email,
            "Verify your NEWSFLASH account",
            f"<div style='font-family:Arial,sans-serif;line-height:1.6'><h2>Welcome to NEWSFLASH!</h2><p>Confirm your email address to secure your account and sync your reading progress across devices.</p><p><a href='{link}' style='display:inline-block;padding:12px 18px;background:#ff9b45;color:#171717;text-decoration:none;border:2px solid #171717;font-weight:bold'>Verify email address</a></p><p>This link expires in 24 hours. If you did not create this account, you can ignore this email.</p></div>",
        )
        if sent:
            flash("Account created! Check your inbox for the verification link.", "success")
        else:
            flash("Your account was created, but the verification email could not be sent. Configure RESEND_API_KEY and MAIL_FROM in Railway, then request another verification email.", "error")
        return redirect(url_for("account", mode="login"))

    if action == "login":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db() as conn:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not user or not check_password_hash(user["password_hash"], password):
                flash("Email or password is incorrect.", "error")
                return redirect(url_for("account"))
            if not user["email_verified_at"]:
                flash("Please verify your email before signing in. You can request a new verification link below.", "error")
                return redirect(url_for("account", mode="login"))
            merge_guest_progress(conn, g.visitor_id, user["primary_visitor_id"])
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["auth_version"] = user["auth_version"]
        g.visitor_id = user["primary_visitor_id"]
        g.force_visitor_cookie = True
        g.authenticated_user = {"id": user["id"], "email": user["email"], "username": user["username"]}
        return redirect(url_for("profile"))

    flash("Please try again.", "error")
    return redirect(url_for("account"))


@app.post("/internal/cron/streak-at-risk")
def send_at_risk_streak_emails():
    """Daily cron endpoint: nudge verified readers with an active streak who are still below two reads."""
    secret = os.environ.get("STREAK_EMAIL_CRON_SECRET", "")
    supplied = request.headers.get("Authorization", "")
    if not secret or not secrets.compare_digest(supplied, f"Bearer {secret}"):
        abort(404)

    today = current_newsflash_day()
    today_key = today.isoformat()
    sent = 0
    skipped = 0
    failed = 0

    with get_db() as conn:
        readers = conn.execute(
            """SELECT u.primary_visitor_id, u.email, u.username
               FROM users u
               WHERE u.email_verified_at IS NOT NULL"""
        ).fetchall()

    for reader in readers:
        visitor_id = reader["primary_visitor_id"]
        try:
            with get_db() as conn:
                day_counts = get_daily_read_counts(conn, visitor_id)
                today_count = day_counts.get(today_key, 0)
                streak = calculate_reading_streaks(day_counts, today)["current_streak"]
                if today_count >= 2 or streak <= 0:
                    skipped += 1
                    continue

                # Do not send an at-risk reminder if the reader already received
                # either daily nudge. The one-away email takes precedence.
                reservation = conn.execute(
                    """INSERT OR IGNORE INTO streak_daily_emails
                       (visitor_id, email_date, email_type, sent_at)
                       SELECT ?, ?, 'at_risk', ?
                       WHERE NOT EXISTS (
                           SELECT 1 FROM streak_daily_emails
                           WHERE visitor_id = ? AND email_date = ?
                       )""",
                    (visitor_id, today_key, datetime.now(timezone.utc).isoformat(),
                     visitor_id, today_key),
                )
                if reservation.rowcount != 1:
                    skipped += 1
                    continue

                config, html = build_streak_email(
                    "at_risk", reader["username"], current_streak=streak,
                    articles_remaining=max(1, 3 - today_count),
                )
                if send_account_email(reader["email"], config["subject"], html):
                    sent += 1
                else:
                    conn.execute(
                        "DELETE FROM streak_daily_emails WHERE visitor_id = ? AND email_date = ? AND email_type = 'at_risk'",
                        (visitor_id, today_key),
                    )
                    failed += 1
        except Exception:
            failed += 1
            app.logger.exception("Could not send at-risk streak email to a reader")

    return jsonify({"ok": True, "sent": sent, "skipped": skipped, "failed": failed})


@app.post("/profile/test-streak-email")
def send_test_streak_email():
    user_context = getattr(g, "authenticated_user", None)
    if not user_context or (user_context.get("username") or "").casefold() != "shloke":
        abort(404)
    if not valid_auth_csrf():
        abort(400)
    email_type = request.form.get("email_type", "at_risk")
    with get_db() as conn:
        user = conn.execute(
            "SELECT email, username, email_verified_at, primary_visitor_id FROM users WHERE id = ?",
            (user_context["id"],),
        ).fetchone()
    if not user or not user["email_verified_at"]:
        flash("Verify your account email before sending a test.", "error")
        return redirect(url_for("profile"))
    try:
        with get_db() as conn:
            day_counts = get_daily_read_counts(conn, user["primary_visitor_id"])
        current_streak = calculate_reading_streaks(
            day_counts, current_newsflash_day()
        )["current_streak"]
        articles_read_today = day_counts.get(current_newsflash_day().isoformat(), 0)
        config, html = build_streak_email(
            email_type,
            user["username"],
            current_streak=current_streak,
            articles_remaining=max(1, 3 - articles_read_today),
        )
    except ValueError:
        abort(400)
    if send_account_email(user["email"], "[TEST] " + config["subject"], html):
        flash(f"Test email sent to {user['email']}. Check your inbox.", "success")
    else:
        flash("The test email could not be sent. Check the Resend configuration in Railway.", "error")
    return redirect(url_for("profile"))


@app.route("/verify-email/<token>")
def verify_email(token):
    token_hash = hash_auth_token(token)
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        record = conn.execute(
            "SELECT t.user_id, t.expires_at, u.primary_visitor_id, u.auth_version, u.email, u.username FROM account_tokens t JOIN users u ON u.id = t.user_id WHERE t.token_hash = ? AND t.purpose = 'verify_email'",
            (token_hash,),
        ).fetchone()
        if not record or record["expires_at"] < now:
            flash("That verification link is invalid or has expired. Request a new one.", "error")
            return redirect(url_for("account"))
        conn.execute("UPDATE users SET email_verified_at = ? WHERE id = ?", (now, record["user_id"]))
        conn.execute("DELETE FROM account_tokens WHERE token_hash = ?", (token_hash,))
        merge_guest_progress(conn, g.visitor_id, record["primary_visitor_id"])
    session.clear()
    session.permanent = True
    session["user_id"] = record["user_id"]
    session["auth_version"] = record["auth_version"]
    g.visitor_id = record["primary_visitor_id"]
    g.force_visitor_cookie = True
    g.authenticated_user = {"id": record["user_id"], "email": record["email"], "username": record["username"]}
    flash("Email verified! Your NEWSFLASH account is ready.", "success")
    return redirect(url_for("profile"))


@app.route("/resend-verification", methods=["POST"])
def resend_verification():
    if not valid_auth_csrf():
        abort(400)
    email = request.form.get("email", "").strip().lower()
    with get_db() as conn:
        user = conn.execute("SELECT id, email_verified_at FROM users WHERE email = ?", (email,)).fetchone()
        if user and not user["email_verified_at"]:
            token = create_auth_token(conn, user["id"], "verify_email")
            link = account_email_link("verify_email", token)
            send_account_email(email, "Verify your NEWSFLASH account", f"<p>Verify your NEWSFLASH account: <a href='{link}'>Confirm email address</a></p><p>This link expires in 24 hours.</p>")
    flash("If an unverified account exists for that address, a new verification email has been sent.", "success")
    return redirect(url_for("account"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        return render_template("account.html", mode="forgot")
    if not valid_auth_csrf():
        abort(400)
    email = request.form.get("email", "").strip().lower()
    with get_db() as conn:
        user = conn.execute("SELECT id FROM users WHERE email = ? AND email_verified_at IS NOT NULL", (email,)).fetchone()
        if user:
            token = create_auth_token(conn, user["id"], "reset_password")
            link = account_email_link("reset_password", token)
            send_account_email(email, "Reset your NEWSFLASH password", f"<p>We received a request to reset your NEWSFLASH password.</p><p><a href='{link}'>Choose a new password</a></p><p>This link expires in 24 hours. If you did not request this, ignore this email.</p>")
    flash("If a verified account exists for that address, a password-reset email has been sent.", "success")
    return redirect(url_for("account"))


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    token_hash = hash_auth_token(token)
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        record = conn.execute("SELECT user_id, expires_at FROM account_tokens WHERE token_hash = ? AND purpose = 'reset_password'", (token_hash,)).fetchone()
    if not record or record["expires_at"] < now:
        flash("That password-reset link is invalid or has expired.", "error")
        return redirect(url_for("account"))
    if request.method == "GET":
        return render_template("account.html", mode="reset", reset_token=token)
    if not valid_auth_csrf():
        abort(400)
    password = request.form.get("password", "")
    confirm = request.form.get("confirm_password", "")
    if len(password) < 10 or password != confirm:
        flash("Use a password of at least 10 characters and make sure both entries match.", "error")
        return redirect(url_for("reset_password", token=token))
    with get_db() as conn:
        conn.execute("UPDATE users SET password_hash = ?, auth_version = auth_version + 1 WHERE id = ?", (generate_password_hash(password, method="scrypt"), record["user_id"]))
        conn.execute("DELETE FROM account_tokens WHERE user_id = ?", (record["user_id"],))
    session.clear()
    flash("Your password has been changed. Please sign in again.", "success")
    return redirect(url_for("account"))


@app.route("/logout", methods=["POST"])
def logout():
    if not valid_auth_csrf():
        abort(400)
    session.clear()
    fresh_id = secrets.token_hex(16)
    with get_db() as conn:
        conn.execute("INSERT INTO visitors (visitor_id, created_at) VALUES (?, ?)", (fresh_id, datetime.now(timezone.utc).isoformat()))
    g.visitor_id = fresh_id
    g.force_visitor_cookie = True
    g.authenticated_user = None
    flash("You have been signed out.", "success")
    return redirect(url_for("index"))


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

        # Repair a short edition during page retrieval as well as in the worker,
        # so readers do not remain stuck with fewer than 25 stories between cycles.
        current_count = conn.execute(
            "SELECT COUNT(*) FROM edition_articles WHERE edition_id = ?",
            (edition["id"],),
        ).fetchone()[0]
        missing = max(0, 25 - current_count)
        if missing:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=36)).isoformat()
            candidates = conn.execute(
                """SELECT a.id, COALESCE(a.ai_score, a.ai_screen_score, 5.0) AS score,
                          COALESCE(a.ai_reason, 'Selected for relevance and recency.') AS reason
                   FROM articles a
                   WHERE a.first_seen_at >= ?
                     AND NOT EXISTS (
                         SELECT 1 FROM edition_articles old_ea
                         JOIN editions old_e ON old_e.id = old_ea.edition_id
                         WHERE old_ea.article_id = a.id
                           AND old_e.edition_date >= date(?, '-7 days')
                     )
                   ORDER BY (a.ai_scored_at IS NOT NULL) DESC,
                            COALESCE(a.ai_score, a.ai_screen_score, 5.0) DESC,
                            a.first_seen_at DESC
                   LIMIT ?""",
                (cutoff, edition["edition_date"], missing),
            ).fetchall()
            next_position = conn.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM edition_articles WHERE edition_id = ?",
                (edition["id"],),
            ).fetchone()[0]
            with conn:
                for offset, candidate in enumerate(candidates):
                    conn.execute(
                        """INSERT OR IGNORE INTO edition_articles
                           (edition_id, article_id, position, score, reason)
                           VALUES (?, ?, ?, ?, ?)""",
                        (edition["id"], candidate["id"], next_position + offset,
                         candidate["score"], candidate["reason"]),
                    )

        rows = conn.execute("""
            SELECT
                a.id,
                a.title,
                a.url,
                a.summary,
                a.ai_summary,
                a.ai_why_important,
                a.ai_category,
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
        raw_category = (article.get("ai_category") or "").strip().casefold()
        category_aliases = {
            "nature": "Nature", "environment": "Nature", "wildlife": "Nature",
            "science": "Science", "technology": "Technology", "tech": "Technology",
            "world": "Foreign Affairs", "foreign affairs": "Foreign Affairs",
            "international": "Foreign Affairs", "geopolitics": "Foreign Affairs",
            "india": "India", "business": "Business", "economy": "Business",
            "health": "Health", "medicine": "Health", "art": "Art & Culture",
            "culture": "Art & Culture", "art & culture": "Art & Culture",
            "oddities": "Oddities", "general": "General",
        }
        article["category"] = category_aliases.get(raw_category, "General")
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
# SEARCH ENGINE DISCOVERY
# ========================================

@app.route("/robots.txt")
def robots_txt():
    response = make_response(
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /account\n"
        "Disallow: /api/\n"
        "Disallow: /out/\n"
        "Disallow: /profile\n"
        "Disallow: /saved\n"
        "Disallow: /customise\n"
        "Disallow: /achievements\n"
        "Disallow: /logout\n"
        "Disallow: /verify-email/\n"
        "Disallow: /reset-password/\n"
        "\n"
        "Sitemap: https://newsflash.ink/sitemap.xml\n"
    )
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    return response


@app.route("/sitemap.xml")
def sitemap_xml():
    # Only list public, canonical pages intended for search indexing.
    pages = (
        ("https://newsflash.ink/", "daily"),
        ("https://newsflash.ink/about", "monthly"),
        ("https://newsflash.ink/impact", "weekly"),
    )
    entries = "".join(
        f"<url><loc>{url}</loc><changefreq>{frequency}</changefreq></url>"
        for url, frequency in pages
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>"
    )
    response = make_response(xml)
    response.headers["Content-Type"] = "application/xml; charset=utf-8"
    return response


# ========================================
# HOMEPAGE
# ========================================

@app.route("/")
def index():
    articles, total, edition_date = get_articles()

    visitor_id = g.visitor_id

    with get_db() as conn:
        articles_read = 0
        saved_article_ids = set()
        if g.authenticated_user:
            articles_read = conn.execute(
                "SELECT COUNT(*) FROM visitor_articles WHERE visitor_id = ?",
                (visitor_id,),
            ).fetchone()[0]
            saved_article_ids = {
                row["article_id"] for row in conn.execute(
                    "SELECT article_id FROM saved_articles WHERE visitor_id = ?",
                    (visitor_id,),
                ).fetchall()
            }

    return render_template(
        "index.html",
        articles=articles,
        total=total,
        articles_read=articles_read,
        edition_date=edition_date,
        is_signed_in=bool(g.authenticated_user),
        saved_article_ids=saved_article_ids,
    )


@app.route("/archive")
def archive():
    """Show the previous 14 days of published editions, newest first."""
    cutoff = (current_newsflash_day() - timedelta(days=14)).isoformat()
    archive_days = []
    if DB_PATH.exists():
        with get_db() as conn:
            rows = conn.execute(
                """SELECT e.edition_date, a.id, a.title, a.url, a.summary,
                          a.ai_summary, a.ai_why_important, a.ai_category,
                          a.author, a.published_at, a.first_seen_at,
                          GROUP_CONCAT(DISTINCT s.name) AS sources
                   FROM editions e
                   JOIN edition_articles ea ON ea.edition_id = e.id
                   JOIN articles a ON a.id = ea.article_id
                   LEFT JOIN article_sources ax ON ax.article_id = a.id
                   LEFT JOIN sources s ON s.id = ax.source_id
                   WHERE e.edition_date >= ?
                     AND e.edition_date < ?
                   GROUP BY e.edition_date, a.id, ea.position
                   ORDER BY e.edition_date DESC, ea.position ASC""",
                (cutoff, current_newsflash_day().isoformat()),
            ).fetchall()

        by_day = {}
        category_aliases = {
            "nature": "Nature", "environment": "Nature", "wildlife": "Nature",
            "science": "Science", "technology": "Technology", "tech": "Technology",
            "world": "Foreign Affairs", "foreign affairs": "Foreign Affairs",
            "international": "Foreign Affairs", "geopolitics": "Foreign Affairs",
            "india": "India", "business": "Business", "economy": "Business",
            "health": "Health", "medicine": "Health", "art": "Art & Culture",
            "culture": "Art & Culture", "art & culture": "Art & Culture",
            "oddities": "Oddities", "general": "General",
        }
        for row in rows:
            article = dict(row)
            article["sources"] = article["sources"] or "Unknown source"
            article["category"] = category_aliases.get(
                (article.get("ai_category") or "").strip().casefold(), "General"
            )
            value = article["published_at"] or article["first_seen_at"]
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                article["date"] = dt.strftime("%d %b %Y")
            except (ValueError, AttributeError):
                article["date"] = "Date unavailable"
            by_day.setdefault(article["edition_date"], []).append(article)

        for edition_date, day_articles in by_day.items():
            day = date.fromisoformat(edition_date)
            archive_days.append({
                "edition_date": edition_date,
                "label": day.strftime("%A, %d %B %Y"),
                "articles": day_articles,
            })

    return render_template(
        "archive.html",
        archive_days=archive_days,
        is_signed_in=bool(g.authenticated_user),
    )


# ========================================
# READER SUGGESTIONS
# ========================================

def extract_reader_article_metadata(article_url):
    """Fetch publisher metadata, with HTML Open Graph fallbacks for older/JS-heavy pages."""
    from html.parser import HTMLParser
    from urllib.parse import urlsplit

    class MetadataParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.values = {}
            self.in_title = False
            self.title_text = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag.lower() == "title":
                self.in_title = True
            if tag.lower() == "meta":
                key = (attrs.get("property") or attrs.get("name") or "").strip().lower()
                value = (attrs.get("content") or "").strip()
                if key and value and key not in self.values:
                    self.values[key] = value

        def handle_endtag(self, tag):
            if tag.lower() == "title":
                self.in_title = False

        def handle_data(self, data):
            if self.in_title and data.strip():
                self.title_text.append(data.strip())

    parsed = urlsplit(article_url)
    downloaded = trafilatura.fetch_url(article_url)
    metadata = trafilatura.extract_metadata(downloaded or "") if downloaded else None
    parser = MetadataParser()
    if downloaded:
        try:
            parser.feed(downloaded)
        except Exception:
            pass

    values = parser.values
    title = (
        (getattr(metadata, "title", None) or "").strip()
        or values.get("og:title", "")
        or values.get("twitter:title", "")
        or " ".join(parser.title_text)
    )
    source = (
        (getattr(metadata, "sitename", None) or "").strip()
        or values.get("og:site_name", "")
        or (parsed.hostname or "").replace("www.", "")
    )
    author = (
        (getattr(metadata, "author", None) or "").strip()
        or values.get("author", "")
        or values.get("article:author", "")
    )
    summary = (
        (getattr(metadata, "description", None) or "").strip()
        or values.get("og:description", "")
        or values.get("description", "")
    )
    article_text = trafilatura.extract(
        downloaded or "", include_comments=False, include_tables=False
    ) or ""
    return {
        "downloaded": downloaded or "",
        "title": title[:400],
        "source": source[:160],
        "author": author[:160],
        "summary": summary[:700],
        "text": article_text[:8000],
    }


@app.route("/suggest", methods=["GET", "POST"])
def suggest_article():
    result = None
    error = None
    # Add metadata fields to existing databases without requiring a destructive migration.
    with get_db() as conn:
        existing_columns = {row["name"] for row in conn.execute("PRAGMA table_info(reader_suggestions)").fetchall()}
        for column, declaration in (
            ("article_title", "TEXT"),
            ("article_source", "TEXT"),
            ("article_author", "TEXT"),
            ("article_summary", "TEXT"),
        ):
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE reader_suggestions ADD COLUMN {column} {declaration}")

    if request.method == "POST":
        if not valid_auth_csrf():
            abort(400, "Your form expired. Refresh and try again.")
        article_url = (request.form.get("article_url") or "").strip()[:1500]
        pasted_text = (request.form.get("article_text") or "").strip()
        if len(pasted_text) > 8000:
            error = "Please keep pasted text under 8,000 characters."
        elif not article_url and len(pasted_text) < 250:
            error = "Paste the article text or provide a link and enough article text to evaluate."
        else:
            article_text = pasted_text
            article_title = ""
            article_source = ""
            article_author = ""
            article_summary = ""
            if article_url:
                from urllib.parse import urlsplit
                parsed = urlsplit(article_url)
                if parsed.scheme not in ("http", "https") or not parsed.hostname:
                    error = "Please enter a valid http or https article link."
                else:
                    try:
                        metadata = extract_reader_article_metadata(article_url)
                        article_title = metadata["title"]
                        article_source = metadata["source"]
                        article_author = metadata["author"]
                        article_summary = metadata["summary"]
                        if not article_text:
                            article_text = metadata["text"]
                    except Exception:
                        app.logger.exception("Could not extract reader article metadata")
                        if not article_text:
                            article_text = ""
                    article_text = article_text[:8000]
                    if not pasted_text and len(article_text) < 250:
                        error = "I couldn't extract enough readable text from that page. Paste the article text instead."
                    if not article_title:
                        article_title = (parsed.hostname or "Untitled article").replace("www.", "")
            if not error:
                import hashlib
                fingerprint = hashlib.sha256((article_url + "\n" + article_text).encode("utf-8")).hexdigest()
                visitor_id = g.visitor_id
                with get_db() as conn:
                    cached = conn.execute(
                        "SELECT verdict, explanation FROM reader_suggestions WHERE visitor_id = ? AND submission_hash = ?",
                        (visitor_id, fingerprint),
                    ).fetchone()
                    if cached:
                        conn.execute(
                            """UPDATE reader_suggestions
                               SET article_title = COALESCE(NULLIF(article_title, ''), ?),
                                   article_source = COALESCE(NULLIF(article_source, ''), ?),
                                   article_author = COALESCE(NULLIF(article_author, ''), ?),
                                   article_summary = COALESCE(NULLIF(article_summary, ''), ?)
                               WHERE visitor_id = ? AND submission_hash = ?""",
                            (article_title, article_source, article_author, article_summary, visitor_id, fingerprint),
                        )
                        xp_awarded = 0
                        if cached["verdict"] == "WORTH CONSIDERING":
                            reward_cursor = conn.execute(
                                """INSERT OR IGNORE INTO xp_transactions
                                   (visitor_id, amount, reason, reference_id, created_at)
                                   VALUES (?, 25, 'accepted_submission', ?, ?)""",
                                (visitor_id, fingerprint, datetime.now(timezone.utc).isoformat()),
                            )
                            xp_awarded = 25 if reward_cursor.rowcount == 1 else 0
                        result = {"verdict": cached["verdict"], "explanation": cached["explanation"],
                                  "cached": True, "xp_awarded": xp_awarded}
                    else:
                        used = conn.execute(
                            "SELECT COUNT(*) FROM reader_suggestions WHERE visitor_id = ? AND date(datetime(created_at), '-30 minutes') = ?",
                            (visitor_id, current_newsflash_day().isoformat()),
                        ).fetchone()[0]
                        # Three fresh AI evaluations per visitor per IST day; cached
                        # repeats are free and do not consume the quota.
                        if used >= 3:
                            error = "You've used today's three free evaluations. Try again tomorrow."
                        else:
                            try:
                                client = OpenAI()
                                prompt = (
                                    "You are NEWSFLASH's cautious editorial screening assistant. Evaluate the supplied "
                                    "article for whether it merits consideration in a curated daily news edition. "
                                    "Assess newsworthiness, public relevance, reporting substance, source credibility "
                                    "based only on supplied evidence, originality, and obvious paywall/access issues. "
                                    "Do not pretend to verify facts or publisher reputation if the text does not support it. "
                                    "Return exactly two lines: VERDICT: WORTH CONSIDERING or VERDICT: NOT RECOMMENDED; "
                                    "REASON: one concise, specific explanation. If evidence is insufficient, say so. "
                                    "This is a recommendation, not automatic publication.\n\n"
                                    f"URL: {article_url or 'Not supplied'}\nARTICLE TEXT:\n{article_text[:8000]}"
                                )
                                response = client.responses.create(
                                    model=(os.environ.get("NEWSFLASH_SUGGESTION_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-6-luna"),
                                    input=prompt,
                                    max_output_tokens=180,
                                )
                                output = (response.output_text or "").strip()
                                lines = [line.strip() for line in output.splitlines() if line.strip()]
                                verdict_line = next((line for line in lines if line.upper().startswith("VERDICT:")), "")
                                explanation_line = next((line for line in lines if line.upper().startswith("REASON:")), "")
                                verdict = "WORTH CONSIDERING" if "WORTH CONSIDERING" in verdict_line.upper() else "NOT RECOMMENDED"
                                explanation = explanation_line.partition(":")[2].strip()[:700] or "The article did not provide enough evidence for a confident recommendation."
                                with get_db() as conn:
                                    conn.execute(
                                        "INSERT OR IGNORE INTO reader_suggestions (visitor_id, submission_hash, article_url, verdict, explanation, created_at, article_title, article_source, article_author, article_summary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                        (visitor_id, fingerprint, article_url, verdict, explanation, datetime.now(IST).isoformat(), article_title, article_source, article_author, article_summary),
                                    )
                                    xp_awarded = 0
                                    if verdict == "WORTH CONSIDERING":
                                        reward_cursor = conn.execute(
                                            """INSERT OR IGNORE INTO xp_transactions
                                               (visitor_id, amount, reason, reference_id, created_at)
                                               VALUES (?, 25, 'accepted_submission', ?, ?)""",
                                            (visitor_id, fingerprint, datetime.now(timezone.utc).isoformat()),
                                        )
                                        xp_awarded = 25 if reward_cursor.rowcount == 1 else 0
                                result = {"verdict": verdict, "explanation": explanation,
                                          "cached": False, "xp_awarded": xp_awarded}
                            except Exception:
                                app.logger.exception("Reader article evaluation failed")
                                error = "The evaluator is temporarily unavailable. Please try again later."
    with get_db() as conn:
        selected_articles = conn.execute(
            """SELECT article_url, explanation, article_title, article_source, article_author,
                      article_summary, MAX(created_at) AS selected_at
               FROM reader_suggestions
               WHERE verdict = 'WORTH CONSIDERING'
                 AND article_url IS NOT NULL AND article_url != ''
               GROUP BY article_url
               ORDER BY selected_at DESC
               LIMIT 20"""
        ).fetchall()

        # Backfill older accepted submissions that were saved before title
        # extraction was added. Each successful fetch is persisted, so it is
        # not repeated on every page view.
        display_articles = []
        for row in selected_articles:
            article = dict(row)
            if not (article.get("article_title") or "").strip():
                try:
                    metadata = extract_reader_article_metadata(article["article_url"])
                    article.update({
                        "article_title": metadata["title"] or "Untitled article",
                        "article_source": article.get("article_source") or metadata["source"],
                        "article_author": article.get("article_author") or metadata["author"],
                        "article_summary": article.get("article_summary") or metadata["summary"],
                    })
                    conn.execute(
                        """UPDATE reader_suggestions
                           SET article_title = ?, article_source = ?, article_author = ?, article_summary = ?
                           WHERE article_url = ? AND verdict = 'WORTH CONSIDERING'""",
                        (article["article_title"], article["article_source"],
                         article["article_author"], article["article_summary"],
                         article["article_url"]),
                    )
                except Exception:
                    app.logger.exception("Could not backfill reader article metadata")
                    article["article_title"] = "Untitled article"
            display_articles.append(article)

    return render_template(
        "suggest.html",
        result=result,
        error=error,
        selected_articles=display_articles,
    )


# ========================================
# IMPACT PAGE
# ========================================

@app.route("/about")
def about():
    return render_template("about.html", has_newsflash_account=bool(getattr(g, "authenticated_user", None)))


@app.route("/impact")
def impact():
    """Show aggregate, privacy-conscious project impact statistics."""
    with get_db() as conn:
        total_discoveries = conn.execute(
            "SELECT COUNT(*) FROM visitor_articles"
        ).fetchone()[0]
        total_visitors = conn.execute(
            "SELECT COUNT(DISTINCT visitor_id) FROM site_page_visits"
        ).fetchone()[0]
        registered_visitors = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        anonymous_visitors = conn.execute(
            "SELECT COUNT(DISTINCT visitor_id) FROM site_page_visits WHERE is_registered = 0"
        ).fetchone()[0]
        today_discoveries = conn.execute(
            "SELECT first_clicked_at FROM visitor_articles"
        ).fetchall()

    # Group first-time visitor/article discoveries by NEWSFLASH day (06:00–05:59 IST).
    today = current_newsflash_day()
    start_day = today - timedelta(days=6)
    daily_counts = { (start_day + timedelta(days=i)).isoformat(): 0 for i in range(7) }
    for row in today_discoveries:
        day_key = newsflash_day(parse_read_timestamp(row["first_clicked_at"])).isoformat()
        if day_key in daily_counts:
            daily_counts[day_key] += 1

    daily_activity = [
        {
            "date": date.fromisoformat(day_key),
            "label": date.fromisoformat(day_key).strftime("%a"),
            "count": count,
        }
        for day_key, count in daily_counts.items()
    ]
    peak = max((day["count"] for day in daily_activity), default=0)

    return render_template(
        "impact.html",
        total_discoveries=total_discoveries,
        total_visitors=total_visitors,
        registered_visitors=registered_visitors,
        anonymous_visitors=anonymous_visitors,
        today_discoveries=daily_counts[today.isoformat()],
        daily_activity=daily_activity,
        peak_daily_discoveries=peak,
    )

# ========================================
# PROFILE PAGE
# ========================================

# ========================================
# COSMETIC CUSTOMISATION
# ========================================

COSMETICS = {
    'nameplates': [
        {"id": "classic-newsprint", "name": "Classic Newsprint", "description": "The trusty front page. No gimmicks, just the newsprint look.", "threshold": 0, "background": "#FFF1D6", "foreground": "#171717", "pattern": "solid"},
        {"id": "skyline", "name": "Skyline", "description": "A tiny city skyline, with rooftops and windows peeking out behind your name.", "threshold": 100, "background": "#B9D9F2", "foreground": "#173B59", "pattern": "cityscape"},
        {"id": "berry-comic", "name": "Berry Comic", "description": "POW! A punchy burst of colour for the plot-twist enthusiast.", "threshold": 200, "background": "#E9B7D0", "foreground": "#51223D", "pattern": "burst"},
        {"id": "mint-edition", "name": "Mint Edition", "description": "Freshly printed halftone. Smells faintly of a very successful scoop.", "threshold": 300, "background": "#BFE3CF", "foreground": "#183D2C", "pattern": "halftone"},
        {"id": "sunset-bulletin", "name": "Sunset Bulletin", "description": "For readers who like their headlines hot and their evenings golden.", "threshold": 450, "background": "#F2A65A", "foreground": "#25180D", "pattern": "burst"},
        {"id": "lavender-press", "name": "Lavender Press", "description": "Neat little checkerboard. Orderly on the outside, curious within.", "threshold": 600, "background": "#D8C8F0", "foreground": "#382653", "pattern": "checker"},
        {"id": "ocean-current", "name": "Ocean Current", "description": "A whole lot of wave. Best equipped while following a developing story.", "threshold": 750, "background": "#287A9B", "foreground": "#FFFFFF", "pattern": "waves"},
        {"id": "cherry-headline", "name": "Cherry Headline", "description": "Sweet, sharp, and impossible to miss. Front-page material.", "threshold": 900, "background": "#C65C65", "foreground": "#FFFFFF", "pattern": "comic"},
        {"id": "lemon-drop", "name": "Lemon Drop", "description": "Bright enough to wake up the entire newsroom. Possibly the printers too.", "threshold": 1100, "background": "#F4E77B", "foreground": "#29230A", "pattern": "halftone"},
        {"id": "midnight-edition", "name": "Midnight Edition", "description": "A quiet midnight sky scattered with little golden stars.", "threshold": 1300, "background": "#29243D", "foreground": "#F8D982", "pattern": "stars"},
        {"id": "candy-stripe", "name": "Candy Stripe", "description": "A sweet-shop spill of wrapped sweets, candy canes and peppermint twists.", "threshold": 1500, "background": "#F5B8A8", "foreground": "#572B2B", "pattern": "candy"},
        {"id": "forest-report", "name": "Forest Report", "description": "A little woodland tucked along the bottom edge, complete with a row of pine trees.", "threshold": 1750, "background": "#315D48", "foreground": "#F0F5D8", "pattern": "forest"},
        {"id": "arctic-flash", "name": "Arctic Flash", "description": "A flurry of little snowflakes drifting across a frosty edition.", "threshold": 2000, "background": "#D9F0F4", "foreground": "#164B58", "pattern": "snow"},
        {"id": "neon-pulse", "name": "Neon Pulse", "description": "Electric little lightning bolts zigzagging through a neon newsroom.", "threshold": 2250, "background": "#25243F", "foreground": "#A9F5D0", "pattern": "lightning"},
        {"id": "royal-purple", "name": "Royal Purple", "description": "Zigzags, drama, and the confidence of a headline set in 72-point type.", "threshold": 2500, "background": "#62418B", "foreground": "#FFFFFF", "pattern": "zigzag"},
        {"id": "coral-reef", "name": "Coral Reef", "description": "A little tropical chaos. Somehow, the newsroom approved it.", "threshold": 3000, "background": "#FF9D8A", "foreground": "#3D2020", "pattern": "sunburst"},
        {"id": "cobalt-wire", "name": "Cobalt Wire", "description": "Big comic dots for stories that deserve a dramatic double-page spread.", "threshold": 3500, "background": "#2454A4", "foreground": "#FFFFFF", "pattern": "comic"},
        {"id": "peach-paper", "name": "Peach Paper", "description": "Looks like a limited-run print edition from a very fashionable press.", "threshold": 4000, "background": "#F6C6A8", "foreground": "#482A1B", "pattern": "tape"},
        {"id": "mono-ink", "name": "Mono Ink", "description": "All ink, no nonsense. The crossword editor's favourite.", "threshold": 5000, "background": "#252525", "foreground": "#FFFFFF", "pattern": "crosshatch"},
        {"id": "tropical-edition", "name": "Tropical Edition", "description": "Palm leaves and a little island energy from the newsroom's holiday desk.", "threshold": 6000, "background": "#77C9B0", "foreground": "#123E36", "pattern": "palms"},
        {"id": "electric-violet", "name": "Electric Violet", "description": "Prismatic, loud, and probably banned by at least one traditional newspaper.", "threshold": 7500, "background": "#A78BFA", "foreground": "#24133F", "pattern": "prism"},
        {"id": "red-alert", "name": "Red Alert", "description": "An all-hands bulletin, with giant exclamation marks stamped across the background.", "threshold": 9000, "background": "#A83232", "foreground": "#FFFFFF", "pattern": "alert"},
        {"id": "gold-leaf", "name": "Gold Leaf", "description": "Diamond-cut detail for someone whose reading record is looking rather precious.", "threshold": 10000, "background": "#D6A93A", "foreground": "#241A08", "pattern": "diamonds"},
        {"id": "deep-space", "name": "Deep Space", "description": "Planets, rings and comets for readers whose curiosity has no earthly limits.", "threshold": 12500, "background": "#182B49", "foreground": "#CDEBFF", "pattern": "planets"},
        {"id": "rose-gold", "name": "Rose Gold", "description": "Art Deco curves. Very elegant. The press pass practically comes with it.", "threshold": 15000, "background": "#DDA5A0", "foreground": "#3B2024", "pattern": "artdeco"},
        {"id": "prism-pop", "name": "Prism Pop", "description": "A kaleidoscope escaped the arts desk and landed on your leaderboard row.", "threshold": 17500, "background": "#B7A7E8", "foreground": "#241B3D", "pattern": "honeycomb"},
        {"id": "black-tie", "name": "Black Tie", "description": "The gala edition. Dress code: impeccable taste and an unreasonable number of articles.", "threshold": 20000, "background": "#101820", "foreground": "#F7E7B4", "pattern": "checker"},
        {"id": "legendary-front-page", "name": "Legendary Front Page", "description": "Confetti, fanfare, and a suspiciously large printing budget. You've earned the splash.", "threshold": 25000, "background": "#F7D36B", "foreground": "#171717", "pattern": "confetti"},

    ],
}


def get_cosmetic_state(conn, visitor_id):
    total_xp = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM xp_transactions WHERE visitor_id = ?",
        (visitor_id,),
    ).fetchone()[0]
    conn.execute(
        """INSERT OR IGNORE INTO visitor_cosmetics
           (visitor_id, updated_at) VALUES (?, ?)""",
        (visitor_id, datetime.now(timezone.utc).isoformat()),
    )
    equipped = dict(conn.execute(
        "SELECT nameplate_id FROM visitor_cosmetics WHERE visitor_id = ?", (visitor_id,)
    ).fetchone())
    # Migrate the former default nameplate ID to the new expanded catalogue.
    if equipped["nameplate_id"] == "classic-gold":
        equipped["nameplate_id"] = "classic-newsprint"
        conn.execute(
            "UPDATE visitor_cosmetics SET nameplate_id = ? WHERE visitor_id = ?",
            ("classic-newsprint", visitor_id),
        )
    return {"xp": total_xp, "equipped": equipped, "catalog": COSMETICS}




def cosmetic_display_from_ids(row):
    nameplates = {item["id"]: item for item in COSMETICS["nameplates"]}
    nameplate = nameplates.get(row.get("nameplate_id"), nameplates["classic-newsprint"])
    return {"nameplate": nameplate}


@app.route("/customise")
def customise():
    if not g.authenticated_user:
        return render_template("account_required.html", requested_page=request.path)
    with get_db() as conn:
        state = get_cosmetic_state(conn, g.visitor_id)
    state["display_name"] = g.authenticated_user["username"]
    state["is_admin"] = g.authenticated_user["username"].casefold() == "shloke"
    state["cosmetics"] = cosmetic_display_from_ids(state["equipped"])
    return render_template("customise.html", **state)


@app.route("/api/cosmetics/equip", methods=["POST"])
def equip_cosmetic():
    if not g.authenticated_user:
        return {"error": "Sign in to customise your profile."}, 401
    payload = request.get_json(silent=True) or {}
    field = payload.get("field")
    item_id = payload.get("item_id")
    field_map = {
        "nameplate": ("nameplate_id", "nameplates"),
    }
    if field not in field_map:
        return {"error": "Unknown cosmetic type."}, 400
    column, category = field_map[field]
    item = next((item for item in COSMETICS[category] if item["id"] == item_id), None)
    if not item:
        return {"error": "Unknown cosmetic."}, 404
    with get_db() as conn:
        state = get_cosmetic_state(conn, g.visitor_id)
        is_admin = (g.authenticated_user.get("username") or "").casefold() == "shloke"
        if not is_admin and state["xp"] < item["threshold"]:
            return {"error": f"Unlock this at {item['threshold']:,} lifetime XP."}, 403
        conn.execute(
            f"UPDATE visitor_cosmetics SET {column} = ?, updated_at = ? WHERE visitor_id = ?",
            (item_id, datetime.now(timezone.utc).isoformat(), g.visitor_id),
        )
    return {"ok": True, "equipped": item_id}


@app.route("/profile")
def profile():
    if not g.authenticated_user:
        return render_template("account_required.html", requested_page=request.path)
    with get_db() as conn:
        evaluate_achievements(conn, g.visitor_id)
        articles_read = conn.execute(
            """
            SELECT COUNT(*)
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]

        display_name = g.authenticated_user["username"]

        total_xp = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM xp_transactions
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchone()[0]
        cosmetic_row = conn.execute(
            """SELECT COALESCE(nameplate_id, 'classic-newsprint') AS nameplate_id
               FROM visitor_cosmetics WHERE visitor_id = ?""",
            (g.visitor_id,),
        ).fetchone()
        cosmetics = cosmetic_display_from_ids(dict(cosmetic_row) if cosmetic_row else {})

    level_info = get_level_info(total_xp)

    return render_template(
        "profile.html",
        articles_read=articles_read,
        display_name=display_name,
        total_xp=total_xp,
        cosmetics=cosmetics,
        is_admin=(g.authenticated_user["username"].casefold() == "shloke"),
        debug_mode=(g.authenticated_user["username"].casefold() == "shloke"),
        debug_csrf_token=auth_csrf_token() if g.authenticated_user["username"].casefold() == "shloke" else "",
        **level_info,
    )


@app.route("/api/debug/xp", methods=["POST"])
def debug_xp():
    user = getattr(g, "authenticated_user", None)
    if not user or (user.get("username") or "").casefold() != "shloke":
        abort(404)

    expected_token = session.get("auth_csrf", "")
    supplied_token = request.headers.get("X-CSRF-Token", "")
    if not expected_token or not secrets.compare_digest(expected_token, supplied_token):
        return jsonify({"error": "Security check failed. Refresh the page and try again."}), 403

    payload = request.get_json(silent=True) or {}
    action = payload.get("action")
    with get_db() as conn:
        if action == "grant":
            try:
                amount = int(payload.get("amount", 0))
            except (TypeError, ValueError):
                return jsonify({"error": "Enter a valid XP amount."}), 400
            if not 1 <= amount <= 100000:
                return jsonify({"error": "XP must be between 1 and 100,000."}), 400
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO xp_transactions (visitor_id, amount, reason, reference_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (g.visitor_id, amount, "debug_grant", "debug-" + secrets.token_hex(12), now),
            )
        elif action == "reset":
            conn.execute("DELETE FROM xp_transactions WHERE visitor_id = ?", (g.visitor_id,))
        else:
            return jsonify({"error": "Unknown debug action."}), 400
        total_xp = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM xp_transactions WHERE visitor_id = ?",
            (g.visitor_id,),
        ).fetchone()[0]
    return jsonify({"ok": True, "total_xp": total_xp})


@app.route("/achievements")
def achievements():
    if not g.authenticated_user:
        return render_template("account_required.html", requested_page=request.path)
    with get_db() as conn:
        cards, unlocked_count, total_xp = evaluate_achievements(conn, g.visitor_id)
    categories = ["Reading", "Streaks", "Quizzes", "Exploration", "Daily Goals", "Secret"]
    return render_template(
        "achievements.html",
        achievements=cards,
        achievement_categories=categories,
        unlocked_count=unlocked_count,
        total_achievements=len(ACHIEVEMENTS),
        achievement_xp=sum(card["xp"] for card in cards if card["unlocked"]),
        total_xp=total_xp,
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
                u.username AS display_name,
                SUM(x.amount) AS total_xp,
                CASE WHEN u.id IS NOT NULL AND u.email_verified_at IS NOT NULL
                     THEN 1 ELSE 0 END AS is_verified_account,
                COALESCE(vc.nameplate_id, 'classic-newsprint') AS nameplate_id,
                COALESCE(vc.name_color_id, 'gold') AS name_color_id,
                COALESCE(vc.avatar_id, 'default') AS avatar_id,
                COALESCE(vc.profile_icon_id, 'none') AS profile_icon_id
            FROM visitors v
            JOIN users u ON u.primary_visitor_id = v.visitor_id
            JOIN xp_transactions x ON x.visitor_id = v.visitor_id
            LEFT JOIN visitor_cosmetics vc
                ON vc.visitor_id = v.visitor_id
            GROUP BY v.visitor_id
            HAVING SUM(x.amount) > 0
            ORDER BY total_xp DESC, u.username ASC
            LIMIT 10
            """
        ).fetchall()

        current = conn.execute(
            """
            SELECT
                COALESCE(u.username, 'YOU') AS display_name,
                COALESCE(SUM(x.amount), 0) AS total_xp,
                CASE WHEN u.id IS NOT NULL AND u.email_verified_at IS NOT NULL
                     THEN 1 ELSE 0 END AS is_verified_account,
                COALESCE(vc.nameplate_id, 'classic-newsprint') AS nameplate_id,
                COALESCE(vc.name_color_id, 'gold') AS name_color_id,
                COALESCE(vc.avatar_id, 'default') AS avatar_id,
                COALESCE(vc.profile_icon_id, 'none') AS profile_icon_id
            FROM visitors v
            LEFT JOIN users u ON u.primary_visitor_id = v.visitor_id
            LEFT JOIN xp_transactions x ON x.visitor_id = v.visitor_id
            LEFT JOIN visitor_cosmetics vc
                ON vc.visitor_id = v.visitor_id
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
                    SELECT v.visitor_id, SUM(x.amount) AS total_xp
                    FROM visitors v
                    JOIN users u ON u.primary_visitor_id = v.visitor_id
                    JOIN xp_transactions x ON x.visitor_id = v.visitor_id
                    GROUP BY v.visitor_id
                    HAVING SUM(x.amount) > ?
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
        leader["cosmetics"] = cosmetic_display_from_ids(leader)
        leader.update(get_level_info(leader["total_xp"]))
        leader["is_current"] = (
            leader["visitor_id"] == g.visitor_id
        )
        leader["is_admin"] = (leader["display_name"] or "").casefold() == "shloke"
        leaders.append(leader)

    current_in_top = any(
        leader["is_current"] for leader in leaders
    )

    return render_template(
        "leaderboard.html",
        leaders=leaders,
        current_name=current["display_name"],
        current_is_admin=(current["display_name"] or "").casefold() == "shloke",
        current_xp=current_xp,
        current_rank=current_rank,
        current_in_top=current_in_top,
        current_cosmetics=cosmetic_display_from_ids(dict(current)),
    )



@app.route("/leaderboard/all")
def leaderboard_all():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT u.primary_visitor_id AS visitor_id,
                   u.username AS display_name,
                   COALESCE(SUM(x.amount), 0) AS total_xp,
                   COALESCE(vc.nameplate_id, 'classic-newsprint') AS nameplate_id,
                   COALESCE(vc.name_color_id, 'gold') AS name_color_id,
                   COALESCE(vc.avatar_id, 'default') AS avatar_id,
                   COALESCE(vc.profile_icon_id, 'none') AS profile_icon_id
            FROM users u
            LEFT JOIN xp_transactions x ON x.visitor_id = u.primary_visitor_id
            LEFT JOIN visitor_cosmetics vc ON vc.visitor_id = u.primary_visitor_id
            GROUP BY u.id, u.primary_visitor_id, u.username, vc.nameplate_id,
                     vc.name_color_id, vc.avatar_id, vc.profile_icon_id
            ORDER BY total_xp DESC, u.username COLLATE NOCASE ASC
            """
        ).fetchall()

    standings = []
    previous_xp = None
    rank = 0
    for index, row in enumerate(rows, start=1):
        if row["total_xp"] != previous_xp:
            rank = index
            previous_xp = row["total_xp"]
        reader = dict(row)
        reader["rank"] = rank
        reader["cosmetics"] = cosmetic_display_from_ids(reader)
        reader.update(get_level_info(reader["total_xp"]))
        reader["is_current"] = reader["visitor_id"] == g.visitor_id
        reader["is_admin"] = (reader["display_name"] or "").casefold() == "shloke"
        standings.append(reader)

    return render_template("leaderboard_all.html", standings=standings)


# ========================================
# ARTICLE QUIZZES
# ========================================

@app.route("/api/article/<int:article_id>/quiz", methods=["POST"])
def article_quiz(article_id):
    if not g.authenticated_user:
        return {"error": "Sign in to take quizzes."}, 401
    with get_db() as conn:
        article = conn.execute(
            """SELECT a.id, a.title, a.url, a.summary, a.ai_summary, a.ai_why_important,
                      a.ai_category, a.author, a.published_at,
                      GROUP_CONCAT(DISTINCT s.name) AS source_names,
                      GROUP_CONCAT(DISTINCT s.category) AS source_categories
               FROM articles a
               LEFT JOIN article_sources ax ON ax.article_id = a.id
               LEFT JOIN sources s ON s.id = ax.source_id
               WHERE a.id = ?
               GROUP BY a.id""",
            (article_id,),
        ).fetchone()
        if article is None:
            abort(404)

        cached = conn.execute(
            "SELECT quiz_json FROM article_quizzes WHERE article_id = ? AND quiz_version = ?",
            (article_id, QUIZ_VERSION),
        ).fetchone()

        payload = request.get_json(silent=True) or {}
        if payload.get("action") == "submit":
            if not cached:
                abort(409)
            quiz = json.loads(cached["quiz_json"])
            answers = payload.get("answers")
            if not isinstance(answers, list) or len(answers) != len(quiz["questions"]):
                abort(400)

            previous = conn.execute(
                "SELECT score, total FROM quiz_attempts WHERE visitor_id=? AND article_id=?",
                (g.visitor_id, article_id),
            ).fetchone()
            if previous:
                return {
                    "already_attempted": True,
                    "score": previous["score"],
                    "total": previous["total"],
                    "xp_awarded": 0,
                }

            score = 0
            feedback = []
            for index, question in enumerate(quiz["questions"]):
                try:
                    selected = int(answers[index])
                except (TypeError, ValueError):
                    selected = -1
                correct = int(question["answer"])
                is_correct = selected == correct
                score += int(is_correct)
                feedback.append({
                    "correct": is_correct,
                    "correct_answer": correct,
                    "explanation": question["explanation"],
                })

            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """INSERT OR IGNORE INTO quiz_attempts
                   (visitor_id, article_id, score, total, completed_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (g.visitor_id, article_id, score, len(quiz["questions"]), now),
            )
            inserted = conn.execute(
                "SELECT changes()"
            ).fetchone()[0] == 1
            if inserted:
                conn.execute(
                    """INSERT OR IGNORE INTO xp_transactions
                       (visitor_id, amount, reason, reference_id, created_at)
                       VALUES (?, ?, 'article_quiz', ?, ?)""",
                    (g.visitor_id, QUIZ_XP_REWARDS.get(score, 20), str(article_id), now),
                )
                evaluate_achievements(conn, g.visitor_id)
            return {
                "score": score,
                "total": len(quiz["questions"]),
                "feedback": feedback,
                "xp_awarded": QUIZ_XP_REWARDS.get(score, 20) if inserted else 0,
            }

        if cached:
            quiz = json.loads(cached["quiz_json"])
        else:
            try:
                # Retry on demand if morning pre-generation failed. The quiz
                # engine uses RSS/metadata automatically when the publisher returns 403.
                quiz = generate_article_quiz(conn, article)
            except Exception:
                app.logger.exception("Could not generate article quiz for %s", article_id)
                return {"error": "We couldn't make this quiz right now. Please try again later."}, 503

        previous = conn.execute(
            "SELECT score, total FROM quiz_attempts WHERE visitor_id=? AND article_id=?",
            (g.visitor_id, article_id),
        ).fetchone()

    return {
        "title": article["title"],
        "questions": [
            {"question": q["question"], "options": q["options"]}
            for q in quiz["questions"]
        ],
        "already_attempted": bool(previous),
        "previous_score": previous["score"] if previous else None,
        "total": previous["total"] if previous else len(quiz["questions"]),
    }


# ========================================
# SAVED STORIES
# ========================================

def valid_api_csrf():
    expected = session.get("auth_csrf", "")
    supplied = request.headers.get("X-CSRF-Token", "")
    return bool(expected and supplied and secrets.compare_digest(expected, supplied))


@app.route("/api/achievements/konami", methods=["POST"])
def unlock_konami_achievement():
    """Award the hidden Konami Code achievement once per signed-in reader."""
    if not g.authenticated_user:
        return jsonify({"error": "Sign in to save secret achievements."}), 401
    if not valid_api_csrf():
        return jsonify({"error": "Security check failed. Refresh the page and try again."}), 403

    achievement = next((item for item in ACHIEVEMENTS if item["id"] == "rollin-around"), None)
    if achievement is None:
        abort(500)

    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        cursor = conn.execute(
            """INSERT OR IGNORE INTO achievement_unlocks
               (visitor_id, achievement_id, unlocked_at) VALUES (?, ?, ?)""",
            (g.visitor_id, achievement["id"], now),
        )
        if cursor.rowcount == 1:
            conn.execute(
                """INSERT OR IGNORE INTO xp_transactions
                   (visitor_id, amount, reason, reference_id, created_at)
                   VALUES (?, ?, 'achievement', ?, ?)""",
                (g.visitor_id, achievement["xp"], achievement["id"], now),
            )
        evaluate_achievements(conn, g.visitor_id)
        total_xp = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM xp_transactions WHERE visitor_id = ?",
            (g.visitor_id,),
        ).fetchone()[0]

    return jsonify({
        "ok": True,
        "unlocked": cursor.rowcount == 1,
        "achievement": achievement["id"],
        "xp_awarded": achievement["xp"] if cursor.rowcount == 1 else 0,
        "total_xp": total_xp,
    })


@app.route("/api/saved/<int:article_id>", methods=["POST", "DELETE"])
def toggle_saved_article(article_id):
    if not g.authenticated_user:
        return jsonify({"error": "Sign in to save stories."}), 401
    if not valid_api_csrf():
        return jsonify({"error": "Security check failed. Refresh the page and try again."}), 403

    with get_db() as conn:
        if request.method == "DELETE":
            conn.execute(
                "DELETE FROM saved_articles WHERE visitor_id = ? AND article_id = ?",
                (g.visitor_id, article_id),
            )
            return jsonify({"ok": True, "saved": False})

        article = conn.execute("""
            SELECT a.id, a.title, a.url, a.summary, a.ai_summary,
                   a.ai_why_important, a.ai_category, a.published_at,
                   a.first_seen_at, GROUP_CONCAT(DISTINCT s.name) AS source_names
            FROM articles a
            LEFT JOIN article_sources ax ON ax.article_id = a.id
            LEFT JOIN sources s ON s.id = ax.source_id
            WHERE a.id = ?
            GROUP BY a.id
        """, (article_id,)).fetchone()
        if article is None:
            return jsonify({"error": "This story is no longer available to save."}), 404

        category_aliases = {
            "nature": "Nature", "environment": "Nature", "wildlife": "Nature",
            "science": "Science", "technology": "Technology", "tech": "Technology",
            "world": "Foreign Affairs", "foreign affairs": "Foreign Affairs",
            "international": "Foreign Affairs", "geopolitics": "Foreign Affairs",
            "india": "India", "business": "Business", "economy": "Business",
            "health": "Health", "medicine": "Health", "art": "Art & Culture",
            "culture": "Art & Culture", "art & culture": "Art & Culture",
            "oddities": "Oddities", "general": "General",
        }
        raw_category = (article["ai_category"] or "").strip().casefold()
        category = category_aliases.get(raw_category, "General")
        conn.execute("""
            INSERT INTO saved_articles
                (visitor_id, article_id, title, url, source_names, summary,
                 why_important, category, published_at, saved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(visitor_id, article_id) DO UPDATE SET
                title=excluded.title, url=excluded.url,
                source_names=excluded.source_names, summary=excluded.summary,
                why_important=excluded.why_important, category=excluded.category,
                published_at=excluded.published_at
        """, (
            g.visitor_id, article["id"], article["title"], article["url"],
            article["source_names"] or "Unknown source",
            article["ai_summary"] or article["summary"] or "",
            article["ai_why_important"] or "", category,
            article["published_at"] or article["first_seen_at"],
            datetime.now(timezone.utc).isoformat(),
        ))
    return jsonify({"ok": True, "saved": True})


@app.route("/saved")
def saved_stories():
    if not g.authenticated_user:
        return render_template("account_required.html", requested_page=request.path)
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, article_id, title, url, source_names, summary,
                   why_important, category, published_at, saved_at
            FROM saved_articles
            WHERE visitor_id = ?
            ORDER BY saved_at DESC, id DESC
        """, (g.visitor_id,)).fetchall()
    return render_template("saved.html", saved_articles=[dict(row) for row in rows])


# ========================================
# OUTBOUND ARTICLE TRACKING
# ========================================

@app.route("/out/<int:article_id>")
def outbound(article_id):
    visitor_id = g.visitor_id
    now = datetime.now(timezone.utc).isoformat()
    xp_awarded = False
    xp_amount_awarded = 0

    with get_db() as conn:
        article = conn.execute(
            "SELECT url FROM articles WHERE id = ?",
            (article_id,),
        ).fetchone()

        if article is None:
            abort(404)

        # Only registered readers contribute to reading progress and XP.
        if g.authenticated_user:
            conn.execute(
                """INSERT INTO article_clicks(visitor_id, article_id, clicked_at)
                   VALUES (?, ?, ?)""", (visitor_id, article_id, now))
            cursor = conn.execute(
                """INSERT OR IGNORE INTO visitor_articles(visitor_id, article_id, first_clicked_at)
                   VALUES (?, ?, ?)""", (visitor_id, article_id, now))
            if cursor.rowcount == 1:
                conn.execute(
                    """INSERT INTO xp_transactions(visitor_id, amount, reason, reference_id, created_at)
                       VALUES (?, ?, 'article_read', ?, ?)""",
                    (visitor_id, XP_PER_ARTICLE, str(article_id), now))
                evaluate_achievements(conn, visitor_id)
                xp_awarded = True
                xp_amount_awarded = XP_PER_ARTICLE
                if DOPAMINE_ENABLED and random.random() < 0.04:
                    bonus = 5
                    conn.execute(
                        """INSERT INTO xp_transactions(visitor_id, amount, reason, reference_id, created_at)
                           VALUES (?, ?, 'lucky_read', ?, ?)""",
                        (visitor_id, bonus, str(article_id), now),
                    )
                    xp_amount_awarded += bonus

                # Send the "one away" nudge immediately on the second unique story.
                today_ist = current_newsflash_day()
                today_key = today_ist.isoformat()
                day_counts = get_daily_read_counts(conn, visitor_id)
                today_count = day_counts.get(today_key, 0)
                streak = calculate_reading_streaks(day_counts, today_ist)["current_streak"]
                recipient = conn.execute(
                    "SELECT email, username FROM users WHERE primary_visitor_id = ? AND email_verified_at IS NOT NULL",
                    (visitor_id,),
                ).fetchone()

                if recipient and today_count == 2 and streak > 0 and streak % 7 != 6:
                    # At-risk and one-away are mutually exclusive for a given day.
                    already_nudged = conn.execute(
                        "SELECT 1 FROM streak_daily_emails WHERE visitor_id = ? AND email_date = ?",
                        (visitor_id, today_key),
                    ).fetchone()
                    if not already_nudged:
                        reservation = conn.execute(
                            """INSERT OR IGNORE INTO streak_daily_emails
                               (visitor_id, email_date, email_type, sent_at)
                               VALUES (?, ?, 'one_away', ?)""",
                            (visitor_id, today_key, now),
                        )
                        if reservation.rowcount == 1:
                            try:
                                config, html = build_streak_email(
                                    "one_away", recipient["username"],
                                    current_streak=streak,
                                    articles_remaining=1,
                                )
                                if not send_account_email(recipient["email"], config["subject"], html):
                                    conn.execute(
                                        "DELETE FROM streak_daily_emails WHERE visitor_id = ? AND email_date = ? AND email_type = 'one_away'",
                                        (visitor_id, today_key),
                                    )
                            except Exception:
                                conn.execute(
                                    "DELETE FROM streak_daily_emails WHERE visitor_id = ? AND email_date = ? AND email_type = 'one_away'",
                                    (visitor_id, today_key),
                                )
                                app.logger.exception("Could not send one-away streak email")

                # Celebrate each 7-day milestone once, when today's third unique
                # story completes the qualifying day. Only verified accounts receive it.
                if recipient and today_count == 3 and streak > 0 and streak % 7 == 0:
                    milestone_cursor = conn.execute(
                        """INSERT OR IGNORE INTO streak_milestone_emails
                           (visitor_id, milestone_days, sent_at) VALUES (?, ?, ?)""",
                        (visitor_id, streak, now),
                    )
                    if milestone_cursor.rowcount == 1:
                        try:
                            config, html = build_streak_email(
                                "milestone", recipient["username"], current_streak=streak
                            )
                            if not send_account_email(recipient["email"], config["subject"], html):
                                conn.execute(
                                    "DELETE FROM streak_milestone_emails WHERE visitor_id = ? AND milestone_days = ?",
                                    (visitor_id, streak),
                                )
                        except Exception:
                            conn.execute(
                                "DELETE FROM streak_milestone_emails WHERE visitor_id = ? AND milestone_days = ?",
                                (visitor_id, streak),
                            )
                            app.logger.exception("Could not send %s-day streak milestone email", streak)

        destination = article["url"]

    response = redirect(destination, code=302)
    if xp_awarded:
        # The home page consumes this one-shot cookie when the reader returns
        # from the publisher's site (or switches back to the original tab).
        response.set_cookie(
            "newsflash_xp_toast",
            str(xp_amount_awarded or XP_PER_ARTICLE),
            max_age=600,
            httponly=False,
            secure=request.is_secure,
            samesite="Lax",
            path="/",
        )
        if DOPAMINE_ENABLED and xp_amount_awarded > XP_PER_ARTICLE:
            response.set_cookie(
                "newsflash_lucky_xp", str(xp_amount_awarded - XP_PER_ARTICLE),
                max_age=600, httponly=False, secure=request.is_secure,
                samesite="Lax", path="/",
            )
    return response

@app.route("/api/me/stats")
def my_stats():
    if not g.authenticated_user:
        return {"articles_read": 0, "xp": 0, **get_level_info(0)}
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

    cosmetic_unlocks = [
        item["id"] for item in COSMETICS["nameplates"]
        if total_xp >= int(item.get("threshold", 0))
    ]
    return {
        "articles_read": articles_read,
        "xp": total_xp,
        "cosmetic_unlocks": cosmetic_unlocks,
        **level_info,
    }


@app.route("/api/me/achievement-unlocks")
def my_achievement_unlocks():
    if not g.authenticated_user:
        return {"authenticated": False, "unlocks": []}
    with get_db() as conn:
        evaluate_achievements(conn, g.visitor_id)
        rows = conn.execute(
            """SELECT achievement_id, unlocked_at
               FROM achievement_unlocks
               WHERE visitor_id = ?
               ORDER BY unlocked_at""",
            (g.visitor_id,),
        ).fetchall()
    definitions = {item["id"]: item for item in ACHIEVEMENTS}
    return {"authenticated": True, "unlocks": [
        {"id": row["achievement_id"],
         "name": definitions.get(row["achievement_id"], {}).get("name", "Achievement unlocked"),
         "xp": definitions.get(row["achievement_id"], {}).get("xp", 0),
         "unlocked_at": row["unlocked_at"]}
        for row in rows
    ]}


@app.route("/api/me/read-articles")
def my_read_articles():
    """Return article IDs this signed-in reader has opened."""
    if not g.authenticated_user:
        return {"article_ids": []}
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT article_id
            FROM visitor_articles
            WHERE visitor_id = ?
            """,
            (g.visitor_id,),
        ).fetchall()

    return {"article_ids": [row["article_id"] for row in rows]}


@app.route("/api/me/daily")
def my_daily_stats():
    if not g.authenticated_user:
        return {"requires_sign_in": True, "goals": [], "quiz_goals": []}
    requested_month = request.args.get("month")
    with get_db() as conn:
        payload = build_daily_stats(
            conn,
            g.visitor_id,
            requested_month=requested_month,
        )
    return payload


@app.route("/api/me/daily/claim/<goal_key>", methods=["POST"])
def claim_daily_goal(goal_key):
    if not g.authenticated_user:
        return {"error": "Sign in to access daily missions."}, 401
    now = datetime.now(IST)
    with get_db() as conn:
        period = get_current_edition_goal_period(conn)
        missions = build_daily_missions(conn, g.visitor_id, period)
        goal = next((item for item in missions if item["key"] == goal_key), None)
        if goal is None:
            return {"error": "That mission is not part of this edition."}, 404
        if not goal["completed"]:
            return {"error": "This mission has not been completed yet."}, 400
        reference_id = period["key"] + ":" + goal_key
        cursor = conn.execute("""INSERT OR IGNORE INTO xp_transactions
            (visitor_id, amount, reason, reference_id, created_at)
            VALUES (?, ?, 'daily_goal', ?, ?)""",
            (g.visitor_id, goal["reward"], reference_id, now.astimezone(timezone.utc).isoformat()))
        payload = build_daily_stats(conn, g.visitor_id)
        total_xp = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM xp_transactions WHERE visitor_id = ?", (g.visitor_id,)).fetchone()[0]
    return {"success": True, "already_claimed": cursor.rowcount == 0, "claimed_goal": goal_key,
            "xp_awarded": goal["reward"] if cursor.rowcount == 1 else 0, "total_xp": total_xp, "daily": payload}

# ========================================
# START SERVER
# ========================================

if __name__ == "__main__":
    initialise_tracking_database()
    app.run(debug=True, port=5000)

