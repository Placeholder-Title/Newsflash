import json
import logging
import os
import random
from datetime import datetime, timezone

import requests
import trafilatura
from openai import OpenAI

QUIZ_VERSION = 5
MIN_ARTICLE_TEXT = 80
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class PublisherAccessBlocked(RuntimeError):
    """The publisher denied access to the full article."""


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


def extract_article_text(url):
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
    if response.status_code == 403:
        raise PublisherAccessBlocked("Publisher returned HTTP 403.")
    response.raise_for_status()
    article_text = _extract(response.text)
    if len(article_text) < MIN_ARTICLE_TEXT:
        raise RuntimeError(
            "The publisher page did not expose enough article text to create a reliable quiz."
        )
    return article_text


def _rss_metadata_source(article):
    """Build a labelled fallback source from stored RSS text and article metadata."""
    summary = (article["summary"] or "").strip()
    ai_summary = (article["ai_summary"] or "").strip()
    why_important = (article["ai_why_important"] or "").strip()
    title = (article["title"] or "").strip()
    source_names = (article["source_names"] or "").strip()
    source_categories = (article["source_categories"] or "").strip()
    author = (article["author"] or "").strip()
    published_at = (article["published_at"] or "").strip()
    ai_category = (article["ai_category"] or "").strip()

    # Prefer the original RSS description. The editorial summary is a secondary
    # fallback when an RSS feed supplied no usable description.
    if len(summary) >= 40:
        factual_text = summary
        source_kind = "RSS description and article metadata"
    elif len(ai_summary) >= 40:
        factual_text = ai_summary
        source_kind = "available article summary and metadata"
    else:
        raise RuntimeError(
            "Publisher returned HTTP 403 and this article has no usable RSS description."
        )

    metadata = [
        f"Headline: {title}" if title else "",
        f"Publisher/source: {source_names}" if source_names else "",
        f"Author: {author}" if author else "",
        f"Published: {published_at}" if published_at else "",
        f"Feed category: {source_categories}" if source_categories else "",
        f"NEWSFLASH category: {ai_category}" if ai_category else "",
        f"Why it matters (editorial context, not a source of new facts): {why_important}" if why_important else "",
    ]
    return source_kind, "\n".join(x for x in metadata if x) + "\n\nRSS/article summary:\n" + factual_text


def _create_quiz(client, article, source_text, source_kind):
    source_length = len(source_text)
    if source_kind == "full publisher article":
        question_count = 1 if source_length < 350 else 2 if source_length < 900 else 3
    else:
        question_count = 1 if source_length < 650 else 2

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

    if source_kind == "full publisher article":
        source_rules = (
            "- Use only the supplied full publisher article text for factual answers. "
            "Do not use the headline, RSS, summaries, or outside knowledge to supply facts.\n"
            "- Ask about specific reported evidence: a named person or organisation's "
            "role, a particular number or comparison, a sequence of events, a stated "
            "reason, a method, a location, or a qualification in the reporting.\n"
        )
    else:
        source_rules = (
            "- This is the RSS/metadata fallback because the publisher returned HTTP 403. "
            "Use only information explicitly present in the supplied RSS/article summary "
            "and metadata. Do not invent details or supplement it with outside knowledge.\n"
            "- Keep questions proportionate to the short source: test a concrete detail, "
            "relationship, named entity, or fact actually stated in the summary. Do not "
            "pretend the summary contains details it does not contain.\n"
            "- Headline, publisher, author, date and category may be tested only when "
            "the requested answer is directly present in those metadata fields.\n"
        )

    response = client.responses.create(
        model=os.environ.get("OPENAI_MODEL", "gpt-6-luna"),
        input=(
            "You are writing a challenging but fair reading-comprehension quiz for NEWSFLASH. "
            "The reader must have read the supplied source carefully to answer. "
            f"Create exactly {question_count} multiple-choice question(s).\n\n"
            "STRICT RULES:\n"
            f"{source_rules}"
            "- Avoid generic questions like 'what is the main topic?' or anything "
            "answerable from a vague impression alone.\n"
            "- Make all four options plausible and similar in length, specificity, "
            "grammar and level of detail.\n"
            "- Distractors should be believable but contradicted by, or not supported "
            "by, the supplied source. Do not invent obscure facts.\n"
            "- Spread correct answers across different option positions.\n"
            "- Explanations must point to the relevant supplied detail.\n"
            f"- Create exactly {question_count} fair question(s).\n\n"
            f"Headline (context): {article['title']}\n\n"
            f"SOURCE TYPE: {source_kind}\n"
            f"SOURCE TEXT AND METADATA:\n{source_text[:12000]}"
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
    return quiz


def generate_article_quiz(conn, article):
    """Generate/cache a quiz; use RSS and metadata only when the publisher returns 403."""
    cached = conn.execute(
        "SELECT quiz_json FROM article_quizzes WHERE article_id = ? AND quiz_version = ?",
        (article["id"], QUIZ_VERSION),
    ).fetchone()
    if cached:
        return json.loads(cached["quiz_json"])

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Quiz generation is not configured.")
    client = OpenAI(api_key=api_key)

    try:
        article_text = extract_article_text(article["url"])
        source_kind = "full publisher article"
    except PublisherAccessBlocked:
        source_kind, article_text = _rss_metadata_source(article)
        logging.info(
            "Publisher returned HTTP 403 for article %s; generating quiz from RSS and metadata",
            article["id"],
        )

    quiz = _create_quiz(client, article, article_text, source_kind)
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
        """SELECT a.id, a.title, a.url, a.summary, a.ai_summary,
                  a.ai_why_important, a.ai_category, a.author, a.published_at,
                  GROUP_CONCAT(DISTINCT s.name) AS source_names,
                  GROUP_CONCAT(DISTINCT s.category) AS source_categories
           FROM editions e
           JOIN edition_articles ea ON ea.edition_id = e.id
           JOIN articles a ON a.id = ea.article_id
           LEFT JOIN article_sources ax ON ax.article_id = a.id
           LEFT JOIN sources s ON s.id = ax.source_id
           WHERE e.edition_date = ?
           GROUP BY a.id
           ORDER BY ea.position""",
        (edition_date,),
    ).fetchall()

    generated = 0
    failed = 0
    for article in articles:
        cached = conn.execute(
            "SELECT 1 FROM article_quizzes WHERE article_id = ? AND quiz_version = ?",
            (article["id"], QUIZ_VERSION),
        ).fetchone()
        if cached:
            continue
        try:
            generate_article_quiz(conn, article)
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
