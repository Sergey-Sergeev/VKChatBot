import shutil
from pathlib import Path
import openpyxl

from paths import DATA_DIR, EXCEL_PATH, PROJECT_ROOT

COL_QUESTION_NAME = "вопрос"
COL_ANSWER_NAME = "ответ"
DEFAULT_EXCEL_PATH = EXCEL_PATH

IGNORED_EXCEL_NAMES = {"feedback.xlsx"}


def _detect_columns(sheet) -> tuple[int, int]:
    """Находит номера столбцов 'Вопрос' и 'Ответ' (1-based) по первой строке."""
    headers = {}
    for col_idx in range(1, sheet.max_column + 1):
        val = sheet.cell(row=1, column=col_idx).value
        if val is not None:
            headers[str(val).strip().lower()] = col_idx

    q_col = headers.get(COL_QUESTION_NAME)
    a_col = headers.get(COL_ANSWER_NAME)

    if q_col and a_col:
        return q_col, a_col

    print(
        "[Excel] Внимание: не найдены заголовки 'Вопрос' и 'Ответ' в строке 1. "
        "Использую столбцы 1 и 2."
    )
    return 1, 2


def _find_root_excel_candidates() -> list[Path]:
    """Ищет .xlsx-файлы в папке запуска программы (без временных ~$ и feedback.xlsx)."""
    search_dirs: list[Path] = [PROJECT_ROOT]
    cwd = Path.cwd().resolve()
    if cwd != PROJECT_ROOT:
        search_dirs.append(cwd)

    candidates: list[Path] = []
    seen: set[Path] = set()

    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for item in sorted(directory.glob("*.xlsx")):
            resolved = item.resolve()
            name_lower = item.name.lower()
            if (
                item.name.startswith("~$")
                or name_lower in IGNORED_EXCEL_NAMES
                or resolved in seen
            ):
                continue
            seen.add(resolved)
            candidates.append(item)

    return candidates


def _choose_candidate_from_list(candidates: list[Path]) -> Path:
    """Выбирает questions.xlsx автоматически или запрашивает выбор, если файлов несколько."""
    for item in candidates:
        if item.name.lower() == "questions.xlsx":
            return item

    if len(candidates) == 1:
        return candidates[0]

    print("\n[Excel] Рядом с программой найдено несколько таблиц Excel:")
    for idx, item in enumerate(candidates, start=1):
        print(f"  {idx}. {item.name}")

    while True:
        choice = input("Введите номер файла с базой вопросов: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(candidates):
            return candidates[int(choice) - 1]
        print("  [Ошибка] Укажите корректный номер из списка.")


def find_excel_file(file_path: Path = DEFAULT_EXCEL_PATH) -> Path:
    """
    Проверяет наличие Data/questions.xlsx.
    При первом запуске ищет таблицу рядом с программой, создаёт папку Data/
    и переносит найденный файл в Data/questions.xlsx.
    """
    target_path = Path(file_path)
    if target_path.exists():
        return target_path

    candidates = _find_root_excel_candidates()
    if candidates:
        source_file = _choose_candidate_from_list(candidates)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(source_file), str(target_path))
            print(
                f"[Excel] Найден файл «{source_file.name}» рядом с программой. "
                f"Создана папка {DATA_DIR.name}/, таблица перенесена в {target_path}."
            )
        except PermissionError:
            shutil.copy2(str(source_file), str(target_path))
            print(
                f"[Excel] Файл «{source_file.name}» сейчас открыт в Excel, поэтому "
                f"он скопирован (не перемещён) в {target_path}."
            )
        return target_path

    raise FileNotFoundError(
        f"Таблица с вопросами не найдена ни в {target_path}, "
        f"ни в папке программы ({PROJECT_ROOT}).\n"
        "Положите файл questions.xlsx рядом с программой и запустите её снова — "
        "папка Data/ создастся автоматически."
    )


def load_questions(file_path: Path = DEFAULT_EXCEL_PATH) -> list[dict]:
    """Читает все заполненные строки (Вопрос + Ответ) из Excel."""
    path = find_excel_file(file_path)
    wb = openpyxl.load_workbook(path)
    try:
        sheet = wb.active
        q_col, a_col = _detect_columns(sheet)
        rows_data: list[dict] = []

        for row_idx in range(2, sheet.max_row + 1):
            raw_q = sheet.cell(row=row_idx, column=q_col).value
            raw_a = sheet.cell(row=row_idx, column=a_col).value

            question = str(raw_q).strip() if raw_q is not None else ""
            answer = str(raw_a).strip() if raw_a is not None else ""

            if not question or not answer:
                continue

            rows_data.append(
                {
                    "row": row_idx,
                    "question": question,
                    "answer": answer,
                }
            )
    finally:
        wb.close()

    return rows_data