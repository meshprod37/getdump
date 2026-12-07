"""Media downloader integrating yt-dlp for downloading audio and video content."""

import contextlib
import io
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

from getdump.config import LOGIN_PATH_MARKER, WINDOWS_MAX_PATH
from getdump.downloader.naming import resolve_collision_within_limit, sanitize_name

logger = logging.getLogger(__name__)

MEDIA_EXTENSIONS: set[str] = {".mp4", ".mp3", ".m4a", ".ogg", ".wav", ".mkv", ".webm"}
INCOMPLETE_EXTENSIONS: set[str] = {".part", ".ytdl"}
SESSION_LOGIN_ERROR_MESSAGE: str = "медиа недоступно: сессия не принята (страница входа)"


@dataclass
class MediaResult:
    """Result of media extraction and download for a lesson."""

    ok: bool
    files: list[Path] = field(default_factory=list)
    skipped: bool = False
    error: str | None = None


def check_existing_media(media_dir: Path) -> list[Path]:
    """Find all completely downloaded media files in media_dir.

    Files with adjacent .part or .ytdl files (or zero-sized files) are excluded.
    """
    if not media_dir.is_dir():
        return []

    all_files = list(media_dir.iterdir())
    part_names = {p.name for p in all_files if p.name.endswith(tuple(INCOMPLETE_EXTENSIONS))}

    completed: list[Path] = []
    for f in sorted(all_files):
        if not f.is_file():
            continue
        if f.suffix.lower() not in MEDIA_EXTENSIONS:
            continue
        if f.stat().st_size == 0:
            continue
        # Check for adjacent unfinished markers
        if (
            f"{f.name}.part" in part_names
            or f"{f.stem}.part" in part_names
            or f"{f.name}.ytdl" in part_names
            or f"{f.stem}.ytdl" in part_names
        ):
            continue
        completed.append(f)

    return completed


class _YtLogger:
    """Capture yt-dlp log messages and errors and forward them to the common log."""

    def __init__(self, log_cb: Callable[[str], None] | None = None) -> None:
        self.errors: list[str] = []
        self.messages: list[str] = []
        self._log_cb = log_cb

    def _emit(self, level: int, text: str, *, to_cb: bool = True) -> None:
        cleaned = str(text).strip()
        if not cleaned:
            return
        self.messages.append(cleaned)
        formatted = f"[yt-dlp] {cleaned}"
        logger.log(level, formatted)
        if to_cb and self._log_cb:
            self._log_cb(formatted)

    def debug(self, msg: str) -> None:
        cleaned = str(msg).strip()
        is_verbose_debug = cleaned.startswith("[debug] ")
        self._emit(logging.DEBUG if is_verbose_debug else logging.INFO, cleaned, to_cb=not is_verbose_debug)

    def info(self, msg: str) -> None:
        self._emit(logging.INFO, msg)

    def warning(self, msg: str) -> None:
        self._emit(logging.WARNING, f"WARNING: {msg}")

    def error(self, msg: str) -> None:
        cleaned = str(msg).strip()
        if cleaned:
            self.errors.append(cleaned)
        self._emit(logging.ERROR, f"ERROR: {cleaned}")


def _classify_ytdlp_error(
    raw_error: str, diagnostic_lines: list[str] | None = None
) -> str:
    """Map yt-dlp errors containing login redirects to a clear session failure message."""
    if LOGIN_PATH_MARKER in raw_error:
        return SESSION_LOGIN_ERROR_MESSAGE
    if diagnostic_lines and any(LOGIN_PATH_MARKER in line for line in diagnostic_lines):
        return SESSION_LOGIN_ERROR_MESSAGE
    return raw_error


