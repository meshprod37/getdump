"""Unit tests for authentication and session management."""

import logging
import queue
import sys
import threading
import time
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


def _make_cookie(name: str, value: str, domain: str, path: str = "/") -> SimpleCookie:
    sc = SimpleCookie()
    sc[name] = value
    sc[name]["domain"] = domain
    sc[name]["path"] = path
    return sc


class _FakePipeEnd:
    """Thread-safe in-memory duplex pipe endpoint matching multiprocessing.Connection."""

    def __init__(
        self,
        in_q: queue.Queue,
        out_q: queue.Queue,
        cond: threading.Condition,
        state: dict[str, int | bool],
        side: str,
    ) -> None:
        self._in_q = in_q
        self._out_q = out_q
        self._cond = cond
        self._state = state
        self._side = side
        self._peer = "child_closed" if side == "parent" else "parent_closed"
        self._self = "parent_closed" if side == "parent" else "child_closed"
        self._local_closed = False

    def dup_for_child(self) -> "_FakePipeEnd":
        with self._cond:
            self._state["child_refs"] = int(self._state["child_refs"]) + 1
        return _FakePipeEnd(self._in_q, self._out_q, self._cond, self._state, self._side)

    def send(self, obj) -> None:
        with self._cond:
            if self._local_closed or self._state[self._self] or self._state[self._peer]:
                raise BrokenPipeError("Pipe closed")
            self._out_q.put(obj)
            self._cond.notify_all()

    def poll(self, timeout: float | None = 0.0) -> bool:
        with self._cond:
            if not self._in_q.empty() or self._state[self._peer]:
                return True
            if timeout is not None and timeout <= 0:
                return False
            deadline = None if timeout is None else time.monotonic() + timeout
            while self._in_q.empty() and not self._state[self._peer]:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._cond.wait(timeout=remaining)
            return not self._in_q.empty() or bool(self._state[self._peer])

    def recv(self):
        with self._cond:
            while self._in_q.empty():
                if self._state[self._peer]:
                    raise EOFError("Peer closed pipe")
                self._cond.wait()
            return self._in_q.get_nowait()

    def close(self) -> None:
        with self._cond:
            if self._local_closed:
                return
            self._local_closed = True
            if self._side == "child":
                remaining = int(self._state["child_refs"]) - 1
                self._state["child_refs"] = remaining
                if remaining <= 0:
                    self._state["child_closed"] = True
            else:
                self._state["parent_closed"] = True
            self._cond.notify_all()


def _make_fake_pipe_pair():
    p2c: queue.Queue = queue.Queue()
    c2p: queue.Queue = queue.Queue()
    cond = threading.Condition()
    state: dict[str, int | bool] = {
        "parent_closed": False,
        "child_closed": False,
        "child_refs": 1,
    }
    return (
        _FakePipeEnd(c2p, p2c, cond, state, "parent"),
        _FakePipeEnd(p2c, c2p, cond, state, "child"),
        state,
    )


class _FakeThreadedProcess:
    def __init__(self, target, args, pipe_state: dict[str, int | bool], exitcode_on_finish: int = 0) -> None:
        self._target = target
        child_conn = args[1].dup_for_child()
        self._args = (args[0], child_conn, *args[2:])
        self._pipe_state = pipe_state
        self._exitcode_on_finish = exitcode_on_finish
        self._thread = threading.Thread(target=self._run, daemon=True)
        self.pid = 4242
        self.exitcode: int | None = None
        self.joined = False
        self.terminated = False

    def _run(self) -> None:
        try:
            self._target(*self._args)
        finally:
            self.exitcode = self._exitcode_on_finish

    def start(self) -> None:
        assert self._target is _login_process_entry
        self._thread.start()

    def join(self, timeout=None) -> None:
        self.joined = True
        self._thread.join(timeout=timeout)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def terminate(self) -> None:
        self.terminated = True


