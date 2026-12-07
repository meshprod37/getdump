"""Main GUI window for GetDump."""

import logging
import queue
import threading
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
import httpx

import getdump
from getdump.auth.session import (
    build_session,
    check_auth,
    extract_base_domain,
    load_cookies,
    open_login_window,
)
from getdump.config import COOKIE_FILE_PATH, DEFAULT_DOWNLOAD_DIR
from getdump.crawler.course_parser import scan_course
from getdump.crawler.models import Course
from getdump.downloader.orchestrator import run_media_download, run_text_download
from getdump.gui.course_tree import CourseTreePanel, build_tree_data
from getdump.gui.log_panel import LogPanel
from getdump.gui.shortcuts import install_editing_shortcuts

logger = logging.getLogger(__name__)


def format_window_title() -> str:
    """Return the main window title using getdump.__version__ as single source of truth."""
    return f"GetDump v{getdump.format_version(getdump.__version__)}"


class MainWindow(ctk.CTk):
    """Main application window following §8 ARCHITECTURE.md layout."""

    def __init__(self):
        super().__init__()

        self.title(format_window_title())
        self.geometry("860x720")
        self.minsize(740, 580)

        # Queue for thread-safe worker communication
        self.queue: queue.Queue = queue.Queue()
        self._worker_thread: threading.Thread | None = None
        self._is_working: bool = False

        # Current session and scanned course state
        self._session: httpx.Client | None = None
        self._current_course: Course | None = None

        # Configure responsive grid
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)  # Course tree expands
        self.grid_rowconfigure(7, weight=0)  # Log panel fixed height

        self._init_header_inputs()
        self._init_step_controls()
        self._init_course_tree()
        self._init_download_controls()
        self._init_log_panel()
        install_editing_shortcuts(self)

    def _init_header_inputs(self) -> None:
        """Initialize course link, download directory, and cookies.txt file inputs."""
        inputs_frame = ctk.CTkFrame(self)
        inputs_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        inputs_frame.grid_columnconfigure(1, weight=1)

        # 1. Course URL input
        url_label = ctk.CTkLabel(inputs_frame, text="Ссылка на курс / урок:", anchor="w")
        url_label.grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))

        self.url_entry = ctk.CTkEntry(
            inputs_frame,
            placeholder_text="https://school.getcourse.ru/teach/control/lesson/view?id=...",
        )
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(8, 4))

        self.check_btn = ctk.CTkButton(
            inputs_frame,
            text="Проверить",
            width=90,
            state="disabled",
        )
        self.check_btn.grid(row=0, column=2, padx=(0, 10), pady=(8, 4))

        # 2. Download directory input
        dir_label = ctk.CTkLabel(inputs_frame, text="Папка загрузки:", anchor="w")
        dir_label.grid(row=1, column=0, sticky="w", padx=10, pady=4)

        self.dir_entry = ctk.CTkEntry(inputs_frame)
        self.dir_entry.insert(0, str(DEFAULT_DOWNLOAD_DIR))
        self.dir_entry.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=4)

        self.browse_dir_btn = ctk.CTkButton(
            inputs_frame,
            text="Обзор…",
            width=90,
            command=self._on_browse_directory,
        )
        self.browse_dir_btn.grid(row=1, column=2, padx=(0, 10), pady=4)

        # 3. Cookies.txt input (optional)
        cookie_label = ctk.CTkLabel(
            inputs_frame,
            text="Файл cookies.txt (необязательно):",
            anchor="w",
        )
        cookie_label.grid(row=2, column=0, sticky="w", padx=10, pady=(4, 8))

        self.cookie_entry = ctk.CTkEntry(
            inputs_frame,
            placeholder_text="Оставьте пустым для входа через окно браузера",
        )
        if COOKIE_FILE_PATH.is_file():
            self.cookie_entry.insert(0, str(COOKIE_FILE_PATH))
        self.cookie_entry.grid(row=2, column=1, sticky="ew", padx=(0, 8), pady=(4, 8))

        self.browse_cookie_btn = ctk.CTkButton(
            inputs_frame,
            text="Обзор…",
            width=90,
            command=self._on_browse_cookies,
        )
        self.browse_cookie_btn.grid(row=2, column=2, padx=(0, 10), pady=(4, 8))

    def _init_step_controls(self) -> None:
        """Initialize step 1 (login & scan), step 2 (download text), and status labels."""
        steps_frame = ctk.CTkFrame(self)
        steps_frame.grid(row=1, column=0, sticky="ew", padx=14, pady=4)
        steps_frame.grid_columnconfigure(1, weight=1)

        # Step 1: Login and scan
        self.login_btn = ctk.CTkButton(
            steps_frame,
            text="1. Войти и просканировать",
            state="normal",
            width=210,
            command=self._on_start_login_scan,
        )
        self.login_btn.grid(row=0, column=0, padx=10, pady=6, sticky="w")

        self.auth_status_label = ctk.CTkLabel(
            steps_frame,
            text="статус входа: ● не выполнен",
            text_color="gray",
            anchor="w",
        )
        self.auth_status_label.grid(row=0, column=1, padx=10, pady=6, sticky="w")

        # Step 2: Download text and attachments (enabled when lessons are selected)
        self.download_text_btn = ctk.CTkButton(
            steps_frame,
            text="2. Скачать текст и вложения",
            state="disabled",
            width=210,
            command=self._on_start_text_download,
        )
        self.download_text_btn.grid(row=1, column=0, padx=10, pady=(0, 6), sticky="w")

        self.scan_status_label = ctk.CTkLabel(
            steps_frame,
            text="найдено: 0 разделов, 0 уроков",
            text_color="gray",
            anchor="w",
        )
        self.scan_status_label.grid(row=1, column=1, padx=10, pady=(0, 6), sticky="w")

    def _init_course_tree(self) -> None:
        """Initialize course tree display panel."""
        tree_label = ctk.CTkLabel(
            self,
            text="Дерево курса (☐/☑ выбор уроков для скачивания):",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        )
        tree_label.grid(row=3, column=0, sticky="w", padx=16, pady=(6, 2))

        self.tree_panel = CourseTreePanel(
            self,
            on_selection_change=self._update_download_button_state,
        )
        self.tree_panel.grid(row=4, column=0, sticky="nsew", padx=14, pady=2)

    def _init_download_controls(self) -> None:
        """Initialize step 3 download button and progress indicators."""
        download_frame = ctk.CTkFrame(self)
        download_frame.grid(row=5, column=0, sticky="ew", padx=14, pady=6)
        download_frame.grid_columnconfigure(1, weight=1)

        self.download_media_btn = ctk.CTkButton(
            download_frame,
            text="3. Скачать медиа",
            state="disabled",
            width=210,
            command=self._on_start_media_download,
        )
        self.download_media_btn.grid(row=0, column=0, padx=10, pady=8, sticky="w")

        self.progress_label = ctk.CTkLabel(
            download_frame,
            text="0/0 уроков (ожидание запуска)",
            text_color="gray",
            anchor="w",
        )
        self.progress_label.grid(row=0, column=1, padx=10, pady=8, sticky="w")

        self.progress_bar = ctk.CTkProgressBar(download_frame)
        self.progress_bar.set(0.0)
        self.progress_bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))

    def _init_log_panel(self) -> None:
        """Initialize bottom log output panel."""
        self.log_panel = LogPanel(self)
        self.log_panel.grid(row=7, column=0, sticky="ew", padx=14, pady=(2, 10))

    def _update_download_button_state(self) -> None:
        """Update the enabled/disabled state of the download buttons."""
        can_download = bool(
            self._current_course
            and self.tree_panel.has_selected_lessons()
            and not self._is_working
        )
        state = "normal" if can_download else "disabled"
        self.download_text_btn.configure(state=state)
        self.download_media_btn.configure(state=state)

    def _on_browse_directory(self) -> None:
        """Open a directory selection dialog and update download directory input."""
        selected_dir = filedialog.askdirectory(
            initialdir=self.dir_entry.get() or str(DEFAULT_DOWNLOAD_DIR),
            title="Выберите папку для сохранения курса",
        )
        if selected_dir:
            self.dir_entry.delete(0, "end")
            self.dir_entry.insert(0, str(Path(selected_dir)))
            self.log_panel.log(f"Выбрана папка сохранения: {selected_dir}")

    def _on_browse_cookies(self) -> None:
        """Open a file selection dialog for cookies.txt."""
        initial_dir = str(COOKIE_FILE_PATH.parent) if COOKIE_FILE_PATH.parent.exists() else str(Path.home())
        selected_file = filedialog.askopenfilename(
            initialdir=initial_dir,
            title="Выберите файл cookies.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if selected_file:
            self.cookie_entry.delete(0, "end")
            self.cookie_entry.insert(0, str(Path(selected_file)))
            self.log_panel.log(f"Выбран файл cookies: {selected_file}")

    def _on_start_login_scan(self) -> None:
        """Handle click on '1. Войти и просканировать' in a non-blocking background thread."""
        if self._is_working:
            return

        url = self.url_entry.get().strip()
        cookie_path = self.cookie_entry.get().strip()

        if not url:
            self.log_panel.log("Ошибка: укажите ссылку на курс или урок.")
            return

        if cookie_path and not Path(cookie_path).is_file():
            self.log_panel.log(f"Ошибка: файл cookies.txt не найден по пути: '{cookie_path}'")
            self.auth_status_label.configure(
                text="статус входа: ● Не авторизован — проверьте cookies.txt",
                text_color="#e74c3c",
            )
            return

        self._is_working = True
        self.login_btn.configure(state="disabled")
        self.download_text_btn.configure(state="disabled")
        self.download_media_btn.configure(state="disabled")
        initial_status = (
            "статус входа: ● проверка..."
            if cookie_path
            else "статус входа: ● Открыто окно входа…"
        )
        self.auth_status_label.configure(
            text=initial_status,
            text_color="#f39c12",
        )
        self.log_panel.log(f"Запуск входа и сканирования для: {url}")

        self._worker_thread = threading.Thread(
            target=self._run_scan_worker,
            args=(url, cookie_path),
            daemon=True,
        )
        self._worker_thread.start()
        self.after(50, self._process_queue)

    def _run_scan_worker(self, url: str, cookie_path: str) -> None:
        """Worker executing in background thread; communicates strictly via self.queue."""
        try:
            base_domain = extract_base_domain(url)
            if not base_domain:
                self.queue.put(("log", "Ошибка: не удалось определить базовый домен из ссылки."))
                self.queue.put(("auth_result", False, "Неверный формат ссылки"))
                return

            self.queue.put(("log", f"Базовый домен: {base_domain}"))

            if cookie_path:
                self.queue.put(("log", f"Чтение cookies из файла: {cookie_path}"))
                cookies = load_cookies(cookie_path)
                if not cookies:
                    self.queue.put(("log", "Предупреждение: в файле cookies не найдено записей."))
                    self.queue.put(("auth_result", False, "Не авторизован — проверьте cookies.txt"))
                    return

                self.queue.put(("log", f"Загружено {len(cookies)} cookies."))
                session = build_session(cookies, base_domain)
            else:
                self.queue.put(("log", f"Открыто окно входа для: {base_domain}"))
                login_res = open_login_window(base_domain)
                if not login_res.ok or login_res.client is None:
                    self.queue.put(("log", f"Вход через окно не выполнен: {login_res.detail}"))
                    self.queue.put(("auth_result", False, login_res.detail))
                    return
                session = login_res.client

            self.queue.put(("log", "Проверка авторизации на сервере..."))
            auth_res = check_auth(
                session,
                failure_detail=(
                    "Не авторизован — проверьте cookies.txt"
                    if cookie_path
                    else "Вход не завершён — авторизация не подтверждена"
                ),
            )

            if not auth_res.ok:
                self.queue.put(("log", f"Проверка входа не пройдена: {auth_res.detail}"))
                self.queue.put(("auth_result", False, auth_res.detail))
                return

            self.queue.put(("log", f"{auth_res.detail}"))
            self.queue.put(("auth_result", True, auth_res.detail))

            # Proceed to scanning
            self.queue.put(("log", f"Сканирование структуры курса: {url}"))
            course = scan_course(
                session,
                url,
                log_cb=lambda msg: self.queue.put(("log", msg)),
            )

            total_sections = course.count_sections()
            total_lessons = course.count_lessons()
            self.queue.put(
                (
                    "log",
                    f"Сканирование завершено: '{course.title}', "
                    f"найдено: {total_sections} разделов, {total_lessons} уроков.",
                )
            )
            self.queue.put(("scan_result", course, session))

        except Exception as exc:
            logger.exception("Unexpected error in scan worker: %s", exc)
            self.queue.put(("log", f"Ошибка: {exc}"))
            self.queue.put(("auth_result", False, f"Ошибка сети: {exc}"))
        finally:
            self.queue.put(("scan_finished", None))

    def _on_start_text_download(self) -> None:
        """Handle click on '2. Скачать текст' in a non-blocking background thread."""
        if self._is_working:
            return

        if not self._current_course:
            self.log_panel.log("Ошибка: курс не просканирован.")
            return

        selected_ids = self.tree_panel.get_selected_lesson_ids()
        if not selected_ids:
            self.log_panel.log("Предупреждение: не выбрано ни одного урока для скачивания.")
            return

        output_dir = Path(self.dir_entry.get().strip() or DEFAULT_DOWNLOAD_DIR)

        self._is_working = True
        self.login_btn.configure(state="disabled")
        self.download_text_btn.configure(state="disabled")
        self.download_media_btn.configure(state="disabled")
        self.progress_bar.set(0.0)
        self.progress_label.configure(
            text=f"0/{len(selected_ids)} уроков (запуск скачивания текста...)"
        )
        self.log_panel.log(
            f"Запуск скачивания текста: {len(selected_ids)} уроков в '{output_dir}'"
        )

        self._worker_thread = threading.Thread(
            target=self._run_download_worker,
            args=(selected_ids, output_dir),
            daemon=True,
        )
        self._worker_thread.start()
        self.after(50, self._process_queue)

    def _run_download_worker(self, selected_ids: list[str], output_dir: Path) -> None:
        """Worker executing text download in background thread."""
        try:
            client = self._session or httpx.Client(follow_redirects=True)

            def progress_callback(cur: int, tot: int, title: str) -> None:
                self.queue.put(("download_progress", cur, tot, title))

            report = run_text_download(
                client=client,
                course=self._current_course,
                selected_lesson_ids=selected_ids,
                output_root=output_dir,
                progress_cb=progress_callback,
            )
            self.queue.put(("download_finished", report))

        except Exception as exc:
            logger.exception("Unexpected error in download worker: %s", exc)
            self.queue.put(("log", f"Ошибка при скачивании текста: {exc}"))
        finally:
            self.queue.put(("download_done_signal", None))

    def _on_start_media_download(self) -> None:
        """Handle click on '3. Скачать медиа' in a non-blocking background thread."""
        if self._is_working:
            return

        if not self._current_course:
            self.log_panel.log("Ошибка: курс не просканирован.")
            return

        selected_ids = self.tree_panel.get_selected_lesson_ids()
        if not selected_ids:
            self.log_panel.log("Предупреждение: не выбрано ни одного урока для скачивания медиа.")
            return

        output_dir = Path(self.dir_entry.get().strip() or DEFAULT_DOWNLOAD_DIR)
        cookie_path = self.cookie_entry.get().strip()

        self._is_working = True
        self.login_btn.configure(state="disabled")
        self.download_text_btn.configure(state="disabled")
        self.download_media_btn.configure(state="disabled")
        self.progress_bar.set(0.0)
        self.progress_label.configure(
            text=f"0/{len(selected_ids)} уроков (запуск скачивания медиа...)"
        )
        self.log_panel.log(
            f"Запуск скачивания медиа: {len(selected_ids)} уроков в '{output_dir}'"
        )

        self._worker_thread = threading.Thread(
            target=self._run_media_worker,
            args=(selected_ids, output_dir, cookie_path),
            daemon=True,
        )
        self._worker_thread.start()
        self.after(50, self._process_queue)

    def _run_media_worker(
        self, selected_ids: list[str], output_dir: Path, cookie_path: str
    ) -> None:
        """Worker executing media download in background thread."""
        try:
            client = self._session or httpx.Client(follow_redirects=True)

            def progress_callback(cur: int, tot: int, lesson_title: str, file_title: str) -> None:
                self.queue.put(("media_progress", cur, tot, lesson_title, file_title))

            def log_callback(msg: str) -> None:
                self.queue.put(("log", msg))

            report = run_media_download(
                client=client,
                course=self._current_course,
                selected_lesson_ids=selected_ids,
                output_root=output_dir,
                cookiefile=cookie_path or None,
                progress_cb=progress_callback,
                log_cb=log_callback,
            )
            self.queue.put(("media_finished", report))

        except Exception as exc:
            logger.exception("Unexpected error in media download worker: %s", exc)
            self.queue.put(("log", f"Ошибка при скачивании медиа: {exc}"))
        finally:
            self.queue.put(("media_done_signal", None))

    def _process_queue(self) -> None:
        """Process messages from background workers on the Tkinter main thread."""
        finished = False
        while True:
            try:
                event_type, *payload = self.queue.get_nowait()
            except queue.Empty:
                break

            if event_type == "log":
                msg = payload[0] if payload else ""
                self.log_panel.log(str(msg))

            elif event_type == "auth_result":
                ok = payload[0] if payload else False
                detail = payload[1] if len(payload) > 1 else ""

                if ok:
                    self.auth_status_label.configure(
                        text="статус входа: ● Вход выполнен",
                        text_color="#2ecc71",
                    )
                elif any(
                    marker in str(detail)
                    for marker in (
                        "Ошибка сети",
                        "Вход не завершён",
                        "Окно входа",
                        "окно входа",
                        "WebView2",
                        "pywebview",
                        "дисплея",
                    )
                ):
                    self.auth_status_label.configure(
                        text=f"статус входа: ● {detail}",
                        text_color="#e74c3c",
                    )
                else:
                    self.auth_status_label.configure(
                        text="статус входа: ● Не авторизован — проверьте cookies.txt",
                        text_color="#e74c3c",
                    )

            elif event_type == "scan_result":
                course = payload[0]
                session = payload[1] if len(payload) > 1 else None
                self._current_course = course
                if session is not None:
                    self._session = session

                total_sections = course.count_sections()
                total_lessons = course.count_lessons()
                self.scan_status_label.configure(
                    text=f"найдено: {total_sections} разделов, {total_lessons} уроков",
                    text_color="#2ecc71" if total_lessons > 0 else "gray",
                )
                tree_data = build_tree_data(course)
                self.tree_panel.populate(tree_data)
                self._update_download_button_state()

            elif event_type == "download_progress":
                cur, tot, title = payload
                ratio = cur / tot if tot > 0 else 0.0
                self.progress_bar.set(ratio)
                self.progress_label.configure(text=f"{cur}/{tot} уроков: {title}")
                self.log_panel.log(f"[{cur}/{tot}] Скачан текст: {title}")

            elif event_type == "download_finished":
                report = payload[0]
                status_summary = (
                    f"Готово: {report.lessons_written} уроков, "
                    f"{report.polls_written} опросов, "
                    f"{report.quizzes_written} тестов, "
                    f"{report.attachments_written} вложений, "
                    f"{report.total_errors} ошибок"
                )
                self.progress_label.configure(text=status_summary)
                self.log_panel.log(f"Загрузка текста и вложений завершена! {status_summary}")
                for p in report.downloaded:
                    self.log_panel.log(f"  Сохранено: {p}")
                for lesson_title, err in report.errors:
                    self.log_panel.log(f"  Ошибка в '{lesson_title}': {err}")
                if getattr(report, "manifest_path", None):
                    self.log_panel.log(f"Манифест: {report.manifest_path}")

            elif event_type == "media_progress":
                cur, tot, lesson_title, file_title = payload
                ratio = cur / tot if tot > 0 else 0.0
                self.progress_bar.set(ratio)
                if file_title:
                    self.progress_label.configure(
                        text=f"{cur}/{tot} уроков: {lesson_title} — {file_title}"
                    )
                    self.log_panel.log(f"[{cur}/{tot}] Скачивание медиа ({lesson_title}): {file_title}")
                else:
                    self.progress_label.configure(text=f"{cur}/{tot} уроков: {lesson_title}")
                    self.log_panel.log(f"[{cur}/{tot}] Обработка медиа: {lesson_title}")

            elif event_type == "media_finished":
                report = payload[0]
                status_summary = (
                    f"Медиа готово: {report.total_downloaded} скачано, "
                    f"{report.total_skipped} пропущено, "
                    f"{report.total_errors} ошибок"
                )
                self.progress_label.configure(text=status_summary)
                self.log_panel.log(f"Загрузка медиа завершена! {status_summary}")
                for p in report.downloaded:
                    self.log_panel.log(f"  Скачано: {p}")
                for p in report.skipped:
                    self.log_panel.log(f"  Пропущено (уже существует): {p}")
                for lesson_title, err in report.errors:
                    self.log_panel.log(f"  Ошибка в '{lesson_title}': {err}")
                if getattr(report, "manifest_path", None):
                    self.log_panel.log(f"Манифест: {report.manifest_path}")

            elif event_type in ("scan_finished", "download_done_signal", "media_done_signal"):
                finished = True
                self._is_working = False
                self.login_btn.configure(state="normal")
                self._update_download_button_state()

        if not finished and self._worker_thread and self._worker_thread.is_alive():
            self.after(50, self._process_queue)
        elif not finished and not self.queue.empty():
            self.after(50, self._process_queue)
        elif finished:
            self._is_working = False
            self.login_btn.configure(state="normal")
            self._update_download_button_state()
