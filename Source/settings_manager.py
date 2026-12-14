import re
from pathlib import Path

from paths import (
    SETTINGS_DIR,
    VK_SETTINGS_FILE,
    YANDEX_GPT_SETTINGS_FILE,
    PHONE_SETTINGS_FILE,
)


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
    if any(ch in val for ch in " -()+"):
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


def _read_clean_entries(file_path: Path) -> list[tuple[str, str]]:
    """
    Читает непустые строки файла и возвращает пары (метка_в_нижнем_регистре, значение).
    Поддерживает форматы 'KEY=VALUE', 'KEY: VALUE' и просто строки со значениями.
    """
    if not file_path.exists():
        return []

    entries: list[tuple[str, str]] = []
    for raw_line in file_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            entries.append((k.strip().lower(), v.strip().strip("\"'")))
        elif ":" in line and not line.startswith("vk1.a."):
            k, v = line.split(":", 1)
            entries.append((k.strip().lower(), v.strip().strip("\"'")))
        else:
            entries.append(("", line.strip("\"'")))
    return entries


# ==========================================================
# ЗАГРУЗКА / СОЗДАНИЕ НАСТРОЕК
# ==========================================================
def load_or_create_vk_settings() -> tuple[str, int]:
    """Загружает токен и group_id VK, либо запрашивает их через консоль и сохраняет."""
    if VK_SETTINGS_FILE.exists():
        entries = _read_clean_entries(VK_SETTINGS_FILE)
        token_candidate = None
        group_candidate = None

        for _, val in entries:
            if val.startswith("vk1.a."):
                token_candidate = val
            elif val.isdigit():
                group_candidate = val

        if token_candidate and group_candidate:
            ok_t, clean_t = validate_vk_token(token_candidate)
            ok_g, clean_g = validate_vk_group_id(group_candidate)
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


def load_or_create_yandex_gpt_settings() -> tuple[str, str]:
    """Загружает api_key и folder_id YandexGPT, либо запрашивает их через консоль и сохраняет."""
    if YANDEX_GPT_SETTINGS_FILE.exists():
        entries = _read_clean_entries(YANDEX_GPT_SETTINGS_FILE)
        key_candidate = None
        folder_candidate = None

        for label, val in entries:
            if "folder" in label:
                folder_candidate = val
            elif "key" in label or "api" in label or "token" in label:
                key_candidate = val

        # Если файл без меток (просто 2 строки) — определяем по формату или порядку
        if (not key_candidate or not folder_candidate) and len(entries) >= 2:
            vals = [v for _, v in entries[:2]]
            if vals[0].startswith("b1g") and not vals[1].startswith("b1g"):
                folder_candidate, key_candidate = vals[0], vals[1]
            else:
                key_candidate, folder_candidate = vals[0], vals[1]

        if key_candidate and folder_candidate:
            ok_k, clean_k = validate_yandex_api_key(key_candidate)
            ok_f, clean_f = validate_yandex_folder_id(folder_candidate)
            if ok_k and ok_f:
                return clean_k, clean_f

        print(f"\n[Настройки] Файл {YANDEX_GPT_SETTINGS_FILE.name} найден, но данные в нём некорректны.")
    else:
        print(f"\n[Настройки] Файл {YANDEX_GPT_SETTINGS_FILE.name} не найден.")

    print("Введите данные для подключения к YandexGPT:")
    api_key = _prompt_until_valid("  YandexGPT API Key: ", validate_yandex_api_key)
    folder_id = _prompt_until_valid("  Yandex Cloud Folder ID: ", validate_yandex_folder_id)

    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    YANDEX_GPT_SETTINGS_FILE.write_text(f"{api_key}\n{folder_id}\n", encoding="utf-8")
    print(f"[Настройки] Сохранено в {YANDEX_GPT_SETTINGS_FILE}\n")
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