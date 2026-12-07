"""Unit tests for course structure parser using synthetic HTML fixtures."""

import logging

import httpx

from getdump.config import LOGIN_PATH_MARKER
from getdump.crawler.course_parser import (
    extract_container_id,
    extract_lesson_id,
    is_container_url,
    is_lesson_url,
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


def test_container_url_helpers():
    assert extract_container_id("/teach/control/stream/view/id/936054184") == "936054184"
    assert extract_container_id("/teach/control/stream/view?id=936054184") == "936054184"
    assert extract_container_id("/pl/teach/control/course/view/id/10") == "10"
    assert extract_container_id("/pl/teach/control/course/view?id=10") == "10"
    assert extract_container_id("/teach/control/training/view/id/20") == "20"
    assert extract_container_id("/teach/control/training/view?foo=bar&id=20") == "20"

    assert is_container_url("/teach/control/stream/view/id/936054184") is True
    assert is_container_url("/teach/control/course/view?id=10") is True
    assert is_container_url("/teach/control/training/view/id/20") is True
    assert is_container_url("/teach/control/lesson/view?id=123") is False
    assert is_container_url("/cms/system/login") is False
    assert is_container_url("#") is False


def test_scan_library_stream_with_modules_direct_lesson_and_back_links(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    entry_html = """<!DOCTYPE html>
    <html>
    <head><title>Библиотека клуба | Энергодыхание</title></head>
    <body>
      <header class="top-header">
        <a href="/teach/control/course/view?id=998">Все курсы</a>
      </header>
      <nav aria-label="breadcrumb" class="breadcrumbs">
        <a href="/teach/control/stream/view/id/997">Главная</a>
      </nav>
      <a class="back-link" href="/teach/control/stream/view/id/996">← К материалам курса</a>
      <h1>Библиотека клуба</h1>

      <div class="modules-grid">
        <div class="module-card">
          <h3>МУЛАДХАРА</h3>
          <span class="counter">15 уроков</span>
          <a href="/teach/control/training/view/id/101">Открыть модуль</a>
        </div>
        <a class="module-card" href="/pl/teach/control/course/view?id=102">
          <h3>СВАДХИСТАНА</h3>
          <span class="badge">просмотрено</span>
        </a>
      </div>

      <div class="book-block">
        <h2>Книга Романа Карловского</h2>
        <a class="lesson-card" href="/teach/control/lesson/view/id/501">
          <span class="eyebrow">Книга Романа Карловского</span>
          <h3>Хроники ясного света</h3>
          <span class="badge">просмотрено</span>
          <span class="subtitle">Электронная книга · PDF и EPUB</span>
        </a>
      </div>

      <footer>
        <a href="/teach/control/training/view/id/995">Поддержка</a>
      </footer>
    </body>
    </html>
    """

    module_101_html = """<!DOCTYPE html>
    <html>
    <body>
      <nav class="breadcrumbs"><a href="/teach/control/stream/view/id/993">Библиотека</a></nav>
      <a href="/teach/control/stream/view/id/994">← К материалам курса</a>
      <h1>МУЛАДХАРА</h1>
      <ul>
        <li><a href="/teach/control/lesson/view?id=1001">1. Введение в практику</a></li>
        <li><a href="/teach/control/lesson/view/id/1002">2. Заземление</a></li>
      </ul>
    </body>
    </html>
    """

    module_102_html = """<!DOCTYPE html>
    <html>
    <body>
      <a href="/teach/control/stream/view/id/936054184">Назад к курсу</a>
      <h1>СВАДХИСТАНА</h1>
      <div class="lessons">
        <a href="/pl/teach/control/lesson/view?id=2001">1. Поток энергии</a>
        <a href="/pl/teach/control/lesson/view/id/2002">2. Дыхательный цикл</a>
      </div>
    </body>
    </html>
    """

    visited_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        visited_urls.append(url_str)
        if "936054184" in url_str:
            return httpx.Response(200, text=entry_html)
        if "101" in url_str:
            return httpx.Response(200, text=module_101_html)
        if "102" in url_str:
            return httpx.Response(200, text=module_102_html)
        return httpx.Response(404, text="Should not be visited")

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    log_messages: list[str] = []
    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/stream/view/id/936054184",
        probe_count=0,
        log_cb=log_messages.append,
    )

    # Breadcrumbs, nav, header, footer, and back-link containers must NOT be visited
    assert len(visited_urls) == 3
    for forbidden in ("993", "994", "995", "996", "997", "998"):
        assert all(forbidden not in u for u in visited_urls)

    assert course.title == "Библиотека клуба"
    assert [sec.title for sec in course.sections] == [
        "Библиотека клуба",
        "МУЛАДХАРА",
        "СВАДХИСТАНА",
    ]
    assert [sec.order for sec in course.sections] == [1, 2, 3]

    # Entry direct lesson first
    assert len(course.sections[0].lessons) == 1
    assert course.sections[0].lessons[0].id == "501"
    assert course.sections[0].lessons[0].title == "Хроники ясного света"

    # Module 101 lessons in DOM order (both query & path URLs)
    assert [les.id for les in course.sections[1].lessons] == ["1001", "1002"]
    assert [les.title for les in course.sections[1].lessons] == [
        "1. Введение в практику",
        "2. Заземление",
    ]

    # Module 102 lessons in DOM order (both /pl query & /pl path URLs)
    assert [les.id for les in course.sections[2].lessons] == ["2001", "2002"]
    assert [les.title for les in course.sections[2].lessons] == [
        "1. Поток энергии",
        "2. Дыхательный цикл",
    ]

    # Log shows page k/N progress
    assert any("Сканирование страницы 1/" in msg for msg in log_messages)
    assert any("Сканирование страницы 2/3: МУЛАДХАРА" in msg for msg in log_messages)
    assert any("Сканирование страницы 3/3: СВАДХИСТАНА" in msg for msg in log_messages)


def test_card_title_cleans_eyebrow_badge_subtitle_and_duplicates(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    html = """<!DOCTYPE html>
    <html>
    <body>
      <h1>Тестовая библиотека</h1>
      <div class="cards">
        <a class="lesson-card" href="/teach/control/lesson/view/id/1">
          <span class="eyebrow">Книга Романа Карловского</span>
          <h3><span>Хроники ясного света</span><span class="badge">просмотрено</span></h3>
          <span class="subtitle">Электронная книга · PDF и EPUB</span>
        </a>
        <a class="lesson-card" href="/teach/control/lesson/view/id/2">
          <span>Первая   практика</span>
          <span>просмотрено</span>
          <span>первая практика</span>
          <span>урок пройден</span>
          <span>15 уроков</span>
          <span>3/10</span>
        </a>
        <div class="lesson-card">
          <span class="eyebrow">Бонус</span>
          <h4>Дыхание   огня</h4>
          <span class="badge">пройдено</span>
          <p class="subtitle">Аудио · MP3</p>
          <a href="/teach/control/lesson/view/id/3">Открыть</a>
        </div>
      </div>
    </body>
    </html>
    """

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text=html)),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/stream/view/id/10",
        probe_count=0,
    )

    assert len(course.sections) == 1
    titles = [les.title for les in course.sections[0].lessons]
    assert titles == [
        "Хроники ясного света",
        "Первая практика",
        "Дыхание огня",
    ]


