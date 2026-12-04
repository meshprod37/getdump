"""Unit tests for course structure parser using synthetic HTML fixtures."""

import httpx

from getdump.config import LOGIN_PATH_MARKER
from getdump.crawler.course_parser import (
    extract_lesson_id,
    is_lesson_url,
    normalize_lesson_url_for_ytdlp,
    scan_course,
)
from getdump.crawler.lesson_fetcher import fetch_lesson_page
from getdump.crawler.models import Lesson

HTML_FLAT_MIXED_URLS = """<!DOCTYPE html>
<html>
<head><title>Основы веб-разработки | Платформа</title></head>
<body>
  <h1>Основы веб-разработки</h1>
  <div class="lessons-container">
    <a href="/teach/control/lesson/view?id=101">1. Введение в HTML</a>
    <a href="/pl/teach/control/lesson/view/id/102">2. Основы CSS</a>
    <a href="/teach/control/lesson/view/id/103">3. Первый JavaScript</a>
    <a href="/pl/teach/control/lesson/view?id=104">4. Итоговая практика</a>
  </div>
</body>
</html>
"""

HTML_WITH_SECTIONS = """<!DOCTYPE html>
<html>
<head><title>Архитектура ПО</title></head>
<body>
  <h1>Курс Архитектура ПО</h1>
  <div class="course-tree">
    <div class="section-block" id="sec-1">
      <h2 class="section-title">Раздел 1: Введение и паттерны</h2>
      <ul>
        <li><a href="/teach/control/lesson/view?id=201">Урок 1.1: SOLID</a></li>
        <li><a href="/teach/control/lesson/view?id=202">Урок 1.2: Фабрика и Фасад</a></li>
      </ul>
    </div>
    <div class="section-block" id="sec-2">
      <h2 class="section-title">Раздел 2: Микросервисы</h2>
      <ul>
        <li><a href="/teach/control/lesson/view/id/203">Урок 2.1: Декомпозиция</a></li>
        <li><a href="/teach/control/lesson/view/id/204">Урок 2.2: Очереди сообщений</a></li>
      </ul>
    </div>
  </div>
</body>
</html>
"""

HTML_WITH_DUPLICATES_AND_JUNK = """<!DOCTYPE html>
<html>
<head><title>Тестовый курс с дубликатами</title></head>
<body>
  <h1>Тестовый курс с дубликатами</h1>
  <nav class="navigation">
    <!-- Junk links -->
    <a href="#">Наверх</a>
    <a href="javascript:void(0)">Поделиться</a>
    <a href="">Пустая ссылка</a>
    <a href="/other/page">Другая ссылка</a>

    <!-- Valid and duplicate lessons -->
    <a href="/teach/control/lesson/view?id=301">Урок 1: Первый</a>
    <a href="/teach/control/lesson/view/id/302">Урок 2: Второй</a>
    <a href="/teach/control/lesson/view?id=301">Дубликат Урока 1</a>
    <a href="/teach/control/lesson/view/id/302">Дубликат Урока 2</a>
    <a href="/teach/control/lesson/view?id=303">Урок 3: Третий</a>
  </nav>
</body>
</html>
"""


def test_url_helpers():
    assert extract_lesson_id("/teach/control/lesson/view?id=123") == "123"
    assert extract_lesson_id("/pl/teach/control/lesson/view?id=456") == "456"
    assert extract_lesson_id("/teach/control/lesson/view/id/789") == "789"
    assert extract_lesson_id("/pl/teach/control/lesson/view/id/999") == "999"
    assert extract_lesson_id("https://school.ru/teach/control/lesson/view?foo=bar&id=555") == "555"
    assert extract_lesson_id("/cms/system/login") is None
    assert extract_lesson_id("#") is None

    assert is_lesson_url("/teach/control/lesson/view?id=1") is True
    assert is_lesson_url("/cms/system/login") is False


def test_scan_flat_structure_both_url_formats():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_FLAT_MIXED_URLS)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/10",
        probe_count=0,
    )

    assert course.title == "Основы веб-разработки"
    assert len(course.sections) == 1
    sec = course.sections[0]
    assert sec.title == "Основы веб-разработки"
    assert len(sec.lessons) == 4

    # Both query and path forms parsed in DOM order
    assert sec.lessons[0].id == "101"
    assert sec.lessons[0].title == "1. Введение в HTML"
    assert sec.lessons[0].order == 1
    assert "id=101" in sec.lessons[0].url

    assert sec.lessons[1].id == "102"
    assert sec.lessons[1].title == "2. Основы CSS"
    assert sec.lessons[1].order == 2
    assert "/view/id/102" in sec.lessons[1].url

    assert sec.lessons[2].id == "103"
    assert sec.lessons[2].order == 3

    assert sec.lessons[3].id == "104"
    assert sec.lessons[3].order == 4


