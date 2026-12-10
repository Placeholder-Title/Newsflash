import json
import logging
import os
import random
from contextlib import contextmanager
from datetime import datetime, timezone

import requests
import trafilatura
from openai import OpenAI

QUIZ_VERSION = 4
MIN_ARTICLE_TEXT = 80
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class PublisherAccessBlocked(RuntimeError):
    """The publisher explicitly denied access; do not retry through a browser."""


def _looks_like_block_page(html):
    sample = (html or "")[:30000].lower()
    markers = (
        "access denied", "request blocked", "temporarily blocked",
        "verify you are human", "captcha", "unusual traffic",
        "automated requests", "enable javascript and cookies to continue",
    )
    return any(marker in sample for marker in markers)


def _extract(html):
    if not html:
        return ""
    text = trafilatura.extract(
        html, include_comments=False, include_tables=True, favor_precision=True
    )
    if not text or len(text.strip()) < 900:
        recalled = trafilatura.extract(
            html, include_comments=False, include_tables=True, favor_recall=True
        )
        if recalled and len(recalled.strip()) > len(text or ""):
            text = recalled
    return (text or "").strip()


class LazyBrowserSession:
    """Launch Chromium only when an accessible page needs JavaScript rendering."""

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.started = False

    def get(self):
        if self.started:
            return self.browser
        self.started = True
        if os.environ.get("QUIZ_BROWSER_ENABLED", "true").lower() not in {"1", "true", "yes"}:
            return None
        try:
            from playwright.sync_api import sync_playwright
            self.playwright = sync_playwright().start()
            self.browser = self.playwright.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            logging.info("Quiz browser session started on demand")
            return self.browser
        except Exception:
            logging.exception("Headless browser unavailable; using normal HTML extraction only")
            self.close()
            return None

    def close(self):
        if self.browser is not None:
            try:
                self.browser.close()
            except Exception:
                pass
            self.browser = None
        if self.playwright is not None:
            try:
                self.playwright.stop()
            except Exception:
                pass
            self.playwright = None


@contextmanager
def browser_session():
    """Lazy, single-browser session used only by the background edition worker."""
    session = LazyBrowserSession()
    try:
        yield session
    finally:
        session.close()


def extract_article_text(url, browser=None):
    response = requests.get(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=(6, 18),
        allow_redirects=True,
    )
    if response.status_code in (401, 403, 429):
        raise PublisherAccessBlocked(
            f"Publisher returned HTTP {response.status_code}; browser retry skipped."
        )
    response.raise_for_status()

    html = response.text
    if _looks_like_block_page(html):
        raise PublisherAccessBlocked("Publisher returned an access-challenge page.")
    article_text = _extract(html)

    # Browser rendering is only for pages that already returned HTTP 200 but
    # contain too little extractable text, typically because the article body
    # is rendered client-side. It is not used to retry 401/403/429 responses.
    browser_instance = browser.get() if browser is not None else None
    if browser_instance is not None and len(article_text) < 900:
        page = None
        try:
            page = browser_instance.new_page()
            navigation = page.goto(url, wait_until="domcontentloaded", timeout=25000)
            if navigation and navigation.status in (401, 403, 429):
                raise PublisherAccessBlocked(
                    f"Publisher returned HTTP {navigation.status} to browser request."
                )
            page.wait_for_timeout(1000)
            rendered_html = page.content()
            if _looks_like_block_page(rendered_html):
                raise PublisherAccessBlocked("Browser received an access-challenge page.")
            rendered_text = _extract(rendered_html)
            if len(rendered_text) > len(article_text):
                article_text = rendered_text
        finally:
            if page is not None:
                page.close()

    if len(article_text) < MIN_ARTICLE_TEXT:
        raise RuntimeError(
            "The publisher page did not expose enough full article text "
            "to create a reliable quiz."
        )
    return article_text