def test_scan_deduplicates_shared_module_across_pages(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Поток</h1>
            <a href="/teach/control/training/view/id/10">Модуль А</a>
            <a href="/teach/control/training/view/id/20">Модуль Б</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Модуль А</h1>
            <a href="/teach/control/lesson/view?id=101">Урок А1</a>
            <a href="/teach/control/training/view/id/30">Общий модуль</a>
        </body></html>""",
        "/teach/control/training/view/id/20": """<html><body>
            <h1>Модуль Б</h1>
            <a href="/teach/control/lesson/view?id=201">Урок Б1</a>
            <a href="/pl/teach/control/training/view?id=30">Общий модуль (дубль)</a>
        </body></html>""",
        "/teach/control/training/view/id/30": """<html><body>
            <h1>Общий модуль</h1>
            <a href="/teach/control/lesson/view?id=301">Урок В1</a>
        </body></html>""",
    }
    fetch_counts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        fetch_counts[path] = fetch_counts.get(path, 0) + 1
        return httpx.Response(200, text=pages.get(path, "<html></html>"))

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/stream/view/id/1",
        probe_count=0,
    )

    assert fetch_counts.get("/teach/control/training/view/id/30") == 1
    assert [sec.title for sec in course.sections] == ["Модуль А", "Модуль Б"]
    assert [les.id for les in course.sections[0].lessons] == ["101"]
    assert [sub.title for sub in course.sections[0].subsections] == ["Общий модуль"]
    assert [les.id for les in course.sections[0].subsections[0].lessons] == ["301"]
    assert [les.id for les in course.sections[1].lessons] == ["201"]
    assert course.sections[1].subsections == []


def test_scan_avoids_cycle_when_module_links_back_to_entry(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Главная библиотека</h1>
            <a href="/teach/control/training/view/id/10">Модуль 1</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Модуль 1</h1>
            <a href="/teach/control/stream/view/id/1">Библиотека (обратно)</a>
            <a href="/pl/teach/control/training/view?id=10">Текущий модуль</a>
            <a href="/teach/control/lesson/view?id=101">Урок 1</a>
        </body></html>""",
    }
    fetch_counts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        fetch_counts[path] = fetch_counts.get(path, 0) + 1
        return httpx.Response(200, text=pages.get(path, "<html></html>"))

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/stream/view/id/1",
        probe_count=0,
    )

    assert fetch_counts == {
        "/teach/control/stream/view/id/1": 1,
        "/teach/control/training/view/id/10": 1,
    }
    assert len(course.sections) == 1
    assert course.sections[0].title == "Модуль 1"
    assert [les.id for les in course.sections[0].lessons] == ["101"]


