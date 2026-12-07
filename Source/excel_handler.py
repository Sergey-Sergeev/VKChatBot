from pathlib import Path
import openpyxl

BASE_DIR = Path(__file__).resolve().parent

COL_QUESTION_NAME = "вопрос"
COL_ANSWER_NAME = "ответ"


def _resolve_default_excel_path() -> Path:
    """Ищет questions.xlsx в папке Data на уровень выше Source/."""
    candidates = [
        BASE_DIR.parent / "Data" / "questions.xlsx",      # VKChatBot/Data/questions.xlsx
        BASE_DIR / "Data" / "questions.xlsx",
        BASE_DIR / "Source" / "Data" / "questions.xlsx",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


DEFAULT_EXCEL_PATH = _resolve_default_excel_path()


def _detect_columns(sheet) -> tuple[int, int]:
    """
    Находит номера столбцов 'Вопрос' и 'Ответ' (1-based) по первой строке.
    Если заголовки не распознаны, использует столбцы 1 и 2.
    """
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


def find_excel_file(file_path: Path = DEFAULT_EXCEL_PATH) -> Path:
    """Проверяет наличие Excel-файла и возвращает путь к нему."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Файл таблицы не найден по пути: {path}\n"
            "Проверь, что questions.xlsx лежит в папке Data/."
        )
    return path


def load_questions(file_path: Path = DEFAULT_EXCEL_PATH) -> list[dict]:
    """
    Читает все заполненные строки из Excel (пропуская строки без вопроса или ответа).

    Возвращает список словарей вида:
    {
        "row": int,      # номер строки в Excel (начиная со 2)
        "question": str, # текст вопроса
        "answer": str    # текст ответа
    }
    """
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


if __name__ == "__main__":
    print(f"Проверка таблицы: {DEFAULT_EXCEL_PATH}\n")
    rows = load_questions()
    print(f"Прочитано строк (вопрос + ответ): {len(rows)}")