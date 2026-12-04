"""Unit tests for HTML to Markdown content block extraction."""

from pathlib import Path

import httpx

from getdump.crawler.models import Course, Lesson, Section
from getdump.downloader.orchestrator import run_text_download
from getdump.extractors.text_extractor import extract_content_blocks

HTML_SIMPLE_TEXT = """<!DOCTYPE html>
<html>
<head><title>Урок 1</title></head>
<body>
  <div class="lesson-content">
    <h2>Введение в курс</h2>
    <p>Это вводный параграф с <strong>важной информацией</strong>.</p>
    <h3>Список тем:</h3>
    <ul>
      <li>Первая тема</li>
      <li>Вторая тема</li>
      <li>Третья тема</li>
    </ul>
  </div>
</body>
</html>
"""

HTML_WITH_IMAGES_AND_LINKS = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-body">
    <h2>Архитектурная схема</h2>
    <p>Обратите внимание на схему ниже:</p>
    <img src="https://cdn.example.com/diagram.png" alt="Схема архитектуры">
    <p>Подробнее в <a href="/teach/control/lesson/view?id=42">следующем уроке</a>.</p>
  </div>
</body>
</html>
"""

HTML_WITH_POLL_AND_TEST = """<!DOCTYPE html>
<html>
<body>
  <div class="content-wrapper">
    <p>Начальный теоретический блок.</p>
    <div class="poll-block" data-title="Опрос обратной связи">
      <form class="poll-form">
        <label>Понравилась ли тема?</label>
        <input type="radio" name="rate" value="5"> Да
      </form>
    </div>
    <p>Промежуточный блок с пояснениями.</p>
    <div class="test-block" data-title="Проверочный тест">
      <form class="test-form">
        <legend>Вопрос 1: Что такое TDD?</legend>
        <input type="checkbox" name="q1"> Test Driven Development
      </form>
    </div>
    <p>Заключительный блок урока.</p>
  </div>
