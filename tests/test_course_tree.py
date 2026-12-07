"""Unit tests for course tree data builder."""

import customtkinter as ctk

from getdump.crawler.models import Course, Lesson, Section
from getdump.gui.course_tree import CourseTreePanel, TreeNode, build_tree_data, format_section_label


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


def test_format_section_label_shows_lesson_count():
    node = TreeNode(
        id="s12",
        title="Практики июля_Манипура",
        node_type="section",
        order=12,
        children=[
            TreeNode(id=f"l{i}", title=f"Урок {i}", node_type="lesson", order=i)
            for i in range(1, 9)
        ],
    )
    assert format_section_label(node) == "12. Практики июля_Манипура (8)"


def test_course_tree_panel_section_label_and_cascade_checkbox(monkeypatch):
    class FakeVar:
        def __init__(self, value: bool = True) -> None:
            self._value = value

        def get(self) -> bool:
            return self._value

        def set(self, value: bool) -> None:
            self._value = bool(value)

    created_checkboxes: list[dict] = []

    class FakeCheckBox:
        def __init__(self, master, **kwargs) -> None:
            self.kwargs = kwargs
            created_checkboxes.append(kwargs)

        def grid(self, *args, **kwargs) -> None:
            pass

        def destroy(self) -> None:
            pass

    class FakeLabel:
        def __init__(self, master, **kwargs) -> None:
            pass

        def grid(self, *args, **kwargs) -> None:
            pass

        def grid_forget(self) -> None:
            pass

    def fake_frame_init(self, master, **kwargs) -> None:
        pass

    monkeypatch.setattr(ctk.CTkScrollableFrame, "__init__", fake_frame_init)
    monkeypatch.setattr(ctk, "BooleanVar", FakeVar)
    monkeypatch.setattr(ctk, "CTkCheckBox", FakeCheckBox)
    monkeypatch.setattr(ctk, "CTkLabel", FakeLabel)
    monkeypatch.setattr(ctk, "CTkFont", lambda **kw: kw)
    monkeypatch.setattr(CourseTreePanel, "grid_columnconfigure", lambda self, *a, **kw: None)

    selection_events: list[int] = []
    panel = CourseTreePanel(None, on_selection_change=lambda: selection_events.append(1))

    sec = Section(
        id="s1",
        title="Практики июля_Манипура",
        order=12,
        lessons=[
            Lesson(id="101", title="Урок 1", url="https://example.com/101", order=1),
            Lesson(id="102", title="Урок 2", url="https://example.com/102", order=2),
        ],
    )
    course = Course(id="c1", title="Курс", url="https://example.com", sections=[sec])
    panel.populate(build_tree_data(course))

    assert created_checkboxes[0]["text"] == "12. Практики июля_Манипура (2)"
    assert panel.get_selected_lesson_ids() == ["101", "102"]

    # Toggle section checkbox off -> cascades to all lessons
    panel._section_vars["s1"].set(False)
    created_checkboxes[0]["command"]()
    assert panel.get_selected_lesson_ids() == []

    # Toggle section checkbox back on -> cascades to all lessons
    panel._section_vars["s1"].set(True)
    created_checkboxes[0]["command"]()
    assert panel.get_selected_lesson_ids() == ["101", "102"]
    assert len(selection_events) >= 3


def test_build_tree_data_nested_sections_and_cascade(monkeypatch):
    l1 = Lesson(id="101", title="Прямой урок", url="http://example.com/101", order=1)
    l2 = Lesson(id="201", title="Глубокий урок 1", url="http://example.com/201", order=1)
    l3 = Lesson(id="202", title="Глубокий урок 2", url="http://example.com/202", order=2)
    leaf_sub = Section(id="sub_leaf", title="Группа", order=1, lessons=[l2, l3])
    mid_sub = Section(id="sub_mid", title="Подраздел", order=2, subsections=[leaf_sub])
    root_sec = Section(
        id="root_sec",
        title="Месяц",
        order=1,
        lessons=[l1],
        subsections=[mid_sub],
    )
    course = Course(id="c1", title="Библиотека", url="http://example.com", sections=[root_sec])

    tree = build_tree_data(course)
    assert len(tree) == 1
    assert format_section_label(tree[0]) == "01. Месяц (3)"
    assert [c.title for c in tree[0].children] == ["Прямой урок", "Подраздел"]
    assert format_section_label(tree[0].children[1]) == "02. Подраздел (2)"
    assert format_section_label(tree[0].children[1].children[0]) == "01. Группа (2)"

    class FakeVar:
        def __init__(self, value: bool = True) -> None:
            self._value = value

        def get(self) -> bool:
            return self._value

        def set(self, value: bool) -> None:
            self._value = bool(value)

    created_checkboxes: list[dict] = []

    class FakeCheckBox:
        def __init__(self, master, **kwargs) -> None:
            self.kwargs = kwargs
            created_checkboxes.append(kwargs)

        def grid(self, *args, **kwargs) -> None:
            pass

        def destroy(self) -> None:
            pass

    class FakeLabel:
        def __init__(self, master, **kwargs) -> None:
            pass

        def grid(self, *args, **kwargs) -> None:
            pass

        def grid_forget(self) -> None:
            pass

    monkeypatch.setattr(ctk.CTkScrollableFrame, "__init__", lambda self, m, **kw: None)
    monkeypatch.setattr(ctk, "BooleanVar", FakeVar)
    monkeypatch.setattr(ctk, "CTkCheckBox", FakeCheckBox)
    monkeypatch.setattr(ctk, "CTkLabel", FakeLabel)
    monkeypatch.setattr(ctk, "CTkFont", lambda **kw: kw)
    monkeypatch.setattr(CourseTreePanel, "grid_columnconfigure", lambda self, *a, **kw: None)

    panel = CourseTreePanel(None)
    panel.populate(tree)
    assert panel.get_selected_lesson_ids() == ["101", "201", "202"]
    assert [les.id for les in panel.get_selected_lessons()] == ["101", "201", "202"]

    # Uncheck mid_sub -> unchecks leaf_sub, 201, 202 and syncs root_sec to False
    panel._section_vars["sub_mid"].set(False)
    panel._on_section_toggled("sub_mid")
    assert panel.get_selected_lesson_ids() == ["101"]
    assert panel._section_vars["sub_leaf"].get() is False
    assert panel._section_vars["root_sec"].get() is False

    # Re-check sub_leaf -> syncs sub_mid and root_sec back to True
    panel._section_vars["sub_leaf"].set(True)
    panel._on_section_toggled("sub_leaf")
    assert panel.get_selected_lesson_ids() == ["101", "201", "202"]
    assert panel._section_vars["sub_mid"].get() is True
    assert panel._section_vars["root_sec"].get() is True
