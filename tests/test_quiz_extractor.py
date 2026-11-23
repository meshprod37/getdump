"""Unit tests for poll and quiz parsing and markdown rendering."""

from getdump.extractors.quiz_extractor import (
    parse_poll,
    parse_quiz,
    render_poll_md,
    render_quiz_md,
)

HTML_POLL_TWO_QUESTIONS = """
<div class="poll-block" data-title="Опрос по курсу">
  <div class="poll-question">
    <p class="question-title">1. Насколько понятен материал?</p>
    <div class="poll-option">Очень понятно</div>
    <div class="poll-option">Средне</div>
    <div class="poll-option">Сложно</div>
  </div>
  <div class="poll-question">
    <p class="question-title">2. Рекомендуете ли курс друзьям?</p>
    <div class="poll-option">Да</div>
    <div class="poll-option">Возможно</div>
    <div class="poll-option">Нет</div>
  </div>
</div>
"""

HTML_QUIZ_WITH_CORRECT_ANSWERS = """
<div class="quiz-block" data-title="Тест по архитектуре">
  <div class="quiz-question">
    <h3 class="question-title">Вопрос 1: Какой принцип входит в SOLID?</h3>
    <div class="quiz-option">Single Responsibility</div>
    <div class="quiz-option correct">Dependency Inversion</div>
    <div class="quiz-option">MVC</div>
  </div>
  <div class="quiz-question">
    <h3 class="question-title">Вопрос 2: Выберите паттерны проектирования:</h3>
    <div class="quiz-option is-correct">Фабричный метод</div>
    <div class="quiz-option">Agile</div>
    <div class="quiz-option right">Фасад</div>
  </div>
</div>
"""

HTML_QUIZ_WITHOUT_ANSWERS = """
<div class="quiz-block" data-title="Скрытый тест">
  <div class="question-block">
    <p class="question-text">Что возвращает функция range(3)?</p>
    <label class="option-item"><input type="radio" name="q1"> 0, 1, 2</label>
    <label class="option-item"><input type="radio" name="q1"> 1, 2, 3</label>
    <label class="option-item"><input type="radio" name="q1"> 0, 1, 2, 3</label>
  </div>
</div>
"""

HTML_WITH_IMAGES_IN_OPTIONS = """
<div class="quiz-block" data-title="Тест с изображениями">
  <div class="question-block">
    <p class="question-title">
      Посмотрите на диаграмму: <img src="https://cdn.example.com/q1.png" alt="Диаграмма классов">
    </p>
    <div class="option-item is-correct">
      Вариант А: <img src="https://cdn.example.com/ans_a.png" alt="Схема А">
    </div>
    <div class="option-item">
      Вариант Б: <img src="https://cdn.example.com/ans_b.png" alt="Схема Б">
    </div>
  </div>
</div>
"""

HTML_GARBAGE_BLOCK = """
<div class="poll-block">
  <p>Здесь нет никаких вопросов или вариантов ответа.</p>
</div>
"""


def test_parse_poll_with_two_questions():
    poll = parse_poll(HTML_POLL_TWO_QUESTIONS)
    assert poll is not None
    assert poll.title == "Опрос по курсу"
    assert len(poll.questions) == 2

    # Question 1
    q1 = poll.questions[0]
    assert "Насколько понятен материал" in q1.text
    assert len(q1.options) == 3
    assert q1.options == ["Очень понятно", "Средне", "Сложно"]
    assert q1.correct == []

    # Question 2
    q2 = poll.questions[1]
    assert "Рекомендуете ли курс друзьям" in q2.text
    assert q2.options == ["Да", "Возможно", "Нет"]

    # Markdown rendering
    md = render_poll_md(poll)
    assert "## Опрос: Опрос по курсу" in md
    assert "### Вопрос 1" in md
    assert "1. Очень понятно" in md
    assert "2. Средне" in md
    assert "3. Сложно" in md
    assert "### Вопрос 2" in md
    assert "1. Да" in md


def test_parse_quiz_with_correct_answers():
    quiz = parse_quiz(HTML_QUIZ_WITH_CORRECT_ANSWERS)
    assert quiz is not None
    assert quiz.title == "Тест по архитектуре"
    assert quiz.show_answers is True
    assert len(quiz.questions) == 2

    # Question 1: option 2 marked correct
    q1 = quiz.questions[0]
    assert "SOLID" in q1.text
    assert len(q1.options) == 3
    assert q1.correct == [2]

    # Question 2: options 1 and 3 marked correct
    q2 = quiz.questions[1]
    assert len(q2.options) == 3
    assert q2.correct == [1, 3]

    # Markdown rendering
    md = render_quiz_md(quiz)
    assert "## Тест: Тест по архитектуре" in md
    assert "### Вопрос 1" in md
    assert "**Правильные ответы:** 2" in md
    assert "### Вопрос 2" in md
    assert "**Правильные ответы:** 1, 3" in md


def test_parse_quiz_without_answer_markers():
    quiz = parse_quiz(HTML_QUIZ_WITHOUT_ANSWERS)
    assert quiz is not None
    assert quiz.title == "Скрытый тест"
    assert quiz.show_answers is False
    assert len(quiz.questions) == 1
    assert quiz.questions[0].correct == []

    md = render_quiz_md(quiz)
    assert "## Тест: Скрытый тест" in md
    assert "_Правильные ответы недоступны: тест не пройден или скрыт платформой_" in md
    assert "**Правильные ответы:**" not in md


def test_options_and_questions_with_images():
    quiz = parse_quiz(HTML_WITH_IMAGES_IN_OPTIONS)
    assert quiz is not None
    assert len(quiz.questions) == 1
    q = quiz.questions[0]

    # Question text retains markdown image syntax
    assert "![Диаграмма классов](https://cdn.example.com/q1.png)" in q.text

    # Options retain markdown image syntax
    assert len(q.options) == 2
    assert "![Схема А](https://cdn.example.com/ans_a.png)" in q.options[0]
    assert "![Схема Б](https://cdn.example.com/ans_b.png)" in q.options[1]
    assert q.correct == [1]


def test_garbage_or_empty_block_returns_none():
    assert parse_poll(HTML_GARBAGE_BLOCK) is None
    assert parse_quiz(HTML_GARBAGE_BLOCK) is None
    assert parse_poll("") is None
    assert parse_quiz("   ") is None


def test_questions_preserve_dom_order():
    html = """
    <div class="test-block" data-title="Порядок вопросов">
      <div class="question-block"><p>Вопрос Альфа</p><div class="option-item">Ответ 1</div></div>
      <div class="question-block"><p>Вопрос Бета</p><div class="option-item">Ответ 2</div></div>
      <div class="question-block"><p>Вопрос Гамма</p><div class="option-item">Ответ 3</div></div>
    </div>
    """
    quiz = parse_quiz(html)
    assert quiz is not None
    assert len(quiz.questions) == 3
    assert quiz.questions[0].text == "Вопрос Альфа"
    assert quiz.questions[1].text == "Вопрос Бета"
    assert quiz.questions[2].text == "Вопрос Гамма"
