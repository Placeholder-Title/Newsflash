NEWSFLASH — DAILY REWARD CLAIM FRONTEND

This package connects the existing profile reward buttons to the claim endpoint
already present in web.py and fixes the positioning of the Profile notification.

Files included:
- web.py
- templates/profile.html
- templates/partials/streak_badge.html
- static/style.css
- newsflash-claim-frontend.patch

No .env, .env.local, database, .venv, or Git files are included.

Install from the project root:
    cp templates/profile.html templates/profile.html.backup
    cp static/style.css static/style.css.backup
    unzip -o newsflash-claim-frontend.zip web.py templates/profile.html templates/partials/streak_badge.html static/style.css

The claim button now POSTs to:
    /api/me/daily/claim/<goal_key>

The backend route in the included web.py implements this endpoint. If you have
made newer changes to web.py since the uploaded archive, keep your newer file
and apply only the frontend files instead.

Then check:
    python -m py_compile web.py

Do not upload .env.local or any secret files to GitHub or share them.