def test_scan_stops_with_warning_when_max_container_pages_exceeded(monkeypatch, caplog):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)
    monkeypatch.setattr("getdump.crawler.course_parser.MAX_CONTAINER_PAGES", 2)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Поток</h1>
            <a href="/teach/control/training/view/id/10">Модуль 1</a>
            <a href="/teach/control/training/view/id/20">Модуль 2</a>
            <a href="/teach/control/training/view/id/30">Модуль 3</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Модуль 1</h1>
            <a href="/teach/control/lesson/view?id=101">Урок 1</a>
        </body></html>""",
        "/teach/control/training/view/id/20": """<html><body>
            <h1>Модуль 2</h1>
            <a href="/teach/control/lesson/view?id=201">Урок 2</a>
        </body></html>""",
        "/teach/control/training/view/id/30": """<html><body>
            <h1>Модуль 3</h1>
            <a href="/teach/control/lesson/view?id=301">Урок 3</a>
        </body></html>""",
    }
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return httpx.Response(200, text=pages[request.url.path])

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    with caplog.at_level(logging.WARNING, logger="getdump.crawler.course_parser"):
        course = scan_course(
            client,
            "https://school.getcourse.ru/teach/control/stream/view/id/1",
            probe_count=0,
        )

    assert len(requested) == 2
    assert requested == [
        "/teach/control/stream/view/id/1",
        "/teach/control/training/view/id/10",
    ]
    assert [sec.title for sec in course.sections] == ["Модуль 1"]
    assert any("лимит" in rec.message.lower() for rec in caplog.records)


def test_scan_warns_with_hrefs_when_cards_have_no_container_links(monkeypatch, caplog):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    html = """<!DOCTYPE html>
    <html><body>
      <h1>Нестандартная библиотека</h1>
      <div class="module-card">
        <h3>Модуль X</h3>
        <a href="/custom/module/slug-42">Открыть модуль</a>
      </div>
    </body></html>
    """

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text=html)),
        follow_redirects=True,
    )

    with caplog.at_level(logging.WARNING, logger="getdump.crawler.course_parser"):
        scan_course(
            client,
            "https://school.getcourse.ru/teach/control/stream/view/id/77",
            probe_count=0,
        )

    assert any(
        "/custom/module/slug-42" in rec.message and rec.levelno == logging.WARNING
        for rec in caplog.records
    )


def test_scan_respects_max_scan_depth(monkeypatch, caplog):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)
    monkeypatch.setattr("getdump.crawler.course_parser.MAX_SCAN_DEPTH", 1)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Уровень 0</h1>
            <a href="/teach/control/training/view/id/10">Уровень 1</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Уровень 1</h1>
            <a href="/teach/control/lesson/view?id=101">Урок уровня 1</a>
            <a href="/teach/control/training/view/id/20">Уровень 2</a>
        </body></html>""",
        "/teach/control/training/view/id/20": """<html><body>
            <h1>Уровень 2</h1>
            <a href="/teach/control/lesson/view?id=201">Урок уровня 2</a>
        </body></html>""",
    }
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return httpx.Response(200, text=pages[request.url.path])

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    with caplog.at_level(logging.WARNING, logger="getdump.crawler.course_parser"):
        course = scan_course(
            client,
            "https://school.getcourse.ru/teach/control/stream/view/id/1",
            probe_count=0,
        )

    assert "/teach/control/training/view/id/20" not in requested
    assert [sec.title for sec in course.sections] == ["Уровень 1"]
    assert any("глубин" in rec.message.lower() for rec in caplog.records)


