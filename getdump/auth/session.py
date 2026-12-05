"""Session management, cookies parsing, browser login window, and authentication checking."""

import logging
import multiprocessing
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from http.cookies import Morsel
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from getdump.config import (
    AUTH_COOKIE_NAMES,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    LOGIN_PATH_MARKER,
)

logger = logging.getLogger(__name__)

WEBVIEW2_DOWNLOAD_URL: str = "https://developer.microsoft.com/en-us/microsoft-edge/webview2/"
_LOGIN_WINDOW_LOCK = threading.Lock()


@dataclass
class AuthResult:
    """Authentication result representation."""

    ok: bool
    detail: str
    client: httpx.Client | None = None


@dataclass
class CookieEntry:
    """Individual parsed cookie record from Netscape format."""

    domain: str
    flag: bool
    path: str
    secure: bool
    expiration: int
    name: str
    value: str

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)


@dataclass
class _SessionCookieSpec:
    name: str
    value: str
    domain: str
    path: str = "/"
    _fields: dict[str, Any] = field(default_factory=dict)


def load_cookies(path: Path | str) -> list[CookieEntry]:
    """Parse a Netscape cookies.txt file into a list of CookieEntry objects.

    Follows Netscape 7-field format (as exported by 'Get cookies.txt LOCALLY').
    - Lines starting with '#HttpOnly_' are parsed as valid cookies (prefix stripped).
    - Other lines starting with '#' are treated as comments and skipped.
    - Domains with leading dots are normalized by stripping the dot.
    - Malformed lines are logged as warnings and skipped.
    """
    file_path = Path(path)
    if not file_path.exists():
        logger.warning("Cookie file not found: %s", file_path)
        return []

    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as err:
        logger.warning("Failed to read cookie file %s: %s", file_path, err)
        return []

    cookies: list[CookieEntry] = []
    for line_num, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue

        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue

        parts = line.split("\t")
        if len(parts) != 7:
            logger.warning(
                "Skipping malformed cookie line %d in %s: expected 7 fields, got %d",
                line_num,
                file_path,
                len(parts),
            )
            continue

        domain, flag_str, cookie_path, secure_str, exp_str, name, value = parts

        # Normalize domain: strip leading dot and lowercase
        domain = domain.lstrip(".").lower()

        try:
            expiration = int(exp_str)
        except ValueError:
            logger.warning(
                "Skipping cookie line %d in %s: invalid expiration '%s'",
                line_num,
                file_path,
                exp_str,
            )
            continue

        flag = flag_str.upper() == "TRUE"
        secure = secure_str.upper() == "TRUE"

        cookies.append(
            CookieEntry(
                domain=domain,
                flag=flag,
                path=cookie_path or "/",
                secure=secure,
                expiration=expiration,
                name=name,
                value=value,
            )
        )

    return cookies


def extract_base_domain(user_url: str) -> str:
    """Normalize any input URL (lesson or course) to 'scheme://domain'.

    Works with any domain zone (e.g. getcourse.ru, getcourse.io, custom school domain).
    """
    clean = user_url.strip()
    if not clean:
        return ""

    if not clean.startswith(("http://", "https://")):
        clean = f"https://{clean}"

    parsed = urlsplit(clean)
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    return f"{scheme}://{netloc}".rstrip("/")


def _normalize_host(value: str) -> str:
    """Normalize a domain or URL to a lowercase hostname without leading dot or port."""
    clean = value.strip()
    if not clean:
        return ""
    if "://" in clean:
        host = urlsplit(clean).hostname or ""
    else:
        host = clean.split("/", 1)[0].split(":", 1)[0]
    return host.lstrip(".").lower()


def _domain_matches(cookie_domain: str, target_domain: str) -> bool:
    """Return True if *cookie_domain* applies to *target_domain*."""
    if not target_domain:
        return True
    target_host = _normalize_host(target_domain)
    if not target_host:
        return True

    raw_cookie = cookie_domain.strip().lower()
    clean_cookie = raw_cookie.lstrip(".")
    if not clean_cookie:
        return True
    if clean_cookie == target_host:
        return True
    if raw_cookie.startswith(".") and target_host.endswith(f".{clean_cookie}"):
        return True
    return False


