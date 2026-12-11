# NEWSFLASH Dopamine Pack

This feature pack is intentionally isolated.

## Master switch
Set the Railway environment variable `NEWSFLASH_DOPAMINE_ENABLED` to `0` (or `false`) to disable all dopamine UI effects and Lucky XP. Set it to `1` to re-enable them. The default is enabled.

## Remove completely
If you decide you do not want the pack:
1. Remove the `{% include "partials/dopamine_assets.html" %}` line from the page templates.
2. Delete `templates/partials/dopamine_assets.html`.
3. Delete `static/dopamine.js` and `static/dopamine.css`.
4. Remove the optional `DOPAMINE_ENABLED` setting, the `lucky_read` bonus block and `newsflash_lucky_xp` cookie block from `web.py`, and the `/api/me/achievement-unlocks` route.
5. Remove the `newsflash:xp-change` event dispatch from `templates/partials/floating_daily_goals.html`.

No database schema or existing XP reward values are changed. Lucky XP is a separate +5 XP bonus with a 4% chance on a reader's first unique article open. Existing article XP and quiz XP remain unchanged.
