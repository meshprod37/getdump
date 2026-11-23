"""Unit tests for atomic file writer."""

from pathlib import Path

from getdump.downloader.file_downloader import write_text_file


def test_write_text_file_atomic(tmp_path: Path):
    target = tmp_path / "урок.md"
    content = "# Урок 1\nПривет, мир! 🚀\nТестовый текст с русскими буквами.\n"

    written = write_text_file(target, content)

    assert written == target
    assert target.exists()
    assert target.read_text(encoding="utf-8") == content


def test_write_text_file_nested_directories(tmp_path: Path):
    target = tmp_path / "deep" / "nested" / "folder" / "урок.md"
    content = "# Вложенный файл\n"

    written = write_text_file(target, content)

    assert written == target
    assert target.exists()
    assert target.read_text(encoding="utf-8") == content


def test_write_text_file_naming_sanitization(tmp_path: Path):
    # Filename with Windows-prohibited characters
    target = tmp_path / 'урок: 1*2?"<>|.md'
    content = "Санитизированное имя файла\n"

    written = write_text_file(target, content)

    assert written.exists()
    assert ":" not in written.name
    assert "*" not in written.name
    assert "?" not in written.name
    assert "<" not in written.name
    assert ">" not in written.name
    assert "|" not in written.name
    assert written.read_text(encoding="utf-8") == content


def test_write_text_file_overwrites_existing(tmp_path: Path):
    target = tmp_path / "урок.md"
    write_text_file(target, "Старый контент\n")
    assert target.read_text(encoding="utf-8") == "Старый контент\n"

    write_text_file(target, "Новый контент\n")
    assert target.read_text(encoding="utf-8") == "Новый контент\n"