def test_open_login_window_captures_cookies_and_closes_on_server_verify(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    state = {"destroyed": False, "url": None}
    parent_conn, child_conn, _ = _make_fake_pipe_pair()

    class FakeEvent:
        def __init__(self):
            self._handlers = []

        def __iadd__(self, fn):
            self._handlers.append(fn)
            return self

        def fire(self):
            for fn in self._handlers:
                fn()

    closed_evt = FakeEvent()

    class FakeWindow:
        events = SimpleNamespace(closed=closed_evt)

        def get_cookies(self):
            return [_make_cookie("PHPSESSID5", "win_secret_42", ".school.getcourse.ru")]

        def destroy(self):
            state["destroyed"] = True
            closed_evt.fire()

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            state["url"] = url
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            func(window)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)

    def parent_verifier() -> None:
        msg = parent_conn.recv()
        assert msg["type"] == "cookies"
        assert msg["cookies"] == [
            {
                "name": "PHPSESSID5",
                "value": "win_secret_42",
                "domain": ".school.getcourse.ru",
                "path": "/",
            }
        ]
        parent_conn.send({"cmd": "close"})

    t = threading.Thread(target=parent_verifier, daemon=True)
    t.start()

    raw_res = _run_webview_login("https://school.getcourse.ru", poll_interval=0.0, conn=child_conn)
    t.join(timeout=2.0)
    assert raw_res["ok"] is True
    assert state["url"] == "https://school.getcourse.ru"
    assert state["destroyed"] is True


def test_open_login_window_uses_spawn_child_process_and_pipe(monkeypatch):
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    parent_conn, child_conn, pipe_state = _make_fake_pipe_pair()
    proc_holder: dict[str, _FakeThreadedProcess] = {}

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            assert duplex is True
            return parent_conn, child_conn

        def Process(self, target, args):
            proc = _FakeThreadedProcess(target, args, pipe_state)
            proc_holder["proc"] = proc
            return proc

    def fake_run_webview(url, poll_interval=1.0, timeout_sec=None, conn=None):
        conn.send(
            {
                "type": "cookies",
                "cookies": [
                    {
                        "name": "PHPSESSID5",
                        "value": "pipe_secret_77",
                        "domain": ".school.getcourse.ru",
                        "path": "/",
                    }
                ],
            }
        )
        cmd = conn.recv()
        assert cmd == {"cmd": "close"}
        return {"ok": True, "reason": "verified", "detail": "Вход через окно выполнен", "cookies": []}

    real_build_session = build_session
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="Dashboard"))

    monkeypatch.setattr("getdump.auth.session._run_webview_login", fake_run_webview)
    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())
    monkeypatch.setattr(
        "getdump.auth.session.build_session",
        lambda cookies, base_domain="": real_build_session(cookies, base_domain=base_domain, transport=transport),
    )

    res = open_login_window("school.getcourse.ru", poll_interval=0.0)
    assert res.ok is True
    assert res.client is not None
    assert pipe_state["child_closed"] is True
    assert proc_holder["proc"].joined is True
    cookie_vals = [c.value for c in res.client.cookies.jar if c.name == "PHPSESSID5"]
    assert cookie_vals == ["pipe_secret_77"]


def test_guest_cookies_server_rejects_window_stays_open(monkeypatch):
    """Guest cookies alone must NOT close the window when server check returns not-authorized."""
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    state = {
        "destroyed": False,
        "polls": 0,
        "server_checks": 0,
        "checked_twice": threading.Event(),
    }
    parent_conn, child_conn, pipe_state = _make_fake_pipe_pair()

    class FakeEvent:
        def __init__(self):
            self._handlers = []

        def __iadd__(self, fn):
            self._handlers.append(fn)
            return self

        def fire(self):
            for fn in self._handlers:
                fn()

    closed_evt = FakeEvent()

    class FakeWindow:
        events = SimpleNamespace(closed=closed_evt)

        def get_cookies(self):
            state["polls"] += 1
            return [_make_cookie("PHPSESSID5", "guest_session_only", ".school.energybreathing.ru")]

        def destroy(self):
            state["destroyed"] = True
            closed_evt.fire()

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            func_thread = threading.Thread(target=func, args=(window,), daemon=True)
            func_thread.start()
            # Keep window open while parent verifies guest cookies at least twice, then user closes it
            assert state["checked_twice"].wait(timeout=3.0)
            closed_evt.fire()
            func_thread.join(timeout=2.0)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        state["server_checks"] += 1
        if state["server_checks"] >= 2:
            state["checked_twice"].set()
        return httpx.Response(302, headers={"Location": f"https://school.energybreathing.ru{LOGIN_PATH_MARKER}"})

    real_build_session = build_session
    transport = httpx.MockTransport(mock_handler)

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            return parent_conn, child_conn

        def Process(self, target, args):
            return _FakeThreadedProcess(target, args, pipe_state)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)
    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())
    monkeypatch.setattr(
        "getdump.auth.session.build_session",
        lambda cookies, base_domain="": real_build_session(cookies, base_domain=base_domain, transport=transport),
    )

    res = open_login_window("https://school.energybreathing.ru/teach/control/stream/view/id/936054184", poll_interval=0.0)
    assert res.ok is False
    assert res.client is None
    assert state["server_checks"] >= 1
    assert state["destroyed"] is False  # Window was NOT closed by code on guest cookies
    assert "Вход не завершён" in res.detail
    assert "cookies.txt" not in res.detail


