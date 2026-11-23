"""Widget for rendering the course structure tree with checkboxes."""

import customtkinter as ctk


class CourseTreePanel(ctk.CTkScrollableFrame):
    """Panel displaying sections and lessons of the course with selection checkboxes."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_columnconfigure(0, weight=1)

        self.empty_label = ctk.CTkLabel(
            self,
            text="Дерево курса пусто.\nУкажите ссылку на курс, выполните вход и нажмите «2. Сканировать курс».",
            text_color="gray",
            font=ctk.CTkFont(size=13),
            justify="center",
        )
        self.empty_label.grid(row=0, column=0, pady=40, padx=20)
