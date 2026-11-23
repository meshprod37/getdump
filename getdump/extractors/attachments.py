"""Extractor for lesson attachments (documents, archives, images)."""

import logging
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

from getdump.config import (
    ATTACHMENT_EXTENSIONS,
    ATTACHMENT_URL_MARKERS,
    LESSON_URL_PATTERNS,
)

logger = logging.getLogger(__name__)


@dataclass
class Attachment:
    """Represents a downloadable lesson attachment."""

    url: str
    title: str
    ext: str


def is_lesson_link(url: str) -> bool:
    """Check if the given URL points to another lesson rather than a file."""
    try:
        parsed = urllib.parse.urlparse(url)
        target = f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
        return any(bool(re.search(pat, target)) for pat in LESSON_URL_PATTERNS)
    except Exception:
        return False


def extract_attachments(lesson_html: str) -> list[Attachment]:
    """Extract downloadable file attachments from lesson HTML.

    - Detects links with file extensions defined in config.ATTACHMENT_EXTENSIONS.
    - Detects links with endpoint markers in config.ATTACHMENT_URL_MARKERS or download attributes.
    - Extracts title from link text, download attribute, title attribute, or URL basename.
    - Filters out service links (javascript:, #, mailto:) and lesson page links.
    - Deduplicates identical URLs while preserving DOM appearance order.
    """
    if not lesson_html or not lesson_html.strip():
        return []

    try:
        soup = BeautifulSoup(lesson_html, "lxml")
    except Exception:
        soup = BeautifulSoup(lesson_html, "html.parser")

    seen_urls: set[str] = set()
    attachments: list[Attachment] = []

    valid_exts = {ext.lower().lstrip(".") for ext in ATTACHMENT_EXTENSIONS}
    markers = [m.lower() for m in ATTACHMENT_URL_MARKERS]

    for a in soup.find_all("a", href=True):
        href = a.get("href", "").strip()
        if not href or href == "#" or href.startswith("#"):
            continue

        href_lower = href.lower()
        if href_lower.startswith(("javascript:", "mailto:", "tel:")):
            continue

        if is_lesson_link(href):
            continue

        try:
            parsed = urllib.parse.urlparse(href)
            url_path = parsed.path
        except Exception:
            url_path = href

        raw_ext = Path(url_path).suffix.lstrip(".").lower()
        has_download_attr = a.has_attr("download")

        is_attachment = False
        ext = ""

        if raw_ext in valid_exts:
            is_attachment = True
            ext = raw_ext
        elif any(marker in href_lower for marker in markers) or has_download_attr:
            is_attachment = True
            ext = raw_ext if raw_ext in valid_exts else raw_ext

        if not is_attachment:
            continue

        if href in seen_urls:
            continue
        seen_urls.add(href)

        # Title extraction: text > download attribute > title attribute > url basename
        link_text = a.get_text(strip=True)
        download_attr = a.get("download", "")
        if isinstance(download_attr, list):
            download_attr = download_attr[0] if download_attr else ""
        download_attr = str(download_attr).strip()

        title_attr = a.get("title", "")
        if isinstance(title_attr, list):
            title_attr = title_attr[0] if title_attr else ""
        title_attr = str(title_attr).strip()

        if link_text:
            title = link_text
        elif download_attr:
            title = download_attr
        elif title_attr:
            title = title_attr
        else:
            unquoted_path = urllib.parse.unquote(url_path)
            basename = Path(unquoted_path).name
            title = basename or "attachment"

        attachments.append(Attachment(url=href, title=title, ext=ext))

    return attachments