def test_card_title_strips_start_datetime_metadata(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    html = """<!DOCTYPE html>
    <html><body>
      <h1>Дыхание</h1>
      <div class="lesson-list">
        <a href="/teach/control/lesson/view?id=501">
          <span class="date">Дата и время начала: Вт 07 Июл 10:00</span>
          <span class="title">Зажигание внутреннего огня</span>
        </a>
        <a href="/teach/control/lesson/view?id=502">
          <span class="label">Дата и время начала:</span>
          <span class="dt">Ср 08 Июл 19:30</span>
          <span class="title">Вечерняя практика</span>
        </a>
      </div>
    </body></html>
    """

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text=html)),
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/training/view/id/99",
        probe_count=0,
    )

    lessons = [les for sec in course.sections for les in sec.lessons]
    assert [les.title for les in lessons] == [
        "Зажигание внутреннего огня",
        "Вечерняя практика",
    ]


def test_scan_preserves_nested_containers_hierarchy_like_real_library(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<!DOCTYPE html><html><body>
            <h1>Библиотека</h1>
            <a href="/teach/control/training/view/id/10">ИЮЛЬ 2026: МАНИПУРА</a>
            <a href="/teach/control/training/view/id/20">АВГУСТ 2026: АНАХАТА</a>
            <a href="/teach/control/lesson/view?id=901">Книга: Хроники</a>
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

    logs: list[str] = []
    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/stream/view/id/1",
        probe_count=0,
        log_cb=logs.append,
    )

    assert [sec.title for sec in course.sections] == [
        "Библиотека",
        "ИЮЛЬ 2026: МАНИПУРА",
        "АВГУСТ 2026: АНАХАТА",
    ]
    assert [les.title for les in course.sections[0].lessons] == ["Книга: Хроники"]

    july = course.sections[1]
    assert [les.title for les in july.lessons] == ["Расписание июля"]
    assert [les.order for les in july.lessons] == [1]
    assert [sub.title for sub in july.subsections] == ["Практики июля"]
    assert [sub.order for sub in july.subsections] == [2]
    assert [les.title for les in july.subsections[0].lessons] == ["Практика 01", "Практика 02"]
    assert [les.order for les in july.subsections[0].lessons] == [1, 2]

    august = course.sections[2]
    assert [les.title for les in august.lessons] == ["Урок 1", "Урок 2"]
    assert [les.order for les in august.lessons] == [1, 2]
    assert "Сканирование страницы 1/" in "\n".join(logs)


