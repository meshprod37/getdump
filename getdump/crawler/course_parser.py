"""Parser for scanning course structure: sections, modules, and lessons."""

import logging
import re
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from getdump.auth.session import extract_base_domain
from getdump.config import (
    BACK_LINK_MARKERS,
    CARD_BADGE_PATTERNS,
    CONTAINER_URL_PATTERNS,
    LESSON_URL_PATTERNS,
    LOGIN_PATH_MARKER,
    MAX_CONTAINER_PAGES,
    MAX_RETRIES,
    MAX_SCAN_DEPTH,
    REQUEST_DELAY_SEC,
    RETRY_BACKOFF_SEC,
    SCAN_LESSONS_PROBE,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Course, Lesson, Section

logger = logging.getLogger(__name__)

_BREADCRUMB_SELECTORS: tuple[str, ...] = (
    ".breadcrumb",
    ".breadcrumbs",
    "[aria-label*='breadcrumb']",
    "[aria-label*='Breadcrumb']",
    "[class*='breadcrumb']",
    "[id*='breadcrumb']",
)

_BACK_LINK_SELECTORS: tuple[str, ...] = (
    "[class*='back-link']",
    "[class*='back_link']",
    "[class*='backlink']",
)

_GENERIC_CTA_RE = re.compile(
    r"^(?:открыть(?:\s+(?:модуль|урок|курс|доступ|материал))?|"
    r"перейти(?:\s+(?:к\s+(?:модулю|уроку|курсу)|в\s+модуль))?|"
    r"подробнее|смотреть|начать|изучить|читать|далее)$",
    re.IGNORECASE,
)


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


def _match_container(url: str) -> tuple[str, str] | None:
    """Return (dedup_key, container_id) for URLs matching CONTAINER_URL_PATTERNS."""
    for pattern in CONTAINER_URL_PATTERNS:
        match = re.search(pattern, url)
        if match:
            groups = match.groupdict()
            cid = groups.get("id") or (match.group(1) if match.lastindex else "")
            if not cid:
                continue
            kind = groups.get("kind") or ""
            key = f"{kind}:{cid}" if kind else cid
            return key, cid
    return None


def extract_container_id(url: str) -> str | None:
    """Extract numeric container ID from URL matching CONTAINER_URL_PATTERNS."""
    matched = _match_container(url)
    return matched[1] if matched else None


def _extract_container_key(url: str) -> str | None:
    """Extract canonical deduplication key for a container URL."""
    matched = _match_container(url)
    return matched[0] if matched else None


def is_container_url(url: str) -> bool:
    """Check if the provided URL points to a container page (stream/course/training)."""
    return extract_container_id(url) is not None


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


@dataclass
class _QueueItem:
    """Item in the BFS container traversal queue."""

    key: str
    url: str
    card_title: str
    depth: int


def _clean_text_parts(strings: Iterable[str]) -> str:
    """Normalize whitespace, drop badge/counter strings and case-insensitive duplicates."""
    badge_patterns = [re.compile(pat, re.IGNORECASE) for pat in CARD_BADGE_PATTERNS]
    kept: list[str] = []
    seen: set[str] = set()

    for raw in strings:
        part = " ".join(raw.split())
        if not part:
            continue
        if any(pat.match(part) for pat in badge_patterns):
            continue
        key = part.casefold()
        if key in seen:
            continue
        seen.add(key)
        kept.append(part)

    return " ".join(kept)


def _count_distinct_target_links(container: Tag) -> int:
    """Count distinct lesson and container targets inside *container*."""
    targets: set[str] = set()
    for a in container.find_all("a"):
        href = a.get("href", "")
        if not isinstance(href, str):
            continue
        href = href.strip()
        if not href or href == "#" or href.startswith("javascript:"):
            continue
        lesson_id = extract_lesson_id(href)
        if lesson_id:
            targets.add(f"lesson:{lesson_id}")
            continue
        container_key = _extract_container_key(href)
        if container_key:
            targets.add(f"container:{container_key}")
    return len(targets)


def _extract_link_title(anchor: Tag, fallback: str) -> str:
    """Extract clean title from a card/link, prioritizing h1-h6 over stripped strings."""
    heading = anchor.find(["h1", "h2", "h3", "h4", "h5", "h6"])
    if heading is not None:
        title = _clean_text_parts(heading.stripped_strings)
        if title:
            return title

    anchor_text = _clean_text_parts(anchor.stripped_strings)
    is_cta = not anchor_text or bool(_GENERIC_CTA_RE.match(anchor_text))

    depth = 0
    for parent in anchor.parents:
        if parent.name in ("body", "html", "[document]", None) or depth >= 4:
            break
        depth += 1
        if _count_distinct_target_links(parent) > 1:
            break
        classes = " ".join(parent.get("class", [])) if isinstance(parent.get("class"), list) else ""
        parent_id = str(parent.get("id", ""))
        is_card = "card" in classes.lower() or "card" in parent_id.lower()
        if is_card or is_cta:
            card_heading = parent.find(["h1", "h2", "h3", "h4", "h5", "h6"])
            if card_heading is not None:
                title = _clean_text_parts(card_heading.stripped_strings)
                if title:
                    return title
            if is_cta:
                title_el = parent.select_one("[class*='title'], [class*='name']")
                if title_el is not None and title_el is not anchor:
                    title = _clean_text_parts(title_el.stripped_strings)
                    if title:
                        return title

    return anchor_text or fallback


def _is_inside_chrome(tag: Tag) -> bool:
    """Return True if *tag* sits inside nav, footer, or breadcrumb chrome."""
    for parent in tag.parents:
        if parent.name in ("nav", "footer"):
            return True
        classes = " ".join(parent.get("class", [])) if isinstance(parent.get("class"), list) else ""
        aria = str(parent.get("aria-label", ""))
        if "breadcrumb" in classes.lower() or "breadcrumb" in aria.lower():
            return True
    return False


def _extract_h1_title(soup: BeautifulSoup) -> str | None:
    """Return cleaned H1 text, preferring headings outside navigation chrome."""
    h1_tags = soup.find_all("h1")
    for h1 in h1_tags:
        if not _is_inside_chrome(h1):
            text = _clean_text_parts(h1.stripped_strings)
            if text:
                return text
    for h1 in h1_tags:
        text = _clean_text_parts(h1.stripped_strings)
        if text:
            return text
    return None


def _extract_doc_title(soup: BeautifulSoup) -> str | None:
    """Extract clean document <title> without platform suffixes."""
    if soup.title and soup.title.get_text(strip=True):
        raw_title = " ".join(soup.title.get_text(" ", strip=True).split())
        cleaned = raw_title.split(" — ")[0].split(" | ")[0].strip()
        return cleaned or raw_title
    return None


def _strip_container_chrome(soup: BeautifulSoup) -> None:
    """Remove nav, header, footer, breadcrumbs, and back-link elements from a container page."""
    for tag in soup.find_all(["script", "style", "nav", "header", "footer"]):
        if tag.parent is not None:
            tag.decompose()

    for selector in (*_BREADCRUMB_SELECTORS, *_BACK_LINK_SELECTORS):
        for el in soup.select(selector):
            if el.parent is not None:
                el.decompose()

    markers = [m.lower() for m in BACK_LINK_MARKERS if m]
    for anchor in list(soup.find_all("a")):
        if anchor.parent is None:
            continue
        anchor_text = " ".join(anchor.stripped_strings).lower()
        if anchor_text and any(marker in anchor_text for marker in markers):
            anchor.decompose()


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
    #    (skip headings inside anchors or single-item cards, which are item titles)
    for prev_heading in anchor.find_all_previous(["h2", "h3", "h4"]):
        if any(p is anchor for p in prev_heading.parents):
            continue
        if prev_heading.find_parent("a") is not None:
            continue
        card_parent = prev_heading.find_parent(
            class_=lambda c: bool(c)
            and any("card" in cls.lower() for cls in (c if isinstance(c, list) else [c]))
        )
        if card_parent is not None and _count_distinct_target_links(card_parent) <= 1:
            continue
        sec_title = _clean_text_parts(prev_heading.stripped_strings) or prev_heading.get_text(
            strip=True
        )
        sec_id = str(id(prev_heading))
        return sec_id, sec_title

    # 3. Flat structure fallback
    return "default_section", course_title


def _probe_lessons(client: httpx.Client, course: Course, probe_count: int) -> None:
    """Probe accessibility for the first *probe_count* lessons in *course*."""
    if probe_count <= 0:
        return
    all_found_lessons = [les for sec in course.sections for les in sec.lessons]
    for lesson in all_found_lessons[:probe_count]:
        try:
            fetch_lesson_page(client, lesson)
        except Exception as probe_exc:
            logger.warning("Error probing lesson %s: %s", lesson.id, probe_exc)


def _scan_single_page(
    client: httpx.Client,
    entry_url: str,
    base_domain: str,
    probe_count: int,
) -> Course:
    """Scan a lesson or unknown (non-container) entry URL using single-page parsing."""
    resp = _http_get_with_retries(client, entry_url)
    if resp is None:
        logger.warning("Failed to fetch entry page: %s", entry_url)
        return Course(id="0", title="Ошибка загрузки страницы", url=entry_url, sections=[])

    final_url = str(resp.url)
    if LOGIN_PATH_MARKER in final_url or LOGIN_PATH_MARKER in resp.url.path:
        logger.warning("Course scan redirected to login page: %s", final_url)
        return Course(id="0", title="Не авторизован", url=entry_url, sections=[])

    html_text = resp.text
    soup = BeautifulSoup(html_text, "html.parser")

    course_title = _extract_h1_title(soup) or _extract_doc_title(soup) or "Курс"

    hint_lesson_match = re.search(r"window\.lessonId\s*=\s*['\"]?(\d+)['\"]?", html_text)
    hint_training_match = re.search(r"window\.trainingId\s*=\s*['\"]?(\d+)['\"]?", html_text)

    course_id = "course"
    if hint_training_match:
        course_id = hint_training_match.group(1)
    elif extract_lesson_id(entry_url):
        course_id = extract_lesson_id(entry_url) or "course"

    seen_lesson_ids: set[str] = set()
    sections_map: dict[str, Section] = {}
    sections_order: list[str] = []

    for anchor in soup.find_all("a"):
        href = anchor.get("href", "")
        if not isinstance(href, str):
            continue
        href = href.strip()
        if not href or href == "#" or href.startswith("javascript:"):
            continue

        lesson_id = extract_lesson_id(href)
        if not lesson_id or lesson_id in seen_lesson_ids:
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
        lesson_title = _extract_link_title(anchor, fallback=f"Урок {lesson_id}")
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
        return Course(
            id=course_id,
            title=course_title,
            url=entry_url,
            sections=[single_section],
        )

    ordered_sections = [sections_map[key] for key in sections_order]
    if len(ordered_sections) == 1 and ordered_sections[0].title != course_title:
        ordered_sections[0].title = course_title

    course = Course(
        id=course_id,
        title=course_title,
        url=entry_url,
        sections=ordered_sections,
    )
    _probe_lessons(client, course, probe_count)
    return course


def _warn_if_cards_without_containers(
    soup: BeautifulSoup,
    page_title: str,
    all_hrefs: list[str],
    unrecognized_hrefs: list[str],
    lesson_links_found: int,
    container_links_found: int,
) -> None:
    """Log a warning with found hrefs if cards exist but no container links matched."""
    if container_links_found > 0:
        return
    if not soup.select("[class*='card']"):
        return
    if not unrecognized_hrefs and lesson_links_found > 0:
        return

    preview = ", ".join(all_hrefs[:20])
    if len(all_hrefs) > 20:
        preview += f" ... (+{len(all_hrefs) - 20})"
    if len(preview) > 500:
        preview = preview[:497] + "..."
    logger.warning(
        "На странице '%s' обнаружены карточки, но не найдено ссылок на контейнеры. "
        "Найденные href (%d): [%s]",
        page_title,
        len(all_hrefs),
        preview,
    )


def _scan_containers_bfs(
    client: httpx.Client,
    entry_url: str,
    base_domain: str,
    probe_count: int,
    log_cb: Callable[[str], None] | None,
) -> Course:
    """Perform BFS traversal across container pages (stream -> modules -> lessons)."""
    entry_key = _extract_container_key(entry_url) or entry_url
    queue: deque[_QueueItem] = deque(
        [_QueueItem(key=entry_key, url=entry_url, card_title="", depth=0)]
    )
    seen_container_keys: set[str] = {entry_key}
    seen_urls: set[str] = {entry_url}
    seen_lesson_ids: set[str] = set()

    entry_title = "Курс"
    course_id = extract_container_id(entry_url) or "course"
    entry_flat_lessons: list[Lesson] = []
    entry_direct_sections_map: dict[str, Section] = {}
    entry_direct_sections_order: list[str] = []

    child_sections_map: dict[str, Section] = {}
    child_sections_order: list[str] = []
    any_child_containers_found = False
    pages_fetched = 0

    while queue:
        if pages_fetched >= MAX_CONTAINER_PAGES:
            warn_msg = (
                f"Превышен лимит сканирования страниц ({MAX_CONTAINER_PAGES}); "
                f"оставшиеся {len(queue)} страниц пропущены."
            )
            logger.warning(warn_msg)
            if log_cb:
                log_cb(warn_msg)
            break

        item = queue.popleft()
        current_num = pages_fetched + 1
        total_known = pages_fetched + 1 + len(queue)
        display_name = item.card_title or item.url
        progress_msg = f"Сканирование страницы {current_num}/{total_known}: {display_name}"
        logger.info(progress_msg)
        if log_cb:
            log_cb(progress_msg)

        resp = _http_get_with_retries(client, item.url)
        pages_fetched += 1

        if resp is None:
            if item.depth == 0:
                logger.warning("Failed to fetch entry page: %s", entry_url)
                return Course(
                    id="0",
                    title="Ошибка загрузки страницы",
                    url=entry_url,
                    sections=[],
                )
            logger.warning("Failed to fetch container page: %s", item.url)
            continue

        final_url = str(resp.url)
        if LOGIN_PATH_MARKER in final_url or LOGIN_PATH_MARKER in resp.url.path:
            if item.depth == 0:
                logger.warning("Course scan redirected to login page: %s", final_url)
                return Course(id="0", title="Не авторизован", url=entry_url, sections=[])
            logger.warning("Container page redirected to login page: %s", final_url)
            continue

        if resp.status_code >= 400:
            logger.warning(
                "HTTP error %d on container page: %s", resp.status_code, item.url
            )
            if item.depth > 0:
                continue

        seen_urls.add(final_url)
        final_key = _extract_container_key(final_url)
        if final_key:
            seen_container_keys.add(final_key)

        html_text = resp.text
        soup = BeautifulSoup(html_text, "html.parser")

        h1_title = _extract_h1_title(soup)
        if item.depth == 0:
            entry_title = h1_title or _extract_doc_title(soup) or "Курс"
            hint_training_match = re.search(
                r"window\.trainingId\s*=\s*['\"]?(\d+)['\"]?", html_text
            )
            if hint_training_match:
                course_id = hint_training_match.group(1)
            page_title = entry_title
        else:
            page_title = (
                h1_title
                or item.card_title
                or _extract_doc_title(soup)
                or f"Модуль {item.key}"
            )
            if item.key in child_sections_map:
                child_sections_map[item.key].title = page_title

        _strip_container_chrome(soup)

        all_hrefs: list[str] = []
        unrecognized_hrefs: list[str] = []
        lesson_links_found = 0
        container_links_found = 0
        url_base = final_url or base_domain or entry_url

        for anchor in soup.find_all("a"):
            href = anchor.get("href", "")
            if not isinstance(href, str):
                continue
            href = href.strip()
            if not href or href == "#" or href.startswith("javascript:"):
                continue

            all_hrefs.append(href)

            lesson_id = extract_lesson_id(href)
            if lesson_id:
                lesson_links_found += 1
                if lesson_id in seen_lesson_ids:
                    continue
                seen_lesson_ids.add(lesson_id)

                lesson_title = _extract_link_title(anchor, fallback=f"Урок {lesson_id}")
                lesson_url = urljoin(url_base, href)

                if item.depth == 0:
                    entry_flat_lessons.append(
                        Lesson(
                            id=lesson_id,
                            title=lesson_title,
                            url=lesson_url,
                            order=len(entry_flat_lessons) + 1,
                        )
                    )
                    sec_key, sec_title = _find_section_for_anchor(anchor, entry_title)
                    if sec_key not in entry_direct_sections_map:
                        sec_order = len(entry_direct_sections_order) + 1
                        sec_id = sec_key if not sec_key.isdigit() else f"section-{sec_order}"
                        entry_direct_sections_map[sec_key] = Section(
                            id=sec_id,
                            title=sec_title,
                            order=sec_order,
                            lessons=[],
                        )
                        entry_direct_sections_order.append(sec_key)
                    sec_target = entry_direct_sections_map[sec_key]
                    sec_target.lessons.append(
                        Lesson(
                            id=lesson_id,
                            title=lesson_title,
                            url=lesson_url,
                            order=len(sec_target.lessons) + 1,
                        )
                    )
                else:
                    target_sec = child_sections_map[item.key]
                    target_sec.lessons.append(
                        Lesson(
                            id=lesson_id,
                            title=lesson_title,
                            url=lesson_url,
                            order=len(target_sec.lessons) + 1,
                        )
                    )
                continue

            child_key = _extract_container_key(href)
            if child_key:
                container_links_found += 1
                any_child_containers_found = True
                child_url = urljoin(url_base, href)
                if child_key in seen_container_keys or child_url in seen_urls:
                    continue
                seen_container_keys.add(child_key)
                seen_urls.add(child_url)

                child_id = extract_container_id(href) or child_key
                card_title = _extract_link_title(anchor, fallback=f"Модуль {child_id}")
                sec_id = child_id if child_id not in child_sections_map else child_key
                child_sections_map[child_key] = Section(
                    id=sec_id,
                    title=card_title,
                    order=0,
                    lessons=[],
                )
                child_sections_order.append(child_key)

                if item.depth + 1 <= MAX_SCAN_DEPTH:
                    queue.append(
                        _QueueItem(
                            key=child_key,
                            url=child_url,
                            card_title=card_title,
                            depth=item.depth + 1,
                        )
                    )
                else:
                    logger.warning(
                        "Достигнута максимальная глубина сканирования (%d), пропуск: %s",
                        MAX_SCAN_DEPTH,
                        child_url,
                    )
                continue

            unrecognized_hrefs.append(href)

        _warn_if_cards_without_containers(
            soup=soup,
            page_title=page_title,
            all_hrefs=all_hrefs,
            unrecognized_hrefs=unrecognized_hrefs,
            lesson_links_found=lesson_links_found,
            container_links_found=container_links_found,
        )

    ordered_sections: list[Section] = []
    if entry_flat_lessons:
        if any_child_containers_found or len(entry_direct_sections_order) <= 1:
            ordered_sections.append(
                Section(
                    id="entry",
                    title=entry_title,
                    order=1,
                    lessons=entry_flat_lessons,
                )
            )
        else:
            for key in entry_direct_sections_order:
                ordered_sections.append(entry_direct_sections_map[key])

    for child_key in child_sections_order:
        sec = child_sections_map[child_key]
        if sec.lessons:
            ordered_sections.append(sec)

    for idx, sec in enumerate(ordered_sections, start=1):
        sec.order = idx

    course = Course(
        id=course_id,
        title=entry_title,
        url=entry_url,
        sections=ordered_sections,
    )
    _probe_lessons(client, course, probe_count)
    return course


def scan_course(
    client: httpx.Client,
    entry_url: str,
    probe_count: int = SCAN_LESSONS_PROBE,
    log_cb: Callable[[str], None] | None = None,
) -> Course:
    """Scan and build the complete Course structure from an entry URL.

    - Determines entry page type: lesson, container (stream/course/training), or unknown.
    - For container entry URLs, performs BFS across nested containers up to
      MAX_SCAN_DEPTH and MAX_CONTAINER_PAGES, stripping navigation chrome and
      back-links before extracting lesson and child-container links.
    - For lesson or unknown entry URLs, parses the single page as before.
    - Deduplicates lesson IDs and container IDs (first occurrence wins).
    - Gracefully handles login redirects, network errors, and unknown DOM without raising.
    - Probes accessibility of the first `probe_count` lessons.
    """
    try:
        base_domain = extract_base_domain(entry_url)
        logger.info("Scanning course from entry URL: %s (base domain: %s)", entry_url, base_domain)

        if is_container_url(entry_url):
            return _scan_containers_bfs(
                client=client,
                entry_url=entry_url,
                base_domain=base_domain,
                probe_count=probe_count,
                log_cb=log_cb,
            )

        return _scan_single_page(
            client=client,
            entry_url=entry_url,
            base_domain=base_domain,
            probe_count=probe_count,
        )

    except Exception as exc:
        logger.warning("Unexpected error during course scan: %s", exc, exc_info=True)
        return Course(
            id="0",
            title="Ошибка сканирования",
            url=entry_url,
            sections=[],
        )
