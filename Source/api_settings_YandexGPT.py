import os

FILE_API_SETTINGS_NAME = 'Settings\\api_settings_YandexGPT.txt'

def load_api_key_and_folder():
    """return api_key and folder_id from YandexGPT api settings file."""

    try:
        # используем тот же подход, что и в api_settings.py
        with open(os.getcwd() + '\\' + FILE_API_SETTINGS_NAME, 'r', encoding='utf-8') as f:
            api_key = f.readline().rstrip('\n')
            folder_id = f.readline().rstrip('\n')

        if api_key == '' or folder_id == '':
            print(f'Ошибка: в файле "{FILE_API_SETTINGS_NAME}" не прописаны ключ и folder_id в первых двух строках.')
            return None, None

        return api_key, folder_id

    except FileNotFoundError:
        print(f'Ошибка: файл "{FILE_API_SETTINGS_NAME}" не найден.')
        return None, None
    except Exception as e:
        print(f'Ошибка при чтении файла: {e}')
        return None, None