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


def _build_section_tree_node(section: Section, parent_id: str | None = None) -> TreeNode:
    """Recursively convert a Section and its subsections/lessons into a TreeNode."""
    section_node = TreeNode(
        id=section.id,
        title=section.title,
        node_type="section",
        checked=True,
        order=section.order,
        parent_id=parent_id,
        section=section,
    )

    for child in section.iter_children():
        if isinstance(child, Lesson):
            section_node.children.append(
                TreeNode(
                    id=child.id,
                    title=child.title,
                    node_type="lesson",
                    checked=True,
                    order=child.order,
                    parent_id=section.id,
                    lesson=child,
                )
            )
        else:
            section_node.children.append(_build_section_tree_node(child, parent_id=section.id))

    return section_node


def build_tree_data(course: Course) -> list[TreeNode]:
    """Convert a Course data model into a nested tree structure for UI presentation.

    Pure function with no GUI/Tk dependencies, easily testable with pytest.
    All nodes have checked=True by default.
    Preserves exact section, subsection, and lesson ordering.
    """
    return [
        _build_section_tree_node(section)
        for section in sorted(course.sections, key=lambda s: s.order)
    ]


def _count_tree_lessons(node: TreeNode) -> int:
    """Count total lesson descendants in *node*."""
    if node.node_type == "lesson":
        return 1
    return sum(_count_tree_lessons(child) for child in node.children)


def format_section_label(section_node: TreeNode) -> str:
    """Format section checkbox label with zero-padded order, title, and lesson count."""
    return f"{section_node.order:02d}. {section_node.title} ({_count_tree_lessons(section_node)})"


class CourseTreePanel(ctk.CTkScrollableFrame):
    """Panel displaying sections and lessons of the course with selection checkboxes."""

    def __init__(self, master, on_selection_change: Callable[[], None] | None = None, **kwargs):
        super().__init__(master, **kwargs)

        self.grid_columnconfigure(0, weight=1)
        self.on_selection_change = on_selection_change

        self._tree_data: list[TreeNode] = []
        self._section_nodes: dict[str, TreeNode] = {}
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
        """Populate the tree panel with nested section and lesson checkboxes."""
        self._tree_data = tree_nodes

        # Clear existing widgets
        for widget in self._widgets:
            widget.destroy()
        self._widgets.clear()
        self._section_nodes.clear()
        self._section_vars.clear()
        self._lesson_vars.clear()

        if not tree_nodes:
            self.empty_label.grid(row=0, column=0, pady=40, padx=20)
            if self.on_selection_change:
                self.on_selection_change()
            return

        self.empty_label.grid_forget()

        current_row = 0

        def _render_nodes(nodes: list[TreeNode], depth: int) -> None:
            nonlocal current_row
            left_pad = 10 + depth * 26
            for node in nodes:
                if node.node_type == "section":
                    self._section_nodes[node.id] = node
                    sec_var = ctk.BooleanVar(value=node.checked)
                    self._section_vars[node.id] = sec_var

                    sec_checkbox = ctk.CTkCheckBox(
                        self,
                        text=format_section_label(node),
                        font=ctk.CTkFont(size=13 if depth == 0 else 12, weight="bold"),
                        variable=sec_var,
                        command=lambda s_id=node.id: self._on_section_toggled(s_id),
                    )
                    sec_checkbox.grid(
                        row=current_row,
                        column=0,
                        sticky="w",
                        padx=(left_pad, 10),
                        pady=(8, 2) if depth == 0 else 2,
                    )
                    self._widgets.append(sec_checkbox)
                    current_row += 1
                    _render_nodes(node.children, depth + 1)
                else:
                    les_var = ctk.BooleanVar(value=node.checked)
                    self._lesson_vars[node.id] = les_var

                    les_checkbox = ctk.CTkCheckBox(
                        self,
                        text=f"{node.order:02d}. {node.title}",
                        font=ctk.CTkFont(size=12),
                        variable=les_var,
                        command=lambda p_id=node.parent_id: self._on_lesson_toggled(p_id),
                    )
                    les_checkbox.grid(
                        row=current_row,
                        column=0,
                        sticky="w",
                        padx=(left_pad, 10),
                        pady=2,
                    )
                    self._widgets.append(les_checkbox)
                    current_row += 1

        _render_nodes(tree_nodes, depth=0)

        if self.on_selection_change:
            self.on_selection_change()

    def _set_subtree_checked(self, node: TreeNode, is_checked: bool) -> None:
        """Recursively set checkbox state for *node* and all descendants."""
        if node.node_type == "section":
            sec_var = self._section_vars.get(node.id)
            if sec_var is not None:
                sec_var.set(is_checked)
            for child in node.children:
                self._set_subtree_checked(child, is_checked)
        else:
            les_var = self._lesson_vars.get(node.id)
            if les_var is not None:
                les_var.set(is_checked)

    def _update_ancestors_checked(self, section_id: str | None) -> None:
        """Walk up ancestor sections and sync each checkbox to its children's states."""
        curr_id = section_id
        while curr_id is not None:
            sec_node = self._section_nodes.get(curr_id)
            sec_var = self._section_vars.get(curr_id)
            if sec_node is None or sec_var is None:
                break
            child_states: list[bool] = []
            for child in sec_node.children:
                if child.node_type == "section":
                    child_var = self._section_vars.get(child.id)
                else:
                    child_var = self._lesson_vars.get(child.id)
                if child_var is not None:
                    child_states.append(child_var.get())
            if child_states:
                sec_var.set(all(child_states))
            curr_id = sec_node.parent_id

    def _on_section_toggled(self, section_id: str) -> None:
        """When section checkbox is toggled, cascade to descendants and sync ancestors."""
        sec_var = self._section_vars.get(section_id)
        sec_node = self._section_nodes.get(section_id)
        if sec_var is None or sec_node is None:
            return

        is_checked = sec_var.get()
        for child in sec_node.children:
            self._set_subtree_checked(child, is_checked)
        self._update_ancestors_checked(sec_node.parent_id)

        if self.on_selection_change:
            self.on_selection_change()

    def _on_lesson_toggled(self, section_id: str | None) -> None:
        """When a lesson is toggled, update its ancestor section checkbox states."""
        self._update_ancestors_checked(section_id)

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

        def _collect(nodes: list[TreeNode]) -> None:
            for node in nodes:
                if node.node_type == "lesson":
                    if node.id in selected_ids and node.lesson is not None:
                        result.append(node.lesson)
                else:
                    _collect(node.children)

        _collect(self._tree_data)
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
