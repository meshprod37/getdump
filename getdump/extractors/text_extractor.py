"""Extractor for converting lesson HTML content into structured ContentBlocks."""

import logging
import re

from bs4 import BeautifulSoup, Tag
from markdownify import markdownify

from getdump.config import (
    LESSON_CONTENT_SELECTORS,
    POLL_SELECTORS,
    TEST_SELECTORS,
    UNWANTED_SELECTORS,
)
from getdump.crawler.models import ContentBlock

logger = logging.getLogger(__name__)


def extract_content_blocks(lesson_html: str) -> list[ContentBlock]:
    """Parse lesson HTML and extract content blocks in DOM order.

    - Tolerantly locates the main lesson content container using LESSON_CONTENT_SELECTORS (falling back to <body>).
    - Removes scripts, styles, navigation, headers, footers, login forms.
    - Identifies poll and test/quiz blocks, preserving them as ContentBlock(kind='poll'/'quiz', html=raw_html).
    - Converts remaining HTML to Markdown using markdownify.
    - Images remain as ![alt](url) in Markdown without downloading.
    - Links to other lessons remain regular links.
    - Preserves DOM order of all blocks.
    """
    if not lesson_html or not lesson_html.strip():
        return []

    soup = BeautifulSoup(lesson_html, "html.parser")

    # Remove unwanted tags across the entire document
    for selector in UNWANTED_SELECTORS:
        for unwanted in soup.select(selector):
            unwanted.decompose()

    # Find content container tolerantly
    container: Tag | None = None
    for selector in LESSON_CONTENT_SELECTORS:
        found = soup.select_one(selector)
        if found:
            container = found
            break

    if container is None:
        container = soup.body if soup.body else soup

    # Find and placeholder poll/test blocks
    special_blocks: dict[str, ContentBlock] = {}
    processed_ids: set[int] = set()
    marker_counter = 0

    # Detect polls
    for poll_sel in POLL_SELECTORS:
        for el in container.select(poll_sel):
            if any(id(p) in processed_ids for p in el.parents):
                continue
            marker = f"GETDUMPBLOCKPOLL{marker_counter}"
            marker_counter += 1
            processed_ids.add(id(el))

            raw_html = str(el)
            heading = el.find(["h2", "h3", "h4", "h5", "h6"])
            title = (
                el.get("data-title")
                or el.get("title")
                or (heading.get_text(strip=True) if heading else None)
                or (el.find(["legend", "label"]).get_text(strip=True) if el.find(["legend", "label"]) else None)
                or "Опрос"
            )
            block = ContentBlock(
                kind="poll",
                title=str(title) or "Опрос",
                html=raw_html,
                content=raw_html,
            )
            special_blocks[marker] = block
            placeholder = soup.new_tag("div")
            placeholder.string = f"\n\n{marker}\n\n"
            el.replace_with(placeholder)

    # Detect tests/quizzes
    for test_sel in TEST_SELECTORS:
        for el in container.select(test_sel):
            if any(id(p) in processed_ids for p in el.parents):
                continue
            marker = f"GETDUMPBLOCKTEST{marker_counter}"
            marker_counter += 1
            processed_ids.add(id(el))

            raw_html = str(el)
            heading = el.find(["h2", "h3", "h4", "h5", "h6"])
            title = (
                el.get("data-title")
                or el.get("title")
                or (heading.get_text(strip=True) if heading else None)
                or (el.find(["legend", "label"]).get_text(strip=True) if el.find(["legend", "label"]) else None)
                or "Тест"
            )
            block = ContentBlock(
                kind="quiz",
                title=str(title) or "Тест",
                html=raw_html,
                content=raw_html,
            )
            special_blocks[marker] = block
            placeholder = soup.new_tag("div")
            placeholder.string = f"\n\n{marker}\n\n"
            el.replace_with(placeholder)

    # Convert container HTML to Markdown
    raw_markdown = markdownify(
        str(container),
        heading_style="ATX",
        strip=["script", "style"],
    )

    # Split markdown by markers and construct final ContentBlocks in DOM order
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
