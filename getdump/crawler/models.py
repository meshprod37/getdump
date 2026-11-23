"""Data models for courses, sections, lessons, and content blocks."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class ContentBlock:
    """Один смысловой блок внутри урока, в порядке появления."""

    kind: Literal["text", "video", "audio", "quiz", "poll", "attachment", "embed"]
    title: str
    source_url: str | None = None
    html: str | None = None
    local_path: str | None = None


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
    """Блок/модуль курса."""

    id: str
    title: str
    order: int
    lessons: list[Lesson] = field(default_factory=list)


@dataclass
class Course:
    """Курс."""

    id: str
    title: str
    url: str
    sections: list[Section] = field(default_factory=list)