def _iter_cookie_records(cookie_snapshot: Any) -> list[dict[str, str]]:
    """Normalize cookie snapshots (dict, SimpleCookie, list of dicts/Morsels) into records."""
    if not cookie_snapshot:
        return []

    records: list[dict[str, str]] = []

    if isinstance(cookie_snapshot, dict):
        if "cookies" in cookie_snapshot and isinstance(cookie_snapshot["cookies"], (list, tuple, dict)):
            return _iter_cookie_records(cookie_snapshot["cookies"])

        if "name" in cookie_snapshot and "value" in cookie_snapshot:
            name = str(cookie_snapshot.get("name", "")).strip()
            if name:
                records.append(
                    {
                        "name": name,
                        "value": str(cookie_snapshot.get("value", "")),
                        "domain": str(cookie_snapshot.get("domain", "")),
                        "path": str(cookie_snapshot.get("path", "/") or "/"),
                    }
                )
            return records

        for key, val in cookie_snapshot.items():
            if key == "target_domain":
                continue
            if isinstance(val, Morsel):
                records.append(
                    {
                        "name": str(key),
                        "value": str(val.value or ""),
                        "domain": str(val.get("domain", "")),
                        "path": str(val.get("path", "/") or "/"),
                    }
                )
            elif isinstance(val, dict):
                records.append(
                    {
                        "name": str(val.get("name") or key),
                        "value": str(val.get("value", "")),
                        "domain": str(val.get("domain", "")),
                        "path": str(val.get("path", "/") or "/"),
                    }
                )
            elif isinstance(val, str):
                records.append({"name": str(key), "value": val, "domain": "", "path": "/"})
        return records

    if isinstance(cookie_snapshot, (list, tuple)):
        for item in cookie_snapshot:
            records.extend(_iter_cookie_records(item))

    return records


def detect_login(cookie_snapshot: dict[str, Any] | list[Any], target_domain: str = "") -> bool:
    """Return True if *cookie_snapshot* contains a non-empty auth cookie for *target_domain*.

    Pure function tested without a live webview window.
    """
    if not cookie_snapshot:
        return False

    effective_domain = target_domain
    if not effective_domain and isinstance(cookie_snapshot, dict):
        effective_domain = str(cookie_snapshot.get("target_domain", ""))

    auth_names = set(AUTH_COOKIE_NAMES)
    for record in _iter_cookie_records(cookie_snapshot):
        name = record.get("name", "")
        value = record.get("value", "")
        domain = record.get("domain", "")
        if name in auth_names and value and _domain_matches(domain, effective_domain):
            return True

    return False


