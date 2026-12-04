"""Extractor for converting lesson HTML content into structured ContentBlocks."""

import logging
import re

from bs4 import BeautifulSoup, Tag
from markdownify import markdownify

from getdump.config import (
    LESSON_CONTENT_SELECTORS,
    MIN_TEXT_COVERAGE,
    POLL_SELECTORS,
    TEST_SELECTORS,
    UNWANTED_SELECTORS,
    VIEW_BADGE_SELECTORS,
)
from getdump.crawler.models import ContentBlock

logger = logging.getLogger(__name__)

_BLOCK_TAGS = frozenset(
    {"div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "section", "article", "form"}
)
_BADGE_CANDIDATE_TAGS = ("span", "small", "div", "p", "em", "i", "b", "strong", "label")
_TEXT_BADGE_RE = re.compile(
    r"^(?:просмотрен[оа]?|просмотрели|урок\s+пройден)(?:[\s:•·\-–—/|\d]*(?:раз[а]?)?)?$",
    re.IGNORECASE,
)


def _decompose_selectors(soup: BeautifulSoup, selectors: list[str]) -> None:
    """Decompose all elements matching any CSS selector in *selectors*."""
    for selector in selectors:
        for el in soup.select(selector):
            if el.parent is not None:
                el.decompose()


def _collect_interactive_elements(soup: BeautifulSoup) -> set[int]:
    """Return object IDs of all poll and quiz/test containers in *soup*."""
    ids: set[int] = set()
    for selector in [*POLL_SELECTORS, *TEST_SELECTORS]:
        for el in soup.select(selector):
            ids.add(id(el))
    return ids


def _is_inside_interactive(tag: Tag, interactive_ids: set[int]) -> bool:
    """Return True if *tag* is or sits inside an interactive poll/test container."""
    return id(tag) in interactive_ids or any(id(p) in interactive_ids for p in tag.parents)


def _decompose_text_badges(soup: BeautifulSoup, interactive_ids: set[int]) -> None:
    """Decompose leaf/inline badge elements whose text is only a view/completion marker."""
    for el in soup.find_all(_BADGE_CANDIDATE_TAGS):
        if el.parent is None or _is_inside_interactive(el, interactive_ids):
            continue
        if el.find(_BLOCK_TAGS) is not None:
            continue
        text = " ".join(el.stripped_strings)
        if text and _TEXT_BADGE_RE.match(text):
            el.decompose()


def _decompose_h1_headings(soup: BeautifulSoup, interactive_ids: set[int]) -> None:
    """Remove page-level H1 headings so lesson title comes solely from lesson.title."""
    for h1 in soup.find_all("h1"):
        if h1.parent is not None and not _is_inside_interactive(h1, interactive_ids):
            h1.decompose()


def _normalized_text(tag: Tag) -> str:
    """Return whitespace-collapsed plain text of *tag*."""
    return " ".join(tag.get_text(" ", strip=True).split())


def _find_content_containers(soup: BeautifulSoup) -> list[Tag]:
    """Select all outermost matching content containers in DOM order."""
    if not LESSON_CONTENT_SELECTORS:
        return []
    combined_selector = ", ".join(LESSON_CONTENT_SELECTORS)
    matched = soup.select(combined_selector)
    if not matched:
        return []
    matched_ids = {id(tag) for tag in matched}
    return [tag for tag in matched if not any(id(parent) in matched_ids for parent in tag.parents)]


def _find_common_parent(soup: BeautifulSoup, containers: list[Tag], extracted_len: int) -> Tag:
    """Locate the nearest common parent container of *containers* below <html>."""
    fallback = soup.body if soup.body else soup
    if len(containers) == 1:
        ancestors = [
            p
            for p in containers[0].parents
            if isinstance(p, Tag) and p.name not in ("[document]", "html")
        ]
        if not ancestors:
            return fallback
        # Skip pure single-container wrappers that add no extra text
        for ancestor in ancestors:
            if len(_normalized_text(ancestor)) > extracted_len:
                return ancestor
        return ancestors[-1]

    other_ancestor_sets = [
        {id(p) for p in c.parents if isinstance(p, Tag)} for c in containers[1:]
    ]
    for parent in containers[0].parents:
        if (
            isinstance(parent, Tag)
            and parent.name not in ("[document]", "html")
            and all(id(parent) in s for s in other_ancestor_sets)
        ):
            return parent
    return fallback


def _find_widest_parent(soup: BeautifulSoup, common_parent: Tag) -> Tag:
    """Return the widest suitable parent container inside <html> (preferring <body>)."""
    if soup.body is not None:
        return soup.body
    ancestors = [
        p
        for p in common_parent.parents
        if isinstance(p, Tag) and p.name not in ("[document]", "html")
    ]
    return ancestors[-1] if ancestors else common_parent


def _escalate_if_incomplete(soup: BeautifulSoup, containers: list[Tag]) -> list[Tag]:
    """Escalate to the widest suitable parent if matched containers cover < MIN_TEXT_COVERAGE."""
    extracted_len = sum(len(_normalized_text(c)) for c in containers)
    common_parent = _find_common_parent(soup, containers, extracted_len)
    parent_len = len(_normalized_text(common_parent))
    if parent_len > 0 and (extracted_len / parent_len) < MIN_TEXT_COVERAGE:
        widest = _find_widest_parent(soup, common_parent)
        logger.debug(
            "Content coverage %.2f < %.2f (%d/%d chars); escalating extraction to <%s>",
            extracted_len / parent_len,
            MIN_TEXT_COVERAGE,
            extracted_len,
            parent_len,
            widest.name,
        )
        return [widest]
    return containers


def _replace_interactive_blocks(
    soup: BeautifulSoup,
    container: Tag,
    selectors: list[str],
    *,
    kind: str,
    marker_prefix: str,
    default_title: str,
    special_blocks: dict[str, ContentBlock],
    processed_ids: set[int],
    marker_counter: int,
) -> int:
    """Replace poll or quiz elements in *container* with placeholder markers."""
    for sel in selectors:
        for el in container.select(sel):
            if any(id(p) in processed_ids for p in el.parents):
                continue
            marker = f"{marker_prefix}{marker_counter}"
            marker_counter += 1
            processed_ids.add(id(el))

            raw_html = str(el)
            heading = el.find(["h2", "h3", "h4", "h5", "h6"])
            label_el = el.find(["legend", "label"])
            title = (
                el.get("data-title")
                or el.get("title")
                or (heading.get_text(strip=True) if heading else None)
                or (label_el.get_text(strip=True) if label_el else None)
                or default_title
            )
            special_blocks[marker] = ContentBlock(
                kind=kind,
                title=str(title) or default_title,
                html=raw_html,
                content=raw_html,
            )
            placeholder = soup.new_tag("div")
            placeholder.string = f"\n\n{marker}\n\n"
            el.replace_with(placeholder)
    return marker_counter


def _normalize_headings(container: Tag) -> None:
    """Rebuild h1-h6 text with spaces so adjacent spans do not glue together."""
    for heading in container.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        text = " ".join(heading.stripped_strings)
        if text:
            heading.string = text
        else:
            heading.decompose()


def _extract_blocks_from_containers(
    soup: BeautifulSoup,
    containers: list[Tag],
) -> list[ContentBlock]:
    """Convert selected containers to ordered text, poll, and quiz ContentBlocks."""
    special_blocks: dict[str, ContentBlock] = {}
    processed_ids: set[int] = set()
    marker_counter = 0

    for container in containers:
        marker_counter = _replace_interactive_blocks(
            soup,
            container,
            POLL_SELECTORS,
            kind="poll",
            marker_prefix="GETDUMPBLOCKPOLL",
            default_title="Опрос",
            special_blocks=special_blocks,
            processed_ids=processed_ids,
            marker_counter=marker_counter,
        )
        marker_counter = _replace_interactive_blocks(
            soup,
            container,
            TEST_SELECTORS,
            kind="quiz",
            marker_prefix="GETDUMPBLOCKTEST",
            default_title="Тест",
            special_blocks=special_blocks,
            processed_ids=processed_ids,
            marker_counter=marker_counter,
        )
        _normalize_headings(container)

    combined_html = "\n\n".join(str(c) for c in containers)
    raw_markdown = markdownify(
        combined_html,
        heading_style="ATX",
        strip=["script", "style"],
    )

    marker_pattern = r"(GETDUMPBLOCK(?:POLL|TEST)\d+)"
    parts = re.split(marker_pattern, raw_markdown)

    blocks: list[ContentBlock] = []
    for part in parts:
        cleaned_part = part.strip()
        if not cleaned_part:
            continue

        if cleaned_part in special_blocks:
            blocks.append(special_blocks[cleaned_part])
        else:
            clean_md = re.sub(r"\n{3,}", "\n\n", cleaned_part).strip()
            if clean_md:
                blocks.append(
                    ContentBlock(
                        kind="text",
                        title="Текст урока",
                        html=clean_md,
                        content=clean_md,
                    )
                )

    return blocks


def extract_content_blocks(lesson_html: str) -> list[ContentBlock]:
    """Parse lesson HTML and extract content blocks in DOM order.

    - Removes unwanted tags, view/completion badges, breadcrumbs, and page-level H1 headings.
    - Collects all outermost matching containers from LESSON_CONTENT_SELECTORS in DOM order
      (falling back to <body> when none match).
    - Escalates to the widest suitable parent container if extracted text covers less than
      MIN_TEXT_COVERAGE of the nearest common parent's raw text.
    - Rebuilds h1-h6 text with spaces so adjacent spans do not concatenate without spaces.
    - Identifies poll and test/quiz blocks, preserving them as ContentBlock(kind='poll'/'quiz', html=raw_html).
    - Converts remaining HTML to Markdown using markdownify while preserving DOM order.
    """
    if not lesson_html or not lesson_html.strip():
        return []

    soup = BeautifulSoup(lesson_html, "html.parser")

    _decompose_selectors(soup, UNWANTED_SELECTORS)
    _decompose_selectors(soup, VIEW_BADGE_SELECTORS)

    interactive_ids = _collect_interactive_elements(soup)
    _decompose_text_badges(soup, interactive_ids)
    _decompose_h1_headings(soup, interactive_ids)

    containers = _find_content_containers(soup)
    if not containers:
        containers = [soup.body if soup.body else soup]
    else:
        containers = _escalate_if_incomplete(soup, containers)

    return _extract_blocks_from_containers(soup, containers)
