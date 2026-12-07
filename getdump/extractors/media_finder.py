"""Extractor for direct audio/media URLs embedded in lesson HTML."""

import html
import logging
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup, Tag

from getdump.config import (
    EMBED_URL_MARKERS,
    MEDIA_AUDIO_EXTENSIONS,
    MEDIA_AUDIO_SELECTORS,
)
from getdump.extractors.attachments import is_lesson_link

logger = logging.getLogger(__name__)

_PRIORITY_DATA_ATTRS: tuple[str, ...] = (
    "data-src",
    "data-audio",
    "data-audio-url",
    "data-mp3",
    "data-url",
    "data-file",
)
_EXPLICIT_AUDIO_DATA_ATTRS: frozenset[str] = frozenset({"data-audio", "data-audio-url", "data-mp3"})
_TITLE_ATTRS: tuple[str, ...] = ("title", "data-title", "data-name", "data-label", "alt")
_IGNORED_SCHEMES: tuple[str, ...] = ("#", "javascript:", "mailto:", "tel:", "data:")


@dataclass
class MediaItem:
    """Represents a direct downloadable media item found in lesson HTML."""

    kind: str
    url: str
    title: str


def _is_ignored_url(url: str) -> bool:
    """Return True if *url* is empty or a non-downloadable service reference."""
    stripped = url.strip().lower()
    return not stripped or stripped.startswith(_IGNORED_SCHEMES)


def _has_audio_extension(url: str, valid_exts: set[str]) -> bool:
    """Check whether the URL path ends with one of *valid_exts*."""
    try:
        path = urllib.parse.urlparse(url).path
    except Exception:
        path = url
    ext = Path(path).suffix.lstrip(".").lower()
    return ext in valid_exts


def _looks_like_url_or_path(value: str) -> bool:
    """Heuristic check that an attribute value looks like a URL or file path."""
    stripped = value.strip()
    if not stripped or stripped.startswith("{") or stripped.lower() in {"true", "false", "1", "0"}:
        return False
    return stripped.startswith(("http://", "https://", "//", "/", "./", "../")) or (
        "/" in stripped and not any(ch.isspace() for ch in stripped)
    )


def _attr_str(tag: Tag, attr: str) -> str:
    """Extract a single attribute value from a BeautifulSoup Tag as stripped str."""
    val = tag.get(attr)
    if val is None:
        return ""
    if isinstance(val, list):
        val = val[0] if val else ""
    return str(val).strip()


def _build_audio_url_regex(valid_exts: set[str]) -> re.Pattern[str] | None:
    """Build a regex matching direct http(s) audio URLs with extensions from *valid_exts*."""
    if not valid_exts:
        return None
    exts_pattern = "|".join(re.escape(ext) for ext in sorted(valid_exts))
    return re.compile(
        r"""https?://[^\s"'<>\\?#]+?\.(?:"""
        + exts_pattern
        + r""")(?:\?[^\s"'<>\\,;\]\)}#]+)?(?=$|[\s"'<>\\,;\]\)}?#])""",
        re.IGNORECASE,
    )


def _build_embedded_path_regex(valid_exts: set[str]) -> re.Pattern[str] | None:
    """Build a regex matching quoted relative /path/file.ext audio references in JSON/config attrs."""
    if not valid_exts:
        return None
    exts_pattern = "|".join(re.escape(ext) for ext in sorted(valid_exts))
    return re.compile(
        rf"""["'](/[^\s"'<>\\?#]+?\.(?:{exts_pattern})(?:\?[^\s"'<>\\#]+)?)["']""",
        re.IGNORECASE,
    )


def _url_basename_title(url: str) -> str:
    """Derive fallback title from URL path basename."""
    try:
        url_path = urllib.parse.urlparse(url).path
    except Exception:
        url_path = url
    basename = Path(urllib.parse.unquote(url_path)).name
    return basename or "audio"


def _extract_media_title(tag: Tag, url: str) -> str:
    """Extract a human-readable title from tag/parent attributes or URL basename."""
    candidates: list[Tag] = [tag]
    if tag.name == "source":
        parent_audio = tag.find_parent("audio")
        if parent_audio is not None:
            candidates.append(parent_audio)

    for candidate in candidates:
        for attr in _TITLE_ATTRS:
            val = _attr_str(candidate, attr)
            if val:
                return val

    if tag.name == "a":
        link_text = tag.get_text(strip=True)
        if link_text:
            return link_text

    return _url_basename_title(url)