def test_scan_preserves_depth3_hierarchy_skips_empty_and_handles_cycles(monkeypatch, caplog):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Корень</h1>
            <a href="/teach/control/training/view/id/10">Модуль 1</a>
            <a href="/teach/control/training/view/id/99">Пустой модуль</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Модуль 1</h1>
            <a href="/teach/control/lesson/view?id=101">Прямой урок 1</a>
            <a href="/teach/control/stream/view/id/20">Контейнер 2</a>
            <a href="/teach/control/stream/view/id/1">Обратно в корень</a>
        </body></html>""",
        "/teach/control/stream/view/id/20": """<html><body>
            <h1>Контейнер 2</h1>
            <a href="/teach/control/lesson/view?id=201">Урок 2.1</a>
            <a href="/teach/control/course/view/id/30">Контейнер 3</a>
            <a href="/teach/control/training/view/id/10">Цикл в Модуль 1</a>
        </body></html>""",
        "/teach/control/course/view/id/30": """<html><body>
            <h1>Контейнер 3</h1>
            <a href="/teach/control/lesson/view?id=301">Урок 3.1</a>
            <a href="/pl/teach/control/stream/view?id=20">Повтор Контейнера 2</a>
        </body></html>""",
        "/teach/control/training/view/id/99": """<html><body>
            <h1>Пустой модуль</h1>
            <p>Пока нет уроков</p>
        </body></html>""",
    }
    fetch_counts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        fetch_counts[request.url.path] = fetch_counts.get(request.url.path, 0) + 1
        return httpx.Response(200, text=pages[request.url.path])

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    with caplog.at_level(logging.WARNING, logger="getdump.crawler.course_parser"):
        course = scan_course(
            client,
            "https://school.energybreathing.ru/teach/control/stream/view/id/1",
            probe_count=0,
        )

    assert all(count == 1 for count in fetch_counts.values())
    assert [sec.title for sec in course.sections] == ["Модуль 1"]
    mod1 = course.sections[0]
    assert [les.title for les in mod1.lessons] == ["Прямой урок 1"]
    assert [les.order for les in mod1.lessons] == [1]
    assert [sub.title for sub in mod1.subsections] == ["Контейнер 2"]
    assert mod1.subsections[0].order == 2

    c2 = mod1.subsections[0]
    assert [les.title for les in c2.lessons] == ["Урок 2.1"]
    assert [sub.title for sub in c2.subsections] == ["Контейнер 3"]
    assert c2.subsections[0].order == 2

    c3 = c2.subsections[0]
    assert [les.title for les in c3.lessons] == ["Урок 3.1"]
    assert any("Пустой модуль" in rec.message and rec.levelno == logging.WARNING for rec in caplog.records)


def test_scan_5_level_hierarchy_and_dfs_card_order(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Библиотека клуба</h1>
            <a href="/teach/control/training/view/id/10">МАЙ 2026: МУЛАДХАРА</a>
            <a href="/teach/control/lesson/view?id=501">Хроники ясного света</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>МАЙ 2026: МУЛАДХАРА</h1>
            <a href="/teach/control/training/view/id/11">Муладхара: опора, безопасность и созидание</a>
            <a href="/teach/control/stream/view/id/12">Практики месяца</a>
        </body></html>""",
        "/teach/control/training/view/id/11": """<html><body>
            <h1>Муладхара: опора, безопасность и созидание</h1>
            <a href="/teach/control/lesson/view?id=1101">Что такое Муладхара</a>
        </body></html>""",
        "/teach/control/stream/view/id/12": """<html><body>
            <h1>Практики месяца</h1>
            <a href="/teach/control/training/view/id/121">Практики Энергодыхания</a>
            <a href="/teach/control/training/view/id/122">Музыка</a>
            <a href="/teach/control/training/view/id/123">Эфир и бонусная практика</a>
        </body></html>""",
        "/teach/control/training/view/id/121": """<html><body>
            <h1>Практики Энергодыхания</h1>
            <a href="/teach/control/course/view/id/1211">Ежедневные практики мая</a>
            <a href="/teach/control/course/view/id/1212">Еженедельные практики мая</a>
        </body></html>""",
        "/teach/control/course/view/id/1211": """<html><body>
            <h1>Ежедневные практики мая</h1>
            <a href="/teach/control/lesson/view?id=12111">Ежедневная практика. Возвращение жизненной силы</a>
        </body></html>""",
        "/teach/control/course/view/id/1212": """<html><body>
            <h1>Еженедельные практики мая</h1>
            <a href="/teach/control/lesson/view?id=12121">Еженедельная практика 1</a>
        </body></html>""",
        "/teach/control/training/view/id/122": """<html><body>
            <h1>Музыка</h1>
            <a href="/teach/control/lesson/view?id=1221">Музыка для медитации</a>
        </body></html>""",
        "/teach/control/training/view/id/123": """<html><body>
            <h1>Эфир и бонусная практика</h1>
            <a href="/teach/control/lesson/view?id=1231">Запись эфира</a>
        </body></html>""",
    }

    visited_order: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visited_order.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, text=pages[request.url.path])

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/stream/view/id/1",
        probe_count=0,
    )

    # DFS visits entire branch of 11 before 12, and 121 -> 1211 -> 1212 before 122 -> 123
    assert visited_order == ["1", "10", "11", "12", "121", "1211", "1212", "122", "123"]
    assert [s.title for s in course.sections] == ["Библиотека клуба", "МАЙ 2026: МУЛАДХАРА"]
    may = course.sections[1]
    assert [s.title for s in may.subsections] == [
        "Муладхара: опора, безопасность и созидание",
        "Практики месяца",
    ]
    practices = may.subsections[1]
    assert [s.title for s in practices.subsections] == [
        "Практики Энергодыхания",
        "Музыка",
        "Эфир и бонусная практика",
    ]
    eb = practices.subsections[0]
    assert [s.title for s in eb.subsections] == [
        "Ежедневные практики мая",
        "Еженедельные практики мая",
    ]
    assert [les.id for les in course.iter_lessons()] == [
        "501",
        "1101",
        "12111",
        "12121",
        "1221",
        "1231",
    ]


