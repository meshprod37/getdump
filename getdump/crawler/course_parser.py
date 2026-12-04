"""Parser for scanning course structure: sections and lessons."""

import logging
import re
import time
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from getdump.auth.session import extract_base_domain
from getdump.config import (
    LESSON_URL_PATTERNS,
    LOGIN_PATH_MARKER,
    MAX_RETRIES,
    REQUEST_DELAY_SEC,
    RETRY_BACKOFF_SEC,
    SCAN_LESSONS_PROBE,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Course, Lesson, Section

logger = logging.getLogger(__name__)


def extract_lesson_id(url: str) -> str | None:
    """Extract numeric lesson ID from URL matching supported LESSON_URL_PATTERNS.

    Supports both query form (?id={id}) and path form (/view/id/{id}).
    """
    for pattern in LESSON_URL_PATTERNS:
        match = re.search(pattern, url)
        if match:
            return match.group("id")
    return None


def is_lesson_url(url: str) -> bool:
    """Check if the provided URL points to a single lesson."""
    return extract_lesson_id(url) is not None


_PATH_LESSON_RE = re.compile(r"^(?:/pl)?/teach/control/lesson/view/id/(?P<id>\d+)/?$")
_QUERY_LESSON_PATH_RE = re.compile(r"^(?:/pl)?/teach/control/lesson/view/?$")


def normalize_lesson_url_for_ytdlp(lesson_url: str, base_domain: str) -> str:
    """Normalize a lesson URL to query form with https scheme and domain for yt-dlp.

    Converts path-form ``/teach/control/lesson/view/id/{id}`` (including ``/pl``
    prefix) into ``https://{domain}/teach/control/lesson/view?id={id}``.
    Preserves query-form URLs with normalized ``https://{domain}``.
    """
    raw_url = lesson_url.strip()
    if not raw_url:
        return ""

    clean_base = base_domain.strip().rstrip("/")
    if "://" in clean_base:
        fallback_domain = urlparse(clean_base).netloc.lower()
    else:
        fallback_domain = clean_base.lstrip("/").split("/")[0].lower()

    parse_target = f"https:{raw_url}" if raw_url.startswith("//") else raw_url
    parsed = urlparse(parse_target)
    domain = parsed.netloc.lower() or fallback_domain
    scheme = "https"

    path_match = _PATH_LESSON_RE.match(parsed.path)
    if path_match:
        lesson_id = path_match.group("id")
        prefix = f"{scheme}://{domain}" if domain else ""
        return f"{prefix}/teach/control/lesson/view?id={lesson_id}"

    if _QUERY_LESSON_PATH_RE.match(parsed.path) and "id" in parse_qs(parsed.query):
        prefix = f"{scheme}://{domain}" if domain else ""
        query = f"?{parsed.query}" if parsed.query else ""
        return f"{prefix}{parsed.path}{query}"

    if domain:
        path = parsed.path if not parsed.path or parsed.path.startswith("/") else f"/{parsed.path}"
        query = f"?{parsed.query}" if parsed.query else ""
        return f"{scheme}://{domain}{path}{query}"
    return raw_url


def _http_get_with_retries(client: httpx.Client, url: str) -> httpx.Response | None:
    """Perform GET request with retries, exponential backoff, and rate-limit delay."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            if attempt > 1:
                backoff = RETRY_BACKOFF_SEC * (2 ** (attempt - 2))
                time.sleep(backoff)
            resp = client.get(url)
            if REQUEST_DELAY_SEC > 0:
                time.sleep(REQUEST_DELAY_SEC)
            return resp
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            logger.warning(
                "Request error on %s (attempt %d/%d): %s",
                url,
                attempt,
                MAX_RETRIES,
                exc,
            )
            if attempt == MAX_RETRIES:
                return None
    return None


def _find_section_for_anchor(anchor: Tag, course_title: str) -> tuple[str, str]:
    """Identify the section ID/key and title for a lesson anchor element.

    Traverses up the DOM hierarchy looking for section/module containers with titles.
    Falls back to previous heading sibling, or course title if flat.
    """
    # 1. Search ancestors for section container
    for parent in anchor.parents:
        if parent.name in ("body", "html", "[document]"):
            break

        classes = " ".join(parent.get("class", [])) if isinstance(parent.get("class"), list) else ""
        parent_id = str(parent.get("id", ""))
        is_section_container = any(
            keyword in classes.lower() or keyword in parent_id.lower()
            for keyword in ("section", "part", "module", "chapter", "group", "folder", "accordion")
        )

        if is_section_container:
            # Look for heading inside this container (that is not inside this anchor)
            heading = parent.find(["h2", "h3", "h4", "h5", "h6"])
            if not heading:
                heading = parent.find(
                    class_=re.compile(
                        r"(section|part|module|chapter|group|folder)[-_]?(title|header|name)",
                        re.I,
                    )
                )

            if heading and heading is not anchor and not any(p is anchor for p in heading.parents):
                title = heading.get_text(strip=True)
                sec_id = parent_id or str(id(parent))
                return sec_id, title

    # 2. Check previous heading sibling or predecessor in document
    prev_heading = anchor.find_previous(["h2", "h3", "h4"])
    if (
        prev_heading
        and prev_heading.name != "h1"
        and not any(p is anchor for p in prev_heading.parents)
    ):
        sec_title = prev_heading.get_text(strip=True)
        sec_id = str(id(prev_heading))
        return sec_id, sec_title

    # 3. Flat structure fallback
    return "default_section", course_title


def scan_course(
    client: httpx.Client,
    entry_url: str,
    probe_count: int = SCAN_LESSONS_PROBE,
) -> Course:
    """Scan and build the complete Course structure from an entry URL.

    - Handles both course overview URLs and individual lesson URLs.
    - Collects lesson links in both query and path forms in original DOM order.
    - Groups lessons by sections (or creates a single section for flat structure).
    - Deduplicates lesson IDs (first occurrence wins).
    - Ignores '#', 'javascript:', and empty links.
    - Gracefully handles login redirects or unknown DOM structure without raising exceptions.
    - Probes accessibility of the first `probe_count` lessons.
    """
    try:
        base_domain = extract_base_domain(entry_url)
        logger.info("Scanning course from entry URL: %s (base domain: %s)", entry_url, base_domain)

        resp = _http_get_with_retries(client, entry_url)
        if resp is None:
            logger.warning("Failed to fetch entry page: %s", entry_url)
            return Course(
                id="0",
                title="Ошибка загрузки страницы",
                url=entry_url,
                sections=[],
            )

        final_url = str(resp.url)
        if LOGIN_PATH_MARKER in final_url or LOGIN_PATH_MARKER in resp.url.path:
            logger.warning("Course scan redirected to login page: %s", final_url)
            return Course(id="0", title="Не авторизован", url=entry_url, sections=[])

        html_text = resp.text
        soup = BeautifulSoup(html_text, "html.parser")

        # Determine course title
        course_title = "Курс"
        h1 = soup.find("h1")
        if h1 and h1.get_text(strip=True):
            course_title = h1.get_text(strip=True)
        elif soup.title and soup.title.get_text(strip=True):
            raw_title = soup.title.get_text(strip=True)
            course_title = raw_title.split(" — ")[0].split(" | ")[0].strip() or raw_title

        # Check for window.lessonId or window.trainingId hints
        hint_lesson_match = re.search(r"window\.lessonId\s*=\s*['\"]?(\d+)['\"]?", html_text)
        hint_training_match = re.search(r"window\.trainingId\s*=\s*['\"]?(\d+)['\"]?", html_text)

        course_id = "course"
        if hint_training_match:
            course_id = hint_training_match.group(1)
        elif extract_lesson_id(entry_url):
            course_id = extract_lesson_id(entry_url) or "course"

        # Collect lesson anchors
        seen_lesson_ids: set[str] = set()
        sections_map: dict[str, Section] = {}
        sections_order: list[str] = []

        all_anchors = soup.find_all("a")
        for anchor in all_anchors:
            href = anchor.get("href", "")
            if not isinstance(href, str):
                continue
            href = href.strip()
            if not href or href == "#" or href.startswith("javascript:"):
                continue

            lesson_id = extract_lesson_id(href)
            if not lesson_id:
                continue

            # Deduplicate by lesson ID (first occurrence wins)
            if lesson_id in seen_lesson_ids:
                continue
            seen_lesson_ids.add(lesson_id)

            sec_key, sec_title = _find_section_for_anchor(anchor, course_title)
            if sec_key not in sections_map:
                sec_order = len(sections_order) + 1
                sec_id = sec_key if not sec_key.isdigit() else f"section-{sec_order}"
                sections_map[sec_key] = Section(
                    id=sec_id,
                    title=sec_title,
                    order=sec_order,
                    lessons=[],
                )
                sections_order.append(sec_key)

            target_section = sections_map[sec_key]
            lesson_title = anchor.get_text(strip=True) or f"Урок {lesson_id}"
            lesson_url = urljoin(base_domain or entry_url, href)
            lesson_order = len(target_section.lessons) + 1

            target_section.lessons.append(
                Lesson(
                    id=lesson_id,
                    title=lesson_title,
                    url=lesson_url,
                    order=lesson_order,
                )
            )

        # Fallback: if entry was a lesson URL and no navigation anchors were found
        if not sections_order and is_lesson_url(entry_url):
            fallback_id = extract_lesson_id(entry_url) or (
                hint_lesson_match.group(1) if hint_lesson_match else "1"
            )
            single_lesson = Lesson(
                id=fallback_id,
                title=course_title,
                url=entry_url,
                order=1,
            )
            single_section = Section(
                id="section-1",
                title=course_title,
                order=1,
                lessons=[single_lesson],
            )
            course = Course(
                id=course_id,
                title=course_title,
                url=entry_url,
                sections=[single_section],
            )
            return course

        # If flat structure had only 1 section key
        ordered_sections = [sections_map[key] for key in sections_order]
        if len(ordered_sections) == 1 and ordered_sections[0].title != course_title:
            ordered_sections[0].title = course_title

        course = Course(
            id=course_id,
            title=course_title,
            url=entry_url,
            sections=ordered_sections,
        )

        # Probe accessibility for the first N lessons
        if probe_count > 0:
            all_found_lessons = [les for sec in course.sections for les in sec.lessons]
            for lesson in all_found_lessons[:probe_count]:
                try:
                    fetch_lesson_page(client, lesson)
                except Exception as probe_exc:
                    logger.warning("Error probing lesson %s: %s", lesson.id, probe_exc)

        return course

    except Exception as exc:
        logger.warning("Unexpected error during course scan: %s", exc, exc_info=True)
        return Course(
            id="0",
            title="Ошибка сканирования",
            url=entry_url,
            sections=[],
        )
