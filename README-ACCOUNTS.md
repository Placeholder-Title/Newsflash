# NEWSFLASH accounts

The account system keeps anonymous reading available and lets a reader register with an email address and password. Email verification is required before sign-in. The first visitor ID becomes the account's canonical reader ID; when the reader signs in on another browser/device, that device's anonymous reading history and XP ledger are merged into the canonical ID. Article reads and XP are deduplicated by the existing database constraints.

## Railway environment variables

Set these on the Flask web service:

- `SECRET_KEY`: a persistent random secret. Generate with `python -c "import secrets; print(secrets.token_hex(32))"`. Do not rotate casually; doing so invalidates existing sessions.
- `PUBLIC_BASE_URL`: `https://newsflash.ink` (the public website origin used in email links).
- `RESEND_API_KEY`: API key from Resend.
- `MAIL_FROM`: a sender on a domain verified with Resend, e.g. `NEWSFLASH <accounts@newsflash.ink>`.
- `COOKIE_SECURE`: `true` in production; set `false` only for local HTTP development.

In Resend, add and verify `newsflash.ink`, then publish the DNS records Resend provides. The sender address must belong to the verified domain. Do not commit the API key or `SECRET_KEY` to Git.

## Routes

- `/account`: sign in or create an account.
- `/verify-email/<token>`: one-time email verification link (24-hour expiry).
- `/resend-verification`: request another verification link.
- `/forgot-password` and `/reset-password/<token>`: password recovery (24-hour expiry).
- `/logout`: sign out and begin a fresh anonymous visitor identity.

The SQLite migration runs when `web.py` starts. Existing visitor records, generated usernames, article reads, XP transactions, goals, and streak history remain in place. Keep the existing persistent Railway volume and `NEWSFLASH_DB_PATH`; do not replace the production database with a local copy.

## Local development

Copy `.env.example` to `.env` or export the variables in your shell. For local HTTP, set `COOKIE_SECURE=false`. Email delivery requires a valid Resend API key and verified sender domain; without them, account creation is stored as unverified and the page explains how to configure email delivery.
