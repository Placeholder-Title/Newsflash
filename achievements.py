"""NEWSFLASH achievement definitions and difficulty-weighted XP rewards."""


def _a(id, xp, name, category, description, icon, metric, target, *, secret=False, hint=None):
    item = {
        "id": id, "xp": xp, "name": name, "category": category,
        "description": description, "icon": icon, "metric": metric, "target": target,
    }
    if secret:
        item["secret"] = True
        item["hint"] = hint or "Keep exploring. There's more to discover."
    return item


ACHIEVEMENTS = [
    # 1–10: Reading milestones
    _a("first-edition", 5, "First Edition", "Reading", "Read your first article.", "newspaper", "articles", 1),
    _a("warming-up", 10, "Warming Up", "Reading", "Read 5 unique articles.", "book-open", "articles", 5),
    _a("getting-the-hang", 10, "Getting the Hang of It", "Reading", "Read 10 unique articles.", "book-marked", "articles", 10),
    _a("a-regular", 15, "A Regular", "Reading", "Read 25 unique articles.", "bookmark", "articles", 25),
    _a("well-informed", 20, "Well Informed", "Reading", "Read 50 unique articles.", "graduation-cap", "articles", 50),
    _a("news-enthusiast", 25, "News Enthusiast", "Reading", "Read 100 unique articles.", "library", "articles", 100),
    _a("the-collector", 35, "The Collector", "Reading", "Read 250 unique articles.", "archive", "articles", 250),
    _a("walking-encyclopaedia", 50, "Walking Encyclopaedia", "Reading", "Read 500 unique articles.", "brain", "articles", 500),
    _a("a-thousand-stories", 75, "A Thousand Stories", "Reading", "Read 1,000 unique articles.", "scroll-text", "articles", 1000),
    _a("never-miss-a-story", 100, "Never Miss a Story", "Reading", "Read 2,000 unique articles.", "books", "articles", 2000),

    # 11–17: Reading streaks
    _a("back-for-more", 10, "Back for More", "Streaks", "Read at least one article on 2 consecutive days.", "calendar-check", "streak", 2),
    _a("three-peat", 15, "Three-Peat", "Streaks", "Read at least one article on 3 consecutive days.", "flame", "streak", 3),
    _a("a-week-of-news", 25, "A Week of News", "Streaks", "Read at least one article on 7 consecutive days.", "calendar-days", "streak", 7),
    _a("dedicated-reader", 40, "Dedicated Reader", "Streaks", "Read at least one article on 14 consecutive days.", "calendar-heart", "streak", 14),
    _a("monthly-commitment", 60, "Monthly Commitment", "Streaks", "Read at least one article on 30 consecutive days.", "calendar-range", "streak", 30),
    _a("unstoppable", 80, "Unstoppable", "Streaks", "Read at least one article on 60 consecutive days.", "zap", "streak", 60),
    _a("the-century-club", 120, "The Century Club", "Streaks", "Read at least one article on 100 consecutive days.", "crown", "streak", 100),

    # 18–26: Quizzes
    _a("pop-quiz", 5, "Pop Quiz", "Quizzes", "Complete your first article quiz.", "clipboard-check", "quizzes", 1),
    _a("quick-learner", 10, "Quick Learner", "Quizzes", "Complete 5 article quizzes.", "lightbulb", "quizzes", 5),
    _a("quiz-regular", 15, "Quiz Regular", "Quizzes", "Complete 10 article quizzes.", "brain-circuit", "quizzes", 10),
    _a("quiz-machine", 25, "Quiz Machine", "Quizzes", "Complete 25 article quizzes.", "list-checks", "quizzes", 25),
    _a("knowledge-seeker", 40, "Knowledge Seeker", "Quizzes", "Complete 50 article quizzes.", "graduation-cap", "quizzes", 50),
    _a("walking-trivia", 60, "Walking Trivia", "Quizzes", "Complete 100 article quizzes.", "trophy", "quizzes", 100),
    _a("flawless", 15, "Flawless", "Quizzes", "Get a perfect score on an article quiz.", "target", "perfect_quizzes", 1),
    _a("perfectionist", 35, "Perfectionist", "Quizzes", "Get perfect scores on 5 article quizzes.", "gem", "perfect_quizzes", 5),
    _a("unquestionable", 75, "Unquestionable", "Quizzes", "Get perfect scores on 20 article quizzes.", "award", "perfect_quizzes", 20),

    # 27–36: Exploration
    _a("worldly", 20, "Worldly", "Exploration", "Read articles from 5 different categories.", "globe", "categories", 5),
    _a("renaissance-reader", 30, "Renaissance Reader", "Exploration", "Read articles from 7 different categories.", "palette", "categories", 7),
    _a("jack-of-all-trades", 50, "Jack of All Trades", "Exploration", "Read articles from all 10 NEWSFLASH categories.", "compass", "categories", 10),
    _a("international-correspondent", 30, "International Correspondent", "Exploration", "Read 25 Foreign Affairs articles.", "plane", "foreign_affairs", 25),
    _a("home-turf", 25, "Home Turf", "Exploration", "Read 25 India articles.", "landmark", "india", 25),
    _a("science-enthusiast", 25, "Science Enthusiast", "Exploration", "Read 25 Science articles.", "flask-conical", "science", 25),
    _a("tech-savvy", 25, "Tech Savvy", "Exploration", "Read 25 Technology articles.", "cpu", "technology", 25),
    _a("culture-vulture", 25, "Culture Vulture", "Exploration", "Read 25 Art & Culture articles.", "drama", "art_culture", 25),
    _a("curious-mind", 25, "Curious Mind", "Exploration", "Read 25 Oddities articles.", "eye", "oddities", 25),
    _a("broadcaster", 40, "Broadcaster", "Exploration", "Read articles from 10 different news sources.", "radio-tower", "sources", 10),

    # 37–42: Daily goals
    _a("goal-getter", 25, "Goal Getter", "Daily Goals", "Complete all 3 daily reading goals in one day (18 unique articles).", "flag", "max_daily_reads", 18),
    _a("overachiever", 60, "Overachiever", "Daily Goals", "Complete all 3 daily reading goals on 7 different days.", "medal", "days_all_read_goals", 7),
    _a("quiz-whiz", 30, "Quiz Whiz", "Daily Goals", "Complete both daily quiz goals in one day (3 quizzes).", "brain", "max_daily_quizzes", 3),
    _a("double-duty", 50, "Double Duty", "Daily Goals", "Complete all 5 daily goals in one day: 3 reading goals and both quiz goals.", "layers", "double_duty_days", 1),
    _a("consistency-counts", 40, "Consistency Counts", "Daily Goals", "Complete at least one daily goal on 15 different days.", "calendar-check-2", "days_any_goal", 15),
    _a("the-long-game", 75, "The Long Game", "Daily Goals", "Complete at least one daily goal on 50 different days.", "chart", "days_any_goal", 50),

    # 43–50: Original secret achievements
    _a("night-owl", 15, "Night Owl", "Secret", "Read an article between midnight and 4 AM IST.", "moon-star", "night_owl", 1, secret=True, hint="Some stories are best discovered when the rest of the world is asleep..."),
    _a("early-bird", 15, "Early Bird", "Secret", "Read an article before 6 AM IST.", "sunrise", "early_bird", 1, secret=True, hint="The day's headlines don't wait for the sun."),
    _a("the-rabbit-hole", 25, "The Rabbit Hole", "Secret", "Read 10 unique articles in a single day.", "rabbit", "max_daily_reads", 10, secret=True, hint="One interesting story has a habit of leading to another..."),
    _a("oddly-specific", 20, "Oddly Specific", "Secret", "Read 10 Oddities articles.", "search", "oddities", 10, secret=True, hint="The strange, the curious, the wonderfully inexplicable."),
    _a("the-perfectionists-nightmare", 20, "The Perfectionist's Nightmare", "Secret", "Complete an article quiz and score zero.", "circle-x", "zero_quiz", 1, secret=True, hint="Not every answer has to be right to teach you something."),
    _a("against-the-clock", 30, "Against the Clock", "Secret", "Read an article within 5 minutes of its publication.", "clock", "breaking_read", 1, secret=True, hint="Be there before the ink is dry."),
    _a("the-completionist", 100, "The Completionist", "Secret", "Unlock 45 other achievements.", "sparkles", "unlocked_others", 45, secret=True, hint="A collection is never complete until it is almost complete."),
    _a("the-final-piece", 150, "The Final Piece", "Secret", "Unlock all 100 other achievements.", "crown", "unlocked_others", 100, secret=True, hint="One sticker remains. Find every other one first."),

    # 51–65: Deeper exploration. Where article-level subject/country metadata is
    # unavailable, these use the site's actual category and publication-source data.
    _a("a-little-bit-of-everything", 15, "A Little Bit of Everything", "Exploration", "Read articles from 3 different categories in one day.", "shapes", "max_daily_categories", 3),
    _a("news-buffet", 30, "News Buffet", "Exploration", "Read articles from 5 different categories in one day.", "utensils", "max_daily_categories", 5),
    _a("the-full-spectrum", 100, "The Full Spectrum", "Exploration", "Read articles from all 10 categories in one day.", "rainbow", "max_daily_categories", 10),
    _a("double-take", 25, "Double Take", "Exploration", "Read two articles in the same category from different news sources.", "copy", "category_with_multiple_sources", 1),
    _a("follow-the-story", 20, "Follow the Story", "Exploration", "Read 5 articles published by the same news source.", "route", "max_source_articles", 5),
    _a("the-explorer", 40, "The Explorer", "Exploration", "Read articles from 5 different sources in one day.", "compass", "max_daily_sources", 5),
    _a("no-stone-unturned", 75, "No Stone Unturned", "Exploration", "Read articles from 10 different sources in one day.", "scan-search", "max_daily_sources", 10),
    _a("a-change-of-perspective", 50, "A Change of Perspective", "Exploration", "Read articles in one category from 3 different news sources.", "binoculars", "max_sources_per_category", 3),
    _a("the-specialist", 40, "The Specialist", "Exploration", "Read 50 articles from a single category.", "microscope", "max_category_reads", 50),
    _a("the-generalist", 60, "The Generalist", "Exploration", "Read at least 10 articles in each of 5 different categories.", "boxes", "categories_10plus", 5),
    _a("cross-continental", 50, "Cross-Continental", "Exploration", "Read articles from at least 5 categories on 5 different days.", "map", "days_five_categories", 5),
    _a("around-the-world", 75, "Around the World", "Exploration", "Read articles from all 10 categories on 3 different days.", "globe-2", "days_all_categories", 3),
    _a("the-science-of-everything", 30, "The Science of Everything", "Exploration", "Read Science, Technology and Nature articles on the same day.", "atom", "science_tech_nature_day", 1),
    _a("culture-trip", 30, "Culture Trip", "Exploration", "Read Art & Culture, India and Foreign Affairs articles on the same day.", "ticket", "culture_india_foreign_day", 1),
    _a("the-unusual-suspect", 40, "The Unusual Suspect", "Exploration", "Read 5 Oddities articles in one day.", "rabbit", "max_daily_oddities", 5),

    # 66–75: Quiz mastery
    _a("off-to-a-good-start", 30, "Off to a Good Start", "Quizzes", "Get 3 perfect article-quiz scores.", "check-circle", "perfect_quizzes", 3),
    _a("sharp-mind", 50, "Sharp Mind", "Quizzes", "Get 10 perfect article-quiz scores.", "brain", "perfect_quizzes", 10),
    _a("quiz-legend", 100, "Quiz Legend", "Quizzes", "Get 50 perfect article-quiz scores.", "trophy", "perfect_quizzes", 50),
    _a("the-comeback", 25, "The Comeback", "Quizzes", "Earn a perfect score after previously scoring zero on a quiz.", "refresh-ccw", "perfect_after_zero", 1),
    _a("consistent-genius", 50, "Consistent Genius", "Quizzes", "Score at least 2 out of 3 on 10 consecutive quizzes.", "trending-up", "two_plus_quiz_streak", 10),
    _a("no-mistakes-allowed", 75, "No Mistakes Allowed", "Quizzes", "Get a perfect score on 5 consecutive quizzes.", "badge-check", "perfect_quiz_streak", 5),
    _a("the-knowledge-bank", 50, "The Knowledge Bank", "Quizzes", "Complete quizzes on articles from 5 different categories.", "book-copy", "quiz_categories", 5),
    _a("test-everything", 100, "Test Everything", "Quizzes", "Complete quizzes on all 10 NEWSFLASH categories.", "test-tube", "quiz_categories", 10),
    _a("brain-marathon", 75, "Brain Marathon", "Quizzes", "Complete 10 article quizzes in one day.", "timer", "max_daily_quizzes", 10),
    _a("unbeaten", 150, "Unbeaten", "Quizzes", "Get a perfect score on 20 consecutive quizzes.", "medal", "perfect_quiz_streak", 20),

    # 76–85: Time and reading habits
    _a("lunch-break", 10, "Lunch Break", "Time & Timing", "Read an article between 12 PM and 2 PM IST.", "sandwich", "lunch_break", 1),
    _a("the-commuter", 25, "The Commuter", "Time & Timing", "Read an article between 7 AM and 10 AM IST on 5 different days.", "train-front", "commuter_days", 5),
    _a("midnight-correspondent", 50, "Midnight Correspondent", "Time & Timing", "Read an article between midnight and 4 AM IST on 5 different days.", "moon", "midnight_days", 5),
    _a("weekend-edition", 40, "Weekend Edition", "Time & Timing", "Read at least one article on 4 consecutive weekends.", "coffee", "consecutive_weekends", 4),
    _a("sunday-papers", 25, "Sunday Papers", "Time & Timing", "Read 5 unique articles on a Sunday.", "newspaper", "max_sunday_reads", 5),
    _a("the-daily-ritual", 50, "The Daily Ritual", "Streaks", "Read at least 3 unique articles on 7 consecutive days.", "sun", "three_read_streak", 7),
    _a("a-month-in-review", 75, "A Month in Review", "Streaks", "Read on at least 25 different days in a single calendar month.", "calendar-range", "max_month_read_days", 25),
    _a("no-days-off", 100, "No Days Off", "Streaks", "Read at least 3 unique articles on 30 consecutive days.", "calendar-check-2", "three_read_streak", 30),
    _a("a-year-of-headlines", 150, "A Year of Headlines", "Streaks", "Read articles on 200 different calendar days.", "calendar", "read_days", 200),
    _a("the-habitual-reader", 100, "The Habitual Reader", "Streaks", "Read at least 5 unique articles on 30 different days.", "repeat", "days_five_reads", 30),

    # 86–95: Sources, archives and intensive reading
    _a("source-hopper", 50, "Source Hopper", "Exploration", "Read articles from 15 different news sources.", "shuffle", "sources", 15),
    _a("the-news-network", 75, "The News Network", "Exploration", "Read articles from 20 different news sources.", "network", "sources", 20),
    _a("the-archive-diver", 40, "The Archive Diver", "Reading", "Read 10 articles that were published more than 30 days before you opened them.", "history", "archive_articles", 10),
    _a("yesterdays-news", 30, "Yesterday's News", "Reading", "Read 10 articles that were 7–30 days old when you opened them.", "calendar-clock", "week_old_articles", 10),
    _a("breaking-the-story", 50, "Breaking the Story", "Reading", "Read 10 articles within 24 hours of publication.", "zap", "breaking_24h", 10),
    _a("the-deep-dive", 30, "The Deep Dive", "Reading", "Read 5 articles from the same category in one day.", "layers", "max_daily_category_reads", 5),
    _a("the-contrarian", 50, "The Contrarian", "Exploration", "Read articles from 5 categories in reverse alphabetical order in one day.", "arrow-down-wide-narrow", "reverse_alpha_categories", 1),
    _a("the-marathon", 100, "The Marathon", "Reading", "Read 20 unique articles in a single day.", "timer", "max_daily_reads", 20),
    _a("the-newsroom", 100, "The Newsroom", "Exploration", "Read at least 10 articles collectively published by 5 different sources in one day.", "building-2", "newsroom_day", 1),
    _a("the-human-index", 75, "The Human Index", "Exploration", "Read at least 100 articles from at least 10 different sources.", "users", "human_index", 1),

    # 96–100: The long haul
    _a("the-unshakable", 150, "The Unshakable", "Streaks", "Maintain a reading streak of 150 consecutive days.", "mountain", "streak", 150),
    _a("the-walking-archive", 150, "The Walking Archive", "Reading", "Read 5,000 unique articles.", "archive", "articles", 5000),
    _a("the-grand-scholar", 150, "The Grand Scholar", "Quizzes", "Complete 500 article quizzes.", "graduation-cap", "quizzes", 500),
    _a("the-collectors-collector", 150, "The Collector's Collector", "Secret", "Unlock 90 other achievements.", "package-check", "unlocked_others", 90, secret=True, hint="A truly extraordinary collection is almost complete."),
    _a("newsflash-legend", 1000, "NEWSFLASH Legend", "Reading", "Read 10,000 unique articles.", "crown", "articles", 10000),
    _a("rollin-around", 25, "Rollin' around", "Secret", "Enter the Konami Code. You know what you did.", "music-2", "konami_code", 1, secret=True, hint="Never gonna give you up. Never gonna let you down."),
]

assert len(ACHIEVEMENTS) == 101, f"Expected 101 achievements, got {len(ACHIEVEMENTS)}"
assert len({item["id"] for item in ACHIEVEMENTS}) == 101, "Achievement IDs must be unique"
assert all(isinstance(item.get("xp"), int) and item["xp"] >= 0 for item in ACHIEVEMENTS)


# These former specialist chapters are now deliberately secret achievements.
for _achievement in ACHIEVEMENTS:
    if _achievement["category"] in {"Time & Timing", "Mastery"}:
        _achievement["category"] = "Secret"
        _achievement["secret"] = True
        _achievement["hint"] = "A hidden milestone. Keep reading and exploring to uncover it."
