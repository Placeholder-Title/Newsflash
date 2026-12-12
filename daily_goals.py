"""NEWSFLASH Stage 2 daily goals, streaks, and calendar helpers.

Integrates with the existing visitor_articles and xp_transactions tables.
All calendar-day boundaries use Asia/Kolkata (IST).
"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

DAILY_GOALS = (
    {"key": "goal_3", "target": 3, "reward": 10, "label": "Getting Started"},
    {"key": "goal_5", "target": 5, "reward": 20, "label": "Curious Reader"},
    {"key": "goal_10", "target": 10, "reward": 40, "label": "News Enthusiast"},
)

# These are incremental goals. Their cumulative completion thresholds are 3, 8, 18.
GOAL_THRESHOLDS = (3, 8, 18)


def initialise_daily_goal_schema(conn):
    """Add indexes only; no destructive migration or new source-of-truth table."""
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_visitor_articles_visitor_date
        ON visitor_articles(visitor_id, first_clicked_at)
    """)


def parse_utc_timestamp(value):
    """Parse existing ISO timestamps, treating naive legacy values as UTC."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def ist_day(value):
    return (parse_utc_timestamp(value).astimezone(IST) - timedelta(hours=6)).date()


def get_daily_article_counts(conn, visitor_id):
    """Return {YYYY-MM-DD: unique Read More opens} using visitor_articles."""
    rows = conn.execute("""
        SELECT first_clicked_at
        FROM visitor_articles
        WHERE visitor_id = ?
    """, (visitor_id,)).fetchall()

    counts = defaultdict(int)
    for row in rows:
        counts[ist_day(row["first_clicked_at"]).isoformat()] += 1
    return dict(counts)


def get_daily_goal_state(article_count):
    """Describe the active sequential goal and cumulative reward status."""
    count = max(0, int(article_count))

    if count < 3:
        active_index, progress, target = 0, count, 3
    elif count < 8:
        active_index, progress, target = 1, count - 3, 5
    elif count < 18:
        active_index, progress, target = 2, count - 8, 10
    else:
        active_index, progress, target = None, 10, 10

    completed = [
        {
            **goal,
            "completed": count >= threshold,
        }
        for goal, threshold in zip(DAILY_GOALS, GOAL_THRESHOLDS)
    ]

    if active_index is None:
        active_goal = None
        next_goal = None
    else:
        active_goal = {
            **DAILY_GOALS[active_index],
            "progress": progress,
            "target": target,
            "remaining": max(0, target - progress),
        }
        next_goal = active_goal

    return {
        "articles_read_today": count,
        "goals": completed,
        "active_goal": active_goal,
        "all_goals_completed": count >= 18,
    }


def award_daily_goal_rewards(conn, visitor_id, clicked_at):
    """Award any newly completed tier; unique ledger keys prevent duplicate claims."""
    day = ist_day(clicked_at).isoformat()
    count = conn.execute("""
        SELECT COUNT(*)
        FROM visitor_articles
        WHERE visitor_id = ?
          AND date(
              datetime(first_clicked_at),
              '-30 minutes'
          ) = ?
    """, (visitor_id, day)).fetchone()[0]

    # The SQL date conversion above handles the stored UTC ISO format. Use the
    # same fixed IST offset as the application's configured calendar timezone.
    now = datetime.now(timezone.utc).isoformat()
    awarded = []

    for goal, threshold in zip(DAILY_GOALS, GOAL_THRESHOLDS):
        if count < threshold:
            continue

        cursor = conn.execute("""
            INSERT OR IGNORE INTO xp_transactions
                (visitor_id, amount, reason, reference_id, created_at)
            VALUES (?, ?, 'daily_goal', ?, ?)
        """, (
            visitor_id,
            goal["reward"],
            f"{day}:{goal['key']}",
            now,
        ))
        if cursor.rowcount == 1:
            awarded.append({
                "goal": goal["key"],
                "amount": goal["reward"],
            })

    return awarded


def calculate_streaks(day_counts, today):
    """Streak days are days on which the first (3-article) goal was completed."""
    qualifying_days = {
        date.fromisoformat(day)
        for day, count in day_counts.items()
        if count >= 3
    }

    anchor = today if today in qualifying_days else today - timedelta(days=1)
    current = 0
    cursor = anchor
    while cursor in qualifying_days:
        current += 1
        cursor -= timedelta(days=1)

    longest = 0
    run = 0
    previous = None
    for day in sorted(qualifying_days):
        if previous is not None and day == previous + timedelta(days=1):
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        previous = day

    return {
        "current_streak": current,
        "longest_streak": longest,
        "streak_goal_articles": 3,
    }


def build_daily_payload(conn, visitor_id, requested_month=None):
    """Build today's goal state, streaks, and a month of calendar data."""
    now = datetime.now(IST)
    today = (now - timedelta(hours=6)).date()

    if requested_month:
        try:
            year_text, month_text = requested_month.split("-", 1)
            year, month = int(year_text), int(month_text)
            month_start = date(year, month, 1)
        except (ValueError, TypeError):
            month_start = today.replace(day=1)
    else:
        month_start = today.replace(day=1)

    if month_start > today.replace(day=1):
        month_start = today.replace(day=1)

    if month_start.month == 12:
        next_month = date(month_start.year + 1, 1, 1)
    else:
        next_month = date(month_start.year, month_start.month + 1, 1)
    month_end = next_month - timedelta(days=1)

    day_counts = get_daily_article_counts(conn, visitor_id)
    today_count = day_counts.get(today.isoformat(), 0)

    claimed_rows = conn.execute("""
        SELECT reference_id, amount
        FROM xp_transactions
        WHERE visitor_id = ?
          AND reason = 'daily_goal'
          AND reference_id LIKE ?
    """, (visitor_id, today.isoformat() + ":%")).fetchall()
    claimed = {row["reference_id"]: row["amount"] for row in claimed_rows}
    goal_state = get_daily_goal_state(today_count)
    for goal in goal_state["goals"]:
        goal["earned"] = f"{today.isoformat()}:{goal['key']}" in claimed
    goal_state["daily_bonus_xp_earned"] = sum(claimed.values())

    calendar = []
    day = month_start
    while day <= month_end:
        count = day_counts.get(day.isoformat(), 0)
        calendar.append({
            "date": day.isoformat(),
            "articles_read": count,
            "goal_completed": count >= 3,
            "all_goals_completed": count >= 18,
            "is_today": day == today,
        })
        day += timedelta(days=1)

    return {
        "timezone": "Asia/Kolkata",
        "today": today.isoformat(),
        **goal_state,
        **calculate_streaks(day_counts, today),
        "calendar": {
            "month": month_start.strftime("%Y-%m"),
            "days": calendar,
        },
    }
