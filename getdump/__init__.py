"""GetDump package."""

import re

__version__ = "0.9.13b0"

_BETA_SUFFIX_RE = re.compile(r"b(\d+)$")


def format_version(version: str) -> str:
    """Format PEP 440 beta suffix for display (e.g. '0.9.11b0' -> '0.9.11beta')."""
    match = _BETA_SUFFIX_RE.search(version)
    if not match:
        return version
    num = int(match.group(1))
    suffix = "beta" if num == 0 else f"beta{num}"
    return f"{version[: match.start()]}{suffix}"
