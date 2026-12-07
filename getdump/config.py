"""Application configuration and default settings."""

from pathlib import Path

# Paths
DEFAULT_DOWNLOAD_DIR: Path = Path.home() / "Downloads"
DEFAULT_CONFIG_DIR: Path = Path.home() / ".getdump"
COOKIE_FILE_PATH: Path = DEFAULT_CONFIG_DIR / "cookies.txt"
DEFAULT_LESSON_FILENAME: str = "урок.md"
DEFAULT_POLLS_FILENAME: str = "опросы.md"
DEFAULT_TESTS_FILENAME: str = "тесты.md"
DEFAULT_MANIFEST_FILENAME: str = "структура.md"

# Attachments
ATTACHMENT_EXTENSIONS: list[str] = [
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "zip",
    "rar",
    "7z",
    "txt",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "csv",
]

ATTACHMENT_URL_MARKERS: list[str] = [
    "/files/",
    "/file/",
    "/download/",
    "/cms/files/",
    "/pl/files/",
    "action=download",
    "download=1",
    "download=true",
    "download=",
]

MAX_ATTACHMENT_MB: int = 500

# Authorization
AUTH_COOKIE_NAMES: list[str] = ["PHPSESSID5"]
LOGIN_PATH_MARKER: str = "/cms/system/login"

# Lesson URL patterns
# Supported lesson URL formats:
# a) query form: /teach/control/lesson/view?id={id} (optional prefix /pl)
# b) path form:  /teach/control/lesson/view/id/{id} (optional prefix /pl)
LESSON_URL_PATTERNS: list[str] = [
    r"(?:/pl)?/teach/control/lesson/view/?\?(?:[^#]*\b)?id=(?P<id>\d+)",
    r"(?:/pl)?/teach/control/lesson/view/id/(?P<id>\d+)",
]

# Container (stream / course / training) URL patterns for recursive scanning.
# Editable list: append regexes with a named (?P<id>\d+) group if a school
# uses additional module or folder URL formats.
CONTAINER_URL_PATTERNS: list[str] = [
    r"(?:/pl)?/teach/control/(?P<kind>stream|course|training)/view/?\?(?:[^#]*\b)?id=(?P<id>\d+)",
    r"(?:/pl)?/teach/control/(?P<kind>stream|course|training)/view/id/(?P<id>\d+)",
]

# Recursive container scan limits
MAX_SCAN_DEPTH: int = 5
MAX_CONTAINER_PAGES: int = 200

# Windows MAX_PATH protection (260 including NUL terminator -> 259 usable chars)
WINDOWS_MAX_PATH: int = 259
PATH_FILE_RESERVE: int = 64

# Back-link markers stripped from container pages before link extraction
BACK_LINK_MARKERS: list[str] = [
    "←",
    "назад",
    "к курсу",
    "к материалам",
]

# Card badge/counter patterns stripped from card titles (reuses 07a badge vocabulary)
CARD_BADGE_PATTERNS: list[str] = [
    r"^(?:просмотрен[оаы]?|просмотрели)(?:[\s:•·\-–—/|\d]*(?:раз[а]?)?)?$",
    r"^(?:(?:урок|модуль|курс|раздел)\s+)?пройден[оаы]?(?:[\s:•·\-–—/|\d]*)?$",
    r"^\d+\s*(?:урок(?:а|ов)|модул(?:я|ей)|занят(?:ия|ий)|материал(?:а|ов)|задан(?:ия|ий)|просмотр(?:а|ов)?|раз[а]?)$",
    r"^\d+\s*/\s*\d+(?:\s*(?:урок(?:а|ов)?|пройдено|просмотрено))?$",
    r"^\d+\s+из\s+\d+(?:\s*(?:урок(?:а|ов)?|пройдено|просмотрено))?$",
    r"^\d+\s*%$",
    r"^(?:просмотров|уроков|модулей|пройдено)\s*[:\-–—]?\s*\d+$",
    r"^(?:завершено|выполнено|не\s+просмотрено|не\s+пройдено|новый|новое|new|done|completed|viewed)$",
    r"^дата(?:\s+и\s+время)?\s+начала\b.*$",
    r"^(?:пн|вт|ср|чт|пт|сб|вс)[.,]?\s+\d{1,2}\s+[а-яё]+(?:\s+\d{4})?(?:[\s,]+\d{1,2}:\d{2})?[:\-–—]?$",
    r"^[\s•·\-–—/|]+$",
]

