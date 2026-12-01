# Daily News Curator — fetching backend

This is the first backend milestone: collect article metadata from a configurable list of RSS feeds and store it in SQLite.

It does **not** use an LLM yet. First we need reliable collection and deduplication.

## Requirements

- Python 3.10+
- Internet access
- `pip`

## Setup (Linux / CachyOS, fish or bash)

```bash
cd news-curator-backend
python -m venv .venv
source .venv/bin/activate.fish   # fish
# For bash/zsh instead: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python main.py
```

Show the latest 20 stored articles without fetching again:

```bash
python main.py --list-only --limit 20
```

## Configure sources

Edit `sources.json`. Each entry needs:

- `name`: display name for the publication/feed
- `feed_url`: RSS feed URL
- `category`: optional broad category

A publication can have multiple feeds (for example, World, Science and Technology).

## Database

The SQLite database is created at `data/news.db`.

Tables:
- `sources`: configured feeds
- `articles`: unique articles
- `article_sources`: links an article to every feed that published it

The `article_sources` table means the same URL appearing in multiple feeds is stored once but retains all source associations.

## Current limitations

- RSS feeds differ in the amount of metadata and article text they expose.
- This prototype stores feed summaries, not full article text.
- URL-based deduplication does not yet identify two different URLs covering the same event.
- Feed availability and publisher terms can change; check each source's permitted use.
- No AI scoring, summaries, website or hosted database yet.

## Next milestone

Add tests and better feed diagnostics, then introduce event-level grouping and LLM-based editorial scoring.
