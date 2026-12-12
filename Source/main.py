import json
import sys
import time
import traceback
from pathlib import Path

CURRENT_DIR = Path(__file__).resolve().parent
SOURCE_DIR = CURRENT_DIR / "Source"
if SOURCE_DIR.is_dir() and str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

from settings_manager import (
    load_or_create_alisa_settings,
    load_or_create_vk_settings,
    load_or_create_specialist_phone,
)
from Alisa_gpt import (
    route_user_message,
    evaluate_candidates,
    enrich_answer_with_tk_refs,
    generate_fallback_answer,
)
from excel_handler import load_questions
from vector_search import sync_embeddings, find_top_matches
from vk_handler import (
    FAQ_LIST_INTRO,
    OTHER_QUESTIONS_INTRO,
    has_tk_reference,
    build_ordered_catalog,
    save_user_top,
    get_remaining_items,
    pick_question_from_session,
    send_text,
    send_qa_answer,
    send_direct_answer,
    send_top_questions,
    update_top_questions_page,
    answer_callback_event,
)

# ==========================================================
# НАСТРОЙКИ БОТА
# ==========================================================
MATCH_THRESHOLD = 80  # минимальный процент смыслового совпадения
TOP_LIMIT = 15

WELCOME_TRIGGERS = {
    "привет",
    "приветствую",
    "здравствуй",
    "здравствуйте",
    "добрый день",
    "доброе утро",
    "добрый вечер",
    "начать",
    "старт",
    "start",
}

WELCOME_TEXT = (
    "Здравствуйте! Я чат-бот-помощник университета по трудовому законодательству РФ (ТК РФ) для студентов.\n"
    "Я отвечаю на частые вопросы о трудоустройстве, стажировках, зарплате, учебном отпуске и ваших правах, "
    "приводя ссылки на статьи ТК РФ.\n\n"
    "Напишите свой вопрос своими словами или выберите подходящую тему из списка ниже."
)

# Кэш обогащённых ответов (чтобы не вызывать ИИ повторно для одной и той же строки Excel)
_ENRICHED_CACHE: dict[str, dict] = {}


def _parse_payload(raw_payload) -> dict:
    """Безопасно преобразует payload из callback-события в словарь."""
    if isinstance(raw_payload, dict):
        return raw_payload
    if isinstance(raw_payload, str):
        try:
            parsed = json.loads(raw_payload)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def _get_faq_answer_with_refs(
    api_key: str,
    folder_id: str,
    question: str,
    base_answer: str,
    user_query: str | None = None,
) -> dict:
    """
    Возвращает ответ из Excel со ссылками на ТК РФ:
    - если в Excel уже есть ссылка на ТК РФ или URL -> ИИ НЕ вызывается;
    - иначе берёт из кэша или один раз дополняет через Алису и кэширует.
    """
    if has_tk_reference(base_answer):
        print("[Bot] Ссылка на ТК РФ уже есть в Excel — пропускаю лишний запрос к ИИ.")
        return {"answer": base_answer, "need_specialist": False}

    if question in _ENRICHED_CACHE:
        return _ENRICHED_CACHE[question]

    enriched = enrich_answer_with_tk_refs(
        api_key, folder_id, user_query or question, base_answer
    )
    _ENRICHED_CACHE[question] = enriched
    return enriched


def _send_faq_catalog(
    vk,
    user_id: int,
    all_rows: list[dict],
    top_pairs: list[list[str]] | None = None,
    exclude_questions: list[str] | None = None,
    intro_text: str = FAQ_LIST_INTRO,
) -> None:
    """
    Собирает единый список (оставшийся TOP-15 + все остальные вопросы Excel),
    сохраняет его в сессию пользователя и отправляет с кнопками.
    """
    catalog = build_ordered_catalog(
        all_rows=all_rows,
        top_pairs=top_pairs,
        exclude_questions=exclude_questions,
    )
    if not catalog:
        return

    save_user_top(user_id, catalog, intro_text=intro_text)
    send_top_questions(
        vk,
        user_id,
        get_remaining_items(user_id),
        intro_text=intro_text,
        page=0,
    )


