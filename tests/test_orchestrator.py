"""Unit tests for text, poll, and quiz download orchestration."""

from pathlib import Path

import httpx

from getdump.crawler.course_parser import scan_course
from getdump.downloader.file_downloader import write_binary_file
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


def test_run_media_download_workflow(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    def handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in request.url.path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in url_str:
            return httpx.Response(
                200,
                text="<html><body><iframe src='https://player02.getcourse.ru/embed/101'></iframe></body></html>",
            )
        if "id=102" in url_str:
            return httpx.Response(
                200,
                text="<html><body><iframe src='https://player02.getcourse.ru/embed/102'></iframe></body></html>",
            )
        if "id/103" in url_str or "id=103" in url_str:
            return httpx.Response(
                200,
                text="<html><body><iframe src='https://player02.getcourse.ru/embed/103'></iframe></body></html>",
            )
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
            if "/101" in lesson_url:
                # Lesson 1: Successfully downloads new file
                file1 = media_dir / "video1.mp4"
                file1.write_bytes(b"data1")
                if progress_cb:
                    progress_cb({"filename": str(file1)})
                return MediaResult(ok=True, files=[file1], skipped=False)
            elif "/102" in lesson_url:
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


def test_write_binary_file_collision_resolution(tmp_path: Path):
    target = tmp_path / "files" / "report.pdf"

    file1 = write_binary_file(target, b"version 1")
    assert file1.name == "report.pdf"
    assert file1.read_bytes() == b"version 1"

    file2 = write_binary_file(target, b"version 2")
    assert file2.name == "report_1.pdf"
    assert file2.read_bytes() == b"version 2"

    file3 = write_binary_file(target, b"version 3")
    assert file3.name == "report_2.pdf"
    assert file3.read_bytes() == b"version 3"


def test_attachment_download_in_run_text_download(tmp_path: Path, monkeypatch):
    html_lesson_with_attachments = """<!DOCTYPE html>
    <html><body>
      <div class="lesson-content">
        <h2>Урок с вложениями</h2>
        <p>Материалы:</p>
        <a href="/download/guide" title="Методичка">Скачать методичку</a>
        <a href="/download/fake_file">Файл-ошибка</a>
        <a href="/download/oversized.zip">Тяжелый архив</a>
      </div>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in str(request.url):
            return httpx.Response(200, text=html_lesson_with_attachments)
        if path == "/download/guide":
            return httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=b"%PDF-1.4 sample content",
            )
        if path == "/download/fake_file":
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                text="<html><body>Страница с ошибкой</body></html>",
            )
        if path == "/download/oversized.zip":
            # Simulate Content-Length exceeding 500 MB (e.g. 600 MB)
            return httpx.Response(
                200,
                headers={
                    "Content-Type": "application/zip",
                    "Content-Length": str(600 * 1024 * 1024),
                },
                content=b"dummy",
            )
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
        selected_lesson_ids=["101"],
        output_root=tmp_path,
    )

    # 1 lesson text + 1 attachment
    assert report.lessons_written == 1
    assert report.attachments_written == 1
    assert report.attachments_errors == 1  # oversized file counted in errors

    lesson_files_dir = tmp_path / "Тестовый Курс" / "01_Раздел 1" / "01_Урок 1" / "files"
    assert lesson_files_dir.exists()

    # Guide must have .pdf appended from Content-Type
    pdf_files = list(lesson_files_dir.glob("*.pdf"))
    assert len(pdf_files) == 1
    assert pdf_files[0].read_bytes().startswith(b"%PDF-1.4")

    # HTML page should NOT be downloaded
    assert not any(f.suffix == ".html" for f in lesson_files_dir.iterdir())
    # Oversized zip should NOT be downloaded
    assert not any(f.suffix == ".zip" for f in lesson_files_dir.iterdir())

    # Manifest should be generated automatically
    assert report.manifest_path is not None
    assert report.manifest_path.exists()
    manifest_text = report.manifest_path.read_text(encoding="utf-8")
    assert "- Вложений: 1" in manifest_text

    # Section index.md should be generated only for downloaded section
    sec1_index = tmp_path / "Тестовый Курс" / "01_Раздел 1" / "index.md"
    sec2_index = tmp_path / "Тестовый Курс" / "02_Раздел 2" / "index.md"
    assert sec1_index.is_file()
    assert not sec2_index.exists()
    sec1_index_text = sec1_index.read_text(encoding="utf-8")
    assert "- [01_Урок 1](01_Урок 1/урок.md) — files (1 файлов)" in sec1_index_text


def test_run_media_download_direct_audio_and_html_skip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    html_lesson_audio = """<!DOCTYPE html>
    <html><body>
      <div class="lesson-content">
        <h2>1F/48/CL/voice</h2>
        <audio src="/pl/files/voice_track.wav" title="1F_48_CL_voice.wav"></audio>
        <a href="/pl/files/broken_audio.mp3">Битое аудио</a>
      </div>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "training" in path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in str(request.url):
            return httpx.Response(200, text=html_lesson_audio)
        if path == "/pl/files/voice_track.wav":
            # Content-Type audio/mpeg must override .wav extension in URL/title
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg"},
                content=b"ID3-fake-mp3-bytes",
            )
        if path == "/pl/files/broken_audio.mp3":
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                text="<html><body>Ошибка доступа</body></html>",
            )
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

    ytdl_urls: list[str] = []

    class NoVideoYtdl:
        def __init__(self, opts: dict) -> None:
            self.logger = opts.get("logger")

        def download(self, urls: list[str]) -> int:
            ytdl_urls.extend(urls)
            if self.logger:
                self.logger.info("No embedded video on page")
            return 0

    log_lines: list[str] = []
    downloader = MediaDownloader(ytdl_cls=NoVideoYtdl, log_cb=log_lines.append)

    report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path,
        downloader=downloader,
        log_cb=log_lines.append,
    )

    assert report.audio_files_written == 1
    assert report.total_downloaded == 1
    assert report.total_errors == 0

    media_dir = tmp_path / "Тестовый Курс" / "01_Раздел 1" / "01_Урок 1" / "media"
    mp3_files = list(media_dir.glob("*.mp3"))
    assert len(mp3_files) == 1
    assert mp3_files[0].name == "01_Урок 1.mp3"
    assert mp3_files[0].read_bytes() == b"ID3-fake-mp3-bytes"
    assert not (media_dir / "Битое аудио.mp3").exists()
    assert not any(f.suffix == ".html" for f in media_dir.iterdir())

    assert ytdl_urls == []
    joined_logs = "\n".join(log_lines)
    assert "прямых аудио найдено: 2" in joined_logs
    assert "встроенное видео не найдено" in joined_logs
    assert "/pl/files/voice_track.wav" in joined_logs
    assert str(mp3_files[0]) in joined_logs
    assert "text/html" in joined_logs

    # Re-run must skip without re-downloading
    ytdl_urls.clear()
    report_second = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path,
        downloader=downloader,
        log_cb=log_lines.append,
    )
    assert report_second.total_downloaded == 0
    assert report_second.audio_files_written == 0
    assert len(report_second.skipped) == 1
    assert ytdl_urls == []


