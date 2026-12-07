"""Unit tests for crawler data models."""

from getdump.crawler.models import ContentBlock, Course, Lesson, Section


def test_create_content_block():
    block = ContentBlock(
        kind="video",
        title="Вводное видео",
        source_url="https://example.com/video.mp4",
        html=None,
        local_path=None,
    )
    assert block.kind == "video"
    assert block.title == "Вводное видео"
    assert block.source_url == "https://example.com/video.mp4"
    assert block.html is None
    assert block.local_path is None


def test_content_block_defaults():
    block = ContentBlock(kind="text", title="Описание")
    assert block.source_url is None
    assert block.html is None
    assert block.local_path is None


def test_create_lesson_with_blocks():
    block1 = ContentBlock(kind="text", title="Теория", html="<p>Текст</p>")
    block2 = ContentBlock(kind="quiz", title="Тест", html="<form>...</form>")
    lesson = Lesson(
        id="101",
        title="Основы",
        url="https://example.com/lesson/101",
        order=1,
        blocks=[block1, block2],
    )
    assert lesson.id == "101"
    assert lesson.title == "Основы"
    assert lesson.order == 1
    assert len(lesson.blocks) == 2
    assert lesson.blocks[0].kind == "text"
    assert lesson.blocks[1].kind == "quiz"


def test_lesson_default_blocks():
    lesson = Lesson(id="1", title="Пустой урок", url="https://example.com/1", order=1)
    assert lesson.blocks == []


def test_create_section_with_lessons():
    l1 = Lesson(id="1", title="Урок 1", url="https://example.com/1", order=1)
    l2 = Lesson(id="2", title="Урок 2", url="https://example.com/2", order=2)
    section = Section(id="sec_1", title="Модуль 1", order=1, lessons=[l1, l2])

    assert section.id == "sec_1"
    assert section.title == "Модуль 1"
    assert section.order == 1
    assert len(section.lessons) == 2
    assert section.lessons[0].title == "Урок 1"


def test_section_default_lessons():
    section = Section(id="sec_empty", title="Пустой модуль", order=1)
    assert section.lessons == []


def test_create_course_tree():
    lesson = Lesson(id="l1", title="Введение", url="https://example.com/l1", order=1)
    section = Section(id="s1", title="Часть 1", order=1, lessons=[lesson])
    course = Course(
        id="c1",
        title="Полный курс",
        url="https://example.com/course/c1",
        sections=[section],
    )

    assert course.id == "c1"
    assert course.title == "Полный курс"
    assert len(course.sections) == 1
    assert len(course.sections[0].lessons) == 1
    assert course.sections[0].lessons[0].title == "Введение"


def test_section_and_lesson_ordering():
    lessons = [
        Lesson(id="3", title="Урок 3", url="https://example.com/3", order=3),
        Lesson(id="1", title="Урок 1", url="https://example.com/1", order=1),
        Lesson(id="2", title="Урок 2", url="https://example.com/2", order=2),
    ]
    sorted_lessons = sorted(lessons, key=lambda x: x.order)
    assert [item.order for item in sorted_lessons] == [1, 2, 3]
    assert [item.title for item in sorted_lessons] == ["Урок 1", "Урок 2", "Урок 3"]


def test_nested_sections_iteration_and_counts():
    l1 = Lesson(id="l1", title="Урок 1", url="https://example.com/1", order=1)
    l2 = Lesson(id="l2", title="Урок 2", url="https://example.com/2", order=1)
    l3 = Lesson(id="l3", title="Урок 3", url="https://example.com/3", order=3)

    sub_leaf = Section(id="sub2", title="Подраздел 2", order=1, lessons=[l2])
    sub_mid = Section(id="sub1", title="Подраздел 1", order=2, subsections=[sub_leaf])
    root_sec = Section(
        id="root_sec",
        title="Модуль",
        order=1,
        lessons=[l1, l3],
        subsections=[sub_mid],
    )
    course = Course(id="c1", title="Курс", url="https://example.com", sections=[root_sec])

    children = root_sec.iter_children()
    assert [c.id for c in children] == ["l1", "sub1", "l3"]
    assert [les.id for les in course.iter_lessons()] == ["l1", "l2", "l3"]
    assert root_sec.count_lessons() == 3
    assert root_sec.count_sections() == 3
    assert course.count_lessons() == 3
    assert course.count_sections() == 3
