"""NEWSFLASH achievement definitions and difficulty-weighted XP rewards."""

ACHIEVEMENTS = [
    # Reading
    {"id":"first-edition","xp":5,"name":"First Edition","category":"Reading","description":"Read your first article.","icon":"newspaper","metric":"articles","target":1},
    {"id":"warming-up","xp":10,"name":"Warming Up","category":"Reading","description":"Read 5 unique articles.","icon":"book-open","metric":"articles","target":5},
    {"id":"getting-the-hang","xp":10,"name":"Getting the Hang of It","category":"Reading","description":"Read 10 unique articles.","icon":"book-marked","metric":"articles","target":10},
    {"id":"a-regular","xp":15,"name":"A Regular","category":"Reading","description":"Read 25 unique articles.","icon":"bookmark","metric":"articles","target":25},
    {"id":"well-informed","xp":20,"name":"Well Informed","category":"Reading","description":"Read 50 unique articles.","icon":"graduation-cap","metric":"articles","target":50},
    {"id":"news-enthusiast","xp":25,"name":"News Enthusiast","category":"Reading","description":"Read 100 unique articles.","icon":"library","metric":"articles","target":100},
    {"id":"the-collector","xp":35,"name":"The Collector","category":"Reading","description":"Read 250 unique articles.","icon":"archive","metric":"articles","target":250},
    {"id":"walking-encyclopaedia","xp":50,"name":"Walking Encyclopaedia","category":"Reading","description":"Read 500 unique articles.","icon":"brain","metric":"articles","target":500},
    {"id":"a-thousand-stories","xp":75,"name":"A Thousand Stories","category":"Reading","description":"Read 1,000 unique articles.","icon":"scroll-text","metric":"articles","target":1000},
    {"id":"never-miss-a-story","xp":100,"name":"Never Miss a Story","category":"Reading","description":"Read 2,000 unique articles.","icon":"books","metric":"articles","target":2000},
    # Streaks
    {"id":"back-for-more","xp":10,"name":"Back for More","category":"Streaks","description":"Read at least one article on 2 consecutive days.","icon":"calendar-check","metric":"streak","target":2},
    {"id":"three-peat","xp":15,"name":"Three-Peat","category":"Streaks","description":"Read at least one article on 3 consecutive days.","icon":"flame","metric":"streak","target":3},
    {"id":"a-week-of-news","xp":25,"name":"A Week of News","category":"Streaks","description":"Read at least one article on 7 consecutive days.","icon":"calendar-days","metric":"streak","target":7},
    {"id":"dedicated-reader","xp":40,"name":"Dedicated Reader","category":"Streaks","description":"Read at least one article on 14 consecutive days.","icon":"calendar-heart","metric":"streak","target":14},
    {"id":"monthly-commitment","xp":60,"name":"Monthly Commitment","category":"Streaks","description":"Read at least one article on 30 consecutive days.","icon":"calendar-range","metric":"streak","target":30},
    {"id":"unstoppable","xp":80,"name":"Unstoppable","category":"Streaks","description":"Read at least one article on 60 consecutive days.","icon":"zap","metric":"streak","target":60},
    {"id":"the-century-club","xp":120,"name":"The Century Club","category":"Streaks","description":"Read at least one article on 100 consecutive days.","icon":"crown","metric":"streak","target":100},
    # Quizzes
    {"id":"pop-quiz","xp":5,"name":"Pop Quiz","category":"Quizzes","description":"Complete your first article quiz.","icon":"clipboard-check","metric":"quizzes","target":1},
    {"id":"quick-learner","xp":10,"name":"Quick Learner","category":"Quizzes","description":"Complete 5 article quizzes.","icon":"lightbulb","metric":"quizzes","target":5},
    {"id":"quiz-regular","xp":15,"name":"Quiz Regular","category":"Quizzes","description":"Complete 10 article quizzes.","icon":"brain-circuit","metric":"quizzes","target":10},
    {"id":"quiz-machine","xp":25,"name":"Quiz Machine","category":"Quizzes","description":"Complete 25 article quizzes.","icon":"list-checks","metric":"quizzes","target":25},
    {"id":"knowledge-seeker","xp":40,"name":"Knowledge Seeker","category":"Quizzes","description":"Complete 50 article quizzes.","icon":"graduation-cap","metric":"quizzes","target":50},
    {"id":"walking-trivia","xp":60,"name":"Walking Trivia","category":"Quizzes","description":"Complete 100 article quizzes.","icon":"trophy","metric":"quizzes","target":100},
    {"id":"flawless","xp":15,"name":"Flawless","category":"Quizzes","description":"Get a perfect score on an article quiz.","icon":"target","metric":"perfect_quizzes","target":1},
    {"id":"perfectionist","xp":35,"name":"Perfectionist","category":"Quizzes","description":"Get perfect scores on 5 article quizzes.","icon":"gem","metric":"perfect_quizzes","target":5},
    {"id":"unquestionable","xp":75,"name":"Unquestionable","category":"Quizzes","description":"Get perfect scores on 20 article quizzes.","icon":"award","metric":"perfect_quizzes","target":20},
    # Exploration
    {"id":"worldly","xp":20,"name":"Worldly","category":"Exploration","description":"Read articles from 5 different categories.","icon":"globe","metric":"categories","target":5},
    {"id":"renaissance-reader","xp":30,"name":"Renaissance Reader","category":"Exploration","description":"Read articles from 7 different categories.","icon":"palette","metric":"categories","target":7},
    {"id":"jack-of-all-trades","xp":50,"name":"Jack of All Trades","category":"Exploration","description":"Read articles from all 10 NEWSFLASH categories.","icon":"compass","metric":"categories","target":10},
    {"id":"international-correspondent","xp":30,"name":"International Correspondent","category":"Exploration","description":"Read 25 Foreign Affairs articles.","icon":"plane","metric":"foreign_affairs","target":25},
    {"id":"home-turf","xp":25,"name":"Home Turf","category":"Exploration","description":"Read 25 India articles.","icon":"landmark","metric":"india","target":25},
    {"id":"science-enthusiast","xp":25,"name":"Science Enthusiast","category":"Exploration","description":"Read 25 Science articles.","icon":"flask-conical","metric":"science","target":25},
    {"id":"tech-savvy","xp":25,"name":"Tech Savvy","category":"Exploration","description":"Read 25 Technology articles.","icon":"cpu","metric":"technology","target":25},
    {"id":"culture-vulture","xp":25,"name":"Culture Vulture","category":"Exploration","description":"Read 25 Art & Culture articles.","icon":"drama","metric":"art_culture","target":25},
    {"id":"curious-mind","xp":25,"name":"Curious Mind","category":"Exploration","description":"Read 25 Oddities articles.","icon":"eye","metric":"oddities","target":25},
    {"id":"broadcaster","xp":40,"name":"Broadcaster","category":"Exploration","description":"Read articles from 10 different news sources.","icon":"radio-tower","metric":"sources","target":10},
    # Daily goals
    {"id":"goal-getter","xp":25,"name":"Goal Getter","category":"Daily Goals","description":"Complete all 3 daily reading goals in one day (18 unique articles).","icon":"flag","metric":"max_daily_reads","target":18},
    {"id":"overachiever","xp":60,"name":"Overachiever","category":"Daily Goals","description":"Complete all 3 daily reading goals on 7 different days.","icon":"medal","metric":"days_all_read_goals","target":7},
    {"id":"quiz-whiz","xp":30,"name":"Quiz Whiz","category":"Daily Goals","description":"Complete both daily quiz goals in one day (3 quizzes).","icon":"brain","metric":"max_daily_quizzes","target":3},
    {"id":"double-duty","xp":50,"name":"Double Duty","category":"Daily Goals","description":"Complete all 5 daily goals in one day: 3 reading goals and both quiz goals.","icon":"layers","metric":"double_duty_days","target":1},
    {"id":"consistency-counts","xp":40,"name":"Consistency Counts","category":"Daily Goals","description":"Complete at least one daily goal on 15 different days.","icon":"calendar-check-2","metric":"days_any_goal","target":15},
    {"id":"the-long-game","xp":75,"name":"The Long Game","category":"Daily Goals","description":"Complete at least one daily goal on 50 different days.","icon":"chart","metric":"days_any_goal","target":50},
    # Secret achievements
    {"id":"night-owl","xp":15,"name":"Night Owl","category":"Secret","description":"Read an article between midnight and 4 AM IST.","hint":"Some stories are best discovered when the rest of the world is asleep...","icon":"moon-star","secret":True,"metric":"night_owl","target":1},
    {"id":"early-bird","xp":15,"name":"Early Bird","category":"Secret","description":"Read an article before 6 AM IST.","hint":"The day's headlines don't wait for the sun.","icon":"sunrise","secret":True,"metric":"early_bird","target":1},
    {"id":"the-rabbit-hole","xp":25,"name":"The Rabbit Hole","category":"Secret","description":"Read 10 unique articles in a single day.","hint":"One interesting story has a habit of leading to another...","icon":"rabbit","secret":True,"metric":"max_daily_reads","target":10},
    {"id":"oddly-specific","xp":20,"name":"Oddly Specific","category":"Secret","description":"Read 10 Oddities articles.","hint":"The strange, the curious, the wonderfully inexplicable.","icon":"search","secret":True,"metric":"oddities","target":10},
    {"id":"the-perfectionists-nightmare","xp":20,"name":"The Perfectionist's Nightmare","category":"Secret","description":"Complete an article quiz and score zero.","hint":"Not every answer has to be right to teach you something.","icon":"circle-x","secret":True,"metric":"zero_quiz","target":1},
    {"id":"against-the-clock","xp":30,"name":"Against the Clock","category":"Secret","description":"Read an article within 5 minutes of its publication.","hint":"Be there before the ink is dry.","icon":"clock","secret":True,"metric":"breaking_read","target":1},
    {"id":"the-completionist","xp":100,"name":"The Completionist","category":"Secret","description":"Unlock 45 other achievements.","hint":"A collection is never complete until it is almost complete.","icon":"sparkles","secret":True,"metric":"unlocked_others","target":45},
    {"id":"the-final-piece","xp":150,"name":"The Final Piece","category":"Secret","description":"Unlock all 49 other achievements.","hint":"There is only one sticker left to find.","icon":"crown","secret":True,"metric":"unlocked_others","target":49},
]

assert len(ACHIEVEMENTS) == 50
assert all(isinstance(item.get("xp"), int) and item["xp"] > 0 for item in ACHIEVEMENTS)
