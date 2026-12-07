NEWSFLASH feature update
========================

Included:
- A dismissible account-creation reminder on Home, Profile, Leaderboard and Impact.
  It is hidden when this browser's visitor is already linked to an account.
- A controlled AI category taxonomy: Nature, Science, Technology, Foreign Affairs,
  India, Business, Health, Art & Culture, Oddities and General.
- Article category tags on the homepage cards.
- On-demand, cached three-question article quizzes in a modal overlay. No separate
  quiz pages are created.
- Quiz attempts are limited to one per visitor per article. A completed quiz awards
  5 XP, regardless of score. Quiz generation is capped at 10 uncached quizzes per
  visitor per IST day to limit API usage.

Deployment:
- Keep your existing Railway database/volume. Do NOT replace it with a blank DB.
- Deploy the updated web.py, main.py, templates and static/style.css.
- The existing OPENAI_API_KEY must be available to the web process as well as the
  RSS worker. OPENAI_MODEL is optional and defaults to the existing project model.
- The new quiz tables are created automatically at web startup. Existing article
  rows are not deleted or reset.
- Existing ai_category values are displayed through category aliases. New articles
  are classified using the controlled taxonomy when the worker scores them.

Validation performed:
- Python syntax compilation for web.py and main.py.
- SQLite execution of the updated tracking-table schema against a copy of the
  supplied database.
- Full live Flask/browser testing was not possible in this environment.
