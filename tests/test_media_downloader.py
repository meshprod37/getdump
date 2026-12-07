"""Unit tests for MediaDownloader and existing media detection."""

from pathlib import Path
from typing import Any

from getdump.downloader.media_downloader import (
    MediaDownloader,
    check_existing_media,
)


def test_check_existing_media_empty_or_nonexistent(tmp_path: Path) -> None:
    non_existent = tmp_path / "does_not_exist"
    assert check_existing_media(non_existent) == []

    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    assert check_existing_media(empty_dir) == []


def test_check_existing_media_filters_incomplete_and_unwanted(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()

    # Valid completed media files
    completed_mp4 = media_dir / "video.mp4"
    completed_mp4.write_bytes(b"content-mp4")
    completed_mp3 = media_dir / "audio.mp3"
    completed_mp3.write_bytes(b"content-mp3")
    completed_mkv = media_dir / "movie.mkv"
    completed_mkv.write_bytes(b"content-mkv")

    # Incomplete files (.part or .ytdl neighbors)
    incomplete_mp4 = media_dir / "incomplete.mp4"
    incomplete_mp4.write_bytes(b"partial-data")
    incomplete_part = media_dir / "incomplete.mp4.part"
    incomplete_part.write_bytes(b"part")

    ytdl_incomplete = media_dir / "stream.webm"
    ytdl_incomplete.write_bytes(b"stream-data")
    ytdl_marker = media_dir / "stream.webm.ytdl"
    ytdl_marker.write_bytes(b"ytdl")

    # Orphan .part file
    orphan_part = media_dir / "orphan.part"
    orphan_part.write_bytes(b"orphan")

    # Zero-sized file
    zero_mp4 = media_dir / "zero.mp4"
    zero_mp4.write_bytes(b"")

    # Non-media files
    text_file = media_dir / "урок.md"
    text_file.write_text("markdown text", encoding="utf-8")

    result = check_existing_media(media_dir)
    assert completed_mp4 in result
    assert completed_mp3 in result
    assert completed_mkv in result
    assert incomplete_mp4 not in result
    assert ytdl_incomplete not in result
    assert orphan_part not in result
    assert zero_mp4 not in result
    assert text_file not in result
    assert len(result) == 3


def test_media_downloader_skip_when_already_exists(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    existing_video = media_dir / "already_downloaded.mp4"
    existing_video.write_bytes(b"sample video bytes")

    called = False

    class MockYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            nonlocal called
            called = True

        def download(self, urls: list[str]) -> int:
            return 0

    downloader = MediaDownloader(ytdl_cls=MockYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://example.com/lesson/1",
        media_dir=media_dir,
    )

    assert result.ok is True
    assert result.skipped is True
    assert result.files == [existing_video]
    assert result.error is None
    assert called is False


def test_media_downloader_invokes_ytdl_with_options(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    captured_opts: dict[str, Any] = {}
    captured_urls: list[str] = []

    class MockYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            nonlocal captured_opts
            captured_opts = opts

        def __enter__(self) -> "MockYtdl":
            return self

        def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

        def download(self, urls: list[str]) -> int:
            captured_urls.extend(urls)
            # Simulate hook
            for hook in captured_opts.get("progress_hooks", []):
                hook(
                    {
                        "status": "downloading",
                        "filename": str(media_dir / "lecture.mp4"),
                        "info_dict": {"title": "lecture"},
                    }
                )
            # Create the downloaded file
            created = media_dir / "lecture.mp4"
            created.write_bytes(b"downloaded mp4 payload")
            return 0

    progress_events: list[dict[str, Any]] = []

    def on_progress(d: dict[str, Any]) -> None:
        progress_events.append(d)

    downloader = MediaDownloader(cookiefile=cookie_file, ytdl_cls=MockYtdl)
    lesson_url = "https://example.com/teach/control/lesson/view?id=42"
    result = downloader.download_lesson_media(
        lesson_url=lesson_url,
        media_dir=media_dir,
        progress_cb=on_progress,
    )

    assert result.ok is True
    assert result.skipped is False
    assert result.files == [media_dir / "lecture.mp4"]
    assert result.error is None

    assert captured_urls == [lesson_url]
    assert captured_opts["noplaylist"] is True
    assert captured_opts["ignoreerrors"] is True
    assert captured_opts["format"] == "bestvideo*+bestaudio/best"
    assert captured_opts["merge_output_format"] == "mp4"
    assert captured_opts["cookiefile"] == str(cookie_file)
    assert captured_opts["outtmpl"].startswith(str(media_dir))
    assert "%(title)" in captured_opts["outtmpl"]
    assert captured_opts["outtmpl"].endswith(".%(ext)s")
    assert len(progress_events) == 1
    assert progress_events[0]["filename"] == str(media_dir / "lecture.mp4")


def test_media_downloader_handles_exception(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"

    class FailingYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            pass

        def download(self, urls: list[str]) -> int:
            raise ConnectionResetError("Connection lost during media download")

    downloader = MediaDownloader(ytdl_cls=FailingYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://example.com/lesson/broken",
        media_dir=media_dir,
    )

    assert result.ok is False
    assert result.skipped is False
    assert result.files == []
    assert "Connection lost during media download" in str(result.error)


def test_media_downloader_handles_nonzero_exit_code(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"

    class ErrorYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.logger = opts.get("logger")

        def download(self, urls: list[str]) -> int:
            if self.logger:
                self.logger.error("No video stream found on this page")
            return 1

    downloader = MediaDownloader(ytdl_cls=ErrorYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://example.com/lesson/novideo",
        media_dir=media_dir,
    )

    assert result.ok is False
    assert result.skipped is False
    assert result.files == []
    assert "No video stream found" in str(result.error)


def test_media_downloader_incomplete_part_triggers_redownload(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()

    # Pre-existing incomplete download
    video_file = media_dir / "webinar.mp4"
    video_file.write_bytes(b"incomplete")
    part_file = media_dir / "webinar.mp4.part"
    part_file.write_bytes(b"part-data")

    called = False

    class MockYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            pass

        def download(self, urls: list[str]) -> int:
            nonlocal called
            called = True
            part_file.unlink()
            video_file.write_bytes(b"fully downloaded video content")
            return 0

    downloader = MediaDownloader(ytdl_cls=MockYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://example.com/lesson/resume",
        media_dir=media_dir,
    )

    assert called is True
    assert result.ok is True
    assert result.skipped is False
    assert result.files == [video_file]


def test_media_downloader_captures_logger_and_stderr_diagnostics(tmp_path: Path) -> None:
    import sys

    media_dir = tmp_path / "media"
    log_lines: list[str] = []

    class DiagnosticErrorYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.logger = opts["logger"]

        def download(self, urls: list[str]) -> int:
            self.logger.info("Extracting URL: https://school.getcourse.ru/teach/control/lesson/view?id=101")
            self.logger.warning("Retrying request")
            self.logger.error("Unsupported URL")
            sys.stderr.write("stderr diagnostic line\n")
            return 0  # Even if ignoreerrors=True yields 0, error must not be swallowed

    downloader = MediaDownloader(ytdl_cls=DiagnosticErrorYtdl, log_cb=log_lines.append)
    result = downloader.download_lesson_media(
        lesson_url="https://school.getcourse.ru/teach/control/lesson/view?id=101",
        media_dir=media_dir,
    )

    assert result.ok is False
    assert "Unsupported URL" in str(result.error)
    joined_logs = "\n".join(log_lines)
    assert "Extracting URL:" in joined_logs
    assert "Retrying request" in joined_logs
    assert "Unsupported URL" in joined_logs
    assert "stderr diagnostic line" in joined_logs


def test_media_downloader_cookiejar_priority_and_instance_sync(tmp_path: Path) -> None:
    import http.cookiejar

    import httpx

    media_dir = tmp_path / "media"
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    client = httpx.Client(base_url="https://school.energybreathing.ru")
    client.cookies.set(
        "PHPSESSID5",
        "sess-secret-123",
        domain="school.energybreathing.ru",
        path="/",
    )

    captured_opts: dict[str, Any] = {}
    synced_jar = http.cookiejar.CookieJar()

    class MockYtdlWithJar:
        def __init__(self, opts: dict[str, Any]) -> None:
            nonlocal captured_opts
            captured_opts = opts
            self.cookiejar = synced_jar

        def download(self, urls: list[str]) -> int:
            (media_dir / "video.mp4").write_bytes(b"mp4-data")
            return 0

    downloader = MediaDownloader(
        cookiefile=cookie_file,
        cookiejar=client.cookies.jar,
        ytdl_cls=MockYtdlWithJar,
    )
    result = downloader.download_lesson_media(
        lesson_url="https://school.energybreathing.ru/teach/control/lesson/view?id=10",
        media_dir=media_dir,
    )

    assert result.ok is True
    assert captured_opts["cookiejar"] is client.cookies.jar
    assert "cookiefile" not in captured_opts
    assert any(
        c.name == "PHPSESSID5"
        and c.value == "sess-secret-123"
        and c.domain == "school.energybreathing.ru"
        for c in synced_jar
    )


def test_media_downloader_classifies_login_redirect_as_session_error(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"

    class LoginRedirectYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.logger = opts["logger"]

        def download(self, urls: list[str]) -> int:
            self.logger.error(
                "Unsupported URL: https://school.energybreathing.ru/cms/system/login?required=true"
            )
            return 1

    downloader = MediaDownloader(ytdl_cls=LoginRedirectYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://school.energybreathing.ru/teach/control/lesson/view?id=10",
        media_dir=media_dir,
    )

    assert result.ok is False
    assert result.error == "медиа недоступно: сессия не принята (страница входа)"


def test_media_downloader_classifies_login_url_in_info_log_with_generic_error(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"

    class SplitLoginErrorYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.logger = opts["logger"]

        def download(self, urls: list[str]) -> int:
            self.logger.info(
                "Extracting URL: https://school.energybreathing.ru/cms/system/login?required=true"
            )
            self.logger.error("Unsupported URL")
            return 0

    downloader = MediaDownloader(ytdl_cls=SplitLoginErrorYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://school.energybreathing.ru/teach/control/lesson/view?id=10",
        media_dir=media_dir,
    )

    assert result.ok is False
    assert result.error == "медиа недоступно: сессия не принята (страница входа)"


def test_media_downloader_empty_player_title_falls_back_to_lesson_dir_name(tmp_path: Path) -> None:
    lesson_dir = tmp_path / "01_Урок медитации"
    media_dir = lesson_dir / "media"

    class EmptyTitleYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.opts = opts

        def download(self, urls: list[str]) -> int:
            for hook in self.opts.get("progress_hooks", []):
                hook(
                    {
                        "status": "finished",
                        "filename": str(media_dir / "NA.mp4"),
                        "info_dict": {"title": ""},
                    }
                )
            (media_dir / "NA.mp4").write_bytes(b"video-bytes")
            return 0

    downloader = MediaDownloader(ytdl_cls=EmptyTitleYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://player.kinescope.io/embed/123",
        media_dir=media_dir,
    )

    assert result.ok is True
    assert result.files == [media_dir / "01_Урок медитации.mp4"]
    assert (media_dir / "01_Урок медитации.mp4").read_bytes() == b"video-bytes"
    assert not (media_dir / "NA.mp4").exists()


def test_media_downloader_logs_final_filename_and_postprocessor_hook(tmp_path: Path) -> None:
    media_dir = tmp_path / "media"
    log_lines: list[str] = []
    progress_events: list[dict[str, Any]] = []

    class MergingYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.opts = opts

        def download(self, urls: list[str]) -> int:
            merged_path = media_dir / "Итоговая лекция.mp4"
            merged_path.write_bytes(b"merged-mp4")
            for pp_hook in self.opts.get("postprocessor_hooks", []):
                pp_hook(
                    {
                        "status": "finished",
                        "postprocessor": "Merger",
                        "info_dict": {"filepath": str(merged_path), "title": "Итоговая лекция"},
                    }
                )
            return 0

    downloader = MediaDownloader(ytdl_cls=MergingYtdl, log_cb=log_lines.append)
    result = downloader.download_lesson_media(
        lesson_url="https://player02.getcourse.ru/embed/777",
        media_dir=media_dir,
        progress_cb=progress_events.append,
    )

    assert result.ok is True
    assert result.files == [media_dir / "Итоговая лекция.mp4"]
    assert any("Итоговая лекция.mp4" in line for line in log_lines)
    assert any(
        ev.get("filename") == str(media_dir / "Итоговая лекция.mp4") for ev in progress_events
    )


def test_media_downloader_caps_outtmpl_title_and_fallback_for_deep_paths(tmp_path: Path) -> None:
    from getdump.config import WINDOWS_MAX_PATH

    deep_lesson = (
        tmp_path
        / ("01_Модуль_" + "x" * 20)
        / ("02_Подраздел_" + "y" * 20)
        / ("03_Урок_" + "z" * 25)
    )
    media_dir = deep_lesson / "media"

    captured_opts: dict[str, Any] = {}

    class EmptyTitleDeepYtdl:
        def __init__(self, opts: dict[str, Any]) -> None:
            nonlocal captured_opts
            captured_opts = opts

        def download(self, urls: list[str]) -> int:
            (media_dir / "NA.mp4").write_bytes(b"video")
            return 0

    downloader = MediaDownloader(ytdl_cls=EmptyTitleDeepYtdl)
    result = downloader.download_lesson_media(
        lesson_url="https://player.kinescope.io/embed/999",
        media_dir=media_dir,
    )

    assert result.ok is True
    assert len(result.files) == 1
    assert len(str(result.files[0])) <= WINDOWS_MAX_PATH
    assert "%(title)." in captured_opts["outtmpl"]
