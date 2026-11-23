"""Unit tests for course tree data builder."""

from getdump.crawler.models import Course, Lesson, Section
from getdump.gui.course_tree import build_tree_data


def test_build_tree_data_order():
    lesson1 = Lesson(id="l1", title="Урок 1", url="http://example.com/1", order=1)
    lesson2 = Lesson(id="l2", title="Урок 2", url="http://example.com/2", order=2)
    section1 = Section(id="s1", title="Раздел 1", order=1, lessons=[lesson1, lesson2])

    lesson3 = Lesson(id="l3", title="Урок 3", url="http://example.com/3", order=1)
    section2 = Section(id="s2", title="Раздел 2", order=2, lessons=[lesson3])

    # Pass in reverse order to ensure sorting by order field
    course = Course(id="c1", title="Тестовый курс", url="http://example.com", sections=[section2, section1])

    tree = build_tree_data(course)

    assert len(tree) == 2
    assert tree[0].id == "s1"
    assert tree[0].order == 1
    assert tree[0].title == "Раздел 1"
    assert len(tree[0].children) == 2
    assert tree[0].children[0].id == "l1"
    assert tree[0].children[0].order == 1
    assert tree[0].children[1].id == "l2"
    assert tree[0].children[1].order == 2

    assert tree[1].id == "s2"
    assert tree[1].order == 2
    assert len(tree[1].children) == 1
    assert tree[1].children[0].id == "l3"


def test_build_tree_data_default_checked():
    lesson = Lesson(id="l1", title="Урок", url="http://example.com/1", order=1)
    section = Section(id="s1", title="Раздел", order=1, lessons=[lesson])
    course = Course(id="c1", title="Курс", url="http://example.com", sections=[section])

    tree = build_tree_data(course)

    assert len(tree) == 1
    assert tree[0].checked is True
    assert len(tree[0].children) == 1
    assert tree[0].children[0].checked is True


def test_build_tree_data_duplicate_lesson_titles_across_sections():
    # Identical lesson title "Введение" in both Module 1 and Module 2
    lesson_sec1 = Lesson(id="l10", title="Введение", url="http://example.com/10", order=1)
    sec1 = Section(id="s1", title="Модуль 1", order=1, lessons=[lesson_sec1])

    lesson_sec2 = Lesson(id="l20", title="Введение", url="http://example.com/20", order=1)
    sec2 = Section(id="s2", title="Модуль 2", order=2, lessons=[lesson_sec2])

    course = Course(id="c1", title="Курс", url="http://example.com", sections=[sec1, sec2])

    tree = build_tree_data(course)

    assert len(tree) == 2
    node1 = tree[0].children[0]
    node2 = tree[1].children[0]

    assert node1.title == "Введение"
    assert node1.id == "l10"
    assert node1.parent_id == "s1"

    assert node2.title == "Введение"
    assert node2.id == "l20"
    assert node2.parent_id == "s2"


def test_build_tree_data_empty_course():
    course = Course(id="c1", title="Пустой курс", url="http://example.com", sections=[])
    tree = build_tree_data(course)
    assert tree == []
