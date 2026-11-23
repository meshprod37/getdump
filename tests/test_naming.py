"""Unit tests for Windows-safe naming and collision resolution."""

from getdump.downloader.naming import (
    format_numbered_name,
    resolve_collision,
    sanitize_name,
)


def test_sanitize_forbidden_characters():
    raw = 'Lesson 1: Intro / Overview * Special? "Quote" <tag> | path\\name'
    cleaned = sanitize_name(raw)
    for forbidden in r'\/:*?"<>|':
        assert forbidden not in cleaned
    assert "Lesson 1_ Intro _ Overview _ Special_ _Quote_ _tag_ _ path_name" == cleaned


def test_sanitize_reserved_windows_names():
    assert sanitize_name("CON") == "_CON"
    assert sanitize_name("prn") == "_prn"
    assert sanitize_name("aux.txt") == "_aux.txt"
    assert sanitize_name("NUL.mp4") == "_NUL.mp4"
    assert sanitize_name("com1") == "_com1"
    assert sanitize_name("lpt9.pdf") == "_lpt9.pdf"


def test_sanitize_trailing_dots_and_spaces():
    raw = "My Folder Name...   "
    cleaned = sanitize_name(raw)
    assert cleaned == "My Folder Name"
    assert not cleaned.endswith((".", " "))


def test_sanitize_empty_and_fallback():
    assert sanitize_name("") == "unnamed"
    assert sanitize_name("   ") == "unnamed"
    assert sanitize_name("???***:::") == "unnamed"
    assert sanitize_name("", fallback="default_section") == "default_section"


def test_sanitize_length_limit():
    long_title = "A" * 300
    cleaned = sanitize_name(long_title)
    assert len(cleaned) <= 255
    assert len(cleaned) == 255

    long_file = f"{'B' * 300}.mp4"
    cleaned_file = sanitize_name(long_file)
    assert len(cleaned_file) <= 255
    assert cleaned_file.endswith(".mp4")


def test_format_numbered_name():
    assert format_numbered_name(1, "Введение в курс") == "01_Введение в курс"
    assert format_numbered_name(25, "Продвинутая практика") == "25_Продвинутая практика"
    assert format_numbered_name(3, "Урок / Тест", pad_width=3) == "003_Урок _ Тест"


def test_resolve_collision_without_extension():
    existing = {"01_Раздел", "01_Раздел_1"}
    resolved = resolve_collision("01_Раздел", existing)
    assert resolved == "01_Раздел_2"

    unused = resolve_collision("02_Раздел", existing)
    assert unused == "02_Раздел"


def test_resolve_collision_with_extension():
    existing = {"video.mp4", "video_1.mp4"}
    resolved = resolve_collision("video.mp4", existing)
    assert resolved == "video_2.mp4"

    unused = resolve_collision("audio.mp3", existing)
    assert unused == "audio.mp3"