def test_scan_sections_structure():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_WITH_SECTIONS)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/20",
        probe_count=0,
    )

    assert course.title == "Курс Архитектура ПО"
    assert len(course.sections) == 2

    sec1 = course.sections[0]
    assert "Раздел 1: Введение и паттерны" in sec1.title
    assert sec1.order == 1
    assert len(sec1.lessons) == 2
    assert sec1.lessons[0].id == "201"
    assert sec1.lessons[0].title == "Урок 1.1: SOLID"
    assert sec1.lessons[0].order == 1
    assert sec1.lessons[1].id == "202"
    assert sec1.lessons[1].order == 2

    sec2 = course.sections[1]
    assert "Раздел 2: Микросервисы" in sec2.title
    assert sec2.order == 2
    assert len(sec2.lessons) == 2
    assert sec2.lessons[0].id == "203"
    assert sec2.lessons[1].id == "204"


def test_scan_duplicate_ids_and_junk_links():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_WITH_DUPLICATES_AND_JUNK)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/lesson/view?id=301",
        probe_count=0,
    )

    assert len(course.sections) == 1
    sec = course.sections[0]
    # Duplicates 301 and 302 should be collapsed; junk links ignored
    assert len(sec.lessons) == 3
    assert [les.id for les in sec.lessons] == ["301", "302", "303"]
    assert sec.lessons[0].title == "Урок 1: Первый"
    assert sec.lessons[1].title == "Урок 2: Второй"
    assert sec.lessons[2].title == "Урок 3: Третий"


def test_scan_redirect_to_login_marker():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/teach/control/training/view/id/99":
            return httpx.Response(
                302,
                headers={"Location": f"https://school.getcourse.ru{LOGIN_PATH_MARKER}"},
            )
        if LOGIN_PATH_MARKER in request.url.path:
            return httpx.Response(200, text="Login Page")
        return httpx.Response(200, text="OK")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/99",
        probe_count=0,
    )

    assert course.title == "Не авторизован"
    assert course.sections == []


def test_fetch_lesson_page_success():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>Контент урока</body></html>")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    lesson = Lesson(
        id="101",
        title="Урок 1",
        url="https://school.getcourse.ru/teach/control/lesson/view?id=101",
        order=1,
    )
    content = fetch_lesson_page(client, lesson)
    assert content is not None
    assert "Контент урока" in content


def test_fetch_lesson_page_redirect_to_login():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": f"https://school.getcourse.ru{LOGIN_PATH_MARKER}"},
        )

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    lesson = Lesson(
        id="101",
        title="Урок 1",
        url="https://school.getcourse.ru/teach/control/lesson/view?id=101",
        order=1,
    )
    content = fetch_lesson_page(client, lesson)
    assert content is None


def test_normalize_lesson_url_for_ytdlp():
    # Path form with and without domain / /pl prefix
    assert (
        normalize_lesson_url_for_ytdlp(
            "https://school.getcourse.ru/teach/control/lesson/view/id/103",
            "school.getcourse.ru",
        )
        == "https://school.getcourse.ru/teach/control/lesson/view?id=103"
    )
    assert (
        normalize_lesson_url_for_ytdlp(
            "/pl/teach/control/lesson/view/id/104",
            "https://School.GetCourse.ru/",
        )
        == "https://school.getcourse.ru/teach/control/lesson/view?id=104"
    )

    # Query form with and without domain, scheme normalized to https
    assert (
        normalize_lesson_url_for_ytdlp(
            "http://SCHOOL.getcourse.ru/teach/control/lesson/view?id=101",
            "school.getcourse.ru",
        )
        == "https://school.getcourse.ru/teach/control/lesson/view?id=101"
    )
    assert (
        normalize_lesson_url_for_ytdlp(
            "/teach/control/lesson/view?id=102&mode=view",
            "school.getcourse.ru",
        )
        == "https://school.getcourse.ru/teach/control/lesson/view?id=102&mode=view"
    )
