"""Session management, cookies parsing, browser login window, and authentication checking."""

import logging
import multiprocessing
import os
import sys
import threading
import time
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


def _is_headless_linux() -> bool:
    """Return True on Linux when neither X11 DISPLAY nor Wayland display is available."""
    return (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    )


def _run_webview_login(
    target_url: str,
    poll_interval: float = 1.0,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    """Run pywebview login window on the current (child process main) thread.

    Returns a plain serializable dict with keys ``ok``, ``detail``, and ``cookies``.
    """
    try:
        import webview  # Imported strictly inside auth layer (§4)
    except ImportError:
        return {
            "ok": False,
            "detail": (
                "Компонент pywebview не установлен. Установите pywebview>=5 "
                f"(и Microsoft Edge WebView2 Runtime на Windows: {WEBVIEW2_DOWNLOAD_URL}) "
                "или укажите файл cookies.txt / --cookies."
            ),
            "cookies": [],
        }

    host = urlsplit(target_url).hostname or target_url
    closed_event = threading.Event()
    captured_cookies: list[dict[str, str]] = []

    def _on_closed() -> None:
        closed_event.set()

    def _poll_loop(win: Any) -> None:
        started = time.monotonic()
        while not closed_event.is_set():
            if timeout_sec is not None and (time.monotonic() - started) >= timeout_sec:
                try:
                    win.destroy()
                except Exception:
                    pass
                closed_event.set()
                break

            try:
                raw_cookies = win.get_cookies()
            except Exception:
                raw_cookies = []

            records = _iter_cookie_records(raw_cookies)
            snapshot = {rec["name"]: rec for rec in records if rec.get("name")}
            if detect_login(snapshot, target_domain=host):
                captured_cookies.extend(records)
                closed_event.set()
                try:
                    win.destroy()
                except Exception:
                    pass
                break

            closed_event.wait(poll_interval)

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
        return {
            "ok": False,
            "detail": (
                f"Не удалось открыть окно входа ({exc}). На Windows установите "
                f"Microsoft Edge WebView2 Runtime ({WEBVIEW2_DOWNLOAD_URL}) "
                "или используйте файл cookies.txt / --cookies."
            ),
            "cookies": [],
        }

    if not captured_cookies:
        return {
            "ok": False,
            "detail": "Окно входа закрыто до завершения авторизации",
            "cookies": [],
        }

    return {
        "ok": True,
        "detail": "Вход через окно выполнен",
        "cookies": captured_cookies,
    }


def _login_process_entry(
    target_url: str,
    conn: Any,
    poll_interval: float,
    timeout_sec: float | None,
) -> None:
    """Top-level spawn worker running the pywebview login loop in its own main thread."""
    try:
        result = _run_webview_login(
            target_url,
            poll_interval=poll_interval,
            timeout_sec=timeout_sec,
        )
        conn.send(result)
    except Exception as exc:
        try:
            conn.send(
                {
                    "ok": False,
                    "detail": (
                        f"Не удалось открыть окно входа ({exc}). На Windows установите "
                        f"Microsoft Edge WebView2 Runtime ({WEBVIEW2_DOWNLOAD_URL}) "
                        "или используйте файл cookies.txt / --cookies."
                    ),
                    "cookies": [],
                }
            )
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def open_login_window(
    domain: str,
    poll_interval: float = 1.0,
    timeout_sec: float | None = None,
) -> AuthResult:
    """Open an embedded pywebview browser window on https://{domain} in a child process.

    Spawns a short-lived ``spawn`` child process so pywebview runs on that process's
    main thread (required on macOS Cocoa and avoids colliding with Tkinter's event loop).
    Captures cookies in memory over a Pipe without touching disk or logs, and builds an
    :class:`httpx.Client` via :func:`build_session`.
    """
    target_url = extract_base_domain(domain)
    if not target_url:
        return AuthResult(ok=False, detail="Не указан корректный домен для окна входа")

    if _is_headless_linux():
        return AuthResult(
            ok=False,
            detail="Невозможно открыть окно входа в headless-окружении (нет дисплея): укажите --cookies.",
        )

    if not _LOGIN_WINDOW_LOCK.acquire(blocking=False):
        return AuthResult(ok=False, detail="Окно входа уже открыто")

    try:
        ctx = multiprocessing.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe(duplex=False)
        proc = ctx.Process(
            target=_login_process_entry,
            args=(target_url, child_conn, poll_interval, timeout_sec),
        )
        proc.start()
        # Close child end in parent so recv() gets EOFError if child exits unexpectedly
        child_conn.close()

        payload: dict[str, Any] | None = None
        try:
            if timeout_sec is not None:
                if parent_conn.poll(timeout_sec + 5.0):
                    payload = parent_conn.recv()
            else:
                payload = parent_conn.recv()
        except (EOFError, OSError):
            payload = None
        finally:
            try:
                parent_conn.close()
            except Exception:
                pass
            proc.join(timeout=5.0)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=2.0)

        if not payload:
            return AuthResult(
                ok=False,
                detail=(
                    "Не удалось открыть окно входа в дочернем процессе. На Windows установите "
                    f"Microsoft Edge WebView2 Runtime ({WEBVIEW2_DOWNLOAD_URL}) "
                    "или используйте файл cookies.txt / --cookies."
                ),
            )

        if not payload.get("ok") or not payload.get("cookies"):
            return AuthResult(
                ok=False,
                detail=str(payload.get("detail") or "Окно входа закрыто до завершения авторизации"),
            )

        session = build_session(payload["cookies"], base_domain=target_url)
        return AuthResult(
            ok=True,
            detail=str(payload.get("detail") or "Вход через окно выполнен"),
            client=session,
        )
    except Exception as exc:
        logger.warning("Failed to launch login window child process: %s", exc)
        return AuthResult(
            ok=False,
            detail=(
                f"Не удалось открыть окно входа ({exc}). На Windows установите "
                f"Microsoft Edge WebView2 Runtime ({WEBVIEW2_DOWNLOAD_URL}) "
                "или используйте файл cookies.txt / --cookies."
            ),
        )
    finally:
        _LOGIN_WINDOW_LOCK.release()


def check_auth(client: httpx.Client, base_domain: str | None = None) -> AuthResult:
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
        return AuthResult(ok=False, detail="Не авторизован — проверьте cookies.txt")

    if response.status_code in (401, 403):
        return AuthResult(ok=False, detail="Не авторизован — проверьте cookies.txt")

    present_cookie_names = {c.name for c in client.cookies.jar}
    found = [name for name in AUTH_COOKIE_NAMES if name in present_cookie_names]

    if found:
        detail = f"Вход выполнен (найдены cookie: {', '.join(found)})"
    else:
        detail = "Вход выполнен (сессионные cookie не из AUTH_COOKIE_NAMES, но доступ открыт)"

    logger.info("Auth check succeeded: %s", detail)
    return AuthResult(ok=True, detail=detail)
