"""Command-line interface (CLI) for running GetDump in headless mode."""

import argparse
import sys
from pathlib import Path

import getdump
from getdump.auth.session import (
    build_session,
    check_auth,
    extract_base_domain,
    load_cookies,
    open_login_window,
)
from getdump.config import DEFAULT_DOWNLOAD_DIR
from getdump.crawler.course_parser import scan_course
from getdump.downloader.orchestrator import run_media_download, run_text_download


def create_parser() -> argparse.ArgumentParser:
    """Create command-line argument parser for headless GetDump execution."""
    parser = argparse.ArgumentParser(
        prog="getdump",
        description="GetDump CLI: скачивание материалов курсов GetCourse в консольном режиме.",
    )
    parser.add_argument(
        "--url",
        "-u",
        type=str,
        help="Ссылка на курс или урок GetCourse",
    )
    parser.add_argument(
        "--cookies",
        "-c",
        type=str,
        default=None,
        help=(
            "Путь к файлу cookies.txt (необязательно: если не указан, "
            "открывается окно входа в браузере; в headless-окружении укажите --cookies)"
        ),
    )
    parser.add_argument(
        "--out",
        "-o",
        type=str,
        default=str(DEFAULT_DOWNLOAD_DIR),
        help=f"Папка для сохранения курса (по умолчанию: {DEFAULT_DOWNLOAD_DIR})",
    )
    parser.add_argument(
        "--no-media",
        action="store_true",
        help="Не скачивать видео и аудио (только текст, опросы, тесты и вложения)",
    )
    parser.add_argument(
        "--no-text",
        action="store_true",
        help="Не скачивать текст, опросы, тесты и вложения (только медиа)",
    )
    parser.add_argument(
        "--only",
        type=str,
        default=None,
        help="Скачать только перечисленные ID уроков через запятую (например, 101,102,103)",
    )
    parser.add_argument(
        "--version",
        "-v",
        action="version",
        version=f"GetDump {getdump.format_version(getdump.__version__)}",
        help="Показать версию приложения и выйти",
    )
    return parser


