"""Unit tests for authentication and session management."""

import sys
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace

import httpx

from getdump.auth.session import (
    _LOGIN_WINDOW_LOCK,
    WEBVIEW2_DOWNLOAD_URL,
    CookieEntry,
    _login_process_entry,
    _run_webview_login,
    build_session,
    check_auth,
    detect_login,
    extract_base_domain,
    load_cookies,
    open_login_window,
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


def test_detect_login_empty_and_wrong_domain():
    assert detect_login({}, "school.getcourse.ru") is False
    assert detect_login([], "school.getcourse.ru") is False

    foreign_snapshot = {
        "PHPSESSID5": {"value": "secret", "domain": "other-site.com", "path": "/"},
    }
    assert detect_login(foreign_snapshot, "school.getcourse.ru") is False

    non_auth_snapshot = {
        "utm_source": {"value": "google", "domain": "school.getcourse.ru", "path": "/"},
    }
    assert detect_login(non_auth_snapshot, "school.getcourse.ru") is False


def test_detect_login_matching_and_leading_dot_domain():
    exact_snapshot = {
        "PHPSESSID5": {"value": "sess_token", "domain": "school.getcourse.ru", "path": "/"},
    }
    assert detect_login(exact_snapshot, "https://school.getcourse.ru") is True

    leading_dot_snapshot = {
        "PHPSESSID5": {"value": "sess_token", "domain": ".school.getcourse.ru", "path": "/"},
    }
    assert detect_login(leading_dot_snapshot, "school.getcourse.ru") is True

    parent_dot_snapshot = {
        "PHPSESSID5": {"value": "sess_token", "domain": ".getcourse.ru", "path": "/"},
    }
    assert detect_login(parent_dot_snapshot, "school.getcourse.ru") is True


def test_build_session_from_window_cookie_dict_sends_cookie_via_mock_transport():
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers["cookie"] = request.headers.get("cookie", "")
        return httpx.Response(200, text="OK")

    cookie_snapshot = {
        "PHPSESSID5": {
            "value": "window_sess_987",
            "domain": ".school.getcourse.ru",
            "path": "/",
        }
    }
    client = build_session(
        cookie_snapshot,
        base_domain="https://school.getcourse.ru",
        transport=httpx.MockTransport(handler),
    )

    assert client.headers["User-Agent"] == DEFAULT_USER_AGENT
    assert client.follow_redirects is True
    resp = client.get("/teach/control/training/view/id/1")
    assert resp.status_code == 200
    assert "PHPSESSID5=window_sess_987" in captured_headers["cookie"]


def test_open_login_window_captures_cookies_and_closes_window(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    sc = SimpleCookie()
    sc["PHPSESSID5"] = "win_secret_42"
    sc["PHPSESSID5"]["domain"] = ".school.getcourse.ru"
    sc["PHPSESSID5"]["path"] = "/"

    state = {"destroyed": False, "url": None}

    class FakeEvent:
        def __iadd__(self, fn):
            return self

    class FakeWindow:
        events = SimpleNamespace(closed=FakeEvent())

        def get_cookies(self):
            return [sc]

        def destroy(self):
            state["destroyed"] = True

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            state["url"] = url
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            func(window)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)

    raw_res = _run_webview_login("https://school.getcourse.ru", poll_interval=0.0)
    assert raw_res["ok"] is True
    assert state["url"] == "https://school.getcourse.ru"
    assert state["destroyed"] is True
    assert raw_res["cookies"] == [
        {
            "name": "PHPSESSID5",
            "value": "win_secret_42",
            "domain": ".school.getcourse.ru",
            "path": "/",
        }
    ]


def test_open_login_window_uses_spawn_child_process_and_pipe(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    fake_cookies = [
        {
            "name": "PHPSESSID5",
            "value": "pipe_secret_77",
            "domain": ".school.getcourse.ru",
            "path": "/",
        }
    ]
    monkeypatch.setattr(
        "getdump.auth.session._run_webview_login",
        lambda url, poll_interval=1.0, timeout_sec=None: {
            "ok": True,
            "detail": "Вход через окно выполнен",
            "cookies": fake_cookies,
        },
    )

    pipe_state: dict[str, object] = {"payload": None, "child_closed": False, "joined": False}

    class FakeConn:
        def __init__(self, is_child: bool) -> None:
            self.is_child = is_child

        def send(self, obj) -> None:
            pipe_state["payload"] = obj

        def recv(self):
            return pipe_state["payload"]

        def poll(self, timeout=None) -> bool:
            return pipe_state["payload"] is not None

        def close(self) -> None:
            if self.is_child:
                pipe_state["child_closed"] = True

    class FakeProcess:
        def __init__(self, target, args) -> None:
            self._target = target
            self._args = args

        def start(self) -> None:
            assert self._target is _login_process_entry
            self._target(*self._args)

        def join(self, timeout=None) -> None:
            pipe_state["joined"] = True

        def is_alive(self) -> bool:
            return False

        def terminate(self) -> None:
            pass

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = False):
            return FakeConn(is_child=False), FakeConn(is_child=True)

        def Process(self, target, args):
            return FakeProcess(target, args)

    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())

    res = open_login_window("school.getcourse.ru", poll_interval=0.0)
    assert res.ok is True
    assert res.client is not None
    assert pipe_state["child_closed"] is True
    assert pipe_state["joined"] is True
    cookie_vals = [c.value for c in res.client.cookies.jar if c.name == "PHPSESSID5"]
    assert cookie_vals == ["pipe_secret_77"]


def test_open_login_window_prevents_reentrant_second_window(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    assert _LOGIN_WINDOW_LOCK.acquire(blocking=False)
    try:
        res = open_login_window("school.getcourse.ru")
        assert res.ok is False
        assert "уже открыто" in res.detail
    finally:
        _LOGIN_WINDOW_LOCK.release()


def test_main_entrypoint_calls_freeze_support(monkeypatch):
    import getdump.__main__ as entrypoint

    called = {"freeze": False}
    monkeypatch.setattr(
        entrypoint.multiprocessing,
        "freeze_support",
        lambda: called.__setitem__("freeze", True),
    )
    monkeypatch.setattr(entrypoint.sys, "argv", ["getdump", "--version"])
    monkeypatch.setattr("getdump.cli.run_cli", lambda argv: 0)

    assert entrypoint.main() == 0
    assert called["freeze"] is True


def test_open_login_window_handles_missing_webview2_runtime(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    class BrokenWebview:
        @staticmethod
        def create_window(*args, **kwargs):
            raise RuntimeError("WebView2 runtime is not installed")

        @staticmethod
        def start(*args, **kwargs):
            pass

    monkeypatch.setitem(sys.modules, "webview", BrokenWebview)

    raw_res = _run_webview_login("https://school.getcourse.ru", poll_interval=0.0)
    assert raw_res["ok"] is False
    assert WEBVIEW2_DOWNLOAD_URL in raw_res["detail"]
    assert "cookies.txt" in raw_res["detail"]
