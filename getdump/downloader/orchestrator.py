"""Download orchestration engine for coordinating lesson text, polls, and quizzes saving."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from getdump.config import (
    DEFAULT_LESSON_FILENAME,
    DEFAULT_POLLS_FILENAME,
    DEFAULT_TESTS_FILENAME,
    REQUEST_DELAY_SEC,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Course, Lesson
from getdump.downloader.file_downloader import write_text_file
from getdump.downloader.media_downloader import MediaDownloader
from getdump.downloader.naming import format_numbered_name, sanitize_name
from getdump.extractors.quiz_extractor import (
    parse_poll,
    parse_quiz,
    render_poll_md,
    render_quiz_md,
)
from getdump.extractors.text_extractor import extract_content_blocks
from getdump.storage.layout import plan_course_dirs

logger = logging.getLogger(__name__)


@dataclass
class DownloadReport:
    """Summary report detailing the outcome of a download run."""

    downloaded: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    polls_written: int = 0
    quizzes_written: int = 0

    @property
    def lessons_written(self) -> int:
        return max(0, self.total_downloaded - self.polls_written - self.quizzes_written)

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
    polls_filename: str = DEFAULT_POLLS_FILENAME,
    tests_filename: str = DEFAULT_TESTS_FILENAME,
) -> DownloadReport:
    """Download text, polls, and quizzes of selected lessons into planned course directories.

    - Iterates over lessons in course order.
    - Fetches lesson page and extracts content blocks.
    - Text blocks are concatenated into lesson_dir / 'урок.md' without poll/quiz placeholders.
    - Poll blocks are parsed into lesson_dir / 'опросы.md' (if polls >= 1).
    - Quiz blocks are parsed into lesson_dir / 'тесты.md' (if quizzes >= 1).
    - If a poll/quiz fails to parse, an informative note is left in 'урок.md' and recorded as an error.
    - If there are no polls or quizzes, empty files are NOT created.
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
        "Starting text, poll, and quiz download for %d lessons in course '%s'",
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
            polls_parts: list[str] = []
            quizzes_parts: list[str] = []

            for block in blocks:
                if block.kind == "text":
                    if block.content:
                        md_parts.append(block.content)

                elif block.kind == "poll":
                    poll_data = parse_poll(block.html or block.content or "")
                    if poll_data:
                        polls_parts.append(render_poll_md(poll_data))
                    else:
                        md_parts.append("> [Опрос: не удалось разобрать]")
                        report.errors.append((lesson.title, "Не удалось разобрать блок опроса"))

                elif block.kind in ("quiz", "test"):
                    quiz_data = parse_quiz(block.html or block.content or "")
                    if quiz_data:
                        quizzes_parts.append(render_quiz_md(quiz_data))
                    else:
                        md_parts.append("> [Тест: не удалось разобрать]")
                        report.errors.append((lesson.title, "Не удалось разобрать блок теста"))

                else:
                    md_parts.append(f"> [{block.kind}: {block.title}]")

            # Resolve target directory
            lesson_dir = lesson_paths.get(lesson.id)
            if not lesson_dir:
                raw_lesson_name = format_numbered_name(lesson.order, lesson.title)
                lesson_dir = output_path / sanitize_name(course.title) / sanitize_name(raw_lesson_name)

            # 1. Write lesson text (урок.md)
            full_markdown = "\n\n".join(md_parts).strip() + "\n"
            target_file = lesson_dir / lesson_filename
            written_lesson_path = write_text_file(target_file, full_markdown)
            report.downloaded.append(written_lesson_path)

            # 2. Write polls if any (опросы.md)
            if polls_parts:
                polls_md = "\n\n---\n\n".join(polls_parts).strip() + "\n"
                polls_file = lesson_dir / polls_filename
                written_polls_path = write_text_file(polls_file, polls_md)
                report.downloaded.append(written_polls_path)
                report.polls_written += 1

            # 3. Write quizzes if any (тесты.md)
            if quizzes_parts:
                quizzes_md = "\n\n---\n\n".join(quizzes_parts).strip() + "\n"
                tests_file = lesson_dir / tests_filename
                written_quiz_path = write_text_file(tests_file, quizzes_md)
                report.downloaded.append(written_quiz_path)
                report.quizzes_written += 1

            if REQUEST_DELAY_SEC > 0 and idx < total:
                time.sleep(REQUEST_DELAY_SEC)

        except Exception as exc:
            logger.exception("Error during text download of lesson %s: %s", lesson.title, exc)
            report.errors.append((lesson.title, str(exc)))

        finally:
            if progress_cb:
                progress_cb(idx, total, lesson.title)

    logger.info(
        "Download complete: %d files written (%d polls, %d quizzes), %d errors, %d skipped",
        report.total_downloaded,
        report.polls_written,
        report.quizzes_written,
        report.total_errors,
        report.total_skipped,
    )
    return report


