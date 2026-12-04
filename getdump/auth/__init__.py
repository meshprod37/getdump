"""Authentication package."""

from getdump.auth.session import (
    AuthResult,
    CookieEntry,
    build_session,
    check_auth,
    detect_login,
    extract_base_domain,
    load_cookies,
    open_login_window,
)

__all__ = [
    "AuthResult",
    "CookieEntry",
    "build_session",
    "check_auth",
    "detect_login",
    "extract_base_domain",
    "load_cookies",
    "open_login_window",
]
