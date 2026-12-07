import json
import re
import requests

YANDEX_GPT_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
MODEL_NAME = "yandexgpt-lite/latest"
REQUEST_TIMEOUT = 30


def _call_yandex_gpt(
    api_key: str,
    folder_id: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    max_tokens: int = 300,
) -> str | None:
    """Базовый запрос к YandexGPT API. Возвращает текст ответа или None при ошибке."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Api-Key {api_key}",
        "x-folder-id": folder_id,
    }

    payload = {
        "modelUri": f"gpt://{folder_id}/{MODEL_NAME}",
        "completionOptions": {
            "stream": False,
            "temperature": temperature,
            "maxTokens": str(max_tokens),
        },
        "messages": [
            {"role": "system", "text": system_prompt},
            {"role": "user", "text": user_prompt},
        ],
    }

    try:
        response = requests.post(
            YANDEX_GPT_URL,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
        return data["result"]["alternatives"][0]["message"]["text"].strip()
    except requests.RequestException as exc:
        print(f"[Alisa_gpt] Ошибка сети/API YandexGPT: {exc}")
        return None
    except (KeyError, IndexError, ValueError) as exc:
        print(f"[Alisa_gpt] Неожиданный формат ответа YandexGPT: {exc}")
        return None


def _clean_json_text(raw_text: str) -> str:
    """Убирает обёртки ```json ... ```, если модель добавила их в ответ."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _parse_json_object(raw_text: str) -> dict | None:
    """Извлекает и парсит JSON-объект {...} из ответа модели."""
    cleaned = _clean_json_text(raw_text)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    return None


# ==========================================================
# 1. ПЕРВИЧНАЯ ПРОВЕРКА И РАЗБИЕНИЕ НА ОТДЕЛЬНЫЕ ВОПРОСЫ
# ==========================================================
def route_user_message(api_key: str, folder_id: str, text: str) -> dict:
    """
    Определяет тип сообщения и разбивает его на отдельные вопросы по ТК РФ.
    Возвращает:
    {
        "is_tk_question": bool,
        "is_greeting": bool,
        "need_specialist": bool,
        "reply": str,
        "questions": list[str]
    }
    """
    system_prompt = (
        "Ты маршрутизатор сообщений в чат-боте ВКонтакте для студентов университета "
        "по трудовому законодательству РФ (ТК РФ).\n"
        "Проанализируй сообщение пользователя и верни СТРОГО валидный JSON-объект с пятью полями:\n"
        '1. "is_tk_question": true — если в сообщении есть хотя бы один вопрос или ситуация про работу, '
        "стажировку, работодателя, зарплату, договор, отпуск, права работника или ТК РФ; "
        "false — если вопроса по трудовому праву нет.\n"
        '2. "is_greeting": true — если пользователь здоровается или спрашивает, кто ты / что ты умеешь; '
        "иначе false.\n"
        '3. "need_specialist": true — если пользователь просит телефон/контакты специалиста или юриста '
        "либо хочет поговорить с живым человеком; иначе false.\n"
        '4. "reply": заполняй ТОЛЬКО если is_tk_question == false и is_greeting == false '
        "(например, ответ на «спасибо», «понятно» или отвлечённую фразу — 1-2 вежливых предложения без номеров телефонов). "
        'Во всех остальных случаях оставь пустую строку "".\n'
        '5. "questions": если is_tk_question == true, разбей сообщение на список отдельных '
        "самостоятельных вопросов по ТК РФ (от 1 до 5 вопросов). Если is_tk_question == false — верни [].\n"
        "Верни ТОЛЬКО JSON без пояснений."
    )

    raw_response = _call_yandex_gpt(
        api_key=api_key,
        folder_id=folder_id,
        system_prompt=system_prompt,
        user_prompt=f"Сообщение пользователя:\n{text}",
        temperature=0.1,
        max_tokens=350,
    )

    if not raw_response:
        return {
            "is_tk_question": True,
            "is_greeting": False,
            "need_specialist": False,
            "reply": "",
            "questions": [text],
        }

    parsed = _parse_json_object(raw_response)
    if parsed is not None:
        is_tk = bool(parsed.get("is_tk_question", True))
        is_greeting = bool(parsed.get("is_greeting", False))
        need_spec = bool(parsed.get("need_specialist", False))
        reply = str(parsed.get("reply", "")).strip()

        raw_questions = parsed.get("questions")
        questions: list[str] = []
        if isinstance(raw_questions, list):
            questions = [str(q).strip() for q in raw_questions if str(q).strip()]

        if is_tk and not questions:
            questions = [text]

        if not is_tk and not is_greeting and not reply:
            reply = "Если у вас появятся вопросы по трудовому законодательству РФ — напишите их сюда или выберите тему из списка ниже."

        return {
            "is_tk_question": is_tk,
            "is_greeting": is_greeting,
            "need_specialist": need_spec,
            "reply": reply,
            "questions": questions[:5],
        }

    return {
        "is_tk_question": True,
        "is_greeting": False,
        "need_specialist": False,
        "reply": "",
        "questions": [text],
    }