def build_session(
    cookies: list[CookieEntry] | list[dict[str, Any]] | dict[str, Any],
    base_domain: str = "",
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """Build an httpx.Client with cookies, standard browser headers, and redirect following."""
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    client = httpx.Client(
        base_url=base_domain if base_domain else None,
        follow_redirects=True,
        timeout=DEFAULT_TIMEOUT,
        headers=headers,
        transport=transport,
    )

    base_host = urlsplit(base_domain).hostname or ""
    cookie_list: list[Any] = _iter_cookie_records(cookies) if isinstance(cookies, dict) else list(cookies)

    for cookie in cookie_list:
        if isinstance(cookie, dict):
            name = str(cookie.get("name", ""))
            value = str(cookie.get("value", ""))
            domain = str(cookie.get("domain", ""))
            path = str(cookie.get("path", "/") or "/")
        else:
            name = cookie.name
            value = cookie.value
            domain = cookie.domain
            path = cookie.path

        if not name:
            continue

        cookie_domain = domain or base_host
        client.cookies.set(name, value, domain=cookie_domain or None, path=path)

    return client


def _filter_cookies_for_domain(
    records: list[dict[str, str]],
    target_domain: str,
) -> list[dict[str, str]]:
    """Keep cookies belonging to target_domain or its parent domains (with leading dot)."""
    return [rec for rec in records if _domain_matches(rec.get("domain", ""), target_domain)]


def _is_headless_linux() -> bool:
    """Return True on Linux when neither X11 DISPLAY nor Wayland display is available."""
    return (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    )


def _is_login_debug() -> bool:
    """Return True when verbose login diagnostics are enabled via GETDUMP_LOGIN_DEBUG=1."""
    return os.environ.get("GETDUMP_LOGIN_DEBUG") == "1"


def _login_debug(msg: str, *args: Any) -> None:
    """Emit diagnostic message for login window flow when GETDUMP_LOGIN_DEBUG=1."""
    if not _is_login_debug():
        return
    formatted = msg % args if args else msg
    logger.debug("[login-debug] %s", formatted)
    sys.stderr.write(f"[login-debug pid={os.getpid()}] {formatted}\n")
    sys.stderr.flush()


def _run_webview_login(
    target_url: str,
    poll_interval: float = 1.0,
    timeout_sec: float | None = None,
    conn: Any = None,
) -> dict[str, Any]:
    """Run pywebview login window on the current (child process main) thread.

    Streams cookie snapshots to the parent process via *conn* and closes the window
    only when the parent sends ``{"cmd": "close"}`` after server-side verification,
    when the user closes the window, or on timeout / unrecoverable error.
    """
    _login_debug(
        "child _run_webview_login start: target_url=%s poll_interval=%s timeout_sec=%s",
        target_url,
        poll_interval,
        timeout_sec,
    )
    try:
        import webview  # Imported strictly inside auth layer (§4)
    except ImportError:
        _login_debug("child pywebview ImportError")
        return {
            "ok": False,
            "reason": "error",
            "detail": (
                "Компонент pywebview не установлен. Установите pywebview>=5 "
                f"(и Microsoft Edge WebView2 Runtime на Windows: {WEBVIEW2_DOWNLOAD_URL}) "
                "или укажите файл cookies.txt / --cookies."
            ),
            "cookies": [],
        }

    host = urlsplit(target_url).hostname or target_url
    closed_event = threading.Event()
    state_lock = threading.Lock()
    close_reason: str | None = None
    last_cookies: list[dict[str, str]] = []

    def _on_closed() -> None:
        nonlocal close_reason
        _login_debug("child window.events.closed fired")
        with state_lock:
            if close_reason is None:
                close_reason = "user_closed"
        closed_event.set()

    def _drain_parent_commands(win: Any) -> bool:
        """Read pending commands from parent Pipe; return True when child loop should stop."""
        nonlocal close_reason
        if conn is None:
            return False
        try:
            while conn.poll(0):
                cmd = conn.recv()
                _login_debug("child received pipe command: %r", cmd)
                if isinstance(cmd, dict) and cmd.get("cmd") == "close":
                    with state_lock:
                        close_reason = "verified"
                    closed_event.set()
                    try:
                        win.destroy()
                    except Exception as exc:
                        _login_debug("child win.destroy() on verified cmd raised: %r", exc)
                    return True
        except (EOFError, OSError, BrokenPipeError) as exc:
            _login_debug("child pipe read error in _drain_parent_commands: %r", exc)
            with state_lock:
                if close_reason is None:
                    close_reason = "pipe_closed"
            closed_event.set()
            try:
                win.destroy()
            except Exception:
                pass
            return True
        return False

    def _poll_loop(win: Any) -> None:
        nonlocal close_reason, last_cookies
        started = time.monotonic()
        poll_num = 0
        while not closed_event.is_set():
            poll_num += 1
            if _drain_parent_commands(win):
                break

            if timeout_sec is not None and (time.monotonic() - started) >= timeout_sec:
                _login_debug(
                    "child poll#%d timeout reached (%.2fs), destroying window",
                    poll_num,
                    time.monotonic() - started,
                )
                with state_lock:
                    if close_reason is None:
                        close_reason = "timeout"
                closed_event.set()
                try:
                    win.destroy()
                except Exception as exc:
                    _login_debug("child win.destroy() on timeout raised: %r", exc)
                break

            # Avoid blocking 20s inside pywebview @_loaded_call while initial page is still loading
            events_obj = getattr(win, "events", None)
            loaded_evt = getattr(events_obj, "loaded", None) if events_obj is not None else None
            loaded_is_set = getattr(loaded_evt, "is_set", None)
            if callable(loaded_is_set) and not loaded_is_set():
                _login_debug("child poll#%d window not loaded yet, will retry", poll_num)
            else:
                try:
                    raw_cookies = win.get_cookies()
                except Exception as exc:
                    _login_debug(
                        "child poll#%d win.get_cookies() raised %r (will retry)\n%s",
                        poll_num,
                        exc,
                        traceback.format_exc().rstrip(),
                    )
                    logger.debug("Temporary cookie polling error in login window (retrying): %s", exc)
                else:
                    records = _iter_cookie_records(raw_cookies)
                    collected = _filter_cookies_for_domain(records, host)
                    cookie_summary = [(rec.get("name", ""), rec.get("domain", "")) for rec in collected]
                    _login_debug(
                        "child poll#%d: raw_cookies=%d accepted=%d cookies=%s",
                        poll_num,
                        len(records),
                        len(collected),
                        cookie_summary,
                    )
                    with state_lock:
                        last_cookies = collected
                    if conn is not None:
                        try:
                            conn.send({"type": "cookies", "cookies": collected})
                        except (OSError, BrokenPipeError, EOFError) as exc:
                            _login_debug("child pipe send cookies error: %r", exc)
                            with state_lock:
                                if close_reason is None:
                                    close_reason = "pipe_closed"
                            closed_event.set()
                            try:
                                win.destroy()
                            except Exception:
                                pass
                            break

            if poll_interval <= 0:
                closed_event.wait(0.001)
            else:
                deadline = time.monotonic() + poll_interval
                while not closed_event.is_set():
                    if _drain_parent_commands(win):
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    closed_event.wait(min(remaining, 0.2))

    try:
        window = webview.create_window(
            title=f"GetDump — Вход ({host})",
            url=target_url,
            width=980,
            height=720,
        )
        if hasattr(window, "events") and hasattr(window.events, "closed"):
            window.events.closed += _on_closed

        try:
            webview.start(_poll_loop, window, private_mode=True)
        except TypeError:
            webview.start(_poll_loop, window)
    except Exception as exc:
        logger.warning("Failed to open pywebview login window: %s", exc)
        _login_debug("child webview exception: %r\n%s", exc, traceback.format_exc().rstrip())
        return {
            "ok": False,
            "reason": "error",
            "detail": (
                f"Не удалось открыть окно входа ({exc}). На Windows установите "
                f"Microsoft Edge WebView2 Runtime ({WEBVIEW2_DOWNLOAD_URL}) "
                "или используйте файл cookies.txt / --cookies."
            ),
            "cookies": [],
        }

    with state_lock:
        reason = close_reason or "user_closed"
        cookies_copy = list(last_cookies)

    _login_debug(
        "child webview.start returned: reason=%s captured_cookies=%d",
        reason,
        len(cookies_copy),
    )

    if reason == "verified":
        return {
            "ok": True,
            "reason": "verified",
            "detail": "Вход через окно выполнен",
            "cookies": cookies_copy,
        }

    if reason == "timeout":
        return {
            "ok": False,
            "reason": "timeout",
            "detail": "Вход не завершён: время ожидания входа истекло",
            "cookies": [],
        }

    return {
        "ok": False,
        "reason": reason,
        "detail": "Вход не завершён: окно закрыто пользователем",
        "cookies": [],
    }


def _login_process_entry(
    target_url: str,
    conn: Any,
    poll_interval: float,
    timeout_sec: float | None,
) -> None:
    """Top-level spawn worker running the pywebview login loop in its own main thread."""
    _login_debug("child _login_process_entry started")
    try:
        result = _run_webview_login(
            target_url,
            poll_interval=poll_interval,
            timeout_sec=timeout_sec,
            conn=conn,
        )
        _login_debug(
            "child sending done result over pipe: ok=%s reason=%s detail=%r cookies_count=%d",
            result.get("ok"),
            result.get("reason"),
            result.get("detail"),
            len(result.get("cookies") or []),
        )
        try:
            conn.send({"type": "done", "result": result})
        except (OSError, BrokenPipeError, EOFError) as send_exc:
            _login_debug("child pipe send done error: %r", send_exc)
    except Exception as exc:
        logger.exception("Unhandled error in login window child process: %s", exc)
        _login_debug("child _login_process_entry exception: %r\n%s", exc, traceback.format_exc().rstrip())
        try:
            conn.send(
                {
                    "type": "done",
                    "result": {
                        "ok": False,
                        "reason": "error",
                        "detail": f"Вход не завершён: ошибка окна входа ({exc})",
                        "cookies": [],
                    },
                }
            )
        except Exception as send_exc:
            _login_debug("child pipe send error failed: %r", send_exc)
    finally:
        try:
            _login_debug("child closing pipe conn")
            conn.close()
        except Exception as close_exc:
            _login_debug("child pipe close failed: %r", close_exc)


def open_login_window(
    domain: str,
    poll_interval: float = 1.0,
    timeout_sec: float | None = None,
) -> AuthResult:
    """Open an embedded pywebview browser window on https://{domain} in a child process.

    Spawns a short-lived ``spawn`` child process so pywebview runs on that process's
    main thread (required on macOS Cocoa and avoids colliding with Tkinter's event loop).
    Periodically receives cookie snapshots over a duplex Pipe, verifies them against the
    server via :func:`check_auth`, and closes the window via Pipe command only upon
    successful server verification.
    """
    target_url = extract_base_domain(domain)
    if not target_url:
        return AuthResult(ok=False, detail="Не указан корректный домен для окна входа")

    if _is_headless_linux():
        return AuthResult(
            ok=False,
            detail="Невозможно открыть окно входа в headless-окружении (нет дисплея): укажите --cookies.",
        )

    if timeout_sec is None:
        env_timeout = os.environ.get("GETDUMP_LOGIN_TIMEOUT")
        if env_timeout:
            try:
                timeout_sec = float(env_timeout)
            except ValueError:
                pass

    if not _LOGIN_WINDOW_LOCK.acquire(blocking=False):
        return AuthResult(ok=False, detail="Окно входа уже открыто")

    try:
        ctx = multiprocessing.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe(duplex=True)
        proc = ctx.Process(
            target=_login_process_entry,
            args=(target_url, child_conn, poll_interval, timeout_sec),
        )
        proc.start()
        _login_debug(
            "parent spawned child pid=%s alive=%s exitcode=%s timeout_sec=%s",
            proc.pid,
            proc.is_alive(),
            proc.exitcode,
            timeout_sec,
        )
        # Close child end in parent so recv() gets EOFError if child exits unexpectedly
        child_conn.close()
        _login_debug("parent closed child_conn")

        verified_client: httpx.Client | None = None
        verified_detail: str = ""
        final_result: dict[str, Any] | None = None
        pipe_failed = False
        child_died = False
        timed_out = False

        started_at = time.monotonic()
        wait_step = 0.25 if poll_interval <= 0 else min(poll_interval, 0.5)
        recheck_interval = 3.0 if poll_interval > 0 else 0.0
        last_checked_signature: tuple[tuple[str, str, str, str], ...] | None = None
        last_checked_at = 0.0

        try:
            while True:
                if timeout_sec is not None and (time.monotonic() - started_at) >= (timeout_sec + 5.0):
                    _login_debug("parent overall wait timeout exceeded (%.2fs)", time.monotonic() - started_at)
                    timed_out = True
                    break

                try:
                    ready = parent_conn.poll(wait_step)
                except (EOFError, OSError) as pipe_exc:
                    logger.exception(
                        "Login window pipe poll failed (child alive=%s, exitcode=%s): %s",
                        proc.is_alive(),
                        proc.exitcode,
                        pipe_exc,
                    )
                    _login_debug(
                        "parent pipe poll error: %r child_alive=%s exitcode=%s",
                        pipe_exc,
                        proc.is_alive(),
                        proc.exitcode,
                    )
                    pipe_failed = True
                    break

                if not ready:
                    if not proc.is_alive():
                        # One non-blocking check in case child sent 'done' right before exiting
                        try:
                            has_trailing = parent_conn.poll(0)
                        except (EOFError, OSError) as pipe_exc:
                            logger.exception(
                                "Login window pipe closed after child exit (exitcode=%s): %s",
                                proc.exitcode,
                                pipe_exc,
                            )
                            pipe_failed = True
                            break
                        if not has_trailing:
                            try:
                                raise RuntimeError(
                                    f"Login window child process exited unexpectedly (exitcode={proc.exitcode})"
                                )
                            except RuntimeError:
                                logger.exception("Login window child process died without result")
                            _login_debug(
                                "parent detected dead child without result: alive=%s exitcode=%s",
                                proc.is_alive(),
                                proc.exitcode,
                            )
                            child_died = True
                            break
                    else:
                        continue

                try:
                    msg = parent_conn.recv()
                except (EOFError, OSError) as pipe_exc:
                    logger.exception(
                        "Login window pipe read failed (child alive=%s, exitcode=%s): %s",
                        proc.is_alive(),
                        proc.exitcode,
                        pipe_exc,
                    )
                    _login_debug(
                        "parent pipe recv error: %r child_alive=%s exitcode=%s",
                        pipe_exc,
                        proc.is_alive(),
                        proc.exitcode,
                    )
                    pipe_failed = True
                    break

                # Drain stale queued cookie snapshots so server check uses the freshest state
                while isinstance(msg, dict) and msg.get("type") == "cookies":
                    try:
                        if not parent_conn.poll(0):
                            break
                        msg = parent_conn.recv()
                    except (EOFError, OSError):
                        break

                if not isinstance(msg, dict):
                    _login_debug("parent ignored unexpected pipe message: %r", type(msg))
                    continue

                msg_type = msg.get("type")
                if msg_type == "done":
                    final_result = msg.get("result") or {}
                    _login_debug(
                        "parent received done message: ok=%s reason=%s detail=%r",
                        final_result.get("ok"),
                        final_result.get("reason"),
                        final_result.get("detail"),
                    )
                    break

                if msg_type == "cookies":
                    records = msg.get("cookies") or []
                    cookie_summary = [(rec.get("name", ""), rec.get("domain", "")) for rec in records]
                    _login_debug(
                        "parent received cookies snapshot: count=%d cookies=%s child_alive=%s",
                        len(records),
                        cookie_summary,
                        proc.is_alive(),
                    )
                    if not records:
                        continue

                    signature = tuple(
                        (
                            str(rec.get("name", "")),
                            str(rec.get("value", "")),
                            str(rec.get("domain", "")),
                            str(rec.get("path", "/")),
                        )
                        for rec in records
                    )
                    now = time.monotonic()
                    if (
                        signature == last_checked_signature
                        and (now - last_checked_at) < recheck_interval
                    ):
                        _login_debug("parent skipping redundant check_auth for unchanged cookies")
                        continue

                    temp_client = build_session(records, base_domain=target_url)
                    auth_res = check_auth(
                        temp_client,
                        base_domain=target_url,
                        failure_detail="Вход не завершён — авторизация не подтверждена",
                    )
                    _login_debug(
                        "parent server check_auth result: ok=%s detail=%r",
                        auth_res.ok,
                        auth_res.detail,
                    )
                    if auth_res.ok:
                        verified_client = temp_client
                        verified_detail = auth_res.detail
                        try:
                            _login_debug("parent sending close command over pipe")
                            parent_conn.send({"cmd": "close"})
                        except (OSError, BrokenPipeError, EOFError) as send_exc:
                            _login_debug("parent failed to send close command: %r", send_exc)
                        break

                    temp_client.close()
                    if not auth_res.detail.startswith("Ошибка сети"):
                        last_checked_signature = signature
                        last_checked_at = now
        finally:
            try:
                parent_conn.close()
                _login_debug("parent closed parent_conn")
            except Exception as close_exc:
                _login_debug("parent parent_conn.close error: %r", close_exc)
            join_timeout = max(3.0, (poll_interval or 0.0) + 2.0)
            proc.join(timeout=join_timeout)
            _login_debug(
                "parent after join: child_alive=%s exitcode=%s",
                proc.is_alive(),
                proc.exitcode,
            )
            if proc.is_alive():
                _login_debug("parent terminating lingering child pid=%s", proc.pid)
                proc.terminate()
                proc.join(timeout=2.0)
                _login_debug(
                    "parent after terminate: child_alive=%s exitcode=%s",
                    proc.is_alive(),
                    proc.exitcode,
                )

        if verified_client is not None:
            return AuthResult(
                ok=True,
                detail=verified_detail or "Вход через окно выполнен",
                client=verified_client,
            )

        if final_result is not None:
            detail = str(final_result.get("detail") or "Вход не завершён: окно закрыто пользователем")
            return AuthResult(ok=False, detail=detail)

        if timed_out:
            return AuthResult(ok=False, detail="Вход не завершён: время ожидания входа истекло")

        if pipe_failed or child_died:
            return AuthResult(
                ok=False,
                detail="Вход не завершён: окно входа завершилось неожиданно",
            )

        return AuthResult(ok=False, detail="Вход не завершён: окно закрыто пользователем")
    except Exception as exc:
        logger.exception("Failed to launch login window child process: %s", exc)
        return AuthResult(
            ok=False,
            detail=f"Вход не завершён: не удалось открыть окно входа ({exc})",
        )
    finally:
        _LOGIN_WINDOW_LOCK.release()


def check_auth(
    client: httpx.Client,
    base_domain: str | None = None,
    *,
    failure_detail: str = "Не авторизован — проверьте cookies.txt",
) -> AuthResult:
    """Verify session authentication by requesting the base domain.

    If final redirected URL contains LOGIN_PATH_MARKER, returns ok=False.
    Otherwise returns ok=True, noting present AUTH_COOKIE_NAMES in detail.
    """
    target_url = base_domain or (str(client.base_url) if str(client.base_url) else "/")
    try:
        response = client.get(target_url)
    except httpx.RequestError as exc:
        logger.warning("Auth check network error: %s", exc)
        return AuthResult(ok=False, detail=f"Ошибка сети: {exc}")

    final_url = str(response.url)
    if LOGIN_PATH_MARKER in final_url or LOGIN_PATH_MARKER in response.url.path:
        logger.info("Auth check failed: redirected to login marker %s", LOGIN_PATH_MARKER)
        return AuthResult(ok=False, detail=failure_detail)

    if response.status_code in (401, 403):
        return AuthResult(ok=False, detail=failure_detail)

    present_cookie_names = {c.name for c in client.cookies.jar}
    found = [name for name in AUTH_COOKIE_NAMES if name in present_cookie_names]

    if found:
        detail = f"Вход выполнен (найдены cookie: {', '.join(found)})"
    else:
        detail = "Вход выполнен (сессионные cookie не из AUTH_COOKIE_NAMES, но доступ открыт)"

    logger.info("Auth check succeeded: %s", detail)
    return AuthResult(ok=True, detail=detail)