# Probing lessons during scan
SCAN_LESSONS_PROBE: int = 3

# Rate limiting and network delays (seconds)
REQUEST_DELAY_SEC: float = 1.0
REQUEST_DELAY_MIN: float = 1.0
REQUEST_DELAY_MAX: float = 2.0
MAX_RETRIES: int = 3
RETRY_BACKOFF_SEC: float = 1.5
DEFAULT_TIMEOUT: float = 15.0

# Media download concurrency and audio detection
MEDIA_PARALLEL_THREADS: int = 2
MEDIA_AUDIO_EXTENSIONS: list[str] = ["mp3", "m4a", "ogg", "wav"]
MEDIA_AUDIO_SELECTORS: list[str] = [
    "audio[src]",
    "audio source[src]",
    "[data-src]",
    "[data-audio]",
    "[data-url]",
    "[data-file]",
    "[data-audio-url]",
    "[data-mp3]",
    "a[href]",
]
MEDIA_MAX_SIZE_MB: int = 500
EMBED_URL_MARKERS: list[str] = [
    "player02.getcourse.ru",
    "cf-api-2.vhcdn.com",
    "player.kinescope.io",
    "kinescope.pro",
]

# HTTP headers
DEFAULT_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# Content extraction selectors
MIN_TEXT_COVERAGE: float = 0.6

LESSON_CONTENT_SELECTORS: list[str] = [
    ".lesson-content",
    ".lesson-body",
    ".content-wrapper",
    ".training-content",
    ".lesson-text",
    ".page-content",
    "[class*='lesson-content']",
    "[class*='lesson-body']",
    "[class*='lesson-text']",
]

VIEW_BADGE_SELECTORS: list[str] = [
    ".view-badge",
    ".views-badge",
    ".view-count",
    ".views-count",
    ".lesson-views",
    ".lesson-view-count",
    ".watched-badge",
    ".lesson-status",
    ".lesson-passed",
    ".lesson-completed",
    ".passed-badge",
    ".completed-badge",
    ".breadcrumb",
    ".breadcrumbs",
    "[aria-label='breadcrumb']",
    "[class*='view-badge']",
    "[class*='view-count']",
    "[class*='views-count']",
    "[class*='viewed']",
    "[class*='breadcrumb']",
    "[class*='lesson-passed']",
    "[class*='lesson-completed']",
    "[class*='passed-badge']",
    "[data-viewed]",
]

UNWANTED_SELECTORS: list[str] = [
    "script",
    "style",
    "nav",
    "header",
    "footer",
    ".lesson-navigation",
    ".training-tree",
    ".course-tree",
    ".lessons-list",
    ".user-profile",
    ".login-form",
    "form[action*='login']",
    ".comments-block",
]

POLL_SELECTORS: list[str] = [
    ".poll-block",
    ".quiz-poll",
    "[data-poll]",
    "[data-type='poll']",
    "form.poll-form",
    "[class*='poll-wrapper']",
    "[class*='poll-container']",
]

TEST_SELECTORS: list[str] = [
    ".test-block",
    ".quiz-block",
    ".testing-block",
    "[data-test]",
    "[data-quiz]",
    "[data-type='test']",
    "form.test-form",
    "form.quiz-form",
    "[class*='test-wrapper']",
    "[class*='quiz-container']",
]

# Quiz and poll element selectors for parsing internal structure
QUIZ_QUESTION_SELECTORS: list[str] = [
    ".question-block",
    ".quiz-question",
    ".poll-question",
    ".testing-question",
    "[data-question]",
    ".question",
    "[class*='question-item']",
    "[class*='question-wrapper']",
    "[class*='quiz-question-item']",
    "fieldset",
]

QUIZ_OPTION_SELECTORS: list[str] = [
    ".option-item",
    ".answer-item",
    ".quiz-option",
    ".poll-option",
    ".answer",
    "label.option",
    "label.radio",
    "label.checkbox",
    "[class*='answer-variant']",
    "[class*='option-row']",
    ".form-check",
    ".checkbox",
    ".radio",
]

QUIZ_TITLE_SELECTORS: list[str] = [
    ".quiz-title",
    ".poll-title",
    ".test-title",
    "h2",
    "h3",
    "h4",
    ".title",
]

QUIZ_CORRECT_MARKER_SELECTORS: list[str] = [
    ".correct",
    ".right",
    ".is-correct",
    ".success",
    "[data-correct='true']",
    "[data-correct='1']",
    "[data-is-correct='true']",
    "[data-is-correct='1']",
]
