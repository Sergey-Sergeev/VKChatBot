import threading
import json
import sys
import time
import traceback
from pathlib import Path
from error_logger import install_global_excepthook, log_error

CURRENT_DIR = Path(__file__).resolve().parent
SOURCE_DIR = CURRENT_DIR / "Source"
if SOURCE_DIR.is_dir() and str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

from paths import PROJECT_ROOT, is_frozen
from settings_manager import (
    load_or_create_yandex_gpt_settings,
    load_or_create_vk_settings,
    load_or_create_specialist_phone,
)
from yandex_gpt import (
    route_user_message,
    evaluate_candidates,
    enrich_answer_with_tk_refs,
    generate_fallback_answer,
)
from excel_handler import load_questions
from vector_search import sync_embeddings, find_top_matches
from feedback_handler import save_feedback
from vk_handler import (
    FAQ_LIST_INTRO,
    OTHER_QUESTIONS_INTRO,
    has_tk_reference,
    build_ordered_catalog,
    save_user_top,
    get_remaining_items,
    pick_question_from_session,
    claim_feedback_item,
    update_rated_message,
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
TOP_LIMIT = 5         # оптимальный баланс точности и расхода токенов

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

_ENRICHED_CACHE: dict[str, dict] = {}


def _pause_if_frozen() -> None:
    """Не даёт окну .exe закрыться мгновенно, чтобы пользователь успел прочитать ошибку."""
    if is_frozen():
        input("\nНажмите Enter для выхода...")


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
    Возвращает ответ из Excel со ссылками на ТК РФ без лишних обращений к ИИ,
    если ссылки уже присутствуют в таблице.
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
    """Собирает и отправляет объединённый каталог вопросов с кнопками."""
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
    """Обрабатывает один конкретный вопрос по ТК РФ через векторный поиск и YandexGPT."""
    top_matches = find_top_matches(
        api_key, folder_id, question_text, indexed_rows, top_n=TOP_LIMIT
    )
    print(f"[Vector] Подвопрос: «{question_text}» | Кандидатов: {len(top_matches)}")

    evaluation = (
        evaluate_candidates(api_key, folder_id, question_text, top_matches)
        if top_matches
        else None
    )
    print(f"[YandexGPT] Оценка [индекс, процент]: {evaluation}")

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
                "source": "FAQ (Excel)",
                "user_question": question_text,
                "title": best_question,
                "answer": enriched["answer"],
                "need_specialist": enriched["need_specialist"],
                "top_matches": top_matches,
                "matched_question": best_question,
            }

        if confidence > 0 and best_idx != 0:
            best_pair = top_matches.pop(best_idx)
            top_matches.insert(0, best_pair)

    print(f"[Bot] Совпадение ниже {MATCH_THRESHOLD}% — отвечает ИИ со ссылками на ТК РФ.")
    fallback = generate_fallback_answer(api_key, folder_id, question_text)
    return {
        "from_faq": False,
        "source": "ИИ (YandexGPT)",
        "user_question": question_text,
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
    """Обрабатывает входящий текстовый запрос студента."""
    text_clean = text.strip()
    if not text_clean:
        send_text(vk, user_id, "Пожалуйста, напишите ваш вопрос текстом.")
        return

    if text_clean.lower().strip(" !?.,") in WELCOME_TRIGGERS:
        send_direct_answer(vk, user_id, WELCOME_TEXT)
        _send_faq_catalog(vk, user_id, all_rows, intro_text=FAQ_LIST_INTRO)
        return

    print(f"\n[VK] Новое сообщение от {user_id}: {text_clean}")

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

    for i, res in enumerate(results):
        is_last = i == len(results) - 1
        phone_to_send = specialist_phone if (is_last and need_specialist) else None
        feedback_meta = {
            "user_question": res["user_question"],
            "title": res["title"],
            "answer": res["answer"],
            "source": res["source"],
        }

        if res["from_faq"] or len(results) > 1:
            send_qa_answer(
                vk,
                user_id,
                res["title"],
                res["answer"],
                specialist_phone=phone_to_send,
                feedback_meta=feedback_meta,
            )
        else:
            send_direct_answer(
                vk,
                user_id,
                res["answer"],
                specialist_phone=phone_to_send,
                feedback_meta=feedback_meta,
            )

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
    """Обрабатывает нажатия на inline callback-кнопки (FAQ, пагинация, оценка ответа)."""
    event_id = event_obj.get("event_id")
    user_id = event_obj.get("user_id")
    peer_id = event_obj.get("peer_id")
    cmid = event_obj.get("conversation_message_id")
    payload = _parse_payload(event_obj.get("payload"))

    if not event_id or user_id is None or peer_id is None:
        return

    action_type = payload.get("type")

    # 1. Оценка полезности ответа
    if action_type == "rate":
        fid = payload.get("fid")
        val = payload.get("val")
        if fid is None or val not in {"up", "down"}:
            answer_callback_event(vk, event_id, user_id, peer_id)
            return

        status, entry = claim_feedback_item(int(fid))
        if status == "expired":
            answer_callback_event(
                vk, event_id, user_id, peer_id, snackbar_text="Эта оценка уже устарела."
            )
            return
        if status == "already_rated" or entry is None:
            answer_callback_event(
                vk, event_id, user_id, peer_id, snackbar_text="Вы уже оценили этот ответ."
            )
            return

        is_helpful = val == "up"
        save_feedback(
            user_id=user_id,
            user_question=entry["user_question"],
            title=entry["title"],
            bot_answer=entry["answer"],
            source=entry["source"],
            is_helpful=is_helpful,
        )

        snackbar = "Спасибо за оценку! 👍" if is_helpful else "Спасибо за отзыв, учтём!"
        answer_callback_event(vk, event_id, user_id, peer_id, snackbar_text=snackbar)

        update_rated_message(
            vk=vk,
            peer_id=peer_id,
            conversation_message_id=cmid,
            original_text=entry["message_text"],
            is_helpful=is_helpful,
            specialist_phone=specialist_phone,
        )
        return

    # Для остальных кнопок подтверждаем нажатие сразу
    answer_callback_event(vk, event_id, user_id, peer_id)

    # 2. Выбор вопроса из каталога FAQ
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
            feedback_meta={
                "user_question": question,
                "title": question,
                "answer": enriched["answer"],
                "source": "Кнопка FAQ",
            },
        )

        if remaining:
            send_top_questions(
                vk,
                user_id,
                remaining,
                intro_text=OTHER_QUESTIONS_INTRO,
                page=0,
            )

    # 3. Перелистывание страниц каталога
    elif action_type == "faq_page":
        page = int(payload.get("page", 0))
        update_top_questions_page(vk, user_id, peer_id, cmid, page)



