"""Data models for courses, sections, lessons, and content blocks."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class ContentBlock:
    """Один смысловой блок внутри урока, в порядке появления."""

    kind: Literal["text", "video", "audio", "quiz", "poll", "test", "attachment", "embed"]
    title: str
    source_url: str | None = None
    html: str | None = None
    local_path: str | None = None
    content: str | None = None

    def __post_init__(self):
        if self.content is not None and self.html is None:
            self.html = self.content
        elif self.html is not None and self.content is None:
            self.content = self.html

    @property
    def type(self) -> str:
        return self.kind


@dataclass
class Lesson:
    """Урок курса."""

    id: str
    title: str
    url: str
    order: int
    blocks: list[ContentBlock] = field(default_factory=list)


@dataclass
class Section:
    """Блок/модуль курса (может содержать уроки и вложенные подразделы)."""

    id: str
    title: str
    order: int
    lessons: list[Lesson] = field(default_factory=list)
    subsections: list["Section"] = field(default_factory=list)

    def iter_children(self) -> list["Lesson | Section"]:
        """Return direct lessons and subsections sorted by sibling order."""
        tagged: list[tuple[int, int, int, Lesson | Section]] = []
        for idx, lesson in enumerate(self.lessons):
            tagged.append((lesson.order, 0, idx, lesson))
        for idx, sub in enumerate(self.subsections):
            tagged.append((sub.order, 1, idx, sub))
        tagged.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in tagged]

    def iter_lessons(self) -> Iterator[Lesson]:
        """Yield all lessons in this section and its subsections in DFS display order."""
        for child in self.iter_children():
            if isinstance(child, Lesson):
                yield child
            else:
                yield from child.iter_lessons()

    def count_lessons(self) -> int:
        """Return total number of lessons in this section and all nested subsections."""
        return len(self.lessons) + sum(sub.count_lessons() for sub in self.subsections)

    def count_sections(self) -> int:
        """Return total number of sections in this subtree (including self)."""
        return 1 + sum(sub.count_sections() for sub in self.subsections)


@dataclass
class Course:
    """Курс."""

    id: str
    title: str
    url: str
    sections: list[Section] = field(default_factory=list)

    def iter_lessons(self) -> Iterator[Lesson]:
        """Yield all lessons across the course hierarchy in DFS display order."""
        for section in sorted(self.sections, key=lambda s: s.order):
            yield from section.iter_lessons()

    def count_lessons(self) -> int:
        """Return total number of lessons across all sections and subsections."""
        return sum(sec.count_lessons() for sec in self.sections)

    def count_sections(self) -> int:
        """Return total number of sections across all nesting levels."""
        return sum(sec.count_sections() for sec in self.sections)
