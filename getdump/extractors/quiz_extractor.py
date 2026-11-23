"""Parser and Markdown renderer for poll and quiz/test interactive blocks."""

import logging
import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, Tag

from getdump.config import (
    QUIZ_CORRECT_MARKER_SELECTORS,
    QUIZ_OPTION_SELECTORS,
    QUIZ_QUESTION_SELECTORS,
    QUIZ_TITLE_SELECTORS,
)

logger = logging.getLogger(__name__)


@dataclass
class Question:
    """Individual question within a poll or quiz."""

    text: str
    options: list[str] = field(default_factory=list)
    correct: list[int] = field(default_factory=list)  # 1-based indices of correct options


@dataclass
class PollData:
    """Structured poll data."""

    title: str
    questions: list[Question] = field(default_factory=list)


@dataclass
class QuizData:
    """Structured test/quiz data."""

    title: str
    questions: list[Question] = field(default_factory=list)
    show_answers: bool = False


def _extract_text_with_images(element: Tag) -> str:
    """Extract clean text from a BeautifulSoup Tag, preserving images as markdown ![alt](url)."""
    # Clone element to avoid modifying original
    clone = BeautifulSoup(str(element), "html.parser")

    # Replace <img> with markdown image syntax
    for img in clone.find_all("img"):
        src = img.get("src", "").strip()
        alt = img.get("alt", "").strip()
        if src:
            img.replace_with(f" ![{alt}]({src}) ")
        else:
            img.decompose()

    text = clone.get_text(separator=" ", strip=True)
    # Collapse multiple whitespace characters
    return re.sub(r"\s+", " ", text).strip()


def _is_option_correct(option_tag: Tag) -> bool:
    """Determine whether an option element is marked as correct in the DOM."""
    # Check classes on the element itself
    classes = option_tag.get("class", [])
    if isinstance(classes, list):
        class_str = " ".join(classes).lower()
    else:
        class_str = str(classes).lower()

    if any(marker in class_str for marker in ("correct", "right", "is-correct", "success")):
        return True
    if "checked" in class_str and "unchecked" not in class_str:
        return True

    # Check data attributes
    for attr in ("data-correct", "data-is-correct", "data-right"):
        if option_tag.get(attr) in ("true", "1", True):
            return True

    # Check child marker tags (e.g. checkmark icon or input attributes)
    for selector in QUIZ_CORRECT_MARKER_SELECTORS:
        if option_tag.select_one(selector):
            return True

    return False


def _extract_title(soup: BeautifulSoup, default_title: str) -> str:
    """Extract the title of a poll or quiz block."""
    # Check root attributes
    root = soup.find()
    if root and isinstance(root, Tag):
        for attr in ("data-title", "title"):
            val = root.get(attr)
            if val and str(val).strip():
                return str(val).strip()

    # Check selectors
    for selector in QUIZ_TITLE_SELECTORS:
        el = soup.select_one(selector)
        if el and el.get_text(strip=True):
            return el.get_text(strip=True)

    return default_title