class MediaDownloader:
    """Downloads audio/video media files for lessons using yt-dlp."""

    def __init__(
        self,
        cookiefile: Path | str | None = None,
        ytdl_cls: type | None = None,
        log_cb: Callable[[str], None] | None = None,
        cookiejar: CookieJar | None = None,
    ) -> None:
        """Initialize MediaDownloader with optional cookie jar/file, YoutubeDL override, and log callback.

        :param cookiefile: Path to Netscape cookies.txt file.
        :param ytdl_cls: Optional YoutubeDL class override for testing.
        :param log_cb: Optional callback receiving diagnostic log lines.
        :param cookiejar: Optional in-memory CookieJar (takes priority over cookiefile).
        """
        self.cookiefile = Path(cookiefile) if cookiefile else None
        self.cookiejar = cookiejar
        self._ytdl_cls = ytdl_cls
        self._log_cb = log_cb
        self._ignored_existing: set[Path] = set()

    def set_ignored_existing(self, paths: set[Path] | None = None) -> None:
        """Temporarily exclude newly downloaded direct audio paths from skip detection."""
        self._ignored_existing = {p.resolve() for p in paths} if paths else set()

    def check_existing_media(self, media_dir: Path) -> list[Path]:
        """Check for completed media files in the given directory."""
        return check_existing_media(media_dir)

    def _check_non_ignored_media(self, media_dir: Path) -> list[Path]:
        existing = self.check_existing_media(media_dir)
        if not self._ignored_existing:
            return existing
        return [p for p in existing if p.resolve() not in self._ignored_existing]

    def download_lesson_media(
        self,
        lesson_url: str,
        media_dir: Path,
        progress_cb: Callable[[dict[str, Any]], None] | None = None,
    ) -> MediaResult:
        """Download media for the specified lesson URL into media_dir.

        If completely downloaded media already exists, skipping is performed without invoking yt-dlp.
        """
        # 1. Skip already downloaded media
        existing = self._check_non_ignored_media(media_dir)
        if existing:
            logger.info("Media already exists in %s, skipping download: %s", media_dir, existing)
            return MediaResult(ok=True, files=existing, skipped=True, error=None)

        # 2. Ensure media directory exists
        media_dir.mkdir(parents=True, exist_ok=True)

        # 3. Configure yt-dlp options (cap title length to stay within Windows MAX_PATH)
        # Overhead: path separator (1) + yt-dlp format/part suffixes like '.f137.mp4.part' (~24)
        max_title_len = max(12, WINDOWS_MAX_PATH - len(str(media_dir)) - 25)
        outtmpl = str(media_dir / f"%(title).{max_title_len}s.%(ext)s")
        yt_logger = _YtLogger(log_cb=self._log_cb)

        ydl_opts: dict[str, Any] = {
            "outtmpl": outtmpl,
            "noplaylist": True,
            "ignoreerrors": True,
            "format": "bestvideo*+bestaudio/best",
            "merge_output_format": "mp4",
            "quiet": True,
            "no_warnings": True,
            "logger": yt_logger,
        }

        has_cookiejar = self.cookiejar is not None and len(self.cookiejar) > 0
        if has_cookiejar:
            ydl_opts["cookiejar"] = self.cookiejar
        elif self.cookiefile and self.cookiefile.is_file():
            ydl_opts["cookiefile"] = str(self.cookiefile)

        saw_empty_title = False

        def _hook(d: dict[str, Any]) -> None:
            nonlocal saw_empty_title
            info_dict = d.get("info_dict")
            if isinstance(info_dict, dict):
                raw_title = info_dict.get("title")
                if raw_title is None or not str(raw_title).strip():
                    saw_empty_title = True
            filename = d.get("filename")
            if filename and Path(str(filename)).stem in ("NA", ""):
                saw_empty_title = True
            if progress_cb:
                try:
                    progress_cb(d)
                except Exception:
                    pass

        def _postprocessor_hook(d: dict[str, Any]) -> None:
            if d.get("status") != "finished":
                return
            info_dict = d.get("info_dict")
            filepath = info_dict.get("filepath") if isinstance(info_dict, dict) else None
            if filepath and progress_cb:
                try:
                    progress_cb(
                        {
                            "status": "finished",
                            "filename": str(filepath),
                            "info_dict": info_dict,
                        }
                    )
                except Exception:
                    pass

        ydl_opts["progress_hooks"] = [_hook]
        ydl_opts["postprocessor_hooks"] = [_postprocessor_hook]

        # 4. Resolve YoutubeDL class
        ytdl_cls = self._ytdl_cls
        if ytdl_cls is None:
            from yt_dlp import YoutubeDL

            ytdl_cls = YoutubeDL

        # 5. Run yt-dlp download with stderr capture
        stderr_buf = io.StringIO()
        try:
            ydl_instance = ytdl_cls(ydl_opts)
            if has_cookiejar and self.cookiejar is not None:
                # yt-dlp's YoutubeDL.cookiejar ignores ydl_opts["cookiejar"] and only
                # reads cookiefile/cookiesfrombrowser, so sync in-memory cookies directly.
                target_jar = getattr(ydl_instance, "cookiejar", None)
                if (
                    target_jar is not None
                    and target_jar is not self.cookiejar
                    and hasattr(target_jar, "set_cookie")
                ):
                    for cookie in self.cookiejar:
                        target_jar.set_cookie(cookie)
            with contextlib.redirect_stderr(stderr_buf):
                if hasattr(ydl_instance, "__enter__") and hasattr(ydl_instance, "__exit__"):
                    with ydl_instance:
                        retcode = ydl_instance.download([lesson_url])
                else:
                    retcode = ydl_instance.download([lesson_url])
        except Exception as exc:
            logger.exception("yt-dlp download failed for %s: %s", lesson_url, exc)
            if self._log_cb:
                self._log_cb(f"[yt-dlp] ERROR: {exc}")
            diag = list(yt_logger.messages)
            stderr_preview = stderr_buf.getvalue().strip()
            if stderr_preview:
                diag.extend(stderr_preview.splitlines())
            return MediaResult(
                ok=False,
                files=[],
                skipped=False,
                error=_classify_ytdlp_error(str(exc), diag),
            )
        finally:
            stderr_text = stderr_buf.getvalue().strip()
            if stderr_text:
                for line in stderr_text.splitlines():
                    cleaned = line.strip()
                    if not cleaned:
                        continue
                    yt_logger.messages.append(cleaned)
                    formatted = f"[yt-dlp stderr] {cleaned}"
                    logger.warning(formatted)
                    if self._log_cb:
                        self._log_cb(formatted)
                    if "error" in cleaned.lower() and cleaned not in yt_logger.errors:
                        yt_logger.errors.append(cleaned)

        # 6. Check downloaded files
        downloaded = self._check_non_ignored_media(media_dir)
        if downloaded:
            fallback_base = sanitize_name(media_dir.parent.name, fallback="video")
            final_files: list[Path] = []
            for file_path in downloaded:
                stem_lower = file_path.stem.lower()
                is_empty_title_file = file_path.stem in ("NA", "") or (
                    saw_empty_title
                    and stem_lower in ("na", "video", "untitled", "unnamed", "")
                )
                if is_empty_title_file:
                    existing_names = {
                        p.name for p in media_dir.iterdir() if p != file_path
                    }
                    max_file_len = max(12, WINDOWS_MAX_PATH - len(str(media_dir)) - 1)
                    target_name = resolve_collision_within_limit(
                        f"{fallback_base}{file_path.suffix}",
                        existing_names,
                        max_length=max_file_len,
                        preserve_ext=True,
                    )
                    target_path = media_dir / target_name
                    file_path.replace(target_path)
                    final_files.append(target_path)
                else:
                    final_files.append(file_path)
            for final_file in final_files:
                msg = f"[yt-dlp] Итоговый файл: {final_file.name}"
                logger.info(msg)
                if self._log_cb:
                    self._log_cb(msg)
            return MediaResult(ok=True, files=final_files, skipped=False, error=None)

        if retcode != 0 or yt_logger.errors:
            raw_err_msg = (
                "; ".join(yt_logger.errors)
                if yt_logger.errors
                else f"yt-dlp вернул код ошибки {retcode}"
            )
            err_msg = _classify_ytdlp_error(raw_err_msg, yt_logger.messages)
            return MediaResult(ok=False, files=[], skipped=False, error=err_msg)

        # Successfully executed, no media found in lesson
        return MediaResult(ok=True, files=[], skipped=False, error=None)
