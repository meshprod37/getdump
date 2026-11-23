"""Unit tests for authentication and session management."""

from pathlib import Path

import httpx

from getdump.auth.session import (
    CookieEntry,
    build_session,
    check_auth,
    extract_base_domain,
    load_cookies,
)
from getdump.config import DEFAULT_USER_AGENT, LOGIN_PATH_MARKER


def test_load_cookies_regular_line(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(
        "school.getcourse.ru\tTRUE\t/\tTRUE\t1772183200\tPHPSESSID5\tabc123xyz\n",
        encoding="utf-8",
    )

    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    c = cookies[0]
    assert c.domain == "school.getcourse.ru"
    assert c.flag is True
    assert c.path == "/"
    assert c.secure is True
    assert c.expiration == 1772183200
    assert c.name == "PHPSESSID5"
    assert c.value == "abc123xyz"
    assert c["name"] == "PHPSESSID5"


def test_load_cookies_httponly_prefix(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    content = (
        "# Netscape HTTP Cookie File\n"
        "#HttpOnly_.school.getcourse.ru\tTRUE\t/\tTRUE\t1772183200\tPHPSESSID5\tsecret_sess\n"
    )
    cookie_file.write_text(content, encoding="utf-8")

    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    assert cookies[0].domain == "school.getcourse.ru"
    assert cookies[0].name == "PHPSESSID5"
    assert cookies[0].value == "secret_sess"


def test_load_cookies_leading_dot_normalization(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    content = ".custom-school.ru\tFALSE\t/teach\tFALSE\t1772183200\tsid\tval999\n"
    cookie_file.write_text(content, encoding="utf-8")

    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    assert cookies[0].domain == "custom-school.ru"
    assert cookies[0].flag is False
    assert cookies[0].secure is False


def test_load_cookies_skips_comments_and_empty(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    content = (
        "# Netscape HTTP Cookie File\n"
        "# Just a comment line\n"
        "\n"
        "   \n"
        "example.com\tTRUE\t/\tFALSE\t1772183200\tuid\t100\n"
    )
    cookie_file.write_text(content, encoding="utf-8")

    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    assert cookies[0].name == "uid"


def test_load_cookies_malformed_lines_handled_gracefully(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    content = (
        "bad line with only three\tfields\there\n"
        "example.com\tTRUE\t/\tTRUE\tNOT_A_TIMESTAMP\tname\tval\n"
        "valid.com\tTRUE\t/\tTRUE\t1772183200\tvalid_cookie\tok\n"
    )
    cookie_file.write_text(content, encoding="utf-8")

    cookies = load_cookies(cookie_file)
    assert len(cookies) == 1
    assert cookies[0].name == "valid_cookie"


def test_load_cookies_empty_file(tmp_path: Path):
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("", encoding="utf-8")

    cookies = load_cookies(cookie_file)
    assert cookies == []


def test_load_cookies_nonexistent_file(tmp_path: Path):
    missing_file = tmp_path / "does_not_exist.txt"
    cookies = load_cookies(missing_file)
    assert cookies == []


def test_extract_base_domain():
    # Query form
    url1 = "https://school.getcourse.ru/teach/control/lesson/view?id=123"
    assert extract_base_domain(url1) == "https://school.getcourse.ru"

    # Path form with /pl
    url2 = "https://course.getcourse.io/pl/teach/control/lesson/view/id/456"
    assert extract_base_domain(url2) == "https://course.getcourse.io"

    # Custom school domain with port
    url3 = "http://my-academy.org:8080/training/view/10"
    assert extract_base_domain(url3) == "http://my-academy.org:8080"

    # Missing scheme input
    url4 = "school.getcourse.ru/teach/control"
    assert extract_base_domain(url4) == "https://school.getcourse.ru"

    # Trailing slash
    url5 = "https://example.com/"
    assert extract_base_domain(url5) == "https://example.com"

    # Empty string
    assert extract_base_domain("") == ""
    assert extract_base_domain("   ") == ""


def test_build_session():
    cookies = [
        CookieEntry(
            domain="school.getcourse.ru",
            flag=True,
            path="/",
            secure=True,
            expiration=1772183200,
            name="PHPSESSID5",
            value="token123",
        )
    ]
    client = build_session(cookies, "https://school.getcourse.ru")
    assert client.headers["User-Agent"] == DEFAULT_USER_AGENT
    assert "text/html" in client.headers["Accept"]
    assert "ru" in client.headers["Accept-Language"]
    assert str(client.base_url).rstrip("/") == "https://school.getcourse.ru"


def test_check_auth_success():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>Welcome!</body></html>")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )
    client.cookies.set("PHPSESSID5", "valid_sess", domain="school.getcourse.ru", path="/")

    result = check_auth(client)
    assert result.ok is True
    assert "PHPSESSID5" in result.detail
    assert "Вход выполнен" in result.detail


def test_check_auth_redirect_to_login():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(
                302,
                headers={"Location": f"https://school.getcourse.ru{LOGIN_PATH_MARKER}"},
            )
        if LOGIN_PATH_MARKER in request.url.path:
            return httpx.Response(200, text="Login Page")
        return httpx.Response(200, text="OK")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    result = check_auth(client)
    assert result.ok is False
    assert "Не авторизован" in result.detail


def test_check_auth_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    result = check_auth(client)
    assert result.ok is False
    assert "Ошибка сети" in result.detail
