"""Authentication package."""

from getdump.auth.session import (
    AuthResult,
    CookieEntry,
    build_session,
    check_auth,
    extract_base_domain,
    load_cookies,
)

__all__ = [
    "AuthResult",
    "CookieEntry",
    "build_session",
    "check_auth",
    "extract_base_domain",
    "load_cookies",
]
