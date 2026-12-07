"""Download orchestration engine for coordinating lesson text, polls, and quizzes saving."""

import logging
import os
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from getdump.config import (
    ATTACHMENT_EXTENSIONS,
    DEFAULT_LESSON_FILENAME,
    DEFAULT_POLLS_FILENAME,
    DEFAULT_TESTS_FILENAME,
    MAX_ATTACHMENT_MB,
    MEDIA_AUDIO_EXTENSIONS,
    MEDIA_MAX_SIZE_MB,
    REQUEST_DELAY_SEC,
    WINDOWS_MAX_PATH,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Course, Lesson
from getdump.downloader.file_downloader import write_binary_file, write_text_file
from getdump.downloader.media_downloader import MediaDownloader
from getdump.downloader.naming import format_numbered_name, sanitize_name, truncate_name
from getdump.extractors.attachments import extract_attachments
from getdump.extractors.media_finder import MediaItem, extract_embed_urls, extract_media_urls
from getdump.extractors.quiz_extractor import (
    parse_poll,
    parse_quiz,
    render_poll_md,
    render_quiz_md,
)
from getdump.extractors.text_extractor import extract_content_blocks
from getdump.storage.layout import plan_course_dirs
from getdump.storage.manifest import write_manifest, write_section_indexes

logger = logging.getLogger(__name__)

MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/x-rar-compressed": ".rar",
    "application/vnd.rar": ".rar",
    "application/x-7z-compressed": ".7z",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
}

AUDIO_MIME_TO_EXT: dict[str, str] = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/aac": ".m4a",
    "audio/ogg": ".ogg",
    "application/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
}


@dataclass
class DownloadReport:
    """Summary report detailing the outcome of a download run."""

    downloaded: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    polls_written: int = 0
    quizzes_written: int = 0
    attachments_written: int = 0
    attachments_errors: int = 0
    manifest_path: Path | None = None

    @property
    def lessons_written(self) -> int:
        return max(
            0,
            self.total_downloaded
            - self.polls_written
            - self.quizzes_written
            - self.attachments_written,
        )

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


