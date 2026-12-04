"""Crawler package for analyzing course structures."""

from getdump.crawler.course_parser import (
    extract_lesson_id,
    is_lesson_url,
    normalize_lesson_url_for_ytdlp,
    scan_course,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import ContentBlock, Course, Lesson, Section

__all__ = [
    "ContentBlock",
    "Course",
    "Lesson",
    "Section",
    "extract_lesson_id",
    "fetch_lesson_page",
    "is_lesson_url",
    "normalize_lesson_url_for_ytdlp",
    "scan_course",
]
