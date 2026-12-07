
# NEWSFLASH

An AI-powered news curation platform that automatically discovers, evaluates, curates and gamifies the most interesting journalism from a predefined collection of journalistic sources.

## Project Vision

To create a platform that filters through the overwhelming amount of daily news and surfaces the stories that genuinely deserve attention.

## Core Features

- Automated news collection through RSS feeds and APIs.
- AI-powered article evaluation and ranking.
- Duplicate detection and related-story clustering.
- Intelligent article categorisation.
- Concise AI-generated summaries.
- Automated daily news editions.
- Links to original journalistic sources.
- Cookie-based anonymous user identification.

## Run

Instructions for running the backend will be added here.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python |
| AI | OpenAI API |
| Database | SQLite / PostgreSQL |
| News collection | RSS feeds |
| Frontend | Next.js |
| Version control | Git / GitHub |

## Editorial Philosophy

We curate journalism that informs, surprises and expands people's understanding of the world.

We prioritise substance over popularity, diversity over repetition, and genuine public interest over sensationalism.

## Development Status

Currently in the initial planning and development phase.

## Roadmap

- [ ] Establish initial publication sources.
- [ ] Build RSS ingestion system.
- [ ] Implement article database.
- [ ] Develop AI editorial scoring engine.
- [ ] Implement article clustering and deduplication.
- [ ] Generate automated daily editions.
- [ ] Build website frontend.
- [ ] Deploy the platform.

## Accounts and email verification

NEWSFLASH supports anonymous reading and optional email/password accounts. Email verification is required before sign-in. When a reader registers, their current generated username and progress become the account's canonical identity. When they sign in on another device, that device's guest progress is merged into the account, with duplicate article reads and XP transactions deduplicated.

See [README-ACCOUNTS.md](README-ACCOUNTS.md) for Railway environment variables, Resend email setup, account routes, and deployment notes.