def _maybe_dump_debug_html(
    output_path: Path,
    lesson: Lesson,
    html: str,
    emit_log: Callable[[int, str], None] | None = None,
) -> Path | None:
    """Save raw lesson HTML to <output>/_debug/lesson-<id>.html when GETDUMP_DEBUG_HTML=1."""
    if os.environ.get("GETDUMP_DEBUG_HTML") != "1":
        return None
    try:
        safe_id = sanitize_name(str(lesson.id), fallback="unknown")
        debug_path = output_path / "_debug" / f"lesson-{safe_id}.html"
        written_path = write_text_file(debug_path, html)
        msg = f"Debug HTML сохранён: {written_path}"
        if emit_log is not None:
            emit_log(logging.INFO, msg)
        else:
            logger.info(msg)
        return written_path
    except Exception as exc:
        logger.warning("Failed to save debug HTML for lesson %s: %s", lesson.id, exc)
        return None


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

    for lesson in course.iter_lessons():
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

            _maybe_dump_debug_html(output_path, lesson, html)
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

            # 4. Download attachments if any
            attachments = extract_attachments(html)
            if attachments:
                files_dir = lesson_dir / "files"
                for att in attachments:
                    try:
                        att_url = att.url
                        if not att_url.startswith(("http://", "https://")):
                            if client.base_url:
                                att_url = str(client.base_url.join(att_url))

                        resp = client.get(att_url, follow_redirects=True)
                        if resp.status_code >= 400:
                            logger.warning(
                                "Failed to fetch attachment %s for %s: HTTP %s",
                                att.url,
                                lesson.title,
                                resp.status_code,
                            )
                            report.errors.append(
                                (
                                    lesson.title,
                                    f"Ошибка скачивания вложения {att.title}: HTTP {resp.status_code}",
                                )
                            )
                            report.attachments_errors += 1
                            continue

                        ct = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                        if ct.startswith("text/html"):
                            logger.warning(
                                "Skipping attachment %s: received HTML page instead of file",
                                att.url,
                            )
                            continue

                        max_bytes = MAX_ATTACHMENT_MB * 1024 * 1024
                        cl_header = resp.headers.get("content-length")
                        if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
                            logger.warning(
                                "Skipping attachment %s: size %s bytes exceeds limit %d MB",
                                att.url,
                                cl_header,
                                MAX_ATTACHMENT_MB,
                            )
                            report.errors.append(
                                (
                                    lesson.title,
                                    f"Вложение {att.title} превышает лимит {MAX_ATTACHMENT_MB} МБ",
                                )
                            )
                            report.attachments_errors += 1
                            continue

                        content = resp.content
                        if len(content) > max_bytes:
                            logger.warning(
                                "Skipping attachment %s: content size %d bytes exceeds limit %d MB",
                                att.url,
                                len(content),
                                MAX_ATTACHMENT_MB,
                            )
                            report.errors.append(
                                (
                                    lesson.title,
                                    f"Вложение {att.title} превышает лимит {MAX_ATTACHMENT_MB} МБ",
                                )
                            )
                            report.attachments_errors += 1
                            continue

                        # Determine file name
                        file_name = att.title.strip() if att.title else ""
                        if not file_name or file_name == "attachment":
                            parsed_url = urllib.parse.urlparse(att.url)
                            file_name = (
                                Path(urllib.parse.unquote(parsed_url.path)).name or "attachment"
                            )

                        # Prioritize Content-Type extension over missing URL extension
                        mime_ext = MIME_TO_EXT.get(ct)
                        if mime_ext:
                            if not file_name.lower().endswith(mime_ext):
                                if not any(
                                    file_name.lower().endswith(f".{e}")
                                    for e in ATTACHMENT_EXTENSIONS
                                ):
                                    file_name = f"{file_name}{mime_ext}"
                        elif att.ext and not file_name.lower().endswith(f".{att.ext.lower()}"):
                            file_name = f"{file_name}.{att.ext}"

                        written_file = write_binary_file(files_dir / file_name, content)
                        report.downloaded.append(written_file)
                        report.attachments_written += 1

                        if REQUEST_DELAY_SEC > 0:
                            time.sleep(REQUEST_DELAY_SEC)

                    except Exception as exc:
                        logger.exception(
                            "Error downloading attachment %s for %s: %s",
                            att.url,
                            lesson.title,
                            exc,
                        )
                        report.errors.append(
                            (lesson.title, f"Ошибка скачивания вложения {att.title}: {exc}")
                        )
                        report.attachments_errors += 1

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

    try:
        manifest_path = write_manifest(course, output_path, report)
        report.manifest_path = manifest_path
    except Exception as exc:
        logger.exception("Failed to write course manifest after text download: %s", exc)

    try:
        index_paths = write_section_indexes(course, output_path)
        for index_path in index_paths:
            logger.info("Section index written: %s", index_path)
    except Exception as exc:
        logger.exception("Failed to write section indexes after text download: %s", exc)

    return report


@dataclass
class MediaReport:
    """Summary report detailing the outcome of a media download run."""

    downloaded: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    audio_files_written: int = 0
    manifest_path: Path | None = None

    @property
    def total_downloaded(self) -> int:
        return len(self.downloaded)

    @property
    def total_skipped(self) -> int:
        return len(self.skipped)

    @property
    def total_errors(self) -> int:
        return len(self.errors)