</body>
</html>
"""

HTML_WITH_UNWANTED_ELEMENTS = """<!DOCTYPE html>
<html>
<head>
  <style>body { background: #fff; }</style>
  <script>alert("tracker");</script>
</head>
<body>
  <header><div class="logo">Логотип сайта</div></header>
  <nav class="lesson-navigation">
    <a href="/prev">Назад</a>
    <a href="/next">Вперед</a>
  </nav>
  <div class="lesson-content">
    <p>Полезный контент урока, который должен сохраниться.</p>
  </div>
  <form action="/cms/system/login" class="login-form">
    <input name="login">
  </form>
  <footer><p>Копирайт 2026</p></footer>
</body>
</html>
"""


def test_extract_simple_text_with_headings_and_lists():
    blocks = extract_content_blocks(HTML_SIMPLE_TEXT)
    assert len(blocks) == 1
    block = blocks[0]
    assert block.kind == "text"
    assert "## Введение в курс" in block.content
    assert "Это вводный параграф" in block.content
    assert "### Список тем:" in block.content
    assert "Первая тема" in block.content
    assert "Вторая тема" in block.content


def test_extract_text_with_images_and_links():
    blocks = extract_content_blocks(HTML_WITH_IMAGES_AND_LINKS)
    assert len(blocks) == 1
    block = blocks[0]
    assert block.kind == "text"
    # Image must be retained as markdown ![alt](url)
    assert "![Схема архитектуры](https://cdn.example.com/diagram.png)" in block.content
    # Lesson link must remain a standard markdown link
    assert "[следующем уроке](/teach/control/lesson/view?id=42)" in block.content


def test_extract_poll_and_test_blocks():
    blocks = extract_content_blocks(HTML_WITH_POLL_AND_TEST)
    assert len(blocks) == 5

    # 1. First text block
    assert blocks[0].kind == "text"
    assert "Начальный теоретический блок." in blocks[0].content

    # 2. Poll block
    assert blocks[1].kind == "poll"
    assert "Опрос" in blocks[1].title
    assert "<form" in blocks[1].html

    # 3. Middle text block
    assert blocks[2].kind == "text"
    assert "Промежуточный блок с пояснениями." in blocks[2].content

    # 4. Test block
    assert blocks[3].kind in ("quiz", "test")
    assert "Проверочный тест" in blocks[3].title
    assert "Вопрос 1: Что такое TDD?" in blocks[3].html

    # 5. Concluding text block
    assert blocks[4].kind == "text"
    assert "Заключительный блок урока." in blocks[4].content


def test_unwanted_elements_are_stripped():
    blocks = extract_content_blocks(HTML_WITH_UNWANTED_ELEMENTS)
    assert len(blocks) == 1
    text = blocks[0].content

    assert "Полезный контент урока" in text
    assert "tracker" not in text
    assert "alert" not in text
    assert "background: #fff" not in text
    assert "Логотип сайта" not in text
    assert "Копирайт" not in text
    assert "login-form" not in text


def test_extract_empty_or_whitespace_html():
    assert extract_content_blocks("") == []
    assert extract_content_blocks("   \n\t  ") == []


def test_fallback_to_body_when_no_content_selectors_match():
    html = "<html><body><p>Текст без специфических классов</p></body></html>"
    blocks = extract_content_blocks(html)
    assert len(blocks) == 1
    assert "Текст без специфических классов" in blocks[0].content


def test_extract_three_sibling_containers_in_dom_order():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-wrapper">
    <div class="lesson-content">
      <h2>ОДНА ФАЗА - 48 BPM</h2>
      <p>Описание первой карточки урока.</p>
    </div>
    <div class="lesson-body">
      <h2>Дыхательный ритм</h2>
      <p>Описание второй карточки урока.</p>
    </div>
    <div class="lesson-content">
      <h2>После практики</h2>
      <p>Рекомендации после выполнения задания.</p>
    </div>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")

    first = "ОДНА ФАЗА - 48 BPM"
    second = "Дыхательный ритм"
    third = "После практики"

    assert first in combined
    assert second in combined
    assert third in combined
    assert "Описание первой карточки урока." in combined
    assert "Описание второй карточки урока." in combined
    assert "Рекомендации после выполнения задания." in combined
    assert combined.index(first) < combined.index(second) < combined.index(third)


def test_nested_containers_do_not_duplicate_text():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-body">
    <h2>Внешний контейнер</h2>
    <p>Вводный текст внешнего блока.</p>
    <div class="lesson-content">
      <p>Уникальный вложенный абзац без дублирования.</p>
    </div>
    <p>Завершающий текст внешнего блока.</p>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")

    assert combined.count("Уникальный вложенный абзац без дублирования.") == 1
    assert combined.count("Внешний контейнер") == 1
    assert "Завершающий текст внешнего блока." in combined


def test_view_badges_breadcrumbs_and_completion_markers_removed():
    html = """<!DOCTYPE html>
<html>
<body>
  <nav aria-label="breadcrumb" class="breadcrumbs">
    <a href="/course">Курс</a> / <span>Модуль 1</span>
  </nav>
  <div class="lesson-content">
    <h2>
      <span>Практика</span>
      <span class="view-badge">просмотрено</span>
      <span class="views-count">просмотрели 42</span>
      <span class="lesson-passed">урок пройден</span>
    </h2>
    <span>просмотрено</span>
    <p>Основной полезный текст урока.</p>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")

    assert "## Практика" in combined
    assert "Основной полезный текст урока." in combined
    assert "просмотрено" not in combined.lower()
    assert "просмотрели" not in combined.lower()
    assert "урок пройден" not in combined.lower()
    assert "Модуль 1" not in combined


def test_heading_adjacent_spans_joined_with_spaces():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <h2><span>жизненной</span><span>силы</span><span>просмотрено</span><span>1 фаза</span></h2>
    <p>Подробное описание фазы.</p>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")

    assert "## жизненной силы 1 фаза" in combined
    assert "жизненной силы" in combined
    assert "силыпросмотрено" not in combined
    assert "просмотрено" not in combined


def test_h1_removed_from_content_and_title_comes_from_lesson_model(tmp_path: Path):
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <h1><span>Заголовок со страницы</span><span class="view-badge">просмотрено</span></h1>
    <h2>Раздел теории</h2>
    <p>Содержимое урока без дубля заголовка.</p>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")
    assert "Заголовок со страницы" not in combined
    assert "## Раздел теории" in combined
    assert "Содержимое урока без дубля заголовка." in combined

    lesson_url = "https://school.example.com/teach/control/lesson/view?id=501"
    course = Course(
        id="c1",
        title="Курс дыхания",
        url="https://school.example.com/course",
        sections=[
            Section(
                id="s1",
                title="Модуль 1",
                order=1,
                lessons=[
                    Lesson(
                        id="501",
                        title="Урок из модели курса",
                        url=lesson_url,
                        order=1,
                    )
                ],
            )
        ],
    )
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, text=html))
    with httpx.Client(transport=transport) as client:
        run_text_download(client, course, ["501"], tmp_path)

    lesson_md = (
        tmp_path / "Курс дыхания" / "01_Модуль 1" / "01_Урок из модели курса" / "урок.md"
    ).read_text(encoding="utf-8")
    assert lesson_md.startswith("# Урок из модели курса\n")
    assert "Заголовок со страницы" not in lesson_md
    assert "## Раздел теории" in lesson_md


def test_escalation_heuristic_on_sparse_container_pulls_parent_text():
    html = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-page-cards">
    <div class="card-block">
      <h2>ОДНА ФАЗА - 48 BPM</h2>
      <p>Первый длинный теоретический блок с подробными инструкциями по выполнению практики.</p>
    </div>
    <div class="card-block">
      <h2>Основная часть занятия</h2>
      <p>Второй длинный блок текста с детальными пояснениями и шагами упражнения для ученика.</p>
    </div>
    <div class="lesson-content">
      <h2>После практики</h2>
      <p>Короткий итог.</p>
    </div>
  </div>
</body>
</html>
"""
    blocks = extract_content_blocks(html)
    combined = "\n\n".join(b.content for b in blocks if b.kind == "text")

    assert "ОДНА ФАЗА - 48 BPM" in combined
    assert "Основная часть занятия" in combined
    assert "После практики" in combined
    assert (
        combined.index("ОДНА ФАЗА - 48 BPM")
        < combined.index("Основная часть занятия")
        < combined.index("После практики")
    )
