"""Directory layout planning for courses and lessons."""

from pathlib import Path

from getdump.crawler.models import Course
from getdump.downloader.naming import format_numbered_name, resolve_collision, sanitize_name


def plan_course_dirs(course: Course, output_root: Path) -> dict:
    """Build a directory tree plan without touching the filesystem.

    Returns a dictionary containing planned paths for the course, sections, and lessons.
    """
    safe_course_title = sanitize_name(course.title, fallback=f"course_{course.id}")
    course_dir = Path(output_root) / safe_course_title

    plan: dict = {
        "course_id": course.id,
        "course_title": course.title,
        "course_dir": course_dir,
        "sections": {},
        "section_paths": {},
        "lesson_paths": {},
    }

    used_section_names: set[str] = set()

    # Sort sections by order to preserve chronological sequence
    sorted_sections = sorted(course.sections, key=lambda s: s.order)

    for section in sorted_sections:
        raw_section_name = format_numbered_name(section.order, section.title)
        section_name = resolve_collision(raw_section_name, used_section_names)
        used_section_names.add(section_name)

        section_dir = course_dir / section_name
        plan["section_paths"][section.id] = section_dir

        section_plan: dict = {
            "id": section.id,
            "title": section.title,
            "order": section.order,
            "dir": section_dir,
            "lessons": {},
        }

        used_lesson_names: set[str] = set()
        sorted_lessons = sorted(section.lessons, key=lambda item: item.order)

        for lesson in sorted_lessons:
            raw_lesson_name = format_numbered_name(lesson.order, lesson.title)
            lesson_name = resolve_collision(raw_lesson_name, used_lesson_names)
            used_lesson_names.add(lesson_name)

            lesson_dir = section_dir / lesson_name
            plan["lesson_paths"][lesson.id] = lesson_dir

            section_plan["lessons"][lesson.id] = {
                "id": lesson.id,
                "title": lesson.title,
                "order": lesson.order,
                "dir": lesson_dir,
            }

        plan["sections"][section.id] = section_plan

    return plan
