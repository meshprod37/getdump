"""Windows-safe file and directory naming utilities."""

import re

# Characters prohibited in Windows file and directory names
FORBIDDEN_CHARS_PATTERN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

# Reserved device names in Windows (case-insensitive)
RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

MAX_NAME_LENGTH = 255


def sanitize_name(name: str, fallback: str = "unnamed") -> str:
    """Sanitize a name to be safe for Windows file systems."""
    if not name:
        return fallback

    # Replace forbidden characters with underscore
    cleaned = FORBIDDEN_CHARS_PATTERN.sub("_", name)

    # Collapse multiple consecutive spaces or underscores
    cleaned = re.sub(r"_+", "_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)

    # Windows ignores and drops trailing dots and spaces
    cleaned = cleaned.strip(". ")

    # If only underscores/dots/spaces remain, treat as empty
    if not cleaned.strip(". _"):
        return fallback

    # Check for reserved Windows device names
    base = cleaned.split(".")[0].upper()
    if base in RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    # Truncate to maximum length of 255 characters
    if len(cleaned) > MAX_NAME_LENGTH:
        # If there is an extension, preserve it
        if "." in cleaned:
            parts = cleaned.rsplit(".", 1)
            ext = f".{parts[1]}"
            max_stem = MAX_NAME_LENGTH - len(ext)
            if max_stem > 0:
                cleaned = f"{parts[0][:max_stem].rstrip('. ')}{ext}"
            else:
                cleaned = cleaned[:MAX_NAME_LENGTH].rstrip(". ")
        else:
            cleaned = cleaned[:MAX_NAME_LENGTH].rstrip(". ")

    return cleaned or fallback


def format_numbered_name(order: int, title: str, pad_width: int = 2) -> str:
    """Format an ordered name with zero-padded numeric prefix: 01_Title."""
    safe_title = sanitize_name(title)
    return f"{order:0{pad_width}d}_{safe_title}"


def truncate_name(
    name: str,
    max_length: int,
    *,
    preserve_ext: bool = True,
    fallback: str = "unnamed",
) -> str:
    """Truncate an already-sanitized name to *max_length* characters.

    When *preserve_ext* is True, preserves the file extension if possible.
    For directories with dots in titles, pass preserve_ext=False.
    """
    if max_length <= 0:
        return (fallback or "x")[:1]
    if len(name) <= max_length:
        return name

    if preserve_ext and "." in name and not name.startswith("."):
        stem, ext = name.rsplit(".", 1)
        ext_part = f".{ext}"
        max_stem = max_length - len(ext_part)
        if max_stem > 0:
            trimmed_stem = stem[:max_stem].rstrip(". _") or stem[:max_stem].rstrip(". ")
            if not trimmed_stem:
                trimmed_stem = (fallback or "f")[:max_stem]
            candidate = f"{trimmed_stem}{ext_part}"
        else:
            candidate = name[:max_length].rstrip(". _") or name[:max_length]
    else:
        candidate = (
            name[:max_length].rstrip(". _")
            or name[:max_length].rstrip(". ")
            or name[:max_length]
        )

    base = candidate.split(".")[0].upper()
    if base in RESERVED_NAMES:
        if len(candidate) < max_length:
            candidate = f"_{candidate}"
        elif max_length > 1:
            candidate = f"_{candidate[: max_length - 1]}"

    return candidate or (fallback or "x")[:max_length]


def resolve_collision(name: str, existing_names: set[str] | list[str]) -> str:
    """Resolve naming collisions by appending a numeric index."""
    existing_set = set(existing_names)
    if name not in existing_set:
        return name

    # Check if there is an extension
    if "." in name and not name.startswith("."):
        stem, ext = name.rsplit(".", 1)
        ext = f".{ext}"
    else:
        stem, ext = name, ""

    index = 1
    candidate = f"{stem}_{index}{ext}"
    while candidate in existing_set:
        index += 1
        candidate = f"{stem}_{index}{ext}"

    return candidate


def resolve_collision_within_limit(
    name: str,
    existing_names: set[str] | list[str],
    max_length: int | None = None,
    *,
    preserve_ext: bool = False,
) -> str:
    """Resolve naming collisions while keeping the final name within *max_length*."""
    if max_length is None:
        return resolve_collision(name, existing_names)

    existing_set = set(existing_names)
    base_name = truncate_name(name, max_length, preserve_ext=preserve_ext)
    if base_name not in existing_set:
        return base_name

    if preserve_ext and "." in base_name and not base_name.startswith("."):
        stem, ext = base_name.rsplit(".", 1)
        ext_part = f".{ext}"
    else:
        stem, ext_part = base_name, ""

    index = 1
    while True:
        suffix = f"_{index}"
        max_stem = max_length - len(suffix) - len(ext_part)
        if max_stem > 0:
            trimmed_stem = stem[:max_stem].rstrip(". _") or stem[:max_stem]
            candidate = f"{trimmed_stem}{suffix}{ext_part}"
        else:
            candidate = f"{index}"[:max_length]
        if candidate not in existing_set:
            return candidate
        index += 1