def test_server_verification_passes_closes_window_and_keeps_parent_domain_cookies(monkeypatch):
    """Window closes via Pipe ONLY after server check succeeds; parent-domain cookies are preserved."""
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    state = {"destroyed": False, "polls": 0, "done_event": threading.Event()}
    parent_conn, child_conn, pipe_state = _make_fake_pipe_pair()

    class FakeEvent:
        def __init__(self):
            self._handlers = []

        def __iadd__(self, fn):
            self._handlers.append(fn)
            return self

        def fire(self):
            for fn in self._handlers:
                fn()

    closed_evt = FakeEvent()

    class FakeWindow:
        events = SimpleNamespace(closed=closed_evt)

        def get_cookies(self):
            state["polls"] += 1
            if state["polls"] == 1:
                return [_make_cookie("PHPSESSID5", "guest_1", "school.energybreathing.ru")]
            return [
                _make_cookie("PHPSESSID5", "authed_99", ".school.energybreathing.ru"),
                _make_cookie("gc_parent", "parent_ok", ".energybreathing.ru"),
                _make_cookie("foreign_ad", "ignore_me", ".other-tracker.com"),
            ]

        def destroy(self):
            state["destroyed"] = True
            closed_evt.fire()
            state["done_event"].set()

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            func(window)
            state["done_event"].wait(timeout=2.0)

    captured_requests: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        cookie_hdr = request.headers.get("cookie", "")
        captured_requests.append(cookie_hdr)
        if "PHPSESSID5=authed_99" in cookie_hdr and "gc_parent=parent_ok" in cookie_hdr:
            return httpx.Response(200, text="Welcome, student!")
        return httpx.Response(302, headers={"Location": f"https://school.energybreathing.ru{LOGIN_PATH_MARKER}"})

    real_build_session = build_session
    transport = httpx.MockTransport(mock_handler)

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            return parent_conn, child_conn

        def Process(self, target, args):
            return _FakeThreadedProcess(target, args, pipe_state)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)
    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())
    monkeypatch.setattr(
        "getdump.auth.session.build_session",
        lambda cookies, base_domain="": real_build_session(cookies, base_domain=base_domain, transport=transport),
    )

    res = open_login_window("https://school.energybreathing.ru", poll_interval=0.0)
    assert res.ok is True
    assert res.client is not None
    assert state["destroyed"] is True
    assert "cookies.txt" not in res.detail

    # Subsequent scenario requests carry both host & leading-dot parent cookies, not foreign ones
    follow_resp = res.client.get("/teach/control/stream/view/id/936054184")
    assert follow_resp.status_code == 200
    assert "PHPSESSID5=authed_99" in captured_requests[-1]
    assert "gc_parent=parent_ok" in captured_requests[-1]
    assert "foreign_ad" not in captured_requests[-1]