def test_run_media_download_audio_and_embed_video_and_ytdlp_error(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    html_audio_lesson = """<!DOCTYPE html>
    <html><body>
      <div class="lesson-content">
        <div class="audio" data-src="/files/practice.m4a" data-title="Практика"></div>
      </div>
    </body></html>
    """
    html_video_lesson = """<!DOCTYPE html>
    <html><body>
      <div class="lesson-content">
        <p>Видеоурок</p>
        <iframe src="https://player.kinescope.io/embed/103"></iframe>
      </div>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in request.url.path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in url_str:
            return httpx.Response(200, text=html_audio_lesson)
        if "id/103" in url_str or "id=103" in url_str:
            return httpx.Response(200, text=html_video_lesson)
        if request.url.path == "/files/practice.m4a":
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mp4"},
                content=b"m4a-audio-data",
            )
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

    captured_urls: list[str] = []

    class MixedYtdl:
        def __init__(self, opts: dict) -> None:
            self.opts = opts
            self.logger = opts.get("logger")

        def download(self, urls: list[str]) -> int:
            captured_urls.extend(urls)
            outtmpl = Path(self.opts["outtmpl"]).parent
            video = outtmpl / "lesson3.mp4"
            video.write_bytes(b"mp4-video-data")
            return 0

    log_lines: list[str] = []
    downloader = MediaDownloader(ytdl_cls=MixedYtdl, log_cb=log_lines.append)

    report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["101", "103"],
        output_root=tmp_path,
        downloader=downloader,
        log_cb=log_lines.append,
    )

    assert report.audio_files_written == 1
    assert report.total_downloaded == 2
    assert report.total_errors == 0
    assert captured_urls == ["https://player.kinescope.io/embed/103"]
    assert "встроенное видео не найдено" in "\n".join(log_lines)

    # Now verify yt-dlp errors on embed URL are surfaced in MediaReport.errors and log
    class FailingYtdl:
        def __init__(self, opts: dict) -> None:
            self.logger = opts.get("logger")

        def download(self, urls: list[str]) -> int:
            if self.logger:
                self.logger.error("HTTP Error 403: Forbidden")
            return 1

    err_logs: list[str] = []
    err_downloader = MediaDownloader(ytdl_cls=FailingYtdl, log_cb=err_logs.append)
    err_report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["103"],
        output_root=tmp_path / "err_run",
        downloader=err_downloader,
        log_cb=err_logs.append,
    )

    assert err_report.total_errors == 1
    assert err_report.errors[0][0] == "Урок 3"
    assert "HTTP Error 403: Forbidden" in err_report.errors[0][1]
    assert any("HTTP Error 403: Forbidden" in line for line in err_logs)


def test_run_media_download_passes_client_cookiejar_or_falls_back_to_cookiefile(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    html_lesson = (
        "<html><body><div class='lesson-content'>"
        "<iframe src='https://player02.getcourse.ru/embed/555'></iframe>"
        "</div></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "training" in request.url.path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        return httpx.Response(200, text=html_lesson)

    captured_opts_list: list[dict] = []

    class SpyYoutubeDL:
        def __init__(self, opts: dict) -> None:
            captured_opts_list.append(opts)
            self.logger = opts.get("logger")

        def download(self, urls: list[str]) -> int:
            out_dir = Path(captured_opts_list[-1]["outtmpl"]).parent
            (out_dir / "video.mp4").write_bytes(b"video")
            return 0

    monkeypatch.setattr("yt_dlp.YoutubeDL", SpyYoutubeDL)

    # 1. Authenticated client (window login, no cookiefile) -> cookiejar in ydl_opts
    auth_client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    auth_client.cookies.set(
        "PHPSESSID5",
        "window-session-xyz",
        domain="school.energybreathing.ru",
        path="/",
    )
    course = scan_course(
        auth_client,
        "https://school.energybreathing.ru/teach/control/training/view/id/1",
        probe_count=0,
    )

    run_media_download(
        client=auth_client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path / "run_jar",
        cookiefile=None,
    )

    assert len(captured_opts_list) == 1
    jar_opts = captured_opts_list[0]
    assert "cookiejar" in jar_opts
    assert "cookiefile" not in jar_opts
    assert any(
        c.name == "PHPSESSID5"
        and c.value == "window-session-xyz"
        and c.domain == "school.energybreathing.ru"
        for c in jar_opts["cookiejar"]
    )

    # 2. Empty client + cookiefile -> cookiefile in ydl_opts
    captured_opts_list.clear()
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    empty_client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )

    run_media_download(
        client=empty_client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=tmp_path / "run_file",
        cookiefile=cookie_file,
    )

    assert len(captured_opts_list) == 1
    file_opts = captured_opts_list[0]
    assert "cookiejar" not in file_opts
    assert file_opts["cookiefile"] == str(cookie_file)


def test_run_media_download_empty_lesson_info_and_debug_html_with_embed_login_error(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    raw_empty_html = "<!DOCTYPE html><html><body><div class='lesson-content'><p>Пусто</p></div></body></html>"
    raw_embed_html = (
        "<!DOCTYPE html><html><body><div class='lesson-content'>"
        "<iframe src='https://player02.getcourse.ru/embed/103'></iframe>"
        "</div></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "training" in request.url.path:
            return httpx.Response(200, text=HTML_COURSE_PAGE)
        if "id=101" in url_str:
            return httpx.Response(200, text=raw_empty_html)
        return httpx.Response(200, text=raw_embed_html)

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/training/view/id/1",
        probe_count=0,
    )

    ytdl_called_urls: list[str] = []

    class LoginFailYtdl:
        def __init__(self, opts: dict) -> None:
            self.logger = opts["logger"]

        def download(self, urls: list[str]) -> int:
            ytdl_called_urls.extend(urls)
            self.logger.error(
                "Unsupported URL: https://school.energybreathing.ru/cms/system/login?required=true"
            )
            return 1

    # 1. Empty lesson (0 audio, 0 embeds) -> info "медиа не найдено", 0 errors, yt-dlp not called
    monkeypatch.delenv("GETDUMP_DEBUG_HTML", raising=False)
    out_empty = tmp_path / "empty_lesson"
    logs_empty: list[str] = []
    empty_report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["101"],
        output_root=out_empty,
        downloader=MediaDownloader(ytdl_cls=LoginFailYtdl, log_cb=logs_empty.append),
        log_cb=logs_empty.append,
    )

    assert empty_report.total_errors == 0
    assert empty_report.total_downloaded == 0
    assert ytdl_called_urls == []
    joined_empty = "\n".join(logs_empty)
    assert "прямых аудио найдено: 0" in joined_empty
    assert "встроенное видео не найдено" in joined_empty
    assert "медиа не найдено" in joined_empty
    assert not (out_empty / "_debug").exists()

    # 2. Lesson with embed + yt-dlp login failure + GETDUMP_DEBUG_HTML=1
    monkeypatch.setenv("GETDUMP_DEBUG_HTML", "1")
    out_debug = tmp_path / "with_debug"
    logs_debug: list[str] = []
    debug_report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=["103"],
        output_root=out_debug,
        downloader=MediaDownloader(ytdl_cls=LoginFailYtdl, log_cb=logs_debug.append),
        log_cb=logs_debug.append,
    )

    assert ytdl_called_urls == ["https://player02.getcourse.ru/embed/103"]
    assert debug_report.total_errors == 1
    assert debug_report.errors[0][1] == "медиа недоступно: сессия не принята (страница входа)"
    debug_file = out_debug / "_debug" / "lesson-103.html"
    assert debug_file.is_file()
    assert debug_file.read_text(encoding="utf-8") == raw_embed_html
    assert any(str(debug_file) in line for line in logs_debug)
    assert debug_report.manifest_path is not None
    manifest_text = debug_report.manifest_path.read_text(encoding="utf-8")
    assert "_debug" not in manifest_text
    assert "lesson-103.html" not in manifest_text


def test_run_media_download_two_mp3_files_and_eight_lesson_section_criterion(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    lesson_titles = [
        "Практика энергодыхания: осознание и активация корневой энергии",
        "Две аудиозаписи",
        "Вводный текст",
        "Практика без медиа",
        "Вторая аудиопрактика",
        "Видео-урок с kinescope",
        "Итоги недели",
        "Заключительное аудио",
    ]
    course_links = "\n".join(
        f'<a href="/teach/control/lesson/view?id={201 + i}">{title}</a>'
        for i, title in enumerate(lesson_titles)
    )
    html_eight_course = f"""<!DOCTYPE html>
    <html><head><title>Энергодыхание</title></head>
    <body><h1>Энергодыхание</h1>{course_links}</body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        url_str = str(request.url)
        if "training" in path:
            return httpx.Response(200, text=html_eight_course)
        if "id=201" in url_str:
            return httpx.Response(
                200,
                text='<audio src="https://cdn.example.com/58c8641a9f0b.mp3"></audio>',
            )
        if "id=202" in url_str:
            return httpx.Response(
                200,
                text=(
                    '<audio src="https://cdn.example.com/hash_a.mp3"></audio>'
                    '<audio src="https://cdn.example.com/hash_b.mp3"></audio>'
                ),
            )
        if "id=205" in url_str:
            return httpx.Response(
                200,
                text='<div data-config=\'{"url":"https://cdn.example.com/hash_c.mp3"}\'></div>',
            )
        if "id=206" in url_str:
            return httpx.Response(
                200,
                text='<iframe src="https://player.kinescope.io/embed/kin-206"></iframe>',
            )
        if "id=208" in url_str:
            return httpx.Response(
                200,
                text='<audio src="https://cdn.example.com/hash_d.mp3"></audio>',
            )
        if path.endswith(".mp3"):
            return httpx.Response(
                200,
                headers={"Content-Type": "audio/mpeg"},
                content=f"mp3:{path}".encode(),
            )
        return httpx.Response(200, text="<html><body><p>Текстовый урок</p></body></html>")

    client = httpx.Client(
        base_url="https://school.energybreathing.ru",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    course = scan_course(
        client,
        "https://school.energybreathing.ru/teach/control/training/view/id/8",
        probe_count=0,
    )

    ytdl_urls: list[str] = []

    class EmbedYtdl:
        def __init__(self, opts: dict) -> None:
            self.opts = opts

        def download(self, urls: list[str]) -> int:
            ytdl_urls.extend(urls)
            out_dir = Path(self.opts["outtmpl"]).parent
            (out_dir / "Видео Kinescope.mp4").write_bytes(b"video-206")
            return 0

    logs: list[str] = []
    report = run_media_download(
        client=client,
        course=course,
        selected_lesson_ids=[str(201 + i) for i in range(8)],
        output_root=tmp_path,
        downloader=MediaDownloader(ytdl_cls=EmbedYtdl, log_cb=logs.append),
        log_cb=logs.append,
    )

    assert report.total_errors == 0
    assert report.audio_files_written == 5
    assert report.total_downloaded == 6
    assert ytdl_urls == ["https://player.kinescope.io/embed/kin-206"]

    from getdump.config import WINDOWS_MAX_PATH
    from getdump.storage.layout import plan_course_dirs

    plan = plan_course_dirs(course, tmp_path)
    course_dir = plan["section_paths"]["entry"]
    les1_dir = plan["lesson_paths"]["201"]
    les1_mp3_candidates = list((les1_dir / "media").glob("*.mp3"))
    assert len(les1_mp3_candidates) == 1
    les1_mp3 = les1_mp3_candidates[0]
    assert les1_mp3.name.startswith("01_Практика энергодыхания")
    assert len(str(les1_mp3)) <= WINDOWS_MAX_PATH

    les2_dir = plan["lesson_paths"]["202"] / "media"
    assert (les2_dir / "02_Две аудиозаписи.mp3").is_file()
    assert (les2_dir / "02_Две аудиозаписи_2.mp3").is_file()

    assert (plan["lesson_paths"]["205"] / "media" / "05_Вторая аудиопрактика.mp3").is_file()
    assert (plan["lesson_paths"]["206"] / "media" / "Видео Kinescope.mp4").is_file()
    assert (plan["lesson_paths"]["208"] / "media" / "08_Заключительное аудио.mp3").is_file()

    joined_logs = "\n".join(logs)
    assert "58c8641a9f0b.mp3" in joined_logs
    assert str(les1_mp3) in joined_logs
    assert "встроенное видео не найдено" in joined_logs
    assert "медиа не найдено" in joined_logs
    assert "Индекс раздела:" in joined_logs
    assert (course_dir / "index.md").is_file()


def test_end_to_end_nested_hierarchy_text_media_and_indexes(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("getdump.crawler.course_parser.REQUEST_DELAY_SEC", 0.0)
    monkeypatch.setattr("getdump.downloader.orchestrator.REQUEST_DELAY_SEC", 0.0)

    pages = {
        "/teach/control/stream/view/id/1": """<!DOCTYPE html><html><body>
            <h1>Библиотека</h1>
            <a href="/teach/control/lesson/view?id=501">Хроники</a>
            <a href="/teach/control/training/view/id/10">МАЙ 2026</a>
        </body></html>""",
        "/teach/control/training/view/id/10": """<!DOCTYPE html><html><body>
            <h1>МАЙ 2026</h1>
            <a href="/teach/control/training/view/id/11">Основы</a>
            <a href="/teach/control/stream/view/id/12">Практики</a>
        </body></html>""",
        "/teach/control/training/view/id/11": """<!DOCTYPE html><html><body>
            <h1>Основы</h1>
            <a href="/teach/control/lesson/view?id=1101">Теория</a>
        </body></html>""",
        "/teach/control/stream/view/id/12": """<!DOCTYPE html><html><body>
            <h1>Практики</h1>
            <a href="/teach/control/course/view/id/121">Ежедневные</a>
            <a href="/teach/control/training/view/id/122">Музыка</a>
        </body></html>""",
        "/teach/control/course/view/id/121": """<!DOCTYPE html><html><body>
            <h1>Ежедневные</h1>
            <a href="/teach/control/lesson/view?id=1211">Утро</a>
        </body></html>""",
        "/teach/control/training/view/id/122": """<!DOCTYPE html><html><body>
            <h1>Музыка</h1>
            <a href="/teach/control/lesson/view?id=1221">Мелодия</a>
        </body></html>""",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in pages:
            return httpx.Response(200, text=pages[path])
        if "id=1221" in str(request.url):
            return httpx.Response(
                200,
                text='<div class="lesson-content"><p>Слушайте трек</p><audio src="/audio/track.mp3"></audio></div>',
            )
        if path == "/audio/track.mp3":
            return httpx.Response(200, headers={"Content-Type": "audio/mpeg"}, content=b"mp3-bytes")
        return httpx.Response(
            200,
            text='<div class="lesson-content"><p>Текст урока</p></div>',
        )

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

    selected = [les.id for les in course.iter_lessons()]
    assert selected == ["501", "1101", "1211", "1221"]

    text_report = run_text_download(client, course, selected, tmp_path)
    assert text_report.total_errors == 0
    assert text_report.lessons_written == 4

    class DummyYtdl:
        def __init__(self, opts: dict) -> None:
            pass

        def download(self, urls: list[str]) -> int:
            return 0

    media_report = run_media_download(
        client,
        course,
        selected,
        tmp_path,
        downloader=MediaDownloader(ytdl_cls=DummyYtdl),
    )
    assert media_report.total_errors == 0
    assert media_report.audio_files_written == 1

    root = tmp_path / "Библиотека"
    assert (root / "01_Библиотека" / "01_Хроники" / "урок.md").is_file()
    assert (root / "02_МАЙ 2026" / "01_Основы" / "01_Теория" / "урок.md").is_file()
    assert (
        root / "02_МАЙ 2026" / "02_Практики" / "01_Ежедневные" / "01_Утро" / "урок.md"
    ).is_file()
    music_dir = root / "02_МАЙ 2026" / "02_Практики" / "02_Музыка" / "01_Мелодия"
    assert (music_dir / "урок.md").is_file()
    assert (music_dir / "media" / "01_Мелодия.mp3").is_file()

    # Nested index.md files generated at every level with links to subsections and lessons
    may_index = (root / "02_МАЙ 2026" / "index.md").read_text(encoding="utf-8")
    assert "[01_Основы](01_Основы/index.md) (1 уроков)" in may_index
    assert "[02_Практики](02_Практики/index.md) (2 уроков)" in may_index

    practices_index = (root / "02_МАЙ 2026" / "02_Практики" / "index.md").read_text(
        encoding="utf-8"
    )
    assert "[01_Ежедневные](01_Ежедневные/index.md) (1 уроков)" in practices_index
    assert "[02_Музыка](02_Музыка/index.md) (1 уроков)" in practices_index

    manifest_text = (root / "структура.md").read_text(encoding="utf-8")
    assert "- Разделов: 6" in manifest_text
    assert "- Уроков: 4" in manifest_text
    assert "## 02_МАЙ 2026" in manifest_text
    assert "### 02_Практики" in manifest_text
    assert "#### 01_Ежедневные" in manifest_text
    assert "##### 01_Утро" in manifest_text


