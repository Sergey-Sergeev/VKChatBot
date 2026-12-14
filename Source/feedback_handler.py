import csv
from datetime import datetime
from pathlib import Path
import openpyxl
from openpyxl.chart import PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Font, PatternFill

from error_logger import log_error
from paths import DATA_DIR, FEEDBACK_PATH

HEADERS = [
    "Дата и время",
    "User ID",
    "Вопрос пользователя",
    "Заголовок ответа",
    "Ответ бота",
    "Источник",
    "Оценка",
]

BACKUP_CSV_PATH = DATA_DIR / "feedback_backup.csv"

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")
_BOLD_FONT = Font(bold=True)


def _save_to_csv_backup(row_values: list) -> None:
    """Запасное сохранение в CSV, если feedback.xlsx сейчас открыт в Excel."""
    BACKUP_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    file_exists = BACKUP_CSV_PATH.exists()
    with BACKUP_CSV_PATH.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        if not file_exists:
            writer.writerow(HEADERS)
        writer.writerow(row_values)


def _find_next_data_row(sheet) -> int:
    """
    Находит первую свободную строку в столбцах A:G (игнорируя блок статистики в I:L).
    """
    last_filled = 1
    for row_idx in range(2, sheet.max_row + 1):
        if any(
            sheet.cell(row=row_idx, column=col).value is not None
            for col in range(1, len(HEADERS) + 1)
        ):
            last_filled = row_idx
    return last_filled + 1


def _ensure_stats_and_chart(sheet) -> None:
    """
    Создаёт или обновляет блок статистики с Excel-формулами (I1:L11)
    и круговую диаграмму рядом (I13).
    """
    # Оформляем шапку основной таблицы (A1:G1)
    for col_idx, title in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=1, column=col_idx, value=title)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # 1. Общая статистика (I1:J6)
    sheet["I1"] = "Показатель"
    sheet["J1"] = "Значение"
    for ref in ("I1", "J1"):
        sheet[ref].font = _HEADER_FONT
        sheet[ref].fill = _HEADER_FILL
        sheet[ref].alignment = Alignment(horizontal="center", vertical="center")

    summary_rows = [
        ("I2", "Всего оценок", "J2", "=COUNTA(G2:G100000)", "0"),
        ("I3", "Полезно", "J3", '=COUNTIF(G2:G100000,"Полезно")', "0"),
        ("I4", "Не помогло", "J4", '=COUNTIF(G2:G100000,"Не помогло")', "0"),
        ("I5", "% полезных", "J5", "=IF(J2>0,J3/J2,0)", "0.0%"),
        ("I6", "% не помогло", "J6", "=IF(J2>0,J4/J2,0)", "0.0%"),
    ]
    for label_ref, label_text, val_ref, formula, num_fmt in summary_rows:
        sheet[label_ref] = label_text
        sheet[label_ref].font = _BOLD_FONT
        sheet[val_ref] = formula
        sheet[val_ref].number_format = num_fmt

    # 2. Статистика по источникам ответа (I8:L11)
    source_headers = [
        ("I8", "Источник"),
        ("J8", "Всего"),
        ("K8", "Полезно"),
        ("L8", "Не помогло"),
    ]
    for ref, text in source_headers:
        sheet[ref] = text
        sheet[ref].font = _HEADER_FONT
        sheet[ref].fill = _HEADER_FILL
        sheet[ref].alignment = Alignment(horizontal="center", vertical="center")

    sources = ["FAQ (Excel)", "ИИ (YandexGPT)", "Кнопка FAQ"]
    for offset, src_name in enumerate(sources, start=9):
        sheet[f"I{offset}"] = src_name
        sheet[f"J{offset}"] = f'=COUNTIF(F2:F100000,"{src_name}")'
        sheet[f"K{offset}"] = f'=COUNTIFS(F2:F100000,"{src_name}",G2:G100000,"Полезно")'
        sheet[f"L{offset}"] = f'=COUNTIFS(F2:F100000,"{src_name}",G2:G100000,"Не помогло")'

    # 3. Круговая диаграмма рядом со статистикой (I13) — пересоздаём без дублей
    sheet._charts.clear()
    chart = PieChart()
    chart.title = "Оценка полезности ответов"
    chart.style = 10

    data_ref = Reference(sheet, min_col=10, min_row=3, max_row=4)   # J3:J4
    cats_ref = Reference(sheet, min_col=9, min_row=3, max_row=4)    # I3:I4
    chart.add_data(data_ref, titles_from_data=False)
    chart.set_categories(cats_ref)

    chart.dataLabels = DataLabelList()
    chart.dataLabels.showVal = True
    chart.dataLabels.showPercent = True
    chart.width = 13
    chart.height = 8

    sheet.add_chart(chart, "I13")

    # Удобная ширина столбцов
    column_widths = {
        "A": 20,
        "B": 13,
        "C": 32,
        "D": 32,
        "E": 45,
        "F": 18,
        "G": 14,
        "H": 4,
        "I": 20,
        "J": 12,
        "K": 12,
        "L": 14,
    }
    for col_letter, width in column_widths.items():
        sheet.column_dimensions[col_letter].width = width


def save_feedback(
    user_id: int,
    user_question: str,
    title: str,
    bot_answer: str,
    source: str,
    is_helpful: bool,
    file_path: Path = FEEDBACK_PATH,
) -> bool:
    """
    Записывает оценку ответа студента в Data/feedback.xlsx
    и поддерживает актуальный блок статистики с графиком.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rating_label = "Полезно" if is_helpful else "Не помогло"

    row_values = [
        timestamp,
        user_id,
        user_question,
        title,
        bot_answer,
        source,
        rating_label,
    ]

    file_path.parent.mkdir(parents=True, exist_ok=True)

    wb = None
    try:
        if file_path.exists():
            wb = openpyxl.load_workbook(file_path)
            sheet = wb.active
        else:
            wb = openpyxl.Workbook()
            sheet = wb.active
            sheet.title = "Оценки"

        next_row = _find_next_data_row(sheet)
        for col_idx, val in enumerate(row_values, start=1):
            sheet.cell(row=next_row, column=col_idx, value=val)

        _ensure_stats_and_chart(sheet)
        wb.save(file_path)
        print(f"[Feedback] Сохранена оценка от {user_id}: {rating_label} ({source})")
        return True
    except PermissionError:
        print(
            f"[Feedback] Файл {file_path.name} открыт в Excel — "
            f"сохраняю оценку в резервный {BACKUP_CSV_PATH.name}."
        )
        _save_to_csv_backup(row_values)
        return True
    except Exception as exc:
        log_error("Ошибка сохранения отзыва в feedback.xlsx", exc)
        print(f"[Feedback] Ошибка сохранения оценки: {exc}")
        _save_to_csv_backup(row_values)
        return False
    finally:
        if wb is not None:
            wb.close()