"""Unit tests for lesson attachment extraction."""

from getdump.extractors.attachments import extract_attachments

HTML_ATTACHMENTS_SAMPLE = """<!DOCTYPE html>
<html>
<body>
  <div class="lesson-content">
    <h1>Урок с материалами</h1>
    <p>Скачайте методические указания к уроку:</p>
    <ul>
      <li><a href="https://example.com/files/manual.pdf">Методичка в PDF</a></li>
      <li><a href="/materials/summary.docx">Конспект лекции</a></li>
      <li><a href="/archives/source_code.zip">Исходные коды (ZIP)</a></li>
      <li><a href="/images/architecture.png">Схема архитектуры</a></li>
    </ul>

    <!-- Audio should NOT be treated as attachment (yt-dlp handles media) -->
    <a href="/podcast/episode1.mp3">Подкаст урока</a>

    <!-- Endpoint markers without standard extension -->
    <a href="/teach/control/files/download?id=555">Файл через контроллер</a>
    <a href="/pl/files/storage/view?hash=abc">Материал из хранилища</a>
    <a href="/download/token123" download="cheatsheet">Шпаргалка</a>

    <!-- Service links to ignore -->
    <a href="#">Пустая ссылка</a>
    <a href="#section2">Якорная ссылка</a>
    <a href="javascript:void(0)">JS кнопка</a>
    <a href="mailto:support@getcourse.ru">Написать в поддержку</a>
    <a href="tel:+78001002030">Позвонить</a>

    <!-- Lesson links that must NOT be attachments -->
    <a href="/teach/control/lesson/view?id=102">Следующий урок</a>
    <a href="/pl/teach/control/lesson/view/id/103">Предыдущий урок</a>
  </div>
</body>
</html>
"""


def test_extract_attachments_standard_extensions():
    attachments = extract_attachments(HTML_ATTACHMENTS_SAMPLE)
    urls = [a.url for a in attachments]

    assert "https://example.com/files/manual.pdf" in urls
    assert "/materials/summary.docx" in urls
    assert "/archives/source_code.zip" in urls
    assert "/images/architecture.png" in urls

    pdf_att = next(a for a in attachments if "manual.pdf" in a.url)
    assert pdf_att.title == "Методичка в PDF"
    assert pdf_att.ext == "pdf"


def test_extract_attachments_endpoint_markers():
    attachments = extract_attachments(HTML_ATTACHMENTS_SAMPLE)
    urls = [a.url for a in attachments]

    assert "/teach/control/files/download?id=555" in urls
    assert "/pl/files/storage/view?hash=abc" in urls
    assert "/download/token123" in urls

    download_att = next(a for a in attachments if a.url == "/download/token123")
    assert download_att.title == "Шпаргалка"


def test_extract_attachments_ignores_service_and_lesson_links():
    attachments = extract_attachments(HTML_ATTACHMENTS_SAMPLE)
    urls = [a.url for a in attachments]

    # Service links ignored
    assert "#" not in urls
    assert "#section2" not in urls
    assert "javascript:void(0)" not in urls
    assert "mailto:support@getcourse.ru" not in urls
    assert "tel:+78001002030" not in urls

    # Lesson links ignored
    assert "/teach/control/lesson/view?id=102" not in urls
    assert "/pl/teach/control/lesson/view/id/103" not in urls

    # MP3 excluded
    assert "/podcast/episode1.mp3" not in urls


def test_extract_attachments_deduplication():
    html_with_duplicates = """
    <div>
      <a href="/files/doc.pdf">Первая ссылка</a>
      <p>Текст</p>
      <a href="/files/doc.pdf">Повторная ссылка</a>
      <a href="/files/doc.pdf">Третья ссылка</a>
    </div>
    """
    attachments = extract_attachments(html_with_duplicates)
    assert len(attachments) == 1
    assert attachments[0].url == "/files/doc.pdf"
    assert attachments[0].title == "Первая ссылка"


def test_extract_attachments_title_fallbacks():
    html = """
    <div>
      <a href="/files/no_text.pdf" download="custom_download.pdf"></a>
      <a href="/files/titled.pdf" title="Custom Title"></a>
      <a href="/files/presentation_slides.pptx"></a>
    </div>
    """
    attachments = extract_attachments(html)
    assert len(attachments) == 3

    assert attachments[0].title == "custom_download.pdf"
    assert attachments[1].title == "Custom Title"
    assert attachments[2].title == "presentation_slides.pptx"


def test_extract_attachments_empty_html():
    assert extract_attachments("") == []
    assert extract_attachments("   ") == []
    assert extract_attachments("<div><p>Нет ссылок</p></div>") == []
