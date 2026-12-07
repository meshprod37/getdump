"""Unit tests for the command-line interface (CLI)."""

from pathlib import Path

import httpx
import pytest

from getdump import __version__, format_version
from getdump.cli import create_parser, run_cli

HTML_TRAINING_PAGE = """<!DOCTYPE html>
<html>
<head><title>Курс по разработке</title></head>
<body>
  <h1>Курс по разработке</h1>
  <div class="part-item">
    <h2>Раздел 1</h2>
    <a href="/teach/control/lesson/view?id=101">Урок 1</a>
  </div>
  <div class="part-item">
    <h2>Раздел 2</h2>
    <a href="/teach/control/lesson/view?id=102">Урок 2</a>
  </div>
</body>
</html>
"""

HTML_LESSON_1 = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Текст Урока 1</h2>
    <p>Содержимое первого урока.</p>
  </div>
</body></html>
"""

HTML_LESSON_2 = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Текст Урока 2</h2>
    <p>Содержимое второго урока.</p>
  </div>
</body></html>
"""


def test_cli_parser_defaults():
    parser = create_parser()
    args = parser.parse_args(["--url", "https://example.com/course"])
    assert args.url == "https://example.com/course"
    assert args.no_media is False
    assert args.no_text is False
    assert args.only is None
    assert args.cookies is None
    assert args.out is not None


