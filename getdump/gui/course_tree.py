"""Widget and data builder for the course structure tree with checkboxes."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import customtkinter as ctk

from getdump.crawler.models import Course, Lesson, Section

logger = logging.getLogger(__name__)


@dataclass
class TreeNode:
    """Tree node representing either a section or a lesson in the UI."""

    id: str
    title: str
    node_type: Literal["section", "lesson"]
    checked: bool = True
    order: int = 1
    parent_id: str | None = None
    children: list["TreeNode"] = field(default_factory=list)
    lesson: Lesson | None = None
    section: Section | None = None


def build_tree_data(course: Course) -> list[TreeNode]:
    """Convert a Course data model into a tree structure for UI presentation.

    Pure function with no GUI/Tk dependencies, easily testable with pytest.
    All nodes have checked=True by default.
    Preserves exact section and lesson ordering.
    """
    tree_nodes: list[TreeNode] = []

    for section in sorted(course.sections, key=lambda s: s.order):
        section_node = TreeNode(
            id=section.id,
            title=section.title,
            node_type="section",
            checked=True,
            order=section.order,
            section=section,
        )

        for lesson in sorted(section.lessons, key=lambda les: les.order):
            lesson_node = TreeNode(
                id=lesson.id,
                title=lesson.title,
                node_type="lesson",
                checked=True,
                order=lesson.order,
                parent_id=section.id,
                lesson=lesson,
            )
            section_node.children.append(lesson_node)

        tree_nodes.append(section_node)

    return tree_nodes


def format_section_label(section_node: TreeNode) -> str:
    """Format section checkbox label with zero-padded order, title, and lesson count."""
    return f"{section_node.order:02d}. {section_node.title} ({len(section_node.children)})"


class CourseTreePanel(ctk.CTkScrollableFrame):
    """Panel displaying sections and lessons of the course with selection checkboxes."""

    def __init__(self, master, on_selection_change: Callable[[], None] | None = None, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_columnconfigure(0, weight=1)
        self.on_selection_change = on_selection_change

        self._tree_data: list[TreeNode] = []
        self._section_vars: dict[str, ctk.BooleanVar] = {}
        self._lesson_vars: dict[str, ctk.BooleanVar] = {}
        self._widgets: list[ctk.CTkBaseClass] = []

        self.empty_label = ctk.CTkLabel(
            self,
            text="Дерево курса пусто.\nУкажите ссылку на курс, выберите файл cookies.txt и нажмите «1. Войти и просканировать».",
            text_color="gray",
            font=ctk.CTkFont(size=13),
            justify="center",
        )
        self.empty_label.grid(row=0, column=0, pady=40, padx=20)

    def populate(self, tree_nodes: list[TreeNode]) -> None:
        """Populate the tree panel with section and lesson checkboxes."""
        self._tree_data = tree_nodes

        # Clear existing widgets
        for widget in self._widgets:
            widget.destroy()
        self._widgets.clear()
        self._section_vars.clear()
        self._lesson_vars.clear()

        if not tree_nodes:
            self.empty_label.grid(row=0, column=0, pady=40, padx=20)
            if self.on_selection_change:
                self.on_selection_change()
            return

        self.empty_label.grid_forget()

        current_row = 0
        for section_node in tree_nodes:
            sec_var = ctk.BooleanVar(value=section_node.checked)
            self._section_vars[section_node.id] = sec_var

            sec_checkbox = ctk.CTkCheckBox(
                self,
                text=format_section_label(section_node),
                font=ctk.CTkFont(size=13, weight="bold"),
                variable=sec_var,
                command=lambda s_id=section_node.id: self._on_section_toggled(s_id),
            )
            sec_checkbox.grid(row=current_row, column=0, sticky="w", padx=10, pady=(8, 2))
            self._widgets.append(sec_checkbox)
            current_row += 1

            for lesson_node in section_node.children:
                les_var = ctk.BooleanVar(value=lesson_node.checked)
                self._lesson_vars[lesson_node.id] = les_var

                les_checkbox = ctk.CTkCheckBox(
                    self,
                    text=f"{lesson_node.order:02d}. {lesson_node.title}",
                    font=ctk.CTkFont(size=12),
                    variable=les_var,
                    command=lambda s_id=section_node.id: self._on_lesson_toggled(s_id),
                )
                les_checkbox.grid(row=current_row, column=0, sticky="w", padx=(36, 10), pady=2)
                self._widgets.append(les_checkbox)
                current_row += 1

        if self.on_selection_change:
            self.on_selection_change()

    def _on_section_toggled(self, section_id: str) -> None:
        """When section checkbox is toggled, update all its child lessons."""
        sec_var = self._section_vars.get(section_id)
        if sec_var is None:
            return

        is_checked = sec_var.get()
        for sec in self._tree_data:
            if sec.id == section_id:
                for child in sec.children:
                    les_var = self._lesson_vars.get(child.id)
                    if les_var is not None:
                        les_var.set(is_checked)
                break

        if self.on_selection_change:
            self.on_selection_change()

    def _on_lesson_toggled(self, section_id: str) -> None:
        """When a lesson is toggled, update the parent section checkbox state."""
        sec_var = self._section_vars.get(section_id)
        if sec_var is None:
            return

        for sec in self._tree_data:
            if sec.id == section_id:
                child_states = [
                    self._lesson_vars[child.id].get()
                    for child in sec.children
                    if child.id in self._lesson_vars
                ]
                if child_states:
                    sec_var.set(all(child_states))
                break

        if self.on_selection_change:
            self.on_selection_change()

    def has_selected_lessons(self) -> bool:
        """Return True if at least one lesson checkbox is currently checked."""
        return any(var.get() for var in self._lesson_vars.values())

    def get_selected_lesson_ids(self) -> list[str]:
        """Return IDs of all currently checked lessons."""
        return [
            lesson_id
            for lesson_id, var in self._lesson_vars.items()
            if var.get()
        ]

    def get_selected_lessons(self) -> list[Lesson]:
        """Return Lesson objects of all currently checked lessons."""
        selected_ids = set(self.get_selected_lesson_ids())
        result: list[Lesson] = []
        for sec in self._tree_data:
            for child in sec.children:
                if child.id in selected_ids and child.lesson is not None:
                    result.append(child.lesson)
        return result

    def select_all(self) -> None:
        """Check all sections and lessons."""
        for var in self._section_vars.values():
            var.set(True)
        for var in self._lesson_vars.values():
            var.set(True)
        if self.on_selection_change:
            self.on_selection_change()

    def deselect_all(self) -> None:
        """Uncheck all sections and lessons."""
        for var in self._section_vars.values():
            var.set(False)
        for var in self._lesson_vars.values():
            var.set(False)
        if self.on_selection_change:
            self.on_selection_change()