# ==========================================================
# 2. СТРОГАЯ ОЦЕНКА СОВПАДЕНИЯ ПО TOP-15
# ==========================================================
def evaluate_candidates(
    api_key: str,
    folder_id: str,
    user_question: str,
    candidates: list[list[str]],
) -> list[int] | None:
    """
    Принимает один вопрос пользователя и двумерный массив топ-15 вида [[вопрос, ответ], ...].
    Возвращает [индекс, процент_совпадения] (от 0 до 100) либо None.
    """
    if not candidates:
        return None

    lines = []
    for idx, pair in enumerate(candidates):
        lines.append(f"{idx}. Вопрос: {pair[0]}\n   Ответ: {pair[1]}")
    candidates_block = "\n".join(lines)

    system_prompt = (
        "Ты строгий эксперт по трудовому праву РФ. "
        "Тебе дан ОДИН вопрос пользователя и пронумерованный список пар «Вопрос + Ответ» из базы.\n"
        "Выбери ОДИН наиболее подходящий вопрос и строго оцени смысловое совпадение от 0 до 100.\n"
        "Шкала оценки:\n"
        "- 85-100: вопрос пользователя точно совпадает по смыслу, ответ полностью и прямо отвечает на него.\n"
        "- 80-84: вопрос очень близок по сути, ответ закрывает главный запрос без искажений.\n"
        "- 50-79: тема смежная (например, оба про работу или студента), но спрашивается о другом аспекте или условии.\n"
        "- 0-49: подходящего ответа в списке нет.\n"
        "Не завышай оценку: если ответ лишь косвенно касается темы, ставь не выше 65.\n"
        "Верни ТОЛЬКО JSON-массив из двух целых чисел: [индекс, процент]. "
        "Никакого другого текста. Пример: [2, 88]"
    )

    user_prompt = (
        f"Вопрос пользователя:\n{user_question}\n\n"
        f"Список возможных вопросов и ответов:\n{candidates_block}"
    )

    raw_response = _call_yandex_gpt(
        api_key=api_key,
        folder_id=folder_id,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=0.0,
        max_tokens=50,
    )

    if not raw_response:
        return None

    cleaned = _clean_json_text(raw_response)

    idx_val = None
    score_val = None

    match = re.search(r"\[[\s\S]*?\]", cleaned)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list) and len(parsed) >= 2:
                idx_val = int(parsed[0])
                score_val = int(round(float(parsed[1])))
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    if idx_val is None or score_val is None:
        numbers = re.findall(r"\d+", cleaned)
        if len(numbers) >= 2:
            idx_val = int(numbers[0])
            score_val = int(numbers[1])

    if idx_val is None or score_val is None:
        print(f"[Alisa_gpt] Не удалось распарсить оценку совпадения: {raw_response}")
        return None

    if idx_val < 0 or idx_val >= len(candidates):
        print(f"[Alisa_gpt] Некорректный индекс {idx_val} для списка длины {len(candidates)}")
        return None

    score_val = max(0, min(100, score_val))
    return [idx_val, score_val]