def _parse_questions(soup: BeautifulSoup, is_quiz: bool) -> list[Question]:
    """Extract questions and their options from a soup element."""
    question_tags: list[Tag] = []
    for selector in QUIZ_QUESTION_SELECTORS:
        found = soup.select(selector)
        if found:
            # Filter top-level question tags to avoid nested duplicates
            for tag in found:
                if not any(p is not tag and p in found for p in tag.parents):
                    question_tags.append(tag)
            break

    # If no explicit question wrapper found, look for option elements directly
    if not question_tags:
        # Check if there are options present
        options_present = any(soup.select(sel) for sel in QUIZ_OPTION_SELECTORS)
        if options_present or soup.find_all("input", type=["radio", "checkbox"]):
            # Whole container forms a single question
            root_el = soup.find()
            if root_el and isinstance(root_el, Tag):
                question_tags = [root_el]

    if not question_tags:
        return []

    questions: list[Question] = []
    for q_tag in question_tags:
        # Find options inside this question
        option_tags: list[Tag] = []
        for opt_sel in QUIZ_OPTION_SELECTORS:
            found_opts = q_tag.select(opt_sel)
            if found_opts:
                for opt in found_opts:
                    if not any(p is not opt and p in found_opts for p in opt.parents):
                        option_tags.append(opt)
                break

        # Fallback to labels or inputs if classes didn't match
        if not option_tags:
            inputs = q_tag.find_all("input", type=["radio", "checkbox"])
            for inp in inputs:
                parent_label = inp.find_parent("label")
                target = parent_label if parent_label else inp.parent
                if target and target not in option_tags:
                    option_tags.append(target)

        if not option_tags:
            continue

        # Extract question text (text outside option tags)
        q_clone = BeautifulSoup(str(q_tag), "html.parser")
        # Remove options from clone to extract only question text
        for opt_sel in QUIZ_OPTION_SELECTORS:
            for opt in q_clone.select(opt_sel):
                opt.decompose()
        for inp in q_clone.find_all("input", type=["radio", "checkbox"]):
            p = inp.find_parent("label") or inp.parent
            if p:
                p.decompose()
            else:
                inp.decompose()

        # Find question title/text
        text_el = q_clone.find(["h3", "h4", "h5", "p", "legend", "label", "div"])
        if text_el:
            q_text = _extract_text_with_images(text_el)
        else:
            q_text = _extract_text_with_images(q_clone)

        # Parse options
        parsed_options: list[str] = []
        correct_indices: list[int] = []

        for idx, opt_tag in enumerate(option_tags, start=1):
            opt_text = _extract_text_with_images(opt_tag)
            if not opt_text:
                continue
            parsed_options.append(opt_text)

            if is_quiz and _is_option_correct(opt_tag):
                correct_indices.append(idx)

        if parsed_options:
            questions.append(
                Question(
                    text=q_text or f"Вопрос {len(questions) + 1}",
                    options=parsed_options,
                    correct=correct_indices,
                )
            )

    return questions


def parse_poll(block_html: str) -> PollData | None:
    """Tolerantly parse a poll block HTML into structured PollData.

    Returns None if no questions or options could be extracted.
    """
    if not block_html or not block_html.strip():
        return None

    soup = BeautifulSoup(block_html, "html.parser")
    for unwanted in soup.find_all(["script", "style"]):
        unwanted.decompose()

    title = _extract_title(soup, "Опрос")
    questions = _parse_questions(soup, is_quiz=False)

    if not questions:
        logger.warning("Poll block could not be parsed: no questions found in HTML")
        return None

    return PollData(title=title, questions=questions)


def parse_quiz(block_html: str) -> QuizData | None:
    """Tolerantly parse a quiz/test block HTML into structured QuizData.

    Detects correct answer markers if present.
    Returns None if no questions or options could be extracted.
    """
    if not block_html or not block_html.strip():
        return None

    soup = BeautifulSoup(block_html, "html.parser")
    for unwanted in soup.find_all(["script", "style"]):
        unwanted.decompose()

    title = _extract_title(soup, "Тест")
    questions = _parse_questions(soup, is_quiz=True)

    if not questions:
        logger.warning("Quiz block could not be parsed: no questions found in HTML")
        return None

    # Check if any question has detected correct answers
    show_answers = any(len(q.correct) > 0 for q in questions)
    return QuizData(title=title, questions=questions, show_answers=show_answers)


def render_poll_md(poll: PollData) -> str:
    """Render PollData into clean Markdown format."""
    lines: list[str] = [f"## Опрос: {poll.title}\n"]

    for idx, question in enumerate(poll.questions, start=1):
        lines.append(f"### Вопрос {idx}")
        if question.text and question.text.strip():
            lines.append(question.text.strip())
        lines.append("")

        for opt_idx, option in enumerate(question.options, start=1):
            lines.append(f"{opt_idx}. {option}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_quiz_md(quiz: QuizData) -> str:
    """Render QuizData into clean Markdown format with answers or unavailable notice."""
    lines: list[str] = [f"## Тест: {quiz.title}\n"]

    for idx, question in enumerate(quiz.questions, start=1):
        lines.append(f"### Вопрос {idx}")
        if question.text and question.text.strip():
            lines.append(question.text.strip())
        lines.append("")

        for opt_idx, option in enumerate(question.options, start=1):
            lines.append(f"{opt_idx}. {option}")
        lines.append("")

        if quiz.show_answers and question.correct:
            ans_str = ", ".join(str(c) for c in question.correct)
            lines.append(f"**Правильные ответы:** {ans_str}\n")
        elif not quiz.show_answers:
            lines.append("_Правильные ответы недоступны: тест не пройден или скрыт платформой_\n")

    return "\n".join(lines).strip() + "\n"
