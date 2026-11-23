"""Unit tests for text download orchestration."""

from pathlib import Path

import httpx

from getdump.crawler.course_parser import scan_course
from getdump.downloader.orchestrator import run_text_download

HTML_COURSE_PAGE = """<!DOCTYPE html>
<html>
<head><title>Тестовый Курс</title></head>
<body>
  <h1>Тестовый Курс</h1>
  <div class="part-item">
    <h2>Раздел 1</h2>
    <a href="/teach/control/lesson/view?id=101">Урок 1</a>
    <a href="/teach/control/lesson/view?id=102">Урок 2</a>
  </div>
  <div class="part-item">
    <h2>Раздел 2</h2>
    <a href="/teach/control/lesson/view/id/103">Урок 3</a>
  </div>
</body>
</html>
"""

HTML_LESSON_1 = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Содержание Урока 1</h2>
    <p>Теория первого урока.</p>
  </div>
</body></html>
"""

HTML_LESSON_2_WITH_POLL = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Содержание Урока 2</h2>
    <p>Перед практикой ответьте на опрос:</p>
    <div class="poll-block" data-title="Опрос по теме">
      <form><input type="radio"> Опция</form>
    </div>
    <p>Продолжение урока после опроса.</p>
  </div>
</body></html>
"""

HTML_LESSON_3_WITH_QUIZ = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Содержание Урока 3</h2>
    <p>Финальный урок курса.</p>
    <div class="test-block" data-title="Контрольный тест">
      <form><input type="checkbox"> Вариант 1</form>
    </div>
  </div>
</body></html>
"""


def test_end_to_end_download_workflow(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode("utf-8") if request.url.query else ""

        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in query or "id/101" in path:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in query or "id/102" in path:
            return httpx.Response(200, text=HTML_LESSON_2_WITH_POLL)
        if "id=103" in query or "id/103" in path:
            return httpx.Response(200, text=HTML_LESSON_3_WITH_QUIZ)
        return httpx.Response(404, text="Not found")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    # 1. Scan course
    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/1",
        probe_count=0,
    )
    assert len(course.sections) == 2

    # 2. Track progress callback
    progress_log = []

    def progress_cb(current: int, total: int, title: str) -> None:
        progress_log.append((current, total, title))

    # 3. Download text of all 3 lessons
    selected_ids = ["101", "102", "103"]
    report = run_text_download(
        client=client,
        course=course,
        selected_lesson_ids=selected_ids,
        output_root=tmp_path,
        progress_cb=progress_cb,
    )

    assert report.total_downloaded == 3
    assert report.total_errors == 0
    assert len(progress_log) == 3
    assert progress_log[-1] == (3, 3, "Урок 3")

    # 4. Check folder structure: Course/NN_Section/NN_Lesson/урок.md
    course_dir = tmp_path / "Тестовый Курс"
    sec1_dir = course_dir / "01_Раздел 1"
    sec2_dir = course_dir / "02_Раздел 2"

    lesson1_file = sec1_dir / "01_Урок 1" / "урок.md"
    lesson2_file = sec1_dir / "02_Урок 2" / "урок.md"
    lesson3_file = sec2_dir / "01_Урок 3" / "урок.md"

    assert lesson1_file.exists()
    assert lesson2_file.exists()
    assert lesson3_file.exists()

    # 5. Check markdown contents and placeholders
    l1_text = lesson1_file.read_text(encoding="utf-8")
    assert "# Урок 1" in l1_text
    assert "Теория первого урока." in l1_text

    l2_text = lesson2_file.read_text(encoding="utf-8")
    assert "# Урок 2" in l2_text
    assert "> [Опрос" in l2_text
    assert "будет скачан на следующем этапе" in l2_text

    l3_text = lesson3_file.read_text(encoding="utf-8")
    assert "# Урок 3" in l3_text
    assert "> [Тест" in l3_text
    assert "будет скачан на следующем этапе" in l3_text


def test_download_with_lesson_error_resilience(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode("utf-8") if request.url.query else ""

        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in query:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in query:
            # Lesson 2 fails
            return httpx.Response(500, text="Internal Server Error")
        if "id=103" in query or "id/103" in path:
            return httpx.Response(200, text=HTML_LESSON_3_WITH_QUIZ)
        return httpx.Response(404, text="Not found")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/1",
        probe_count=0,
    )

    report = run_text_download(
        client=client,
        course=course,
        selected_lesson_ids=["101", "102", "103"],
        output_root=tmp_path,
    )

    # 2 succeeded, 1 error; did not crash
    assert report.total_downloaded == 2
    assert report.total_errors == 1
    assert report.errors[0][0] == "Урок 2"

    course_dir = tmp_path / "Тестовый Курс"
    assert (course_dir / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()
    assert not (course_dir / "01_Раздел 1" / "02_Урок 2" / "урок.md").exists()
    assert (course_dir / "02_Раздел 2" / "01_Урок 3" / "урок.md").exists()


def test_download_filters_unselected_lessons(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode("utf-8") if request.url.query else ""

        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in query:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=103" in query or "id/103" in path:
            return httpx.Response(200, text=HTML_LESSON_3_WITH_QUIZ)
        return httpx.Response(404, text="Not found")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(
        base_url="https://school.getcourse.ru",
        transport=transport,
        follow_redirects=True,
    )

    course = scan_course(
        client,
        "https://school.getcourse.ru/teach/control/training/view/id/1",
        probe_count=0,
    )

    # Only lessons 101 and 103 selected (102 excluded)
    report = run_text_download(
        client=client,
        course=course,
        selected_lesson_ids=["101", "103"],
        output_root=tmp_path,
    )

    assert report.total_downloaded == 2
    assert "102" in report.skipped

    course_dir = tmp_path / "Тестовый Курс"
    assert (course_dir / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()
    assert not (course_dir / "01_Раздел 1" / "02_Урок 2").exists()
    assert (course_dir / "02_Раздел 2" / "01_Урок 3" / "урок.md").exists()
