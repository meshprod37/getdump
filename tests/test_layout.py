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


def test_plan_nested_5_level_hierarchy_matches_site_order(tmp_path: Path):
    l_book = Lesson(id="501", title="Хроники ясного света", url="https://example.com/501", order=1)
    s_entry = Section(id="entry", title="Библиотека клуба", order=1, lessons=[l_book])

    l_what = Lesson(id="1101", title="Что такое Муладхара", url="https://example.com/1101", order=1)
    s_sub1 = Section(
        id="11",
        title="Муладхара: опора, безопасность и созидание",
        order=1,
        lessons=[l_what],
    )

    l_daily = Lesson(
        id="12111",
        title="Ежедневная практика. Возвращение жизненной силы",
        url="https://example.com/12111",
        order=1,
    )
    s_daily = Section(id="1211", title="Ежедневные практики мая", order=1, lessons=[l_daily])
    l_weekly = Lesson(id="12121", title="Неделя 1", url="https://example.com/12121", order=1)
    s_weekly = Section(id="1212", title="Еженедельные практики мая", order=2, lessons=[l_weekly])

    s_eb = Section(
        id="121",
        title="Практики Энергодыхания",
        order=1,
        subsections=[s_daily, s_weekly],
    )
    l_music = Lesson(id="1221", title="Трек", url="https://example.com/1221", order=1)
    s_music = Section(id="122", title="Музыка", order=2, lessons=[l_music])
    l_bonus = Lesson(id="1231", title="Эфир", url="https://example.com/1231", order=1)
    s_bonus = Section(id="123", title="Эфир и бонусная практика", order=3, lessons=[l_bonus])

    s_practices = Section(
        id="12",
        title="Практики месяца",
        order=2,
        subsections=[s_eb, s_music, s_bonus],
    )
    s_may = Section(
        id="10",
        title="МАЙ 2026: МУЛАДХАРА",
        order=2,
        subsections=[s_sub1, s_practices],
    )
    course = Course(
        id="1",
        title="Библиотека клуба",
        url="https://example.com/1",
        sections=[s_entry, s_may],
    )

    plan = plan_course_dirs(course, Path("/out"))
    base = Path("/out") / "Библиотека клуба"

    assert plan["lesson_paths"]["501"] == base / "01_Библиотека клуба" / "01_Хроники ясного света"
    assert (
        plan["lesson_paths"]["1101"]
        == base
        / "02_МАЙ 2026_ МУЛАДХАРА"
        / "01_Муладхара_ опора, безопасность и созидание"
        / "01_Что такое Муладхара"
    )
    assert (
        plan["lesson_paths"]["12111"]
        == base
        / "02_МАЙ 2026_ МУЛАДХАРА"
        / "02_Практики месяца"
        / "01_Практики Энергодыхания"
        / "01_Ежедневные практики мая"
        / "01_Ежедневная практика. Возвращение жизненной силы"
    )
    assert (
        plan["section_paths"]["122"]
        == base / "02_МАЙ 2026_ МУЛАДХАРА" / "02_Практики месяца" / "02_Музыка"
    )


def test_plan_enforces_windows_max_path_budget_and_preserves_short_segments():
    long_lesson = Lesson(
        id="l1",
        title="Очень длинное название ежедневной практики дыхания и глубокого восстановления сил организма",
        url="https://example.com/l1",
        order=1,
    )
    short_lesson = Lesson(
        id="l2",
        title="Второй урок с таким же очень длинным названием ежедневной практики дыхания и восстановления",
        url="https://example.com/l2",
        order=1,
    )
    s_deep = Section(
        id="s4",
        title="Ежедневные практики месяца с очень длинным описанием и дополнительными словами",
        order=1,
        lessons=[long_lesson, short_lesson],
    )
    s3 = Section(
        id="s3",
        title="Практики Энергодыхания расширенный модуль",
        order=1,
        subsections=[s_deep],
    )
    s2 = Section(id="s2", title="Практики месяца", order=2, subsections=[s3])
    s1 = Section(id="s1", title="МАЙ 2026", order=1, subsections=[s2])
    course = Course(id="c1", title="Библиотека", url="https://example.com", sections=[s1])

    root = Path("/C/Users/Administrator/Downloads")
    plan = plan_course_dirs(course, root, max_path_length=259)

    p1 = plan["lesson_paths"]["l1"]
    p2 = plan["lesson_paths"]["l2"]
    assert len(str(p1)) <= 259 - 64
    assert len(str(p2)) <= 259 - 64
    assert p1 != p2
    # Short segments like course, s1 ("01_МАЙ 2026"), and s2 ("02_Практики месяца") remain intact
    assert plan["course_dir"].name == "Библиотека"
    assert plan["section_paths"]["s1"].name == "01_МАЙ 2026"
    assert plan["section_paths"]["s2"].name == "02_Практики месяца"
    # Numeric prefixes preserved on trimmed segments
    assert p1.name.startswith("01_")
    assert p2.name.startswith("01_")
