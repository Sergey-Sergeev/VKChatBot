import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _resolve_settings_dir() -> Path:
    """Ищет папку Settings в корне проекта (на уровень выше Source/)."""
    candidates = [
        BASE_DIR.parent / "Settings",    
        BASE_DIR / "Settings",
        BASE_DIR / "Source" / "Settings",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


SETTINGS_DIR = _resolve_settings_dir()
VK_SETTINGS_FILE = SETTINGS_DIR / "api_settings.txt"
ALISA_SETTINGS_FILE = SETTINGS_DIR / "api_settings_Alisa.txt"
PHONE_SETTINGS_FILE = SETTINGS_DIR / "specialist_phone_number.txt"


# ==========================================================
# ВАЛИДАЦИЯ ДАННЫХ
# ==========================================================
def validate_vk_token(token: str) -> tuple[bool, str]:
    val = token.strip()
    if not val:
        return False, "Токен не может быть пустым."
    if " " in val:
        return False, "Токен не должен содержать пробелы."
    if not val.startswith("vk1.a."):
        return False, "Токен сообщества VK должен начинаться с 'vk1.a.'."
    if len(val) < 40:
        return False, "Токен выглядит слишком коротким — проверь, что скопировал его полностью."
    return True, val


def validate_vk_group_id(group_id_raw: str) -> tuple[bool, int | str]:
    val = group_id_raw.strip()
    if not val:
        return False, "ID сообщества не может быть пустым."
    if val.startswith("-"):
        return False, "Укажи ID сообщества без знака минуса (только цифры)."
    if not val.isdigit():
        return False, "ID сообщества должен состоять только из цифр."
    group_id = int(val)
    if group_id <= 0:
        return False, "ID сообщества должен быть положительным числом."
    return True, group_id


def validate_yandex_api_key(api_key: str) -> tuple[bool, str]:
    val = api_key.strip()
    if not val:
        return False, "API-ключ YandexGPT не может быть пустым."
    if " " in val:
        return False, "API-ключ не должен содержать пробелы."
    if len(val) < 20 or not re.fullmatch(r"[A-Za-z0-9_\-.]+", val):
        return False, "Некорректный формат API-ключа YandexGPT (проверь на лишние символы)."
    return True, val


def validate_yandex_folder_id(folder_id: str) -> tuple[bool, str]:
    val = folder_id.strip()
    if not val:
        return False, "Folder ID не может быть пустым."
    if " " in val:
        return False, "Folder ID не должен содержать пробелы."
    if len(val) < 10 or not re.fullmatch(r"[A-Za-z0-9_\-]+", val):
        return False, "Некорректный формат Folder ID (ожидаются латинские буквы и цифры)."
    return True, val


def validate_phone_number(phone_raw: str) -> tuple[bool, str]:
    val = phone_raw.strip()
    if not val:
        return False, "Номер телефона не может быть пустым."
    if " " in val or "-" in val or "(" in val or ")" in val or "+" in val:
        return False, "Введи номер без пробелов, плюсов и скобок (формат: 88005553535)."
    if not val.isdigit():
        return False, "Номер телефона должен содержать только цифры."
    if len(val) != 11:
        return False, f"В номере должно быть ровно 11 цифр (сейчас введено {len(val)})."
    if not (val.startswith("8") or val.startswith("7")):
        return False, "Номер должен начинаться с 8 или 7 (например: 88005553535)."
    return True, val


def _prompt_until_valid(prompt_text: str, validator):
    """Запрашивает значение в консоли, пока оно не пройдёт проверку."""
    while True:
        raw = input(prompt_text).strip()
        ok, result = validator(raw)
        if ok:
            return result
        print(f"  [Ошибка] {result} Попробуй ещё раз.")


def _parse_two_values_file(file_path: Path) -> tuple[str | None, str | None]:
    """
    Универсально читает файл из 2 значений (поддерживает и 'KEY=VALUE', и просто 2 строки).
    """
    if not file_path.exists():
        return None, None

    lines = [
        line.strip()
        for line in file_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(lines) < 2:
        return None, None

    def extract_val(line: str) -> str:
        if "=" in line:
            return line.split("=", 1)[1].strip()
        if ":" in line and not line.startswith("vk1.a."):
            return line.split(":", 1)[1].strip()
        return line.strip()

    return extract_val(lines[0]), extract_val(lines[1])


# ==========================================================
# ЗАГРУЗКА / СОЗДАНИЕ НАСТРОЕК
# ==========================================================
def load_or_create_vk_settings() -> tuple[str, int]:
    """Загружает токен и group_id VK, либо запрашивает их через консоль и сохраняет."""
    if VK_SETTINGS_FILE.exists():
        # 1. Пробуем через существующий модуль api_settings.py
        try:
            import api_settings
            token, group_id = api_settings.load_token_and_id()
            if token and group_id:
                ok_t, clean_t = validate_vk_token(str(token))
                ok_g, clean_g = validate_vk_group_id(str(group_id))
                if ok_t and ok_g:
                    return clean_t, clean_g
        except Exception:
            pass

        # 2. Запасное чтение файла напрямую
        raw_token, raw_group = _parse_two_values_file(VK_SETTINGS_FILE)
        if raw_token and raw_group:
            ok_t, clean_t = validate_vk_token(raw_token)
            ok_g, clean_g = validate_vk_group_id(raw_group)
            if ok_t and ok_g:
                return clean_t, clean_g

        print(f"\n[Настройки] Файл {VK_SETTINGS_FILE.name} найден, но данные в нём некорректны.")
    else:
        print(f"\n[Настройки] Файл {VK_SETTINGS_FILE.name} не найден.")

    print("Введите данные для подключения к сообществу ВКонтакте:")
    token = _prompt_until_valid("  VK API токен (начинается с vk1.a.): ", validate_vk_token)
    group_id = _prompt_until_valid("  ID сообщества VK (только цифры): ", validate_vk_group_id)

    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    VK_SETTINGS_FILE.write_text(f"{token}\n{group_id}\n", encoding="utf-8")
    print(f"[Настройки] Сохранено в {VK_SETTINGS_FILE}\n")
    return token, group_id


def load_or_create_alisa_settings() -> tuple[str, str]:
    """Загружает api_key и folder_id YandexGPT, либо запрашивает их через консоль и сохраняет."""
    if ALISA_SETTINGS_FILE.exists():
        # 1. Пробуем через существующий модуль api_settings_Alisa.py
        try:
            import api_settings_Alisa
            api_key, folder_id = api_settings_Alisa.load_api_key_and_folder()
            if api_key and folder_id:
                ok_k, clean_k = validate_yandex_api_key(str(api_key))
                ok_f, clean_f = validate_yandex_folder_id(str(folder_id))
                if ok_k and ok_f:
                    return clean_k, clean_f
        except Exception:
            pass

        # 2. Запасное чтение файла напрямую
        raw_key, raw_folder = _parse_two_values_file(ALISA_SETTINGS_FILE)
        if raw_key and raw_folder:
            ok_k, clean_k = validate_yandex_api_key(raw_key)
            ok_f, clean_f = validate_yandex_folder_id(raw_folder)
            if ok_k and ok_f:
                return clean_k, clean_f

        print(f"\n[Настройки] Файл {ALISA_SETTINGS_FILE.name} найден, но данные в нём некорректны.")
    else:
        print(f"\n[Настройки] Файл {ALISA_SETTINGS_FILE.name} не найден.")

    print("Введите данные для подключения к YandexGPT (Алиса):")
    api_key = _prompt_until_valid("  YandexGPT API Key: ", validate_yandex_api_key)
    folder_id = _prompt_until_valid("  Yandex Cloud Folder ID: ", validate_yandex_folder_id)

    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    ALISA_SETTINGS_FILE.write_text(f"{api_key}\n{folder_id}\n", encoding="utf-8")
    print(f"[Настройки] Сохранено в {ALISA_SETTINGS_FILE}\n")
    return api_key, folder_id


def load_or_create_specialist_phone() -> str:
    """
    Загружает номер телефона специалиста из первой строки specialist_phone_number.txt
    (формат: 88005553535 без пробелов) либо запрашивает его в консоли и сохраняет.
    """
    if PHONE_SETTINGS_FILE.exists():
        lines = PHONE_SETTINGS_FILE.read_text(encoding="utf-8").splitlines()
        first_line = lines[0].strip() if lines else ""
        ok, clean_phone = validate_phone_number(first_line)
        if ok:
            return clean_phone
        print(
            f"\n[Настройки] Файл {PHONE_SETTINGS_FILE.name} содержит некорректный номер: '{first_line}'."
        )
    else:
        print(f"\n[Настройки] Файл {PHONE_SETTINGS_FILE.name} не найден.")

    print("Введите телефон специалиста для консультаций (11 цифр без пробелов, например 88005553535):")
    phone = _prompt_until_valid("  Телефон специалиста: ", validate_phone_number)

    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    PHONE_SETTINGS_FILE.write_text(f"{phone}\n", encoding="utf-8")
    print(f"[Настройки] Телефон сохранён в {PHONE_SETTINGS_FILE}\n")
    return phone


# ==========================================================
# ЛОКАЛЬНЫЙ ТЕСТ МОДУЛЯ
# ==========================================================
if __name__ == "__main__":
    print(f"Папка настроек: {SETTINGS_DIR}\n")
    vk_token, vk_group = load_or_create_vk_settings()
    alisa_key, alisa_folder = load_or_create_alisa_settings()
    spec_phone = load_or_create_specialist_phone()

    print("=== Итого загружено ===")
    print(f"VK Group ID:         {vk_group} (токен: {vk_token[:10]}...)")
    print(f"Yandex Folder ID:    {alisa_folder} (ключ: {alisa_key[:8]}...)")
    print(f"Телефон специалиста: {spec_phone}")