def generate_article_quiz(conn, article, browser=None):
    """Generate and cache a quiz using publisher article text only (never RSS)."""
    cached = conn.execute(
        "SELECT quiz_json FROM article_quizzes WHERE article_id = ? AND quiz_version = ?",
        (article["id"], QUIZ_VERSION),
    ).fetchone()
    if cached:
        return json.loads(cached["quiz_json"])

    article_text = extract_article_text(article["url"], browser=browser)
    source_text = article_text[:12000]
    source_length = len(source_text)
    question_count = 1 if source_length < 350 else 2 if source_length < 900 else 3

    schema = {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "minItems": question_count,
                "maxItems": question_count,
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "options": {
                            "type": "array",
                            "minItems": 4,
                            "maxItems": 4,
                            "items": {"type": "string"},
                        },
                        "answer": {"type": "integer", "minimum": 0, "maximum": 3},
                        "explanation": {"type": "string"},
                    },
                    "required": ["question", "options", "answer", "explanation"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["questions"],
        "additionalProperties": False,
    }

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Quiz generation is not configured.")
    client = OpenAI(api_key=api_key)
    response = client.responses.create(
        model=os.environ.get("OPENAI_MODEL", "gpt-6-luna"),
        input=(
            "You are writing a challenging reading-comprehension quiz for NEWSFLASH. "
            "The reader must have read the article carefully to answer. "
            f"Create exactly {question_count} multiple-choice question(s), each testing "
            "a concrete detail or relationship stated in the article.\n\n"
            "STRICT RULES:\n"
            "- Use only the supplied full publisher article text as the factual source. "
            "Do not use the headline, RSS, summaries, or outside knowledge to supply facts.\n"
            "- Ask about specific reported evidence: a named person or organisation's "
            "role, a particular number or comparison, a sequence of events, a stated "
            "reason, a method, a location, or a qualification in the reporting.\n"
            "- Avoid generic questions like 'what is the main topic?' or anything "
            "answerable from the headline alone.\n"
            "- Make all four options plausible and similar in length, specificity, "
            "grammar and level of detail. Keep the correct option concise.\n"
            "- Distractors should be believable but contradicted by, or not supported "
            "by, the article. Do not invent obscure facts.\n"
            "- Spread correct answers across different option positions.\n"
            "- Explanations must point to the relevant detail in the article.\n"
            f"- Create exactly {question_count} fair question(s).\n\n"
            f"Headline (context only): {article['title']}\n\n"
            f"FULL PUBLISHER ARTICLE TEXT:\n{source_text}"
        ),
        text={
            "format": {
                "type": "json_schema",
                "name": "article_quiz",
                "strict": True,
                "schema": schema,
            }
        },
        max_output_tokens=1200,
    )
    if response.status != "completed" or not response.output_text:
        raise RuntimeError("Quiz generation did not return a completed response.")

    quiz = json.loads(response.output_text)
    for question in quiz["questions"]:
        correct_option = question["options"][int(question["answer"])]
        options = list(question["options"])
        random.shuffle(options)
        question["options"] = options
        question["answer"] = options.index(correct_option)

    conn.execute(
        """INSERT INTO article_quizzes
           (article_id, quiz_json, created_at, quiz_version)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(article_id) DO UPDATE SET
               quiz_json=excluded.quiz_json,
               created_at=excluded.created_at,
               quiz_version=excluded.quiz_version""",
        (
            article["id"],
            json.dumps(quiz),
            datetime.now(timezone.utc).isoformat(),
            QUIZ_VERSION,
        ),
    )
    conn.commit()
    return quiz


def generate_edition_quizzes(conn, edition_date):
    """Pre-generate every selected article quiz sequentially after publication."""
    articles = conn.execute(
        """SELECT a.id, a.title, a.url
           FROM editions e
           JOIN edition_articles ea ON ea.edition_id = e.id
           JOIN articles a ON a.id = ea.article_id
           WHERE e.edition_date = ?
           ORDER BY ea.position""",
        (edition_date,),
    ).fetchall()

    generated = 0
    failed = 0
    with browser_session() as browser:
        for article in articles:
            cached = conn.execute(
                "SELECT 1 FROM article_quizzes WHERE article_id = ? AND quiz_version = ?",
                (article["id"], QUIZ_VERSION),
            ).fetchone()
            if cached:
                continue
            try:
                generate_article_quiz(conn, article, browser=browser)
                generated += 1
                logging.info("Pre-generated quiz for article %s", article["id"])
            except Exception as exc:
                failed += 1
                logging.warning(
                    "Morning quiz generation failed for article %s (%s): %s",
                    article["id"], article["title"], exc,
                )
    logging.info(
        "Edition %s quiz pre-generation complete: generated=%d failed=%d total=%d",
        edition_date, generated, failed, len(articles),
    )
    return generated, failed
