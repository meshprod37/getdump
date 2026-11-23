"""Unit tests for course manifest generation."""

from pathlib import Path

from getdump.crawler.models import Course, Lesson, Section
from getdump.downloader.orchestrator import DownloadReport
from getdump.storage.manifest import write_manifest


def _build_dummy_course() -> Course:
    lesson1 = Lesson(id="101", title="Введение в курс", url="https://example.com/lesson/101", order=1)
    lesson2 = Lesson(id="102", title="Основы архитектуры", url="https://example.com/lesson/102", order=2)
    lesson3 = Lesson(id="103", title="Практическая работа", url="https://example.com/lesson/103", order=1)

    sec1 = Section(id="s1", title="Теоретический блок", lessons=[lesson1, lesson2], order=1)
    sec2 = Section(id="s2", title="Практический блок", lessons=[lesson3], order=2)

    return Course(
        id="c1",
        title="Архитектура Систем",
        url="https://example.com/course/1",
        sections=[sec1, sec2],
    )


def test_write_manifest_creates_structure_with_real_files(tmp_path: Path):
    course = _build_dummy_course()
    report = DownloadReport()

    # Pre-create directory and dummy files on disk as orchestrator would
    course_dir = tmp_path / "Архитектура Систем"
    les1_dir = course_dir / "01_Теоретический блок" / "01_Введение в курс"
    les1_dir.mkdir(parents=True, exist_ok=True)
    (les1_dir / "урок.md").write_text("# Введение", encoding="utf-8")
    (les1_dir / "опросы.md").write_text("# Опрос", encoding="utf-8")

    files_dir = les1_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    (files_dir / "slides.pdf").write_bytes(b"dummy pdf")

    media_dir = les1_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "intro.mp4").write_bytes(b"dummy video")

    les3_dir = course_dir / "02_Практический блок" / "01_Практическая работа"
    les3_dir.mkdir(parents=True, exist_ok=True)
    (les3_dir / "урок.md").write_text("# Практика", encoding="utf-8")
    (les3_dir / "тесты.md").write_text("# Тест", encoding="utf-8")

    manifest_path = write_manifest(course, tmp_path, report=report)

    assert manifest_path.exists()
    assert manifest_path == course_dir / "структура.md"

    content = manifest_path.read_text(encoding="utf-8")

    # Header and course title
    assert "# Архитектура Систем" in content
    assert "Дата генерации:" in content

    # Statistics check
    assert "- Разделов: 2" in content
    assert "- Уроков: 3" in content
    assert "- Текстов: 2" in content
    assert "- Опросов: 1" in content
    assert "- Тестов: 1" in content
    assert "- Медиа: 1" in content
    assert "- Вложений: 1" in content
    assert "- Ошибок: 0" in content

    # Section and lesson structure
    assert "## 01_Теоретический блок" in content
    assert "### 01_Введение в курс" in content
    assert "- files/slides.pdf" in content
    assert "- media/intro.mp4" in content
    assert "- урок.md" in content
    assert "- опросы.md" in content

    assert "## 02_Практический блок" in content
    assert "### 01_Практическая работа" in content
    assert "- тесты.md" in content


def test_write_manifest_marks_lesson_errors(tmp_path: Path):
    course = _build_dummy_course()

    course_dir = tmp_path / "Архитектура Систем"
    les2_dir = course_dir / "01_Теоретический блок" / "02_Основы архитектуры"
    les2_dir.mkdir(parents=True, exist_ok=True)

    report = DownloadReport()
    report.errors.append(("Основы архитектуры", "Сетевой таймаут"))

    manifest_path = write_manifest(course, tmp_path, report=report)
    content = manifest_path.read_text(encoding="utf-8")

    assert "- Ошибок: 1" in content
    assert "### 02_Основы архитектуры (ошибка при скачивании)" in content
    # Lesson 1 had no error
    assert "### 01_Введение в курс (ошибка при скачивании)" not in content


def test_write_manifest_overwrites_on_subsequent_call(tmp_path: Path):
    course = _build_dummy_course()
    course_dir = tmp_path / "Архитектура Систем"
    les1_dir = course_dir / "01_Теоретический блок" / "01_Введение в курс"
    les1_dir.mkdir(parents=True, exist_ok=True)
    (les1_dir / "урок.md").write_text("# Текст", encoding="utf-8")

    # First write
    manifest_path = write_manifest(course, tmp_path)
    content1 = manifest_path.read_text(encoding="utf-8")
    assert "- Медиа: 0" in content1

    # Simulate media download step
    media_dir = les1_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "lecture.mp4").write_bytes(b"video bytes")

    # Second write
    manifest_path2 = write_manifest(course, tmp_path)
    assert manifest_path2 == manifest_path
    content2 = manifest_path2.read_text(encoding="utf-8")
    assert "- Медиа: 1" in content2
    assert "- media/lecture.mp4" in content2