def _process_single_question(
    api_key: str,
    folder_id: str,
    indexed_rows: list[dict],
    question_text: str,
) -> dict:
    """
    Обрабатывает один конкретный вопрос по ТК РФ через векторный поиск и Алису.
    """
    top_matches = find_top_matches(
        api_key, folder_id, question_text, indexed_rows, top_n=TOP_LIMIT
    )
    print(f"[Vector] Подвопрос: «{question_text}» | Кандидатов: {len(top_matches)}")

    evaluation = (
        evaluate_candidates(api_key, folder_id, question_text, top_matches)
        if top_matches
        else None
    )
    print(f"[Alisa] Оценка [индекс, процент]: {evaluation}")

    if evaluation is not None:
        best_idx, confidence = evaluation

        if confidence >= MATCH_THRESHOLD:
            best_question, best_answer = top_matches[best_idx]
            print(f"[Bot] Уверенный ответ ({confidence}%): {best_question}")

            enriched = _get_faq_answer_with_refs(
                api_key,
                folder_id,
                best_question,
                best_answer,
                user_query=question_text,
            )
            return {
                "from_faq": True,
                "title": best_question,
                "answer": enriched["answer"],
                "need_specialist": enriched["need_specialist"],
                "top_matches": top_matches,
                "matched_question": best_question,
            }

        if confidence > 0 and best_idx != 0:
            best_pair = top_matches.pop(best_idx)
            top_matches.insert(0, best_pair)

    print(f"[Bot] Совпадение < {MATCH_THRESHOLD}% — отвечает ИИ со ссылками на ТК РФ.")
    fallback = generate_fallback_answer(api_key, folder_id, question_text)
    return {
        "from_faq": False,
        "title": question_text,
        "answer": fallback["answer"],
        "need_specialist": fallback["need_specialist"],
        "top_matches": top_matches,
        "matched_question": None,
    }


def handle_text_message(
    vk,
    api_key: str,
    folder_id: str,
    all_rows: list[dict],
    indexed_rows: list[dict],
    specialist_phone: str,
    user_id: int,
    text: str,
) -> None:
    """Обрабатывает входящий текстовый запрос студента (в том числе несколько вопросов сразу)."""
    text_clean = text.strip()
    if not text_clean:
        send_text(vk, user_id, "Пожалуйста, напишите ваш вопрос текстом.")
        return

    if text_clean.lower().strip(" !?.,") in WELCOME_TRIGGERS:
        send_direct_answer(vk, user_id, WELCOME_TEXT)
        _send_faq_catalog(vk, user_id, all_rows, intro_text=FAQ_LIST_INTRO)
        return

    print(f"\n[VK] Новое сообщение от {user_id}: {text_clean}")

    # 1. Первичная проверка и разбиение на отдельные вопросы
    route = route_user_message(api_key, folder_id, text_clean)
    is_tk_question = route["is_tk_question"]
    need_specialist = route["need_specialist"]
    sub_questions = route.get("questions") or [text_clean]
    print(
        f"[Router] ТК РФ: {is_tk_question} | Приветствие: {route.get('is_greeting')} | "
        f"Специалист: {need_specialist} | Подвопросов: {len(sub_questions)}"
    )

    if not is_tk_question:
        phone_to_send = specialist_phone if need_specialist else None
        reply_text = WELCOME_TEXT if route.get("is_greeting") else route["reply"]
        send_direct_answer(vk, user_id, reply_text, specialist_phone=phone_to_send)
        _send_faq_catalog(vk, user_id, all_rows, intro_text=FAQ_LIST_INTRO)
        return

    wait_msg = (
        "Анализирую ваши вопросы…"
        if len(sub_questions) > 1
        else "Анализирую ваш вопрос…"
    )
    send_text(vk, user_id, wait_msg)

    # 2. Обрабатываем каждый вопрос отдельно
    combined_top: list[list[str]] = []
    matched_questions: list[str] = []
    results: list[dict] = []

    for sub_q in sub_questions:
        res = _process_single_question(api_key, folder_id, indexed_rows, sub_q)
        results.append(res)
        need_specialist = need_specialist or res["need_specialist"]
        combined_top.extend(res["top_matches"])
        if res["matched_question"]:
            matched_questions.append(res["matched_question"])

    # 3. Отправляем ответы (телефон специалиста добавляем один раз — к последнему ответу)
    for i, res in enumerate(results):
        is_last = i == len(results) - 1
        phone_to_send = specialist_phone if (is_last and need_specialist) else None

        if res["from_faq"] or len(results) > 1:
            send_qa_answer(
                vk,
                user_id,
                res["title"],
                res["answer"],
                specialist_phone=phone_to_send,
            )
        else:
            send_direct_answer(
                vk,
                user_id,
                res["answer"],
                specialist_phone=phone_to_send,
            )

    # 4. Один раз в конце прикрепляем оставшиеся вопросы из топа + все остальные вопросы базы
    _send_faq_catalog(
        vk,
        user_id,
        all_rows,
        top_pairs=combined_top,
        exclude_questions=matched_questions,
        intro_text=FAQ_LIST_INTRO,
    )


