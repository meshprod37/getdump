"""Downloader package for handling files and media."""

from getdump.downloader.file_downloader import write_binary_file, write_text_file
from getdump.downloader.media_downloader import MediaDownloader, MediaResult
from getdump.downloader.naming import format_numbered_name, resolve_collision, sanitize_name
from getdump.downloader.orchestrator import (
    DownloadReport,
    MediaReport,
    Report,
    run_media_download,
    run_text_download,
)

__all__ = [
    "DownloadReport",
    "MediaDownloader",
    "MediaReport",
    "MediaResult",
    "Report",
    "format_numbered_name",
    "resolve_collision",
    "run_media_download",
    "run_text_download",
    "sanitize_name",
    "write_binary_file",
    "write_text_file",
]
