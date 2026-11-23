"""Session management, cookies parsing, and authentication checking."""

import logging
from dataclasses import dataclass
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


@dataclass
class AuthResult:
    """Authentication result representation."""

    ok: bool
    detail: str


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


def build_session(
    cookies: list[CookieEntry] | list[dict],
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

    for cookie in cookies:
        if isinstance(cookie, dict):
            name = cookie.get("name", "")
            value = cookie.get("value", "")
            domain = cookie.get("domain", "")
            path = cookie.get("path", "/")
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