def test_cli_version(capsys):
    with pytest.raises(SystemExit) as exc_info:
        run_cli(["--version"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert f"GetDump {format_version(__version__)}" in captured.out
    assert "GetDump 0.9.11beta" in captured.out


def test_cli_conflicting_flags(capsys):
    code = run_cli(["--url", "https://example.com", "--no-media", "--no-text"])
    assert code == 2
    captured = capsys.readouterr()
    assert "одновременно указаны флаги --no-media и --no-text" in captured.err


def test_cli_missing_url(capsys):
    code = run_cli([])
    assert code == 2
    captured = capsys.readouterr()
    assert "не указана ссылка на курс" in captured.err


def test_cli_missing_cookie_file(tmp_path: Path, capsys):
    missing_file = tmp_path / "absent_cookies.txt"
    code = run_cli(["--url", "https://school.getcourse.ru/course", "--cookies", str(missing_file)])
    assert code == 2
    captured = capsys.readouterr()
    assert "файл cookies.txt не найден" in captured.err


def test_cli_successful_run(tmp_path: Path, monkeypatch, capsys):
    # Setup valid cookies.txt
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        "school.getcourse.ru\tTRUE\t/\tTRUE\t2000000000\tPHPSESSID5\tsession_secret_123\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "downloads"

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "login" in url_str:
            return httpx.Response(200, text="Welcome back")
        if "training" in url_str or "course" in url_str:
            return httpx.Response(200, text=HTML_TRAINING_PAGE)
        if "id=101" in url_str:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in url_str:
            return httpx.Response(200, text=HTML_LESSON_2)
        return httpx.Response(200, text="OK")

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    # Monkeypatch session builder to use our mock transport
    import getdump.cli as cli_module

    monkeypatch.setattr(cli_module, "build_session", lambda cookies, base_domain: mock_client)

    # Run CLI with --no-media
    exit_code = run_cli(
        [
            "--url",
            "https://school.getcourse.ru/teach/control/training/view/id/1",
            "--cookies",
            str(cookie_file),
            "--out",
            str(out_dir),
            "--no-media",
        ]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Авторизация успешна" in captured.out
    assert "Курс: 'Курс по разработке'" in captured.out
    assert "Готово (текст): 2 уроков" in captured.out

    course_folder = out_dir / "Курс по разработке"
    assert (course_folder / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()
    assert (course_folder / "02_Раздел 2" / "01_Урок 2" / "урок.md").exists()
    assert (course_folder / "структура.md").exists()


def test_cli_only_filter(tmp_path: Path, monkeypatch, capsys):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        "school.getcourse.ru\tTRUE\t/\tTRUE\t2000000000\tPHPSESSID5\tsession_secret_123\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "downloads_filtered"

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in url_str:
            return httpx.Response(200, text=HTML_TRAINING_PAGE)
        if "id=101" in url_str:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in url_str:
            return httpx.Response(200, text=HTML_LESSON_2)
        return httpx.Response(404, text="Not found")

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    import getdump.cli as cli_module

    monkeypatch.setattr(cli_module, "build_session", lambda cookies, base_domain: mock_client)

    # Run with --only 101
    exit_code = run_cli(
        [
            "--url",
            "https://school.getcourse.ru/teach/control/training/view/id/1",
            "--cookies",
            str(cookie_file),
            "--out",
            str(out_dir),
            "--only",
            "101",
            "--no-media",
        ]
    )

    assert exit_code == 0
    course_folder = out_dir / "Курс по разработке"
    assert (course_folder / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()
    assert not (course_folder / "02_Раздел 2").exists()


def test_cli_partial_errors_exit_code(tmp_path: Path, monkeypatch, capsys):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        "school.getcourse.ru\tTRUE\t/\tTRUE\t2000000000\tPHPSESSID5\tsession_secret_123\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "downloads_error"

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in url_str:
            return httpx.Response(200, text=HTML_TRAINING_PAGE)
        # Lessons return 500 error
        return httpx.Response(500, text="Server Error")

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    import getdump.cli as cli_module

    monkeypatch.setattr(cli_module, "build_session", lambda cookies, base_domain: mock_client)

    exit_code = run_cli(
        [
            "--url",
            "https://school.getcourse.ru/teach/control/training/view/id/1",
            "--cookies",
            str(cookie_file),
            "--out",
            str(out_dir),
            "--no-media",
        ]
    )

    # Exit code 1 indicates partial errors occurred
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "[Ошибка]" in captured.err


def test_cli_without_cookies_in_headless_env_returns_2(monkeypatch, capsys):
    import sys
    from types import SimpleNamespace

    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: True)
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace())

    exit_code = run_cli(["--url", "https://school.getcourse.ru/teach/control/training/view/id/1"])
    assert exit_code == 2
    captured = capsys.readouterr()
    assert "укажите --cookies" in captured.err


def test_cli_without_cookies_uses_login_window_when_available(tmp_path: Path, monkeypatch, capsys):
    import getdump.cli as cli_module
    from getdump.auth.session import AuthResult

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in url_str:
            return httpx.Response(200, text=HTML_TRAINING_PAGE)
        if "id=101" in url_str:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in url_str:
            return httpx.Response(200, text=HTML_LESSON_2)
        return httpx.Response(200, text="OK")

    mock_client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(mock_handler),
        follow_redirects=True,
    )
    mock_client.cookies.set("PHPSESSID5", "win_token", domain="school.getcourse.ru", path="/")

    monkeypatch.setattr(
        cli_module,
        "open_login_window",
        lambda domain: AuthResult(ok=True, detail="Вход через окно выполнен", client=mock_client),
    )

    out_dir = tmp_path / "downloads_window"
    exit_code = run_cli(
        [
            "--url",
            "https://school.getcourse.ru/teach/control/training/view/id/1",
            "--out",
            str(out_dir),
            "--no-media",
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Авторизация успешна" in captured.out
    assert (out_dir / "Курс по разработке" / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()


def test_cli_without_cookies_window_failure_skips_check_auth_and_mentions_no_cookies_txt(
    monkeypatch, capsys
):
    import getdump.cli as cli_module
    from getdump.auth.session import AuthResult

    check_calls = {"count": 0}
    monkeypatch.setattr(
        cli_module,
        "open_login_window",
        lambda domain: AuthResult(ok=False, detail="Вход не завершён: окно закрыто пользователем"),
    )
    monkeypatch.setattr(
        cli_module,
        "check_auth",
        lambda *args, **kwargs: check_calls.__setitem__("count", check_calls["count"] + 1),
    )

    exit_code = run_cli(["--url", "https://school.getcourse.ru/teach/control/training/view/id/1"])
    assert exit_code == 2
    assert check_calls["count"] == 0
    captured = capsys.readouterr()
    assert "Вход не завершён" in captured.err
    assert "cookies.txt" not in captured.err
