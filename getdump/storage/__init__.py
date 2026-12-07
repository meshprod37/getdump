"""Storage package for filesystem layout and state management."""

from getdump.storage.layout import plan_course_dirs
from getdump.storage.manifest import write_manifest, write_section_indexes

__all__ = ["plan_course_dirs", "write_manifest", "write_section_indexes"]
