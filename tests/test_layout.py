"""Unit tests for filesystem layout planning."""

from pathlib import Path

from getdump.crawler.models import Course, Lesson, Section
from getdump.storage.layout import plan_course_dirs


def test_plan_course_dirs_basic(tmp_path: Path):
    lesson = Lesson(id="l1", title="Вводный урок", url="https://example.com/l1", order=1)
    section = Section(id="s1", title="Основы", order=1, lessons=[lesson])
    course = Course(id="c1", title="Мой курс", url="https://example.com/c1", sections=[section])

    plan = plan_course_dirs(course, tmp_path)

    expected_course_dir = tmp_path / "Мой курс"
    expected_section_dir = expected_course_dir / "01_Основы"
    expected_lesson_dir = expected_section_dir / "01_Вводный урок"

    assert plan["course_dir"] == expected_course_dir
    assert plan["section_paths"]["s1"] == expected_section_dir
    assert plan["lesson_paths"]["l1"] == expected_lesson_dir
    assert plan["sections"]["s1"]["dir"] == expected_section_dir
    assert plan["sections"]["s1"]["lessons"]["l1"]["dir"] == expected_lesson_dir


def test_plan_preserves_section_order(tmp_path: Path):
    s2 = Section(id="s2", title="Продвинутый уровень", order=2)
    s1 = Section(id="s1", title="Начальный уровень", order=1)
    course = Course(id="c1", title="Курс", url="https://example.com/c1", sections=[s2, s1])

    plan = plan_course_dirs(course, tmp_path)

    assert plan["section_paths"]["s1"] == tmp_path / "Курс" / "01_Начальный уровень"
    assert plan["section_paths"]["s2"] == tmp_path / "Курс" / "02_Продвинутый уровень"


def test_plan_preserves_lesson_order(tmp_path: Path):
    l2 = Lesson(id="l2", title="Часть 2", url="https://example.com/l2", order=2)
    l1 = Lesson(id="l1", title="Часть 1", url="https://example.com/l1", order=1)
    section = Section(id="s1", title="Модуль", order=1, lessons=[l2, l1])
    course = Course(id="c1", title="Курс", url="https://example.com/c1", sections=[section])

    plan = plan_course_dirs(course, tmp_path)

    base = tmp_path / "Курс" / "01_Модуль"
    assert plan["lesson_paths"]["l1"] == base / "01_Часть 1"
    assert plan["lesson_paths"]["l2"] == base / "02_Часть 2"


def test_plan_handles_special_characters(tmp_path: Path):
    lesson = Lesson(id="l1", title="Вопрос / Ответ * 1?", url="https://example.com/l1", order=1)
    section = Section(id="s1", title="Модуль: 1 <Теория>", order=1, lessons=[lesson])
    course = Course(id="c1", title="Курс: Special | Edition", url="https://example.com", sections=[section])

    plan = plan_course_dirs(course, tmp_path)

    course_dir = plan["course_dir"]
    assert ":" not in course_dir.name
    assert "|" not in course_dir.name

    section_dir = plan["section_paths"]["s1"]
    assert ":" not in section_dir.name
    assert "<" not in section_dir.name

    lesson_dir = plan["lesson_paths"]["l1"]
    assert "/" not in lesson_dir.name
    assert "?" not in lesson_dir.name
    assert "*" not in lesson_dir.name


def test_plan_resolves_duplicate_section_titles(tmp_path: Path):
    s1 = Section(id="s1", title="Повторение", order=1)
    s2 = Section(id="s2", title="Повторение", order=2)
    course = Course(id="c1", title="Курс", url="https://example.com", sections=[s1, s2])

    plan = plan_course_dirs(course, tmp_path)

    p1 = plan["section_paths"]["s1"]
    p2 = plan["section_paths"]["s2"]
    # Even if orders differ, names differ: 01_Повторение vs 02_Повторение
    assert p1.name == "01_Повторение"
    assert p2.name == "02_Повторение"


def test_plan_resolves_duplicate_section_orders_and_titles(tmp_path: Path):
    s1 = Section(id="s1", title="Одинаковый", order=1)
    s2 = Section(id="s2", title="Одинаковый", order=1)
    course = Course(id="c1", title="Курс", url="https://example.com", sections=[s1, s2])

    plan = plan_course_dirs(course, tmp_path)

    p1 = plan["section_paths"]["s1"]
    p2 = plan["section_paths"]["s2"]
    assert p1 != p2
    assert p1.name == "01_Одинаковый"
    assert p2.name == "01_Одинаковый_1"


def test_plan_resolves_duplicate_lesson_titles(tmp_path: Path):
    l1 = Lesson(id="l1", title="Практика", url="https://example.com/1", order=1)
    l2 = Lesson(id="l2", title="Практика", url="https://example.com/2", order=1)
    section = Section(id="s1", title="Модуль", order=1, lessons=[l1, l2])
    course = Course(id="c1", title="Курс", url="https://example.com", sections=[section])

    plan = plan_course_dirs(course, tmp_path)

    p1 = plan["lesson_paths"]["l1"]
    p2 = plan["lesson_paths"]["l2"]
    assert p1 != p2
    assert p1.name == "01_Практика"
    assert p2.name == "01_Практика_1"


def test_plan_does_not_create_files_on_disk(tmp_path: Path):
    lesson = Lesson(id="l1", title="Урок", url="https://example.com/1", order=1)
    section = Section(id="s1", title="Раздел", order=1, lessons=[lesson])
    course = Course(id="c1", title="Тестовый курс", url="https://example.com", sections=[section])

    plan = plan_course_dirs(course, tmp_path)

    # Verify that plan returns Path instances
    assert isinstance(plan["course_dir"], Path)
    assert isinstance(plan["section_paths"]["s1"], Path)
    assert isinstance(plan["lesson_paths"]["l1"], Path)

    # Verify no directories or files were created
    assert not plan["course_dir"].exists()
    assert not plan["section_paths"]["s1"].exists()
    assert not plan["lesson_paths"]["l1"].exists()
