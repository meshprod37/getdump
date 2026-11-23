"""Unit tests for HTML to Markdown content block extraction."""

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
