"""Log panel widget for displaying progress and diagnostic messages."""

from datetime import datetime

import customtkinter as ctk


class LogPanel(ctk.CTkFrame):
    """Scrollable log output panel."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.title_label = ctk.CTkLabel(
            self,
            text="Лог событий:",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        )
        self.title_label.grid(row=0, column=0, sticky="w", padx=10, pady=(6, 2))

        self.textbox = ctk.CTkTextbox(
            self,
            wrap="word",
            font=ctk.CTkFont(family="Consolas", size=12),
            height=120,
        )
        self.textbox.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

        # Initial test line
        self.log("Приложение GetDump запущено и готово к работе.")

    def log(self, message: str) -> None:
        """Append a timestamped message to the log."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] {message}\n"
        self.textbox.configure(state="normal")
        self.textbox.insert("end", entry)
        self.textbox.configure(state="disabled")
        self.textbox.yview_moveto(1.0)
