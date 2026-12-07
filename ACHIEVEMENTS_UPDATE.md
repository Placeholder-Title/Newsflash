# NEWSFLASH achievements update

- The scrapbook now contains 100 achievements, each with its own SVG icon and difficulty-weighted XP reward.
- Achievement progress is calculated from unique Read More opens, IST timestamps, article categories, source associations and completed quiz attempts.
- The 50 additional achievements use measurable site data. The original country/topic-based concepts were adapted to category/source challenges because the current article schema does not store reliable country or topic-entity tags.
- **The Final Piece** now requires all 99 other achievements. Any legacy unlock earned under the old 50-achievement threshold is revoked, along with its XP transaction, when progress is evaluated.
- **NEWSFLASH Legend** requires 10,000 unique articles and awards 1,000 XP.
- Existing quiz rewards remain score-based: 0/3 = 0 XP, 1/3 = 5 XP, 2/3 = 10 XP, 3/3 = 20 XP.
- The ZIP intentionally excludes `.env` files, `.git`, virtual environments and SQLite databases. Keep the existing local database and Railway persistent volume; this is a code update, not a database replacement.