@dataclass
class MediaReport:
    """Summary report detailing the outcome of a media download run."""

    downloaded: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)

    @property
    def total_downloaded(self) -> int:
        return len(self.downloaded)

    @property
    def total_skipped(self) -> int:
        return len(self.skipped)

    @property
    def total_errors(self) -> int:
        return len(self.errors)


def _make_media_progress_hook(
    current_idx: int,
    total_count: int,
    lesson_title: str,
    file_title_holder: list[str],
    progress_callback: Callable[[int, int, str, str], None] | None,
) -> Callable[[dict[str, Any]], None]:
    def hook(d: dict[str, Any]) -> None:
        filename = d.get("filename")
        if filename:
            file_title_holder[0] = Path(filename).name
        elif "info_dict" in d and d["info_dict"].get("title"):
            file_title_holder[0] = str(d["info_dict"]["title"])
        if progress_callback:
            progress_callback(current_idx, total_count, lesson_title, file_title_holder[0])

    return hook


def run_media_download(
    client: httpx.Client,
    course: Course,
    selected_lesson_ids: list[str] | set[str],
    output_root: Path | str,
    cookiefile: Path | str | None = None,
    progress_cb: Callable[[int, int, str, str], None] | None = None,
    downloader: MediaDownloader | None = None,
) -> MediaReport:
    """Download audio and video media for selected lessons sequentially.

    - Iterates over lessons in course order.
    - Media files are downloaded into lesson_dir / 'media'.
    - Skips already downloaded completed files without contacting servers.
    - Calls progress_cb(current, total, lesson_title, file_title).
    - Errors on individual lessons are logged in MediaReport and do not interrupt other lessons.
    - Applies REQUEST_DELAY_SEC between lesson downloads.
    """
    output_path = Path(output_root)
    report = MediaReport()

    plan = plan_course_dirs(course, output_path)
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    selected_set = set(selected_lesson_ids)
    target_lessons: list[Lesson] = []

    for section in sorted(course.sections, key=lambda s: s.order):
        for lesson in sorted(section.lessons, key=lambda les: les.order):
            if lesson.id in selected_set:
                target_lessons.append(lesson)

    total = len(target_lessons)
    logger.info(
        "Starting media download for %d lessons in course '%s'",
        total,
        course.title,
    )

    if total == 0:
        return report

    if downloader is None:
        downloader = MediaDownloader(cookiefile=cookiefile)

    for idx, lesson in enumerate(target_lessons, start=1):
        lesson_dir = lesson_paths.get(lesson.id)
        if not lesson_dir:
            raw_lesson_name = format_numbered_name(lesson.order, lesson.title)
            lesson_dir = output_path / sanitize_name(course.title) / sanitize_name(raw_lesson_name)

        media_dir = lesson_dir / "media"
        current_file_title = [""]
        hook = _make_media_progress_hook(
            current_idx=idx,
            total_count=total,
            lesson_title=lesson.title,
            file_title_holder=current_file_title,
            progress_callback=progress_cb,
        )

        try:
            if progress_cb:
                progress_cb(idx, total, lesson.title, "")

            result = downloader.download_lesson_media(
                lesson_url=lesson.url,
                media_dir=media_dir,
                progress_cb=hook,
            )

            if result.ok:
                if result.skipped:
                    report.skipped.extend(result.files)
                else:
                    report.downloaded.extend(result.files)
            else:
                report.errors.append((lesson.title, result.error or "Ошибка скачивания медиа"))

            if REQUEST_DELAY_SEC > 0 and idx < total:
                time.sleep(REQUEST_DELAY_SEC)

        except Exception as exc:
            logger.exception("Error during media download of lesson %s: %s", lesson.title, exc)
            report.errors.append((lesson.title, str(exc)))

        finally:
            if progress_cb:
                progress_cb(idx, total, lesson.title, current_file_title[0])

    logger.info(
        "Media download complete: %d downloaded, %d skipped, %d errors",
        report.total_downloaded,
        report.total_skipped,
        report.total_errors,
    )
    return report

