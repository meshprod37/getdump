"""Directory layout planning for nested courses, sections, and lessons."""

from dataclasses import dataclass, field
from pathlib import Path

from getdump.config import PATH_FILE_RESERVE, WINDOWS_MAX_PATH
from getdump.crawler.models import Course, Lesson, Section
from getdump.downloader.naming import (
    format_numbered_name,
    resolve_collision_within_limit,
    sanitize_name,
    truncate_name,
)


@dataclass
class _PlanNode:
    """Internal tree node used to compute path-length budgets before resolving names."""

    node_type: str
    obj: Course | Section | Lesson
    raw_name: str
    children: list["_PlanNode"] = field(default_factory=list)
    max_len: int | None = None


def _build_section_plan_node(section: Section) -> _PlanNode:
    node = _PlanNode(
        node_type="section",
        obj=section,
        raw_name=format_numbered_name(section.order, section.title),
    )
    for child in section.iter_children():
        if isinstance(child, Lesson):
            node.children.append(
                _PlanNode(
                    node_type="lesson",
                    obj=child,
                    raw_name=format_numbered_name(child.order, child.title),
                )
            )
        else:
            node.children.append(_build_section_plan_node(child))
    return node


def _collect_leaf_paths(node: _PlanNode, prefix: list[_PlanNode]) -> list[list[_PlanNode]]:
    current = [*prefix, node]
    if not node.children:
        return [current]
    paths: list[list[_PlanNode]] = []
    for child in node.children:
        paths.extend(_collect_leaf_paths(child, current))
    return paths


def _waterfill_cap(lengths: list[int], available: int) -> int:
    """Compute largest uniform segment cap so sum(min(len_i, cap)) <= available."""
    if available <= 0:
        return 4
    low = 1
    high = max(lengths)
    best = 1
    while low <= high:
        mid = (low + high) // 2
        if sum(min(length, mid) for length in lengths) <= available:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return max(4, best)


def _apply_path_budget(
    course_node: _PlanNode,
    output_root: Path,
    max_path_length: int,
) -> None:
    """Cap overly long segment names so every lesson path leaves room for files under MAX_PATH."""
    max_dir_path = max_path_length - PATH_FILE_RESERVE
    root_str = str(output_root)
    base_prefix_len = 0 if root_str in ("/", "\\") else len(root_str.rstrip("/\\"))

    for path_nodes in _collect_leaf_paths(course_node, []):
        raw_total = base_prefix_len + sum(1 + len(n.raw_name) for n in path_nodes)
        if raw_total <= max_dir_path:
            continue
        available = max_dir_path - base_prefix_len - len(path_nodes)
        cap = _waterfill_cap([len(n.raw_name) for n in path_nodes], available)
        for n in path_nodes:
            if n.max_len is None or cap < n.max_len:
                n.max_len = cap


def _populate_section_plan(
    sec_node: _PlanNode,
    parent_dir: Path,
    used_sibling_names: set[str],
    section_paths: dict[str, Path],
    lesson_paths: dict[str, Path],
) -> dict:
    section = sec_node.obj
    assert isinstance(section, Section)

    section_name = resolve_collision_within_limit(
        sec_node.raw_name,
        used_sibling_names,
        max_length=sec_node.max_len,
        preserve_ext=False,
    )
    used_sibling_names.add(section_name)

    section_dir = parent_dir / section_name
    section_paths[section.id] = section_dir

    section_plan: dict = {
        "id": section.id,
        "title": section.title,
        "order": section.order,
        "dir": section_dir,
        "lessons": {},
        "subsections": {},
    }

    used_child_names: set[str] = set()
    for child_node in sec_node.children:
        if child_node.node_type == "lesson":
            lesson = child_node.obj
            assert isinstance(lesson, Lesson)
            lesson_name = resolve_collision_within_limit(
                child_node.raw_name,
                used_child_names,
                max_length=child_node.max_len,
                preserve_ext=False,
            )
            used_child_names.add(lesson_name)

            lesson_dir = section_dir / lesson_name
            lesson_paths[lesson.id] = lesson_dir
            section_plan["lessons"][lesson.id] = {
                "id": lesson.id,
                "title": lesson.title,
                "order": lesson.order,
                "dir": lesson_dir,
            }
        else:
            sub_section = child_node.obj
            assert isinstance(sub_section, Section)
            section_plan["subsections"][sub_section.id] = _populate_section_plan(
                sec_node=child_node,
                parent_dir=section_dir,
                used_sibling_names=used_child_names,
                section_paths=section_paths,
                lesson_paths=lesson_paths,
            )

    return section_plan


def plan_course_dirs(
    course: Course,
    output_root: Path,
    max_path_length: int = WINDOWS_MAX_PATH,
) -> dict:
    """Build a nested directory tree plan without touching the filesystem.

    Preserves arbitrary section nesting, site card order, collision resolution,
    and Windows MAX_PATH safety.
    """
    output_path = Path(output_root)
    raw_course_name = sanitize_name(course.title, fallback=f"course_{course.id}")
    course_node = _PlanNode(
        node_type="course",
        obj=course,
        raw_name=raw_course_name,
        children=[
            _build_section_plan_node(section)
            for section in sorted(course.sections, key=lambda s: s.order)
        ],
    )

    _apply_path_budget(course_node, output_path, max_path_length=max_path_length)

    course_name = (
        truncate_name(
            course_node.raw_name,
            course_node.max_len,
            preserve_ext=False,
            fallback=f"course_{course.id}",
        )
        if course_node.max_len is not None
        else course_node.raw_name
    )
    course_dir = output_path / course_name

    plan: dict = {
        "course_id": course.id,
        "course_title": course.title,
        "course_dir": course_dir,
        "sections": {},
        "section_paths": {},
        "lesson_paths": {},
    }

    used_section_names: set[str] = set()
    for sec_node in course_node.children:
        section = sec_node.obj
        assert isinstance(section, Section)
        plan["sections"][section.id] = _populate_section_plan(
            sec_node=sec_node,
            parent_dir=course_dir,
            used_sibling_names=used_section_names,
            section_paths=plan["section_paths"],
            lesson_paths=plan["lesson_paths"],
        )

    return plan
