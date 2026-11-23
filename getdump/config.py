"""Application configuration and default settings."""

from pathlib import Path

# Paths
DEFAULT_DOWNLOAD_DIR: Path = Path.home() / "Downloads"

# Authorization cookie names
AUTH_COOKIE_NAMES: list[str] = ["session_id", "sid2", "gsid"]

# Rate limiting and network delays (seconds)
REQUEST_DELAY_MIN: float = 1.0
REQUEST_DELAY_MAX: float = 2.0

# Media download concurrency
MEDIA_PARALLEL_THREADS: int = 2

# HTTP headers
DEFAULT_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
