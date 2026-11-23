"""Unit tests for text, poll, and quiz download orchestration."""

from pathlib import Path

import httpx

from getdump.crawler.course_parser import scan_course
from getdump.downloader.media_downloader import MediaDownloader, MediaResult
from getdump.downloader.orchestrator import run_media_download, run_text_download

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
      <div class="poll-question">
        <p class="question-title">Оцените полезность:</p>
        <div class="poll-option">Полезно</div>
        <div class="poll-option">Бесполезно</div>
      </div>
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
      <div class="quiz-question">
        <h3 class="question-title">Вопрос 1: Итоги курса</h3>
        <div class="quiz-option correct">Пройден успешно</div>
        <div class="quiz-option">Требует повторения</div>
      </div>
    </div>
  </div>
</body></html>
"""

HTML_LESSON_WITH_TWO_POLLS = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Урок с двумя опросами</h2>
    <div class="poll-block" data-title="Первый опрос">
      <div class="poll-question">
        <p class="question-title">Вопрос 1</p>
        <div class="poll-option">Вариант А</div>
      </div>
    </div>
    <p>Текст между опросами.</p>
    <div class="poll-block" data-title="Второй опрос">
      <div class="poll-question">
        <p class="question-title">Вопрос 2</p>
        <div class="poll-option">Вариант Б</div>
      </div>
    </div>
  </div>
</body></html>
"""

