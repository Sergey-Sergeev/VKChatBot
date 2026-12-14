import sys
from pathlib import Path


def is_frozen() -> bool:
    """Возвращает True, если программа запущена как собранный .exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_project_root() -> Path:
    """
    Возвращает корневую папку проекта:
    - в .exe — папка, где лежит VKChatBot.exe;
    - в исходниках — папка на уровень выше Source/.
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent

    current = Path(__file__).resolve().parent
    if current.name.lower() == "source":
        return current.parent
    return current


PROJECT_ROOT = get_project_root()
DATA_DIR = PROJECT_ROOT / "Data"
SETTINGS_DIR = PROJECT_ROOT / "Settings"

EXCEL_PATH = DATA_DIR / "questions.xlsx"
EMBEDDINGS_PATH = DATA_DIR / "embeddings.json"
FEEDBACK_PATH = DATA_DIR / "feedback.xlsx"
ERRORS_LOG_PATH = DATA_DIR / "errors.log"

VK_SETTINGS_FILE = SETTINGS_DIR / "api_settings.txt"
YANDEX_GPT_SETTINGS_FILE = SETTINGS_DIR / "api_settings_YandexGPT.txt"
PHONE_SETTINGS_FILE = SETTINGS_DIR / "specialist_phone_number.txt"