def run_cli(args_list: list[str] | None = None) -> int:
    """Run CLI headless workflow.

    Return codes:
    0 — successfully completed without errors
    1 — completed with partial lesson errors
    2 — critical error (invalid arguments, auth failure, network failure)
    """
    parser = create_parser()
    args = parser.parse_args(args_list)

    if args.no_media and args.no_text:
        sys.stderr.write(
            "Ошибка: одновременно указаны флаги --no-media и --no-text. Нечего скачивать.\n"
        )
        return 2

    if not args.url:
        sys.stderr.write(
            "Ошибка: не указана ссылка на курс или урок (--url).\n"
            "Используйте --help для просмотра справки.\n"
        )
        return 2

    base_domain = extract_base_domain(args.url)
    if not base_domain:
        sys.stderr.write(
            f"Ошибка: не удалось определить базовый домен из ссылки: '{args.url}'\n"
        )
        return 2

    print(f"Базовый домен: {base_domain}")

    cookie_path: Path | None = None
    if args.cookies:
        cookie_path = Path(args.cookies)
        if not cookie_path.is_file():
            sys.stderr.write(f"Ошибка: файл cookies.txt не найден по пути: '{cookie_path}'\n")
            return 2

        print(f"Чтение cookies: {cookie_path}")
        cookies = load_cookies(cookie_path)
        if not cookies:
            sys.stderr.write("Ошибка: в файле cookies.txt не найдено записей.\n")
            return 2

        session = build_session(cookies, base_domain)
    else:
        print("Открытие окна входа в браузере...")
        login_result = open_login_window(base_domain)
        if not login_result.ok or login_result.client is None:
            sys.stderr.write(f"Ошибка авторизации: {login_result.detail}\n")
            return 2
        session = login_result.client

    print("Проверка авторизации...")
    auth_result = check_auth(
        session,
        failure_detail=(
            "Не авторизован — проверьте cookies.txt"
            if cookie_path is not None
            else "Вход не завершён — авторизация не подтверждена"
        ),
    )
    if not auth_result.ok:
        sys.stderr.write(f"Ошибка авторизации: {auth_result.detail}\n")
        return 2

    print(f"Авторизация успешна: {auth_result.detail}")

    print(f"Сканирование курса: {args.url}")
    try:
        course = scan_course(session, args.url, log_cb=print)
    except Exception as exc:
        sys.stderr.write(f"Критическая ошибка при сканировании структуры курса: {exc}\n")
        return 2

    all_lessons = [les for sec in course.sections for les in sec.lessons]
    total_scanned = len(all_lessons)
    print(
        f"Курс: '{course.title}', разделов: {len(course.sections)}, уроков: {total_scanned}"
    )

    if args.only:
        selected_set = {lid.strip() for lid in args.only.split(",") if lid.strip()}
        target_lessons = [les for les in all_lessons if les.id in selected_set]
        print(f"Выбрано по фильтру --only: {len(target_lessons)} уроков")
    else:
        target_lessons = all_lessons

    if not target_lessons:
        sys.stderr.write("Предупреждение: нет выбранных уроков для скачивания.\n")
        return 0

    selected_ids = [les.id for les in target_lessons]
    output_root = Path(args.out)
    output_root.mkdir(parents=True, exist_ok=True)
    print(f"Папка сохранения: {output_root.resolve()}")

    has_partial_errors = False

    # 1. Download text & attachments
    if not args.no_text:
        print(f"\n--- Скачивание текста и вложений ({len(selected_ids)} уроков) ---")

        def text_progress(cur: int, tot: int, title: str) -> None:
            print(f"[{cur}/{tot}] Текст: {title}")

        try:
            text_report = run_text_download(
                client=session,
                course=course,
                selected_lesson_ids=selected_ids,
                output_root=output_root,
                progress_cb=text_progress,
            )
            print(
                f"Готово (текст): {text_report.lessons_written} уроков, "
                f"{text_report.polls_written} опросов, "
                f"{text_report.quizzes_written} тестов, "
                f"{text_report.attachments_written} вложений, "
                f"{text_report.total_errors} ошибок."
            )
            if text_report.errors:
                has_partial_errors = True
                for les_title, err in text_report.errors:
                    sys.stderr.write(f"  [Ошибка] {les_title}: {err}\n")
            if text_report.manifest_path:
                print(f"Манифест: {text_report.manifest_path}")
        except Exception as exc:
            sys.stderr.write(f"Ошибка при скачивании текста: {exc}\n")
            has_partial_errors = True

    # 2. Download media
    if not args.no_media:
        print(f"\n--- Скачивание медиа ({len(selected_ids)} уроков) ---")

        def media_progress(cur: int, tot: int, les_title: str, file_title: str) -> None:
            if file_title:
                print(f"[{cur}/{tot}] Медиа ({les_title}): {file_title}")
            else:
                print(f"[{cur}/{tot}] Медиа: {les_title}")

        try:
            media_report = run_media_download(
                client=session,
                course=course,
                selected_lesson_ids=selected_ids,
                output_root=output_root,
                cookiefile=cookie_path,
                progress_cb=media_progress,
            )
            print(
                f"Готово (медиа): {media_report.total_downloaded} скачано, "
                f"{media_report.total_skipped} пропущено, "
                f"{media_report.total_errors} ошибок."
            )
            if media_report.errors:
                has_partial_errors = True
                for les_title, err in media_report.errors:
                    sys.stderr.write(f"  [Ошибка] {les_title}: {err}\n")
            if media_report.manifest_path:
                print(f"Манифест: {media_report.manifest_path}")
        except Exception as exc:
            sys.stderr.write(f"Ошибка при скачивании медиа: {exc}\n")
            has_partial_errors = True

    print("\nЗавершено.")
    return 1 if has_partial_errors else 0
