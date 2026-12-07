"""File writer utilities with atomic file replacement and naming sanitization."""

import logging
import os
import uuid
from pathlib import Path

from getdump.config import WINDOWS_MAX_PATH
from getdump.downloader.naming import (
    resolve_collision_within_limit,
    sanitize_name,
    truncate_name,
)

logger = logging.getLogger(__name__)


def _max_filename_for_dir(parent_dir: Path) -> int:
    """Return max filename length so temp atomic write path stays within WINDOWS_MAX_PATH."""
    # Overhead: path separator (1) + '.tmp_' (5) + '_' (1) + 8-char uuid hex = 15
    return max(12, WINDOWS_MAX_PATH - len(str(parent_dir)) - 15)


def write_text_file(path: Path | str, content: str) -> Path:
    """Atomically write text content to a file with utf-8 encoding.

    Ensures the parent directory exists, sanitizes the filename with naming.py,
    and writes through a temporary file in the same directory using os.replace
    for atomic replacement.
    """
    target_path = Path(path)
    parent_dir = target_path.parent
    parent_dir.mkdir(parents=True, exist_ok=True)

    safe_name = sanitize_name(target_path.name, fallback="unnamed.md")
    safe_name = truncate_name(
        safe_name,
        _max_filename_for_dir(parent_dir),
        preserve_ext=True,
        fallback="unnamed.md",
    )
    final_file = parent_dir / safe_name

    temp_file = parent_dir / f".tmp_{safe_name}_{uuid.uuid4().hex[:8]}"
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


def write_binary_file(path: Path | str, content: bytes) -> Path:
    """Atomically write binary content to a file.

    Ensures the parent directory exists, sanitizes the filename with naming.py,
    resolves name collisions if the file already exists, and writes through a
    temporary file in the same directory using os.replace for atomic replacement.
    """
    target_path = Path(path)
    parent_dir = target_path.parent
    parent_dir.mkdir(parents=True, exist_ok=True)

    safe_name = sanitize_name(target_path.name, fallback="file.bin")
    max_len = _max_filename_for_dir(parent_dir)
    existing_names = {p.name for p in parent_dir.iterdir()} if parent_dir.exists() else set()
    resolved_name = resolve_collision_within_limit(
        safe_name,
        existing_names,
        max_length=max_len,
        preserve_ext=True,
    )
    final_file = parent_dir / resolved_name

    temp_file = parent_dir / f".tmp_{resolved_name}_{uuid.uuid4().hex[:8]}"
    try:
        temp_file.write_bytes(content)
        os.replace(temp_file, final_file)
        logger.debug("Successfully wrote binary file atomically: %s", final_file)
        return final_file
    finally:
        if temp_file.exists():
            try:
                temp_file.unlink()
            except OSError:
                pass

