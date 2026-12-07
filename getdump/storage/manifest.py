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
from getdump.crawler.models import Course, Lesson, Section
from getdump.downloader.file_downloader import write_text_file
from getdump.downloader.naming import format_numbered_name, sanitize_name
from getdump.storage.layout import plan_course_dirs

logger = logging.getLogger(__name__)


def _collect_lesson_disk_files(lesson_dir: Path) -> tuple[list[str], dict[str, int]]:
    """Collect relative file paths inside *lesson_dir* and count content metrics."""
    disk_files: list[str] = []
    counts = {"texts": 0, "polls": 0, "quizzes": 0, "media": 0, "attachments": 0}
    if not lesson_dir.is_dir():
        return disk_files, counts

    for root, _, filenames in os.walk(lesson_dir):
        for fname in filenames:
            if fname.startswith((".", "tmp")) or fname == "index.md":
                continue
            full_path = Path(root) / fname
            rel_path = full_path.relative_to(lesson_dir).as_posix()
            disk_files.append(rel_path)

            if fname == DEFAULT_LESSON_FILENAME or fname.endswith(DEFAULT_LESSON_FILENAME):
                counts["texts"] += 1
            elif fname == DEFAULT_POLLS_FILENAME:
                counts["polls"] += 1
            elif fname == DEFAULT_TESTS_FILENAME:
                counts["quizzes"] += 1
            elif rel_path.startswith("media/"):
                counts["media"] += 1
            elif rel_path.startswith("files/"):
                counts["attachments"] += 1

    disk_files.sort()
    return disk_files, counts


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
    course_dir: Path = plan.get("course_dir") or (output_path / sanitize_name(course.title))
    section_paths: dict[str, Path] = plan.get("section_paths", {})
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    course_dir.mkdir(parents=True, exist_ok=True)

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

    totals = {"texts": 0, "polls": 0, "quizzes": 0, "media": 0, "attachments": 0}
    sections_md_parts: list[str] = []

    def _render_section(section: Section, parent_dir: Path, depth: int) -> None:
        section_dir = section_paths.get(section.id)
        if not section_dir:
            sec_name = format_numbered_name(section.order, section.title)
            section_dir = parent_dir / sanitize_name(sec_name)
        sec_heading_name = format_numbered_name(section.order, section.title)
        sec_hashes = "#" * min(6, depth + 1)
        sections_md_parts.append(f"{sec_hashes} {sec_heading_name}\n")

        for child in section.iter_children():
            if isinstance(child, Lesson):
                les_name = format_numbered_name(child.order, child.title)
                lesson_dir = lesson_paths.get(child.id)
                if not lesson_dir:
                    lesson_dir = section_dir / sanitize_name(les_name)

                has_error = child.title in error_titles or child.id in error_titles
                error_suffix = " (ошибка при скачивании)" if has_error else ""
                les_hashes = "#" * min(6, depth + 2)
                sections_md_parts.append(f"{les_hashes} {les_name}{error_suffix}\n")

                disk_files, counts = _collect_lesson_disk_files(lesson_dir)
                for key, val in counts.items():
                    totals[key] += val

                if disk_files:
                    for fpath in disk_files:
                        sections_md_parts.append(f"- {fpath}")
                else:
                    sections_md_parts.append("- (нет файлов)")
                sections_md_parts.append("")
            else:
                _render_section(child, section_dir, depth + 1)

    for section in sorted(course.sections, key=lambda s: s.order):
        _render_section(section, course_dir, depth=1)

    total_sections = course.count_sections()
    total_lessons = course.count_lessons()

    header_parts: list[str] = [
        f"# {course.title}\n",
        f"- Дата генерации: {now_str}",
        "- Статистика:",
        f"  - Разделов: {total_sections}",
        f"  - Уроков: {total_lessons}",
        f"  - Текстов: {totals['texts']}",
        f"  - Опросов: {totals['polls']}",
        f"  - Тестов: {totals['quizzes']}",
        f"  - Медиа: {totals['media']}",
        f"  - Вложений: {totals['attachments']}",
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
    course_dir: Path = plan.get("course_dir") or (output_path / sanitize_name(course.title))
    section_paths: dict[str, Path] = plan.get("section_paths", {})
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    written_paths: list[Path] = []

    def _write_for_section(section: Section, parent_dir: Path) -> None:
        sec_name = format_numbered_name(section.order, section.title)
        section_dir = section_paths.get(section.id)
        if not section_dir:
            section_dir = parent_dir / sanitize_name(sec_name)
        if not section_dir.is_dir():
            return

        # Generate child subsection index.md files first so parent links resolve
        for sub in sorted(section.subsections, key=lambda s: s.order):
            _write_for_section(sub, section_dir)

        lines: list[str] = [f"# {section.title}", ""]
        has_entries = False

        for child in section.iter_children():
            if isinstance(child, Lesson):
                les_name = format_numbered_name(child.order, child.title)
                lesson_dir = lesson_paths.get(child.id)
                if not lesson_dir:
                    lesson_dir = section_dir / sanitize_name(les_name)
                if not lesson_dir.is_dir():
                    continue

                disk_files, counts = _collect_lesson_disk_files(lesson_dir)
                has_lesson_md = any(
                    Path(rel).name == DEFAULT_LESSON_FILENAME for rel in disk_files
                )
                has_polls_md = counts["polls"] > 0
                has_tests_md = counts["quizzes"] > 0
                media_count = counts["media"]
                files_count = counts["attachments"]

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
            else:
                sub_name = format_numbered_name(child.order, child.title)
                sub_dir = section_paths.get(child.id)
                if not sub_dir:
                    sub_dir = section_dir / sanitize_name(sub_name)
                if not sub_dir.is_dir():
                    continue
                sub_rel = sub_dir.relative_to(section_dir).as_posix()
                if (sub_dir / "index.md").is_file():
                    entry = f"- [{sub_rel}]({sub_rel}/index.md) ({child.count_lessons()} уроков)"
                else:
                    entry = f"- {sub_rel}"
                lines.append(entry)
                has_entries = True

        if not has_entries:
            lines.append("- (нет файлов)")

        content = "\n".join(lines).rstrip() + "\n"
        index_path = write_text_file(section_dir / "index.md", content)
        written_paths.append(index_path)
        logger.info("Successfully generated section index at: %s", index_path)

    for section in sorted(course.sections, key=lambda s: s.order):
        _write_for_section(section, course_dir)

    return written_paths