# ==========================================================
# 3. ДОБАВЛЕНИЕ ССЫЛОК НА ТК РФ К ОТВЕТУ ИЗ БАЗЫ + ФЛАГ СПЕЦИАЛИСТА
# ==========================================================
def enrich_answer_with_tk_refs(
    api_key: str,
    folder_id: str,
    user_question: str,
    base_answer: str,
) -> dict:
    """
    Дополняет ответ из Excel ссылками на конкретные статьи ТК РФ (если их нет)
    и решает, нужно ли предложить пользователю телефон специалиста.
    Возвращает {"answer": str, "need_specialist": bool}.
    """
    system_prompt = (
        "Ты юрист-консультант по трудовому законодательству РФ (ТК РФ).\n"
        "Тебе дан вопрос студента и базовый ответ из справочника.\n"
        "Задача:\n"
        "1. Сохрани смысл базового ответа и обязательно добавь в него ссылки на конкретные "
        "статьи Трудового кодекса РФ (например: «ст. 59 ТК РФ», «ч. 1 ст. 63 ТК РФ», «ст. 173 ТК РФ»). "
        "Если ссылки на статьи ТК РФ уже есть в тексте — оставь их и при необходимости уточни. "
        "Не выдумывай несуществующие веб-ссылки (URL).\n"
        "2. Определи поле need_specialist: true — если у студента конфликт с работодателем, "
        "нарушение прав (невыплата зарплаты, незаконное увольнение, принуждение, травма), "
        "сложный индивидуальный случай или прямая просьба о живой консультации; иначе false.\n"
        "3. ВАЖНО: никогда не пиши в ответе номера телефонов — программа добавит контакт сама.\n"
        "Верни ТОЛЬКО валидный JSON-объект:\n"
        '{"answer": "текст ответа со ссылками на статьи ТК РФ", "need_specialist": false}'
    )

    user_prompt = (
        f"Вопрос студента:\n{user_question}\n\n"
        f"Базовый ответ из справочника:\n{base_answer}"
    )

    raw_response = _call_yandex_gpt(
        api_key=api_key,
        folder_id=folder_id,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=0.1,
        max_tokens=600,
    )

    if not raw_response:
        return {"answer": base_answer, "need_specialist": False}

    parsed = _parse_json_object(raw_response)
    if parsed and parsed.get("answer"):
        return {
            "answer": str(parsed["answer"]).strip(),
            "need_specialist": bool(parsed.get("need_specialist", False)),
        }

    return {"answer": base_answer, "need_specialist": False}


# ==========================================================
# 4. САМОСТОЯТЕЛЬНЫЙ ОТВЕТ ИИ (ЕСЛИ В БАЗЕ НЕ НАШЛОСЬ СОВПАДЕНИЯ)
# ==========================================================
def generate_fallback_answer(
    api_key: str,
    folder_id: str,
    user_question: str,
) -> dict:
    """
    Когда в Excel нет подходящего вопроса (< 80%), ИИ сам даёт понятный ответ
    с обязательными ссылками на статьи ТК РФ и решает, нужен ли телефон специалиста.
    Возвращает {"answer": str, "need_specialist": bool}.
    """
    system_prompt = (
        "Ты юрист-консультант в студенческом боте ВКонтакте по трудовому законодательству РФ (ТК РФ).\n"
        "Подходящего готового ответа в базе FAQ не нашлось, поэтому ответь на вопрос студента сам.\n"
        "Правила:\n"
        "1. Ответь понятно, кратко и по существу (3-6 предложений).\n"
        "2. ОБЯЗАТЕЛЬНО приведи ссылки на применимые статьи Трудового кодекса РФ "
        "(например: «ст. 136 ТК РФ», «ч. 1 ст. 80 ТК РФ»). Не придумывай веб-ссылки (URL).\n"
        "3. Поставь need_specialist: true, если ситуация спорная, требует разбора документов, "
        "касается нарушения трудовых прав (невыплата зарплаты, незаконное увольнение, споры с работодателем) "
        "или ты не уверен в деталях индивидуального случая; иначе false.\n"
        "4. ВАЖНО: никогда не пиши в ответе номера телефонов — программа подставит номер сама.\n"
        "Верни ТОЛЬКО валидный JSON-объект:\n"
        '{"answer": "ваш ответ со ссылками на статьи ТК РФ", "need_specialist": true}'
    )

    raw_response = _call_yandex_gpt(
        api_key=api_key,
        folder_id=folder_id,
        system_prompt=system_prompt,
        user_prompt=f"Вопрос студента:\n{user_question}",
        temperature=0.2,
        max_tokens=700,
    )

    if not raw_response:
        return {
            "answer": (
                "Не удалось автоматически сформировать ответ по вашему вопросу. "
                "Попробуйте выбрать близкую тему из списка ниже или обратитесь к специалисту."
            ),
            "need_specialist": True,
        }

    parsed = _parse_json_object(raw_response)
    if parsed and parsed.get("answer"):
        return {
            "answer": str(parsed["answer"]).strip(),
            "need_specialist": bool(parsed.get("need_specialist", False)),
        }

    return {"answer": _clean_json_text(raw_response), "need_specialist": True}