def _resolve_audio_filename(
    lesson_base: str,
    item_index: int,
    audio_url: str,
    content_type: str,
    max_filename_len: int | None = None,
) -> str:
    """Build target audio filename from lesson folder basename and Content-Type/URL extension."""
    valid_exts = {f".{ext.lower().lstrip('.')}" for ext in MEDIA_AUDIO_EXTENSIONS}
    parsed_url = urllib.parse.urlparse(audio_url)
    url_ext = Path(urllib.parse.unquote(parsed_url.path)).suffix.lower()

    safe_base = sanitize_name(lesson_base, fallback="audio")
    stem = safe_base if item_index <= 1 else f"{safe_base}_{item_index}"

    mime_ext = AUDIO_MIME_TO_EXT.get(content_type)
    ext = mime_ext or (url_ext if url_ext in valid_exts else "")
    candidate = sanitize_name(f"{stem}{ext}", fallback="audio")
    if max_filename_len is not None:
        return truncate_name(candidate, max_filename_len, preserve_ext=True, fallback="audio")
    return candidate


def _find_existing_audio_match(
    lesson_base: str,
    item_index: int,
    existing_before: list[Path],
    max_filename_len: int | None = None,
) -> Path | None:
    """Return pre-existing completed audio file matching lesson audio slot if already downloaded."""
    if not existing_before:
        return None
    audio_exts = {f".{ext.lower().lstrip('.')}" for ext in MEDIA_AUDIO_EXTENSIONS}
    safe_base = sanitize_name(lesson_base, fallback="audio")
    raw_stem = safe_base if item_index <= 1 else f"{safe_base}_{item_index}"
    expected_stem = raw_stem.lower()
    truncated_stems: set[str] = {expected_stem}
    if max_filename_len is not None:
        for ext in audio_exts:
            truncated = Path(
                truncate_name(f"{raw_stem}{ext}", max_filename_len, preserve_ext=True, fallback="audio")
            ).stem.lower()
            truncated_stems.add(truncated)

    for existing in existing_before:
        if existing.suffix.lower() in audio_exts and existing.stem.lower() in truncated_stems:
            return existing
    return None


