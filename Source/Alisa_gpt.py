import requests

YANDEX_GPT_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"

CLASSIFY_PROMPT = (
    "Ты — классификатор вопросов по трудовому праву студентов. "
    "Тебе дан список тем. Определи, к какой ОДНОЙ теме относится вопрос пользователя. "
    "Ответь ТОЛЬКО точным названием темы из списка, без кавычек и пояснений. "
    "Если ни одна тема не подходит — ответь ровно словом: НЕТ."
)


def classify_question(api_key: str, folder_id: str, user_query: str, topics: list[str]) -> str | None:
    """
    Отправляет вопрос пользователя в YandexGPT и просит выбрать тему из списка.
    Возвращает название темы (как в списке topics) или None, если ничего не подошло.
    """
    if not topics:
        return None

    topics_str = "\n".join(f"- {t}" for t in topics)

    headers = {
        "Authorization": f"Api-Key {api_key}",
        "Content-Type": "application/json",
    }

    body = {

        "modelUri": f"gpt://{folder_id}/yandexgpt-lite/latest",
        "completionOptions": {
            "stream": False,
            "temperature": 0.0,
            "maxTokens": "50",
        },
        "messages": [
            {"role": "system", "text": CLASSIFY_PROMPT},
            {
                "role": "user",
                "text": f"Список тем:\n{topics_str}\n\nВопрос пользователя: {user_query}",
            },
        ],
    }

    try:
        resp = requests.post(YANDEX_GPT_URL, headers=headers, json=body, timeout=30)
        resp.raise_for_status()  # Проверяет статус-код (вызовет ошибку, если не 200)
        result = resp.json()["result"]["alternatives"][0]["message"]["text"].strip()
    except requests.exceptions.HTTPError as e:
        print(f"HTTP Ошибка от YandexGPT: {e}")
        print(f"Тело ответа сервера: {e.response.text}")  # Это покажет точную причину (например, неверный folder_id)
        return None
    except Exception as e:
        print(f"Ошибка запроса к YandexGPT: {e}")
        return None

    # Защита от «фантазий» модели
    result_lower = result.lower().strip(" .,:;!?\"'")
    for topic in topics:
        if topic.lower() in result_lower or result_lower in topic.lower():
            return topic

    return None