class _SwitchableStream:
    """Обёртка над stdout/stderr, которая пропускает вывод только при включённых логах."""

    def __init__(self, stream, controller: "ConsoleLogController") -> None:
        self._stream = stream
        self._controller = controller

    def write(self, data: str) -> int:
        return self._controller.write_log(self._stream, data)

    def flush(self) -> None:
        if not self._controller.is_muted():
            self._stream.flush()

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


class ConsoleLogController:
    """Управляет выводом логов в консоль во время работы бота."""

    def __init__(self) -> None:
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._enabled = False
        self._active = False
        self._lock = threading.Lock()

    def start_silent_mode(self) -> None:
        """Включает перехват логов (изначально логи выключены)."""
        self._enabled = False
        self._active = True
        if self._orig_stdout is not None:
            sys.stdout = _SwitchableStream(self._orig_stdout, self)
        if self._orig_stderr is not None:
            sys.stderr = _SwitchableStream(self._orig_stderr, self)

    def restore(self) -> None:
        """Возвращает стандартные потоки вывода при завершении программы."""
        self._active = False
        sys.stdout = self._orig_stdout
        sys.stderr = self._orig_stderr

    def set_logging(self, enabled: bool) -> None:
        self._enabled = enabled

    def is_muted(self) -> bool:
        return self._active and not self._enabled

    def system_print(self, text: str) -> None:
        """Всегда печатает системное сообщение в консоль, даже при выключенных логах."""
        if self._orig_stdout is None:
            return
        with self._lock:
            self._orig_stdout.write(text + "\n")
            self._orig_stdout.flush()

    def write_log(self, stream, data: str) -> int:
        if self.is_muted():
            return len(data)
        with self._lock:
            stream.write(data)
            stream.flush()
        return len(data)