def _download_direct_audio_items(
    client: httpx.Client,
    lesson: Lesson,
    base_url: str,
    media_items: list[MediaItem],
    media_dir: Path,
    existing_before: list[Path],
    report: MediaReport,
    emit_log: Callable[[int, str], None],
    lesson_idx: int,
    total_lessons: int,
    progress_cb: Callable[[int, int, str, str], None] | None,
) -> tuple[list[Path], list[Path]]:
    """Download direct audio items into *media_dir* via httpx."""
    downloaded_paths: list[Path] = []
    skipped_paths: list[Path] = []
    max_bytes = MEDIA_MAX_SIZE_MB * 1024 * 1024
    lesson_base = sanitize_name(media_dir.parent.name, fallback="audio")
    max_filename_len = max(12, WINDOWS_MAX_PATH - len(str(media_dir)) - 15)
    saved_or_skipped_count = 0

    for item in media_items:
        try:
            audio_url = urllib.parse.urljoin(base_url, item.url)
            next_index = saved_or_skipped_count + 1

            already_present = _find_existing_audio_match(
                lesson_base,
                next_index,
                existing_before,
                max_filename_len=max_filename_len,
            )
            if already_present is not None:
                skipped_paths.append(already_present)
                saved_or_skipped_count += 1
                emit_log(
                    logging.INFO,
                    f"  Пропущено аудио (уже существует): {already_present.name}",
                )
                continue

            resp = client.get(audio_url, follow_redirects=True)
            if resp.status_code >= 400:
                err_msg = f"Ошибка скачивания аудио {item.title}: HTTP {resp.status_code}"
                emit_log(logging.WARNING, f"  [{lesson.title}] {err_msg}")
                report.errors.append((lesson.title, err_msg))
                continue

            ct = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if ct.startswith("text/html"):
                emit_log(
                    logging.WARNING,
                    f"  Предупреждение ({lesson.title}): пропущено аудио {item.url} — получен text/html вместо файла",
                )
                continue

            cl_header = resp.headers.get("content-length")
            if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
                err_msg = f"Аудио {item.title} превышает лимит {MEDIA_MAX_SIZE_MB} МБ"
                emit_log(logging.WARNING, f"  [{lesson.title}] {err_msg}")
                report.errors.append((lesson.title, err_msg))
                continue

            content = resp.content
            if len(content) > max_bytes:
                err_msg = f"Аудио {item.title} превышает лимит {MEDIA_MAX_SIZE_MB} МБ"
                emit_log(logging.WARNING, f"  [{lesson.title}] {err_msg}")
                report.errors.append((lesson.title, err_msg))
                continue

            file_name = _resolve_audio_filename(
                lesson_base,
                next_index,
                audio_url,
                ct,
                max_filename_len=max_filename_len,
            )
            written_file = write_binary_file(media_dir / file_name, content)
            downloaded_paths.append(written_file)
            saved_or_skipped_count += 1
            report.downloaded.append(written_file)
            report.audio_files_written += 1
            emit_log(logging.INFO, f"  Скачано аудио: {audio_url} -> {written_file}")

            if progress_cb:
                progress_cb(lesson_idx, total_lessons, lesson.title, written_file.name)

            if REQUEST_DELAY_SEC > 0:
                time.sleep(REQUEST_DELAY_SEC)

        except Exception as exc:
            err_msg = f"Ошибка скачивания аудио {item.title}: {exc}"
            logger.exception("Error downloading direct audio %s for %s: %s", item.url, lesson.title, exc)
            emit_log(logging.ERROR, f"  [{lesson.title}] {err_msg}")
            report.errors.append((lesson.title, err_msg))

    return downloaded_paths, skipped_paths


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
    log_cb: Callable[[str], None] | None = None,
) -> MediaReport:
    """Download direct audio and embedded video media for selected lessons sequentially.

    - Iterates over lessons in course order.
    - Extracts direct audio URLs from lesson HTML and downloads them via httpx into lesson_dir / 'media'.
    - Normalizes lesson URL for yt-dlp and downloads embedded video into lesson_dir / 'media'.
    - Skips already downloaded completed files without re-downloading.
    - Calls progress_cb(current, total, lesson_title, file_title) and optional log_cb(message).
    - Errors on individual files or lessons are logged in MediaReport and do not interrupt others.
    - Applies REQUEST_DELAY_SEC between downloads.
    """
    output_path = Path(output_root)
    report = MediaReport()

    def emit_log(level: int, msg: str) -> None:
        logger.log(level, msg)
        if log_cb:
            log_cb(msg)

    plan = plan_course_dirs(course, output_path)
    lesson_paths: dict[str, Path] = plan.get("lesson_paths", {})

    selected_set = set(selected_lesson_ids)
    target_lessons: list[Lesson] = [
        lesson for lesson in course.iter_lessons() if lesson.id in selected_set
    ]

    total = len(target_lessons)
    logger.info(
        "Starting media download for %d lessons in course '%s'",
        total,
        course.title,
    )

    if total == 0:
        return report

    client_jar = getattr(getattr(client, "cookies", None), "jar", None)
    if downloader is None:
        downloader = MediaDownloader(
            cookiefile=cookiefile,
            cookiejar=client_jar,
            log_cb=log_cb,
        )
    elif (
        getattr(downloader, "cookiejar", None) is None
        and getattr(downloader, "cookiefile", None) is None
        and client_jar is not None
        and len(client_jar) > 0
    ):
        downloader.cookiejar = client_jar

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

            base_url = lesson.url or str(client.base_url or "")

            lesson_html: str | None = None
            try:
                lesson_html = fetch_lesson_page(client, lesson)
            except Exception as exc:
                emit_log(
                    logging.WARNING,
                    f"[{idx}/{total}] {lesson.title}: не удалось загрузить HTML урока для поиска аудио ({exc})",
                )

            if lesson_html:
                _maybe_dump_debug_html(output_path, lesson, lesson_html, emit_log=emit_log)

            media_items = extract_media_urls(lesson_html) if lesson_html else []
            emit_log(
                logging.INFO,
                f"[{idx}/{total}] {lesson.title}: прямых аудио найдено: {len(media_items)}",
            )

            existing_before = downloader.check_existing_media(media_dir)
            audio_downloaded, audio_skipped = _download_direct_audio_items(
                client=client,
                lesson=lesson,
                base_url=base_url,
                media_items=media_items,
                media_dir=media_dir,
                existing_before=existing_before,
                report=report,
                emit_log=emit_log,
                lesson_idx=idx,
                total_lessons=total,
                progress_cb=progress_cb,
            )

            if audio_skipped:
                existing_skipped = set(report.skipped)
                for skipped_path in audio_skipped:
                    if skipped_path not in existing_skipped:
                        report.skipped.append(skipped_path)
                        existing_skipped.add(skipped_path)

            embed_urls = extract_embed_urls(lesson_html) if lesson_html else []
            if not embed_urls:
                emit_log(
                    logging.INFO,
                    f"[{idx}/{total}] {lesson.title}: встроенное видео не найдено",
                )
                if len(media_items) == 0:
                    emit_log(
                        logging.INFO,
                        f"[{idx}/{total}] {lesson.title}: медиа не найдено",
                    )
            else:
                emit_log(
                    logging.INFO,
                    f"[{idx}/{total}] {lesson.title}: найдено встроенных видео: {len(embed_urls)}",
                )
                lesson_ignored: set[Path] = set(audio_downloaded) | set(audio_skipped)
                for raw_embed_url in embed_urls:
                    embed_url = urllib.parse.urljoin(base_url, raw_embed_url)
                    if lesson_ignored and hasattr(downloader, "set_ignored_existing"):
                        downloader.set_ignored_existing(lesson_ignored)

                    try:
                        result = downloader.download_lesson_media(
                            lesson_url=embed_url,
                            media_dir=media_dir,
                            progress_cb=hook,
                        )
                    finally:
                        if hasattr(downloader, "set_ignored_existing"):
                            downloader.set_ignored_existing(None)

                    if result.ok:
                        known_downloaded = set(report.downloaded)
                        known_skipped = set(report.skipped)
                        if result.skipped:
                            for file_path in result.files:
                                if (
                                    file_path not in known_downloaded
                                    and file_path not in known_skipped
                                ):
                                    report.skipped.append(file_path)
                                    known_skipped.add(file_path)
                        else:
                            for file_path in result.files:
                                lesson_ignored.add(file_path)
                                if file_path not in known_downloaded:
                                    report.downloaded.append(file_path)
                                    known_downloaded.add(file_path)
                    else:
                        err_msg = result.error or "Ошибка скачивания медиа"
                        emit_log(logging.ERROR, f"Ошибка медиа ({lesson.title}): {err_msg}")
                        report.errors.append((lesson.title, err_msg))

            if REQUEST_DELAY_SEC > 0 and idx < total:
                time.sleep(REQUEST_DELAY_SEC)

        except Exception as exc:
            logger.exception("Error during media download of lesson %s: %s", lesson.title, exc)
            emit_log(logging.ERROR, f"Ошибка медиа ({lesson.title}): {exc}")
            report.errors.append((lesson.title, str(exc)))

        finally:
            if progress_cb:
                progress_cb(idx, total, lesson.title, current_file_title[0])

    logger.info(
        "Media download complete: %d downloaded (%d direct audio), %d skipped, %d errors",
        report.total_downloaded,
        report.audio_files_written,
        report.total_skipped,
        report.total_errors,
    )

    try:
        manifest_path = write_manifest(course, output_path, report)
        report.manifest_path = manifest_path
    except Exception as exc:
        logger.exception("Failed to write course manifest after media download: %s", exc)

    try:
        index_paths = write_section_indexes(course, output_path)
        for index_path in index_paths:
            emit_log(logging.INFO, f"Индекс раздела: {index_path}")
    except Exception as exc:
        logger.exception("Failed to write section indexes after media download: %s", exc)

    return report

