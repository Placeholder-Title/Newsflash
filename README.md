# NEWSFLASH

**The world is weird. Stay informed.**

NEWSFLASH is an AI-assisted news curation website that makes keeping up with journalism more engaging and less overwhelming. It collects stories from configured RSS feeds, uses AI to help summarise and categorise them, and encourages readers to explore through quizzes, reading goals and achievements.

Live site: https://newsflash.ink

## Features

- Curated daily news from the feeds in `sources.json`.
- AI-assisted article summaries and categorisation.
- Ten categories: Nature, Science, Technology, Foreign Affairs, India, Business, Health, Art & Culture, Oddities and General.
- Persistent anonymous reading progress and unique article tracking.
- Cached, three-question article quizzes (one attempt per visitor per article).
- XP, daily reading and quiz goals, and streaks.
- 100 achievements with progress-based unlocks.
- Reader profiles, generated usernames and a global leaderboard.
- Unlockable cosmetic nameplates based on accumulated XP.
- Optional email/password accounts, verification and cross-device progress.
- An About section explaining the project's impact and purpose.

## Technology

| Area | Stack |
|---|---|
| Web application | Python, Flask, Jinja |
| RSS ingestion | Python, feedparser |
| AI summaries and quizzes | OpenAI API |
| Database | SQLite |
| Transactional email | Resend |
| Hosting | Railway, Gunicorn |

The web application is in `web.py`; the RSS and AI worker is in `main.py`. Supporting modules include `achievements.py`, `daily_goals.py` and `retention.py`.

## Local setup

Requirements: Python 3.10 or newer. An OpenAI API key is needed for AI-powered processing.

1. Clone the repository:

   ```bash
   git clone https://github.com/Placeholder-Title/Newsflash.git
   cd Newsflash
   ```

2. Create a virtual environment and activate it.

   Linux/macOS (bash or zsh):
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```

   Linux (fish):
   ```fish
   python -m venv .venv
   source .venv/bin/activate.fish
   ```

   Windows (PowerShell):
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

3. Install dependencies and create your local environment file:

   ```bash
   pip install -r requirements.txt
   cp .env.example .env
   ```

4. Edit `.env`. Set a unique `SECRET_KEY` (generate one with `python -c "import secrets; print(secrets.token_hex(32))"`) and your `OPENAI_API_KEY`. For local HTTP development, set `COOKIE_SECURE=false`. Email features also need a Resend API key and a sender domain verified with Resend.

5. Start the Flask app:

   ```bash
   python web.py
   ```

   Visit http://127.0.0.1:5000.

6. In a second terminal, activate the same virtual environment and start the RSS/AI worker:

   ```bash
   python main.py --worker
   ```

   One-off worker commands: `python main.py --fetch-once`, `python main.py --publish-now`, and `python main.py --list-edition`.

The web app and worker must use the same database. Keep local development separate from production data.

## Environment variables

See [`.env.example`](.env.example) for the template.

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Persistent Flask session signing key |
| `OPENAI_API_KEY` | OpenAI API access |
| `OPENAI_MODEL` | Optional model override supported by your API account |
| `MAX_DAILY_SCORING_ARTICLES` | Maximum article-scoring attempts per Asia/Kolkata day (default: `150`); failed attempts count toward the cap |
| `RESEND_API_KEY` | Resend transactional email |
| `MAIL_FROM` | Sender address on a verified domain |
| `PUBLIC_BASE_URL` | Public site origin used in email links |
| `COOKIE_SECURE` | `true` behind HTTPS; `false` for local HTTP |
| `NEWSFLASH_DB_PATH` | Optional database path override where supported |

Never commit `.env`, API keys, passwords or other secrets.

## Railway deployment

The production site uses a persistent Railway volume for SQLite.

- Run the web service with Gunicorn targeting `web:app`.
- Run the RSS/AI worker as a separate service using `python main.py --worker`.
- Mount the persistent volume for both processes at the same path and configure the database path consistently.
- Configure production environment variables, including a stable `SECRET_KEY`, `OPENAI_API_KEY`, `PUBLIC_BASE_URL=https://newsflash.ink` and Resend settings if email is enabled.
- Set `COOKIE_SECURE=true`.
- Verify the sending domain and DNS records in Resend before using account verification or password-reset emails.

**Database warning:** never replace the production database with a blank local copy or remove the persistent volume during deployment. Back up the volume before migrations or operational changes. Application startup may create/migrate tables, but that does not replace existing reader data.

## Accounts and reader progress

Reading is available without an account. The site assigns a persistent anonymous visitor identity to a browser. A reader can register and verify an email address; their existing identity and progress are associated with the account. When they sign in on another device, guest activity can be merged, with duplicate reads and XP transactions deduplicated.

Routes:
- `/account` — sign in or register.
- `/verify-email/<token>` — verify an email address.
- `/resend-verification` — request another verification email.
- `/forgot-password` and `/reset-password/<token>` — password recovery.
- `/logout` — sign out.

Keep the database and Flask secret key persistent. Verification and password-reset links expire.

## News sources

Edit [`sources.json`](sources.json) to configure RSS publications and their categories. Feed availability and publisher access policies can change. NEWSFLASH links readers to original reporting; AI summaries and categories are a quick guide, not a replacement for reading the source article.

## Repository layout

```text
web.py              Flask application and routes
main.py             RSS ingestion, AI processing and daily edition worker
achievements.py     Achievement definitions and evaluation
daily_goals.py      Daily reading and quiz goals
retention.py        Reader retention logic
sources.json        RSS source configuration
requirements.txt    Python dependencies
templates/          Jinja templates
static/             CSS, images and frontend assets
data/               Runtime data and wordlists
```

## Development

- Keep secrets, databases, caches and virtual environments out of Git.
- Test database changes against a disposable copy before deploying.
- Check Python syntax before pushing:

  ```bash
  python -m py_compile web.py main.py achievements.py daily_goals.py retention.py
  ```

- The repository does not currently include a comprehensive automated test suite; syntax checks do not replace functional testing.
- Do not overwrite newer source files or the production database with an older patch/archive.

## Editorial philosophy

We aim to surface journalism that informs, surprises and broadens people's understanding of the world. NEWSFLASH prioritises substance over popularity, variety over repetition, and interesting or overlooked stories alongside major headlines.