def handle_callback_event(
    vk,
    api_key: str,
    folder_id: str,
    specialist_phone: str,
    event_obj,
) -> None:
    """Обрабатывает нажатия на inline callback-кнопки."""
    event_id = event_obj.get("event_id")
    user_id = event_obj.get("user_id")
    peer_id = event_obj.get("peer_id")
    cmid = event_obj.get("conversation_message_id")
    payload = _parse_payload(event_obj.get("payload"))

    if not event_id or user_id is None or peer_id is None:
        return

    answer_callback_event(vk, event_id, user_id, peer_id)

    action_type = payload.get("type")

    if action_type == "faq_pick":
        item_id = payload.get("id")
        if item_id is None:
            return

        picked = pick_question_from_session(user_id, int(item_id))
        if picked is None:
            send_text(
                vk,
                user_id,
                "Этот список вопросов устарел (возможно, бот перезапускался). "
                "Напишите ваш вопрос ещё раз.",
            )
            return

        question, answer, remaining = picked
        print(f"[VK] Пользователь {user_id} выбрал кнопку: {question}")

        enriched = _get_faq_answer_with_refs(api_key, folder_id, question, answer)
        phone_to_send = specialist_phone if enriched["need_specialist"] else None

        send_qa_answer(
            vk,
            user_id,
            question,
            enriched["answer"],
            specialist_phone=phone_to_send,
        )

        if remaining:
            send_top_questions(
                vk,
                user_id,
                remaining,
                intro_text=OTHER_QUESTIONS_INTRO,
                page=0,
            )

    elif action_type == "faq_page":
        page = int(payload.get("page", 0))
        update_top_questions_page(vk, user_id, peer_id, cmid, page)


def main() -> None:
    print("=== Запуск VK-бота по трудовому законодательству ===\n")

    print("[1/4] Проверка настроек YandexGPT...")
    api_key, folder_id = load_or_create_alisa_settings()
    print("[1/4] YandexGPT готов к работе.")

    print("[2/4] Проверка настроек VK и подключение к API...")
    token, group_id = load_or_create_vk_settings()
    try:
        vk_session = vk_api.VkApi(token=token, api_version="5.131")
        vk = vk_session.get_api()
        longpoll = VkBotLongPoll(vk_session, group_id)
    except Exception:
        print("ОШИБКА инициализации VK API (проверь токен и ID сообщества):")
        traceback.print_exc()
        return
    print("[2/4] VK-бот подключён.")

    print("[3/4] Проверка телефона специалиста...")
    specialist_phone = load_or_create_specialist_phone()
    print(f"[3/4] Телефон специалиста загружен: {specialist_phone}")

    print("[4/4] Загрузка Excel и синхронизация векторного индекса...")
    try:
        all_rows = load_questions()
    except FileNotFoundError as exc:
        print(f"ОШИБКА: {exc}")
        return
    except Exception:
        print("ОШИБКА при чтении Excel:")
        traceback.print_exc()
        return

    indexed_rows = sync_embeddings(api_key, folder_id, all_rows)
    print(
        f"[4/4] База готова: всего вопросов — {len(all_rows)}, "
        f"в векторном поиске — {len(indexed_rows)}.\n"
    )

    if not indexed_rows:
        print("ВНИМАНИЕ: векторный индекс пуст!")

    print("=== Бот запущен и ожидает сообщения в VK ===")

    while True:
        try:
            for event in longpoll.listen():
                if event.type == VkBotEventType.MESSAGE_NEW:
                    message = event.obj.message
                    user_id = message.get("from_id")
                    text = message.get("text", "")
                    if user_id is None or user_id < 0:
                        continue
                    handle_text_message(
                        vk,
                        api_key,
                        folder_id,
                        all_rows,
                        indexed_rows,
                        specialist_phone,
                        user_id,
                        text,
                    )

                elif event.type == VkBotEventType.MESSAGE_EVENT:
                    handle_callback_event(
                        vk,
                        api_key,
                        folder_id,
                        specialist_phone,
                        event.obj,
                    )

        except KeyboardInterrupt:
            print("\nБот остановлен пользователем.")
            break
        except Exception:
            print("[VK] Потеряно соединение LongPoll, переподключение через 3 сек...")
            traceback.print_exc()
            time.sleep(3)


if __name__ == "__main__":
    main()