def test_scan_dfs_preserves_interleaved_lesson_and_subsection_order_and_crosslinks(monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<html><body>
            <h1>Курс</h1>
            <a href="/teach/control/training/view/id/10">Модуль 1</a>
            <a href="/teach/control/training/view/id/20">Модуль 2</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<html><body>
            <h1>Модуль 1</h1>
            <a href="/teach/control/lesson/view?id=101">Урок A</a>
            <a href="/teach/control/stream/view/id/100">Пустой подраздел</a>
            <a href="/teach/control/stream/view/id/101">Подраздел B</a>
            <a href="/teach/control/lesson/view?id=102">Урок C</a>
            <a href="/teach/control/training/view/id/20">Ссылка на Модуль 2</a>
        </body></html>""",
        "/teach/control/stream/view/id/100": """<html><body>
            <h1>Пустой подраздел</h1>
        </body></html>""",
        "/teach/control/stream/view/id/101": """<html><body>
            <h1>Подраздел B</h1>
            <a href="/teach/control/lesson/view?id=1011">Урок B1</a>
        </body></html>""",
        "/teach/control/training/view/id/20": """<html><body>
            <h1>Модуль 2</h1>
            <a href="/teach/control/lesson/view?id=201">Урок 2.1</a>
        </body></html>""",
    }

    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=pages[req.url.path])),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/stream/view/id/1",
        probe_count=0,
    )

    # Cross-link from Модуль 1 to Модуль 2 must NOT steal Модуль 2 from root
    assert [s.title for s in course.sections] == ["Модуль 1", "Модуль 2"]
    mod1 = course.sections[0]
    # Empty subsection pruned, remaining children renumbered 1, 2, 3 in exact card order
    assert [(c.order, c.title) for c in mod1.iter_children()] == [
        (1, "Урок A"),
        (2, "Подраздел B"),
        (3, "Урок C"),
    ]
    assert [les.id for les in course.iter_lessons()] == ["101", "1011", "102", "201"]