HTML_LESSON_WITH_BROKEN_POLL = """<!DOCTYPE html>
<html><body>
  <div class="lesson-content">
    <h2>Урок с битым опросом</h2>
    <div class="poll-block">
      <p>Здесь нет вариантов ответов и вопросов.</p>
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

    # 3 lessons, 1 poll, 1 quiz -> 5 total files written
    assert report.total_downloaded == 5
    assert report.lessons_written == 3
    assert report.polls_written == 1
    assert report.quizzes_written == 1
    assert report.total_errors == 0
    assert len(progress_log) == 3
    assert progress_log[-1] == (3, 3, "Урок 3")

    course_dir = tmp_path / "Тестовый Курс"
    sec1_dir = course_dir / "01_Раздел 1"
    sec2_dir = course_dir / "02_Раздел 2"

    # Lesson 1: only урок.md (no polls or tests)
    lesson1_dir = sec1_dir / "01_Урок 1"
    assert (lesson1_dir / "урок.md").exists()
    assert not (lesson1_dir / "опросы.md").exists()
    assert not (lesson1_dir / "тесты.md").exists()

    l1_text = (lesson1_dir / "урок.md").read_text(encoding="utf-8")
    assert "# Урок 1" in l1_text
    assert "Теория первого урока." in l1_text

    # Lesson 2: урок.md without placeholders, and опросы.md exists
    lesson2_dir = sec1_dir / "02_Урок 2"
    assert (lesson2_dir / "урок.md").exists()
    assert (lesson2_dir / "опросы.md").exists()
    assert not (lesson2_dir / "тесты.md").exists()

    l2_text = (lesson2_dir / "урок.md").read_text(encoding="utf-8")
    assert "# Урок 2" in l2_text
    assert "> [Опрос" not in l2_text  # No placeholders in урок.md
    assert "Перед практикой ответьте на опрос:" in l2_text

    l2_poll = (lesson2_dir / "опросы.md").read_text(encoding="utf-8")
    assert "## Опрос: Опрос по теме" in l2_poll
    assert "1. Полезно" in l2_poll
    assert "2. Бесполезно" in l2_poll

    # Lesson 3: урок.md without placeholders, and тесты.md exists with answers
    lesson3_dir = sec2_dir / "01_Урок 3"
    assert (lesson3_dir / "урок.md").exists()
    assert (lesson3_dir / "тесты.md").exists()
    assert not (lesson3_dir / "опросы.md").exists()

    l3_text = (lesson3_dir / "урок.md").read_text(encoding="utf-8")
    assert "# Урок 3" in l3_text
    assert "> [Тест" not in l3_text

    l3_quiz = (lesson3_dir / "тесты.md").read_text(encoding="utf-8")
    assert "## Тест: Контрольный тест" in l3_quiz
    assert "Вопрос 1: Итоги курса" in l3_quiz
    assert "**Правильные ответы:** 1" in l3_quiz


def test_multiple_polls_in_single_lesson(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        return httpx.Response(200, text=HTML_LESSON_WITH_TWO_POLLS)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(base_url="https://school.getcourse.ru", transport=transport)

    course = scan_course(client, "https://school.getcourse.ru/teach/control/training/view/id/1", probe_count=0)
    report = run_text_download(
        client=client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path,
    )

    lesson_dir = tmp_path / "Тестовый Курс" / "01_Раздел 1" / "01_Урок 1"
    assert (lesson_dir / "урок.md").exists()
    assert (lesson_dir / "опросы.md").exists()

    polls_content = (lesson_dir / "опросы.md").read_text(encoding="utf-8")
    # Both polls in a single file in order
    assert "## Опрос: Первый опрос" in polls_content
    assert "## Опрос: Второй опрос" in polls_content
    assert polls_content.index("Первый опрос") < polls_content.index("Второй опрос")
    assert report.polls_written == 1


def test_unparseable_interactive_block(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        return httpx.Response(200, text=HTML_LESSON_WITH_BROKEN_POLL)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(base_url="https://school.getcourse.ru", transport=transport)

    course = scan_course(client, "https://school.getcourse.ru/teach/control/training/view/id/1", probe_count=0)
    report = run_text_download(
        client=client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path,
    )

    lesson_dir = tmp_path / "Тестовый Курс" / "01_Раздел 1" / "01_Урок 1"
    l_text = (lesson_dir / "урок.md").read_text(encoding="utf-8")
    # Informative fallback marker placed in урок.md
    assert "> [Опрос: не удалось разобрать]" in l_text
    # No empty опросы.md created
    assert not (lesson_dir / "опросы.md").exists()
    # Non-critical error recorded
    assert any("Не удалось разобрать блок опроса" in err[1] for err in report.errors)


def test_download_with_lesson_error_resilience(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query = request.url.query.decode("utf-8") if request.url.query else ""

        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in query:
            return httpx.Response(200, text=HTML_LESSON_1)
        if "id=102" in query:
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

    # 2 lessons succeeded, 1 quiz written -> 3 files written
    assert report.lessons_written == 2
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

    assert report.lessons_written == 2
    assert "102" in report.skipped

    course_dir = tmp_path / "Тестовый Курс"
    assert (course_dir / "01_Раздел 1" / "01_Урок 1" / "урок.md").exists()
    assert not (course_dir / "01_Раздел 1" / "02_Урок 2").exists()
    assert (course_dir / "02_Раздел 2" / "01_Урок 3" / "урок.md").exists()


def test_run_media_download_workflow(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_COURSE_PAGE)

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

    class StubMediaDownloader(MediaDownloader):
        def download_lesson_media(
            self,
            lesson_url: str,
            media_dir: Path,
            progress_cb=None,
        ) -> MediaResult:
            media_dir.mkdir(parents=True, exist_ok=True)
            if "id=101" in lesson_url:
                # Lesson 1: Successfully downloads new file
                file1 = media_dir / "video1.mp4"
                file1.write_bytes(b"data1")
                if progress_cb:
                    progress_cb({"filename": str(file1)})
                return MediaResult(ok=True, files=[file1], skipped=False)
            elif "id=102" in lesson_url:
                # Lesson 2: Already downloaded file (skipped)
                file2 = media_dir / "video2.mp4"
                file2.write_bytes(b"data2")
                return MediaResult(ok=True, files=[file2], skipped=True)
            else:
                # Lesson 3: Fails
                return MediaResult(ok=False, files=[], error="Access denied")

    progress_calls = []

    def progress_cb(cur: int, tot: int, lesson_title: str, file_title: str) -> None:
        progress_calls.append((cur, tot, lesson_title, file_title))

    stub_downloader = StubMediaDownloader()
    report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["101", "102", "103"],
        output_root=tmp_path,
        progress_cb=progress_cb,
        downloader=stub_downloader,
    )

    assert report.total_downloaded == 1
    assert report.total_skipped == 1
    assert report.total_errors == 1

    assert report.downloaded == [
        tmp_path / "Тестовый Курс" / "01_Раздел 1" / "01_Урок 1" / "media" / "video1.mp4"
    ]
    assert report.skipped == [
        tmp_path / "Тестовый Курс" / "01_Раздел 1" / "02_Урок 2" / "media" / "video2.mp4"
    ]
    assert report.errors[0][0] == "Урок 3"
    assert "Access denied" in report.errors[0][1]

    # Verify progress callbacks were made
    assert len(progress_calls) > 0
    # Last call for lesson 1 contained the filename
    lesson_1_calls = [c for c in progress_calls if c[2] == "Урок 1"]
    assert any("video1.mp4" in c[3] for c in lesson_1_calls)


def test_run_media_download_empty_selection(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_COURSE_PAGE)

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

    report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=[],
        output_root=tmp_path,
    )

    assert report.total_downloaded == 0
    assert report.total_skipped == 0
    assert report.total_errors == 0

