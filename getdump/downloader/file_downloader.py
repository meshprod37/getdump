"""File writer utilities with atomic file replacement and naming sanitization."""

import logging
import os
import uuid
from pathlib import Path

from getdump.downloader.naming import sanitize_name

logger = logging.getLogger(__name__)


def write_text_file(path: Path | str, content: str) -> Path:
    """Atomically write text content to a file with utf-8 encoding.

    Ensures the parent directory exists, sanitizes the filename with naming.py,
    and writes through a temporary file in the same directory using os.replace
    for atomic replacement.
    """
    target_path = Path(path)
    safe_name = sanitize_name(target_path.name, fallback="unnamed.md")
    final_file = target_path.parent / safe_name

    final_file.parent.mkdir(parents=True, exist_ok=True)

    temp_file = final_file.parent / f".tmp_{safe_name}_{uuid.uuid4().hex[:8]}"
    try:
        temp_file.write_text(content, encoding="utf-8")
        os.replace(temp_file, final_file)
        logger.debug("Successfully wrote text file atomically: %s", final_file)
        return final_file
    finally:
        if temp_file.exists():
            try:
                temp_file.unlink()
            except OSError:
                pass
