"""Media downloader integrating yt-dlp for downloading audio and video content."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MEDIA_EXTENSIONS: set[str] = {".mp4", ".mp3", ".m4a", ".mkv", ".webm"}
INCOMPLETE_EXTENSIONS: set[str] = {".part", ".ytdl"}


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
    """Capture yt-dlp log errors for reporting without polluting stdout."""

    def __init__(self) -> None:
        self.errors: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        self.errors.append(msg)


class MediaDownloader:
    """Downloads audio/video media files for lessons using yt-dlp."""

    def __init__(
        self,
        cookiefile: Path | str | None = None,
        ytdl_cls: type | None = None,
    ) -> None:
        """Initialize MediaDownloader with optional cookie file and YoutubeDL dependency injection.

        :param cookiefile: Path to Netscape cookies.txt file.
        :param ytdl_cls: Optional YoutubeDL class override for testing.
        """
        self.cookiefile = Path(cookiefile) if cookiefile else None
        self._ytdl_cls = ytdl_cls

    def check_existing_media(self, media_dir: Path) -> list[Path]:
        """Check for completed media files in the given directory."""
        return check_existing_media(media_dir)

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
        existing = self.check_existing_media(media_dir)
        if existing:
            logger.info("Media already exists in %s, skipping download: %s", media_dir, existing)
            return MediaResult(ok=True, files=existing, skipped=True, error=None)

        # 2. Ensure media directory exists
        media_dir.mkdir(parents=True, exist_ok=True)

        # 3. Configure yt-dlp options
        outtmpl = str(media_dir / "%(title)s.%(ext)s")
        yt_logger = _YtLogger()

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

        if self.cookiefile and self.cookiefile.is_file():
            ydl_opts["cookiefile"] = str(self.cookiefile)

        if progress_cb:

            def _hook(d: dict[str, Any]) -> None:
                try:
                    progress_cb(d)
                except Exception:
                    pass

            ydl_opts["progress_hooks"] = [_hook]

        # 4. Resolve YoutubeDL class
        ytdl_cls = self._ytdl_cls
        if ytdl_cls is None:
            from yt_dlp import YoutubeDL

            ytdl_cls = YoutubeDL

        # 5. Run yt-dlp download
        try:
            ydl_instance = ytdl_cls(ydl_opts)
            if hasattr(ydl_instance, "__enter__") and hasattr(ydl_instance, "__exit__"):
                with ydl_instance:
                    retcode = ydl_instance.download([lesson_url])
            else:
                retcode = ydl_instance.download([lesson_url])
        except Exception as exc:
            logger.exception("yt-dlp download failed for %s: %s", lesson_url, exc)
            return MediaResult(ok=False, files=[], skipped=False, error=str(exc))

        # 6. Check downloaded files
        downloaded = self.check_existing_media(media_dir)
        if downloaded:
            return MediaResult(ok=True, files=downloaded, skipped=False, error=None)

        if retcode != 0:
            err_msg = (
                "; ".join(yt_logger.errors)
                if yt_logger.errors
                else f"yt-dlp вернул код ошибки {retcode}"
            )
            return MediaResult(ok=False, files=[], skipped=False, error=err_msg)

        # Successfully executed, no media found in lesson
        return MediaResult(ok=True, files=[], skipped=False, error=None)
