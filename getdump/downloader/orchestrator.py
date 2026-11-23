"""Download orchestration engine for coordinating lesson text saving."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from getdump.config import DEFAULT_LESSON_FILENAME, REQUEST_DELAY_SEC
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Course, Lesson
from getdump.downloader.file_downloader import write_text_file
from getdump.downloader.naming import format_numbered_name, sanitize_name
from getdump.extractors.text_extractor import extract_content_blocks
from getdump.storage.layout import plan_course_dirs

logger = logging.getLogger(__name__)


@dataclass
class DownloadReport:
    """Summary report detailing the outcome of a download run."""

    downloaded: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)

    @property
    def total_downloaded(self) -> int:
        return len(self.downloaded)

    @property
    def total_errors(self) -> int:
        return len(self.errors)

    @property
    def total_skipped(self) -> int:
        return len(self.skipped)


# Alias Report for flexible importing
Report = DownloadReport


def run_text_download(
    client: httpx.Client,
    course: Course,
    selected_lesson_ids: list[str] | set[str],
    output_root: Path | str,
    progress_cb: Callable[[int, int, str], None] | None = None,
    lesson_filename: str = DEFAULT_LESSON_FILENAME,
) -> DownloadReport:
    """Download text of selected lessons into planned course directory hierarchy.

    - Iterates over lessons in course order.
    - Fetches lesson page and extracts content blocks.
    - Concatenates text blocks, placing placeholders for poll and test blocks.
    - Writes to planned course directories atomically.
    - Invokes progress_cb(current, total, lesson_title) after each lesson.
    - Tolerates lesson errors without aborting the overall process.
    """
    output_path = Path(output_root)
    report = DownloadReport()

    # Plan directories
    plan = plan_course_dirs(course, output_path)
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    selected_set = set(selected_lesson_ids)
    target_lessons: list[Lesson] = []

    for section in sorted(course.sections, key=lambda s: s.order):
        for lesson in sorted(section.lessons, key=lambda les: les.order):
            if lesson.id in selected_set:
                target_lessons.append(lesson)
            else:
                report.skipped.append(lesson.id)

    total = len(target_lessons)
    logger.info(
        "Starting text download for %d lessons in course '%s'",
        total,
        course.title,
    )

    if total == 0:
        return report

    for idx, lesson in enumerate(target_lessons, start=1):
        try:
            logger.info("[%d/%d] Processing lesson: %s", idx, total, lesson.title)
            html = fetch_lesson_page(client, lesson)

            if not html:
                report.errors.append((lesson.title, "Страница урока недоступна"))
                if progress_cb:
                    progress_cb(idx, total, lesson.title)
                continue

            blocks = extract_content_blocks(html)
            lesson.blocks = blocks

            md_parts: list[str] = [f"# {lesson.title}\n"]
            for block in blocks:
                if block.kind == "text":
                    if block.content:
                        md_parts.append(block.content)
                elif block.kind == "poll":
                    desc = f" ({block.title})" if block.title and block.title != "Опрос" else ""
                    md_parts.append(f"> [Опрос{desc} — будет скачан на следующем этапе]")
                elif block.kind in ("quiz", "test"):
                    desc = f" ({block.title})" if block.title and block.title != "Тест" else ""
                    md_parts.append(f"> [Тест{desc} — будет скачан на следующем этапе]")
                else:
                    md_parts.append(f"> [{block.kind}: {block.title}]")

            full_markdown = "\n\n".join(md_parts).strip() + "\n"

            # Resolve target directory
            lesson_dir = lesson_paths.get(lesson.id)
            if not lesson_dir:
                raw_lesson_name = format_numbered_name(lesson.order, lesson.title)
                lesson_dir = output_path / sanitize_name(course.title) / sanitize_name(raw_lesson_name)

            target_file = lesson_dir / lesson_filename
            written_path = write_text_file(target_file, full_markdown)
            report.downloaded.append(written_path)

            if REQUEST_DELAY_SEC > 0 and idx < total:
                time.sleep(REQUEST_DELAY_SEC)

        except Exception as exc:
            logger.exception("Error during text download of lesson %s: %s", lesson.title, exc)
            report.errors.append((lesson.title, str(exc)))

        finally:
            if progress_cb:
                progress_cb(idx, total, lesson.title)

    logger.info(
        "Text download complete: %d downloaded, %d errors, %d skipped",
        report.total_downloaded,
        report.total_errors,
        report.total_skipped,
    )
    return report
