"""Unit tests for course manifest generation."""

from pathlib import Path

from getdump.crawler.course_parser import scan_course
from getdump.crawler.models import Course, Lesson, Section
from getdump.downloader.naming import sanitize_name
from getdump.downloader.orchestrator import DownloadReport
from getdump.gui.course_tree import build_tree_data
from getdump.storage.manifest import write_manifest, write_section_indexes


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


def test_write_section_indexes_creates_and_overwrites_existing_sections_only(tmp_path: Path):
    course = _build_dummy_course()
    course_dir = tmp_path / "Архитектура Систем"
    sec1_dir = course_dir / "01_Теоретический блок"
    les1_dir = sec1_dir / "01_Введение в курс"
    les1_dir.mkdir(parents=True, exist_ok=True)
    (les1_dir / "урок.md").write_text("# Введение", encoding="utf-8")
    (les1_dir / "опросы.md").write_text("# Опрос", encoding="utf-8")
    (les1_dir / "files").mkdir()
    (les1_dir / "files" / "slides.pdf").write_bytes(b"pdf")

    # Section 2 does NOT exist on disk (e.g. partial download of only section 1)
    sec2_dir = course_dir / "02_Практический блок"
    assert not sec2_dir.exists()

    written = write_section_indexes(course, tmp_path)
    assert written == [sec1_dir / "index.md"]
    assert not sec2_dir.exists()

    text1 = (sec1_dir / "index.md").read_text(encoding="utf-8")
    assert text1.startswith("# Теоретический блок\n")
    assert "- [01_Введение в курс](01_Введение в курс/урок.md) — files (1 файлов), опросы.md" in text1
    assert "index.md" not in text1

    # Add media and second lesson, re-run must overwrite index.md cleanly
    (les1_dir / "media").mkdir()
    (les1_dir / "media" / "01_Введение в курс.mp3").write_bytes(b"mp3")
    les2_dir = sec1_dir / "02_Основы архитектуры"
    les2_dir.mkdir()
    (les2_dir / "урок.md").write_text("# Основы", encoding="utf-8")
    (les2_dir / "тесты.md").write_text("# Тест", encoding="utf-8")

    written2 = write_section_indexes(course, tmp_path)
    assert written2 == [sec1_dir / "index.md"]
    text2 = (sec1_dir / "index.md").read_text(encoding="utf-8")
    assert (
        "- [01_Введение в курс](01_Введение в курс/урок.md) — "
        "media (1 файлов), files (1 файлов), опросы.md"
    ) in text2
    assert "- [02_Основы архитектуры](02_Основы архитектуры/урок.md) — тесты.md" in text2
    assert "index.md" not in text2


def test_manifest_and_section_indexes_match_gui_tree_after_nested_scan(tmp_path: Path, monkeypatch):
    import re

    import httpx

    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<!DOCTYPE html><html><body>
            <h1>Библиотека</h1>
            <a href="/teach/control/lesson/view?id=901">Книга: Хроники</a>
            <a href="/teach/control/training/view/id/10">ИЮЛЬ 2026: МАНИПУРА</a>
            <a href="/teach/control/training/view/id/20">АВГУСТ 2026: АНАХАТА</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<!DOCTYPE html><html><body>
            <h1>ИЮЛЬ 2026: МАНИПУРА</h1>
            <a href="/teach/control/lesson/view?id=101">Расписание июля</a>
            <a href="/teach/control/stream/view/id/100">Практики июля</a>
        </body></html>""",
        "/teach/control/stream/view/id/100": """<!DOCTYPE html><html><body>
            <h1>Практики июля</h1>
            <a href="/teach/control/lesson/view?id=102">Практика 01</a>
            <a href="/teach/control/lesson/view?id=103">Практика 02</a>
        </body></html>""",
        "/teach/control/training/view/id/20": """<!DOCTYPE html><html><body>
            <h1>АВГУСТ 2026: АНАХАТА</h1>
            <a href="/teach/control/lesson/view?id=201">Урок 1</a>
            <a href="/teach/control/lesson/view?id=202">Урок 2</a>
        </body></html>""",
    }
    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=pages[req.url.path])),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/stream/view/id/1",
        probe_count=0,
    )

    tree = build_tree_data(course)
    manifest_path = write_manifest(course, tmp_path)
    manifest_text = manifest_path.read_text(encoding="utf-8")

    # Parse sections and lessons from manifest and compare exact order & composition with GUI tree
    manifest_sections: list[tuple[str, list[str]]] = []
    for line in manifest_text.splitlines():
        sec_match = re.match(r"^## \d+_(.+)$", line)
        if sec_match:
            manifest_sections.append((sec_match.group(1), []))
            continue
        les_match = re.match(r"^### \d+_(.+)$", line)
        if les_match and manifest_sections:
            manifest_sections[-1][1].append(les_match.group(1))

    gui_sections = [
        (sanitize_name(sec.title), [sanitize_name(les.title) for les in sec.children])
        for sec in tree
    ]
    assert manifest_sections == gui_sections

    # Nested subsection lessons appear under #### headings in manifest
    assert "### 02_Практики июля" in manifest_text
    assert "#### 01_Практика 01" in manifest_text
    assert "#### 02_Практика 02" in manifest_text
    assert "- Разделов: 4" in manifest_text
    assert "- Уроков: 6" in manifest_text
