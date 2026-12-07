"""Course manifest generation creating structured markdown documentation of course files."""

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from getdump.config import (
    DEFAULT_LESSON_FILENAME,
    DEFAULT_MANIFEST_FILENAME,
    DEFAULT_POLLS_FILENAME,
    DEFAULT_TESTS_FILENAME,
)
from getdump.crawler.models import Course
from getdump.downloader.file_downloader import write_text_file
from getdump.downloader.naming import format_numbered_name, sanitize_name
from getdump.storage.layout import plan_course_dirs

logger = logging.getLogger(__name__)


def write_manifest(
    course: Course,
    output_root: Path | str,
    report: Any = None,
    manifest_filename: str = DEFAULT_MANIFEST_FILENAME,
) -> Path:
    """Generate and write the course manifest structure.md in the course root directory.

    Reflects the actual filesystem state by inspecting files on disk,
    including lesson texts, polls, quizzes, media, and attachments, and
    marks lessons with errors reported during download.
    """
    output_path = Path(output_root)
    plan = plan_course_dirs(course, output_path)
    course_dir: Path = plan.get("course_path", output_path / sanitize_name(course.title))
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    course_dir.mkdir(parents=True, exist_ok=True)

    # Collect lessons with errors
    error_titles: set[str] = set()
    total_errors = 0
    if report and hasattr(report, "errors"):
        for item in report.errors:
            if isinstance(item, tuple) and item:
                error_titles.add(item[0])
            elif isinstance(item, str):
                error_titles.add(item)
        total_errors = len(report.errors)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Metrics counters across actual disk files
    total_texts = 0
    total_polls = 0
    total_quizzes = 0
    total_media = 0
    total_attachments = 0

    sections_md_parts: list[str] = []

    for section in sorted(course.sections, key=lambda s: s.order):
        sec_name = format_numbered_name(section.order, section.title)
        sections_md_parts.append(f"## {sec_name}\n")

        for lesson in sorted(section.lessons, key=lambda les: les.order):
            les_name = format_numbered_name(lesson.order, lesson.title)
            lesson_dir = lesson_paths.get(lesson.id)
            if not lesson_dir:
                lesson_dir = course_dir / sanitize_name(sec_name) / sanitize_name(les_name)

            has_error = lesson.title in error_titles or lesson.id in error_titles
            error_suffix = " (ошибка при скачивании)" if has_error else ""
            sections_md_parts.append(f"### {les_name}{error_suffix}\n")

            # Collect actual disk files inside lesson_dir
            disk_files: list[str] = []
            if lesson_dir.is_dir():
                for root, _, filenames in os.walk(lesson_dir):
                    for fname in filenames:
                        if fname.startswith((".", "tmp")) or fname == "index.md":
                            continue
                        full_path = Path(root) / fname
                        rel_path = full_path.relative_to(lesson_dir).as_posix()
                        disk_files.append(rel_path)

                        # Count metrics
                        if fname == DEFAULT_LESSON_FILENAME or fname.endswith(DEFAULT_LESSON_FILENAME):
                            total_texts += 1
                        elif fname == DEFAULT_POLLS_FILENAME:
                            total_polls += 1
                        elif fname == DEFAULT_TESTS_FILENAME:
                            total_quizzes += 1
                        elif rel_path.startswith("media/"):
                            total_media += 1
                        elif rel_path.startswith("files/"):
                            total_attachments += 1

            disk_files.sort()

            if disk_files:
                for fpath in disk_files:
                    sections_md_parts.append(f"- {fpath}")
            else:
                sections_md_parts.append("- (нет файлов)")

            sections_md_parts.append("")  # Empty line after lesson

    total_sections = len(course.sections)
    total_lessons = sum(len(s.lessons) for s in course.sections)

    header_parts: list[str] = [
        f"# {course.title}\n",
        f"- Дата генерации: {now_str}",
        "- Статистика:",
        f"  - Разделов: {total_sections}",
        f"  - Уроков: {total_lessons}",
        f"  - Текстов: {total_texts}",
        f"  - Опросов: {total_polls}",
        f"  - Тестов: {total_quizzes}",
        f"  - Медиа: {total_media}",
        f"  - Вложений: {total_attachments}",
        f"  - Ошибок: {total_errors}\n",
        "---\n",
    ]

    manifest_content = "\n".join(header_parts) + "\n".join(sections_md_parts).strip() + "\n"
    manifest_path = course_dir / manifest_filename
    write_text_file(manifest_path, manifest_content)
    logger.info("Successfully generated course manifest at: %s", manifest_path)
    return manifest_path


def write_section_indexes(course: Course, output_root: Path | str) -> list[Path]:
    """Generate/overwrite index.md in every section folder that exists on disk."""
    output_path = Path(output_root)
    plan = plan_course_dirs(course, output_path)
    course_dir: Path = plan.get("course_path", output_path / sanitize_name(course.title))
    section_paths: dict[str, Path] = plan.get("section_paths", {})
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    written_paths: list[Path] = []

    for section in sorted(course.sections, key=lambda s: s.order):
        sec_name = format_numbered_name(section.order, section.title)
        section_dir = section_paths.get(section.id)
        if not section_dir:
            section_dir = course_dir / sanitize_name(sec_name)
        if not section_dir.is_dir():
            continue

        lines: list[str] = [f"# {section.title}", ""]
        has_entries = False

        for lesson in sorted(section.lessons, key=lambda les: les.order):
            les_name = format_numbered_name(lesson.order, lesson.title)
            lesson_dir = lesson_paths.get(lesson.id)
            if not lesson_dir:
                lesson_dir = section_dir / sanitize_name(les_name)
            if not lesson_dir.is_dir():
                continue

            has_lesson_md = False
            has_polls_md = False
            has_tests_md = False
            media_count = 0
            files_count = 0

            for root, _, filenames in os.walk(lesson_dir):
                for fname in filenames:
                    if fname.startswith((".", "tmp")) or fname == "index.md":
                        continue
                    rel_path = (Path(root) / fname).relative_to(lesson_dir).as_posix()
                    if fname == DEFAULT_LESSON_FILENAME:
                        has_lesson_md = True
                    elif fname == DEFAULT_POLLS_FILENAME:
                        has_polls_md = True
                    elif fname == DEFAULT_TESTS_FILENAME:
                        has_tests_md = True
                    elif rel_path.startswith("media/"):
                        media_count += 1
                    elif rel_path.startswith("files/"):
                        files_count += 1

            lesson_rel = lesson_dir.relative_to(section_dir).as_posix()
            if has_lesson_md:
                entry = f"- [{lesson_rel}]({lesson_rel}/{DEFAULT_LESSON_FILENAME})"
            else:
                entry = f"- {lesson_rel}"

            extras: list[str] = []
            if media_count > 0:
                extras.append(f"media ({media_count} файлов)")
            if files_count > 0:
                extras.append(f"files ({files_count} файлов)")
            if has_polls_md:
                extras.append(DEFAULT_POLLS_FILENAME)
            if has_tests_md:
                extras.append(DEFAULT_TESTS_FILENAME)

            if extras:
                entry = f"{entry} — {', '.join(extras)}"

            lines.append(entry)
            has_entries = True

        if not has_entries:
            lines.append("- (нет файлов)")

        content = "\n".join(lines).rstrip() + "\n"
        index_path = write_text_file(section_dir / "index.md", content)
        written_paths.append(index_path)
        logger.info("Successfully generated section index at: %s", index_path)

    return written_paths
