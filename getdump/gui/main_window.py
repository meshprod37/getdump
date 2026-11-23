"""Main GUI window for GetDump."""

from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from getdump.config import DEFAULT_DOWNLOAD_DIR
from getdump.gui.course_tree import CourseTreePanel
from getdump.gui.log_panel import LogPanel


class MainWindow(ctk.CTk):
    """Main application window following §8 ARCHITECTURE.md layout."""

    def __init__(self):
        super().__init__()

        self.title("GetDump")
        self.geometry("820x680")
        self.minsize(720, 560)

        # Configure responsive grid
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)  # Course tree expands
        self.grid_rowconfigure(7, weight=0)  # Log panel fixed height

        self._init_header_inputs()
        self._init_step_controls()
        self._init_course_tree()
        self._init_download_controls()
        self._init_log_panel()

    def _init_header_inputs(self) -> None:
        """Initialize course link and download directory inputs."""
        inputs_frame = ctk.CTkFrame(self)
        inputs_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        inputs_frame.grid_columnconfigure(1, weight=1)

        # Course URL input
        url_label = ctk.CTkLabel(inputs_frame, text="Ссылка на курс:", anchor="w")
        url_label.grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))

        self.url_entry = ctk.CTkEntry(
            inputs_frame,
            placeholder_text="https://school.getcourse.ru/pl/teaching/...",
        )
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(8, 4))

        self.check_btn = ctk.CTkButton(
            inputs_frame,
            text="Проверить",
            width=90,
            state="disabled",
        )
        self.check_btn.grid(row=0, column=2, padx=(0, 10), pady=(8, 4))

        # Download directory input
        dir_label = ctk.CTkLabel(inputs_frame, text="Папка загрузки:", anchor="w")
        dir_label.grid(row=1, column=0, sticky="w", padx=10, pady=(4, 8))

        self.dir_entry = ctk.CTkEntry(inputs_frame)
        self.dir_entry.insert(0, str(DEFAULT_DOWNLOAD_DIR))
        self.dir_entry.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(4, 8))

        self.browse_btn = ctk.CTkButton(
            inputs_frame,
            text="Обзор…",
            width=90,
            command=self._on_browse_directory,
        )
        self.browse_btn.grid(row=1, column=2, padx=(0, 10), pady=(4, 8))

    def _init_step_controls(self) -> None:
        """Initialize step 1 (login) and step 2 (scan) controls."""
        steps_frame = ctk.CTkFrame(self)
        steps_frame.grid(row=1, column=0, sticky="ew", padx=14, pady=4)
        steps_frame.grid_columnconfigure(1, weight=1)

        # Step 1: Login
        self.login_btn = ctk.CTkButton(
            steps_frame,
            text="1. Открыть окно входа",
            state="disabled",
            width=180,
        )
        self.login_btn.grid(row=0, column=0, padx=10, pady=6, sticky="w")

        self.auth_status_label = ctk.CTkLabel(
            steps_frame,
            text="статус входа: ● не выполнен",
            text_color="gray",
            anchor="w",
        )
        self.auth_status_label.grid(row=0, column=1, padx=10, pady=6, sticky="w")

        # Step 2: Scan
        self.scan_btn = ctk.CTkButton(
            steps_frame,
            text="2. Сканировать курс",
            state="disabled",
            width=180,
        )
        self.scan_btn.grid(row=1, column=0, padx=10, pady=(0, 6), sticky="w")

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

        self.tree_panel = CourseTreePanel(self)
        self.tree_panel.grid(row=4, column=0, sticky="nsew", padx=14, pady=2)

    def _init_download_controls(self) -> None:
        """Initialize step 3 download button and progress indicators."""
        download_frame = ctk.CTkFrame(self)
        download_frame.grid(row=5, column=0, sticky="ew", padx=14, pady=6)
        download_frame.grid_columnconfigure(1, weight=1)

        self.download_btn = ctk.CTkButton(
            download_frame,
            text="3. Скачать выбранное",
            state="disabled",
            width=180,
        )
        self.download_btn.grid(row=0, column=0, padx=10, pady=8, sticky="w")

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

    def _on_browse_directory(self) -> None:
        """Open a directory selection dialog and update the input field."""
        selected_dir = filedialog.askdirectory(
            initialdir=self.dir_entry.get() or str(DEFAULT_DOWNLOAD_DIR),
            title="Выберите папку для сохранения курса",
        )
        if selected_dir:
            self.dir_entry.delete(0, "end")
            self.dir_entry.insert(0, str(Path(selected_dir)))
            self.log_panel.log(f"Выбрана папка сохранения: {selected_dir}")
