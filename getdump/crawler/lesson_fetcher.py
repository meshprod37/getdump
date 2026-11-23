"""Fetcher for individual lesson pages."""

import logging

import httpx

from getdump.config import LOGIN_PATH_MARKER
from getdump.crawler.models import Lesson

logger = logging.getLogger(__name__)


def fetch_lesson_page(client: httpx.Client, lesson: Lesson | str) -> str | None:
    """Fetch a single lesson HTML page using client session.

    If redirected to LOGIN_PATH_MARKER, logs the lesson as unavailable and returns None.
    Catches network errors gracefully without raising exceptions.
    """
    if isinstance(lesson, Lesson):
        url = lesson.url
        title = lesson.title
        lesson_id = lesson.id
    else:
        url = str(lesson)
        title = url
        lesson_id = ""

    logger.info("Fetching lesson page: '%s' (ID %s, %s)", title, lesson_id, url)
    try:
        response = client.get(url)
    except httpx.RequestError as exc:
        logger.warning(
            "Lesson '%s' (ID %s) unavailable: network error: %s",
            title,
            lesson_id,
            exc,
        )
        return None

    final_url = str(response.url)
    if LOGIN_PATH_MARKER in final_url or LOGIN_PATH_MARKER in response.url.path:
        logger.warning(
            "Lesson '%s' (ID %s) unavailable: redirected to login page (%s)",
            title,
            lesson_id,
            final_url,
        )
        return None

    if response.status_code >= 400:
        logger.warning(
            "Lesson '%s' (ID %s) unavailable: HTTP status %d",
            title,
            lesson_id,
            response.status_code,
        )
        return None

    return response.text