def _console_command_listener(log_controller: ConsoleLogController) -> None:
    """Фоновый поток для приёма команд /logon и /logoff в консоли."""
    while True:
        try:
            line = sys.stdin.readline()
        except (EOFError, OSError):
            break

        if not line:
            break

        cmd = line.strip().lower()
        if not cmd:
            continue

        if cmd == "/logon":
            log_controller.set_logging(True)
            log_controller.system_print("[Система] Логи ВКЛЮЧЕНЫ. Для отключения введите /logoff")
        elif cmd == "/logoff":
            log_controller.set_logging(False)
            log_controller.system_print("[Система] Логи ВЫКЛЮЧЕНЫ. Для включения введите /logon")
        else:
            log_controller.system_print("[Система] Неизвестная команда. Доступно: /logon, /logoff")



def main() -> None:
    install_global_excepthook()

    print("=== Запуск VK-бота по трудовому законодательству ===")
    print(f"Рабочая папка проекта: {PROJECT_ROOT}\n")

    print("[1/4] Проверка настроек YandexGPT...")
    api_key, folder_id = load_or_create_yandex_gpt_settings()
    print("[1/4] YandexGPT готов к работе.")

    print("[2/4] Проверка настроек VK и подключение к API...")
    token, group_id = load_or_create_vk_settings()
    try:
        vk_session = vk_api.VkApi(token=token, api_version="5.131")
        vk = vk_session.get_api()
        longpoll = VkBotLongPoll(vk_session, group_id)
    except Exception as exc:
        log_error("Ошибка инициализации VK API", exc)
        print("ОШИБКА инициализации VK API (проверь токен и ID сообщества):")
        traceback.print_exc()
        _pause_if_frozen()
        return
    print("[2/4] VK-бот подключён.")

    print("[3/4] Проверка телефона специалиста...")
    specialist_phone = load_or_create_specialist_phone()
    print(f"[3/4] Телефон специалиста загружен: {specialist_phone}")

    print("[4/4] Поиск/загрузка Excel и синхронизация векторного индекса...")
    try:
        all_rows = load_questions()
    except FileNotFoundError as exc:
        log_error("Не найден файл таблицы questions.xlsx", exc)
        print(f"ОШИБКА: {exc}")
        _pause_if_frozen()
        return
    except Exception as exc:
        log_error("Ошибка чтения Excel-таблицы", exc)
        print("ОШИБКА при чтении Excel:")
        traceback.print_exc()
        _pause_if_frozen()
        return

    indexed_rows = sync_embeddings(api_key, folder_id, all_rows)
    print(
        f"[4/4] База готова: всего вопросов — {len(all_rows)}, "
        f"в векторном поиске — {len(indexed_rows)}.\n"
    )

    if not indexed_rows:
        print("ВНИМАНИЕ: векторный индекс пуст!")

    print("=== Бот запущен и ожидает сообщения в VK ===")
    print("Логирование по умолчанию ВЫКЛЮЧЕНО (критические ошибки пишутся в Data/errors.log).")
    print("Команды в консоли: /logon — включить логи, /logoff — выключить логи.\n")

    log_controller = ConsoleLogController()
    log_controller.start_silent_mode()

    cmd_thread = threading.Thread(
        target=_console_command_listener,
        args=(log_controller,),
        daemon=True,
    )
    cmd_thread.start()

    try:
        while True:
            try:
                for event in longpoll.listen():
                    if event.type == VkBotEventType.MESSAGE_NEW:
                        message = event.obj.message
                        user_id = message.get("from_id")
                        text = message.get("text", "")
                        if user_id is None or user_id < 0:
                            continue
                        try:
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
                        except Exception as exc:
                            log_error(f"Сбой обработки сообщения от {user_id}", exc)
                            traceback.print_exc()

                    elif event.type == VkBotEventType.MESSAGE_EVENT:
                        try:
                            handle_callback_event(
                                vk,
                                api_key,
                                folder_id,
                                specialist_phone,
                                event.obj,
                            )
                        except Exception as exc:
                            log_error("Сбой обработки callback-кнопки", exc)
                            traceback.print_exc()

            except KeyboardInterrupt:
                log_controller.system_print("\nБот остановлен пользователем.")
                break
            except Exception as exc:
                log_error("Сбой соединения VK LongPoll (переподключение через 3 сек)", exc)
                print("[VK] Потеряно соединение LongPoll, переподключение через 3 сек...")
                traceback.print_exc()
                time.sleep(3)
    finally:
        log_controller.restore()


if __name__ == "__main__":
    main()