def test_child_process_crash_returns_error_without_empty_server_check(monkeypatch, caplog):
    """If child dies or Pipe closes without result, log stack and never run check_auth on empty session."""
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    server_calls = {"count": 0}
    parent_conn, child_conn, _ = _make_fake_pipe_pair()

    class CrashingProcess:
        pid = 9999
        exitcode = 139

        def __init__(self, target, args):
            self._child_conn = args[1]

        def start(self) -> None:
            # Crash immediately by closing pipe without sending any result
            self._child_conn.close()

        def join(self, timeout=None) -> None:
            pass

        def is_alive(self) -> bool:
            return False

        def terminate(self) -> None:
            pass

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            return parent_conn, child_conn

        def Process(self, target, args):
            return CrashingProcess(target, args)

    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())
    monkeypatch.setattr(
        "getdump.auth.session.check_auth",
        lambda *args, **kwargs: server_calls.__setitem__("count", server_calls["count"] + 1),
    )

    with caplog.at_level(logging.ERROR):
        res = open_login_window("https://school.energybreathing.ru", poll_interval=0.0)

    assert res.ok is False
    assert res.client is None
    assert server_calls["count"] == 0
    assert "Вход не завершён" in res.detail
    assert "cookies.txt" not in res.detail
    assert any(rec.exc_info is not None for rec in caplog.records)


def test_user_closes_window_without_login_returns_incomplete(monkeypatch):
    """When user closes window before logging in, detail states 'Вход не завершён' without cookies.txt."""
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    parent_conn, child_conn, pipe_state = _make_fake_pipe_pair()

    class FakeEvent:
        def __init__(self):
            self._handlers = []

        def __iadd__(self, fn):
            self._handlers.append(fn)
            return self

        def fire(self):
            for fn in self._handlers:
                fn()

    closed_evt = FakeEvent()

    class FakeWindow:
        events = SimpleNamespace(closed=closed_evt)

        def get_cookies(self):
            return []

        def destroy(self):
            closed_evt.fire()

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            # Simulate user closing the window immediately
            closed_evt.fire()
            func(window)

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            return parent_conn, child_conn

        def Process(self, target, args):
            return _FakeThreadedProcess(target, args, pipe_state)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)
    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())

    res = open_login_window("https://school.energybreathing.ru", poll_interval=0.0)
    assert res.ok is False
    assert res.client is None
    assert "Вход не завершён" in res.detail
    assert "cookies.txt" not in res.detail


def test_cookie_poll_exception_retries_instead_of_exiting(monkeypatch):
    """Transient get_cookies() exceptions during page load must retry, not abort the loop."""
    monkeypatch.setattr("getdump.auth.session._is_headless_linux", lambda: False)

    state = {"attempts": 0, "destroyed": False, "done_event": threading.Event()}
    parent_conn, child_conn, pipe_state = _make_fake_pipe_pair()

    class FakeEvent:
        def __init__(self):
            self._handlers = []

        def __iadd__(self, fn):
            self._handlers.append(fn)
            return self

        def fire(self):
            for fn in self._handlers:
                fn()

    closed_evt = FakeEvent()

    class FakeWindow:
        events = SimpleNamespace(closed=closed_evt)

        def get_cookies(self):
            state["attempts"] += 1
            if state["attempts"] <= 2:
                raise RuntimeError("WebView still initializing")
            return [_make_cookie("PHPSESSID5", "recovered_token", ".school.energybreathing.ru")]

        def destroy(self):
            state["destroyed"] = True
            closed_evt.fire()
            state["done_event"].set()

    class FakeWebview:
        @staticmethod
        def create_window(title, url, width=0, height=0):
            return FakeWindow()

        @staticmethod
        def start(func, window, private_mode=False):
            func(window)
            state["done_event"].wait(timeout=2.0)

    real_build_session = build_session
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="OK"))

    class FakeSpawnContext:
        def Pipe(self, duplex: bool = True):
            return parent_conn, child_conn

        def Process(self, target, args):
            return _FakeThreadedProcess(target, args, pipe_state)

    monkeypatch.setitem(sys.modules, "webview", FakeWebview)
    monkeypatch.setattr("getdump.auth.session.multiprocessing.get_context", lambda method: FakeSpawnContext())
    monkeypatch.setattr(
        "getdump.auth.session.build_session",
        lambda cookies, base_domain="": real_build_session(cookies, base_domain=base_domain, transport=transport),
    )

    res = open_login_window("https://school.energybreathing.ru", poll_interval=0.0)
    assert res.ok is True
    assert res.client is not None
    assert state["attempts"] == 3
    assert state["destroyed"] is True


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