def _iter_tag_audio_urls(
    tag: Tag,
    valid_exts: set[str],
    url_regex: re.Pattern[str] | None = None,
    embedded_path_regex: re.Pattern[str] | None = None,
) -> list[str]:
    """Return candidate direct audio URLs attached to *tag* in priority order."""
    urls: list[str] = []

    if tag.name == "audio":
        src = _attr_str(tag, "src")
        if src and not _is_ignored_url(src):
            urls.append(src)
    elif tag.name == "source":
        src = _attr_str(tag, "src")
        if src and not _is_ignored_url(src):
            in_audio = tag.find_parent("audio") is not None
            in_video = tag.find_parent("video") is not None
            if in_audio or (not in_video and _has_audio_extension(src, valid_exts)):
                urls.append(src)
    elif tag.name == "a":
        href = _attr_str(tag, "href")
        if (
            href
            and not _is_ignored_url(href)
            and not is_lesson_link(href)
            and _has_audio_extension(href, valid_exts)
        ):
            urls.append(href)

    # Inspect data-* attributes (explicit selector attrs first, then any remaining data-* attrs)
    checked_attrs: set[str] = set()
    ordered_data_attrs = list(_PRIORITY_DATA_ATTRS) + [
        k for k in tag.attrs if k.startswith("data-") and k not in _PRIORITY_DATA_ATTRS
    ]
    for attr in ordered_data_attrs:
        if attr in checked_attrs or attr in _TITLE_ATTRS:
            continue
        checked_attrs.add(attr)
        val = _attr_str(tag, attr)
        if not val or _is_ignored_url(val) or is_lesson_link(val):
            continue
        if _has_audio_extension(val, valid_exts) or (
            attr in _EXPLICIT_AUDIO_DATA_ATTRS and _looks_like_url_or_path(val)
        ):
            urls.append(val)
        elif val.lstrip().startswith(("{", "[")):
            normalized_val = val.replace(r"\/", "/")
            if url_regex is not None:
                for match in url_regex.finditer(normalized_val):
                    urls.append(match.group(0))
            if embedded_path_regex is not None:
                for match in embedded_path_regex.finditer(normalized_val):
                    candidate = match.group(1)
                    if not _is_ignored_url(candidate) and not is_lesson_link(candidate):
                        urls.append(candidate)

    return urls


def extract_media_urls(lesson_html: str) -> list[MediaItem]:
    """Extract direct downloadable audio/media URLs from lesson HTML in DOM order.

    Inspects ``<audio>``, ``<audio><source>``, ``data-*`` attributes, and ``<a href>``
    links across the entire DOM tree (including hidden tabs and navigation), then runs
    a fallback regex scan of the raw HTML for ``https?://`` audio links in quotes,
    attributes, and JS configs matching :data:`MEDIA_AUDIO_EXTENSIONS`.
    Filters out service links (``javascript:``, ``#``, ``mailto:``) and deduplicates
    identical URLs while preserving first-seen order.
    """
    if not lesson_html or not lesson_html.strip():
        return []

    try:
        soup = BeautifulSoup(lesson_html, "lxml")
    except Exception:
        soup = BeautifulSoup(lesson_html, "html.parser")

    valid_exts = {ext.lower().lstrip(".") for ext in MEDIA_AUDIO_EXTENSIONS if ext.strip()}
    url_regex = _build_audio_url_regex(valid_exts)
    embedded_path_regex = _build_embedded_path_regex(valid_exts)
    seen_urls: set[str] = set()
    items: list[MediaItem] = []

    # Collect tags matching configured selectors + any tag carrying data-* attributes
    selector_tags: set[int] = set()
    if MEDIA_AUDIO_SELECTORS:
        for matched in soup.select(", ".join(MEDIA_AUDIO_SELECTORS)):
            selector_tags.add(id(matched))

    for tag in soup.find_all(True):
        has_data_attr = any(k.startswith("data-") for k in tag.attrs)
        if id(tag) not in selector_tags and not has_data_attr:
            continue

        for url in _iter_tag_audio_urls(
            tag,
            valid_exts,
            url_regex=url_regex,
            embedded_path_regex=embedded_path_regex,
        ):
            if url in seen_urls:
                continue
            seen_urls.add(url)
            title = _extract_media_title(tag, url)
            items.append(MediaItem(kind="audio", url=url, title=title))

    # Fallback strategy: regex scan of raw HTML (attributes, quotes, inline JS configs)
    if url_regex is not None:
        raw_for_scan = html.unescape(lesson_html).replace(r"\/", "/")
        for match in url_regex.finditer(raw_for_scan):
            url = match.group(0)
            if not url or _is_ignored_url(url) or is_lesson_link(url) or url in seen_urls:
                continue
            seen_urls.add(url)
            items.append(MediaItem(kind="audio", url=url, title=_url_basename_title(url)))

    return items


def extract_embed_urls(lesson_html: str) -> list[str]:
    """Extract embedded player iframe ``src`` URLs matching :data:`EMBED_URL_MARKERS`.

    Matches ``iframe[src]`` case-insensitively across the entire DOM tree,
    filtering out service URLs and deduplicating while preserving DOM order.
    """
    if not lesson_html or not lesson_html.strip():
        return []

    markers = [m.lower() for m in EMBED_URL_MARKERS if m.strip()]
    if not markers:
        return []

    try:
        soup = BeautifulSoup(lesson_html, "lxml")
    except Exception:
        soup = BeautifulSoup(lesson_html, "html.parser")

    seen: set[str] = set()
    urls: list[str] = []
    for iframe in soup.select("iframe[src]"):
        src = _attr_str(iframe, "src")
        if not src or _is_ignored_url(src):
            continue
        src_lower = src.lower()
        if not any(marker in src_lower for marker in markers):
            continue
        if src in seen:
            continue
        seen.add(src)
        urls.append(src)

    return urls
