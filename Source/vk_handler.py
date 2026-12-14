import json
import re
import traceback
from collections import OrderedDict
from urllib.parse import quote_plus
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
from vk_api.utils import get_random_id

# Ограничения VK API для inline-клавиатур
MAX_BUTTON_LABEL_LEN = 40
MAX_INLINE_WITHOUT_PAGING = 6
QUESTIONS_PER_PAGE = 5
MAX_PENDING_FEEDBACK = 500

FAQ_LIST_INTRO = (
    "Вот часто задаваемые вопросы по ТК РФ — выберите интересующий "
    "или полистайте список:"
)

OTHER_QUESTIONS_INTRO = (
    "Вот оставшиеся часто задаваемые вопросы по ТК РФ — выберите следующий "
    "или полистайте список:"
)

LONG_QUESTIONS_HINT = (
    "Полный текст длинных вопросов (номера совпадают с кнопками ниже):"
)

TK_REF_PATTERN = re.compile(
    r"(?P<ref>"
    r"(?:(?:абз\.|п\.|пп\.|ч\.)\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*\s*)*"
    r"(?:ст\.ст\.|ст\.|статья|статьи|статье|статью|статьей|статьях|статьями)\s*"
    r"\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*"
    r"\s*(?:ТК\s*РФ|Трудового\s+кодекса\s+РФ)"
    r")"
    r"(?!\s*\(?https?://)",
    flags=re.IGNORECASE,
)

# Хранилище текущего списка вопросов по каждому пользователю
_USER_SESSIONS: dict[int, dict] = {}

# Хранилище ответов, ожидающих оценки полезности (ограничено последними 500 записями)
_PENDING_FEEDBACK: OrderedDict[int, dict] = OrderedDict()
_FEEDBACK_COUNTER = 0


def has_tk_reference(text: str) -> bool:
    """Проверяет, есть ли в ответе упоминание статьи ТК РФ или готовая ссылка."""
    if not text:
        return False
    lowered = text.lower()
    if "http://" in lowered or "https://" in lowered:
        return True
    if "тк рф" in lowered or "трудового кодекса рф" in lowered:
        return True
    return bool(TK_REF_PATTERN.search(text))


def add_consultant_links(text: str) -> str:
    """Находит упоминания статей ТК РФ и подставляет рядом ссылку на поиск КонсультантПлюс."""
    if not text:
        return text

    def _replace(match: re.Match) -> str:
        ref_text = " ".join(match.group("ref").split())
        encoded_query = quote_plus(ref_text)
        url = f"https://www.consultant.ru/search/?q={encoded_query}"
        return f"{ref_text} ({url})"

    return TK_REF_PATTERN.sub(_replace, text)


def truncate_label(text: str, max_len: int = MAX_BUTTON_LABEL_LEN) -> str:
    """Обрезает текст кнопки под лимит VK (40 символов)."""
    clean = " ".join(text.split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def format_specialist_note(phone_number: str | None) -> str:
    """Возвращает блок с телефоном специалиста для добавления в конец ответа."""
    if not phone_number:
        return ""
    return (
        "\n\nЕсли вам нужна индивидуальная консультация специалиста по трудовому праву, "
        f"вы можете позвонить по номеру: {phone_number}"
    )


def _register_feedback_item(feedback_meta: dict, message_text: str) -> int:
    """Сохраняет метаданные ответа для последующей оценки и возвращает его ID."""
    global _FEEDBACK_COUNTER
    _FEEDBACK_COUNTER += 1
    fid = _FEEDBACK_COUNTER

    _PENDING_FEEDBACK[fid] = {
        "user_question": feedback_meta.get("user_question", ""),
        "title": feedback_meta.get("title", ""),
        "answer": feedback_meta.get("answer", ""),
        "source": feedback_meta.get("source", ""),
        "message_text": message_text,
        "rated": False,
    }

    while len(_PENDING_FEEDBACK) > MAX_PENDING_FEEDBACK:
        _PENDING_FEEDBACK.popitem(last=False)

    return fid


def build_rating_keyboard(feedback_id: int) -> str:
    """Собирает inline-клавиатуру из двух кнопок оценки в один ряд."""
    keyboard = VkKeyboard(inline=True)
    keyboard.add_callback_button(
        label="👍 Полезно",
        color=VkKeyboardColor.POSITIVE,
        payload={"type": "rate", "fid": feedback_id, "val": "up"},
    )
    keyboard.add_callback_button(
        label="👎 Не помогло",
        color=VkKeyboardColor.NEGATIVE,
        payload={"type": "rate", "fid": feedback_id, "val": "down"},
    )
    return keyboard.get_keyboard()


def claim_feedback_item(feedback_id: int) -> tuple[str, dict | None]:
    """
    Проверяет статус оценки по ID.
    Возвращает ("ok", entry), ("already_rated", None) или ("expired", None).
    """
    entry = _PENDING_FEEDBACK.get(feedback_id)
    if entry is None:
        return "expired", None
    if entry.get("rated"):
        return "already_rated", None
    entry["rated"] = True
    return "ok", entry


def update_rated_message(
    vk,
    peer_id: int,
    conversation_message_id: int | None,
    original_text: str,
    is_helpful: bool,
    specialist_phone: str | None = None,
) -> None:
    """
    Редактирует оценённое сообщение: убирает кнопки оценки и дописывает благодарность.
    При отрицательной оценке дополнительно указывает телефон специалиста (если его не было).
    """
    if not conversation_message_id:
        return

    if is_helpful:
        suffix = "\n\n✅ Спасибо за оценку!"
    else:
        suffix = "\n\n📝 Спасибо за отзыв, мы учтём его!"
        if specialist_phone and specialist_phone not in original_text:
            suffix += (
                "\nЕсли ответ не решил вашу задачу, вы можете уточнить вопрос "
                f"или позвонить специалисту: {specialist_phone}"
            )

    try:
        # Вызов messages.edit без параметра keyboard убирает inline-кнопки оценки
        vk.messages.edit(
            peer_id=peer_id,
            conversation_message_id=conversation_message_id,
            message=f"{original_text}{suffix}",
        )
    except Exception:
        traceback.print_exc()


def build_ordered_catalog(
    all_rows: list[dict],
    top_pairs: list[list[str]] | None = None,
    exclude_questions: list[str] | None = None,
) -> list[list[str]]:
    """
    Формирует единый список вопросов без дубликатов:
    сначала идут вопросы из топа, затем все остальные вопросы из Excel.
    """
    excluded = {q.strip().lower() for q in (exclude_questions or []) if q}
    seen: set[str] = set()
    catalog: list[list[str]] = []

    def add_pair(question: str, answer: str) -> None:
        key = question.strip().lower()
        if not key or key in excluded or key in seen:
            return
        seen.add(key)
        catalog.append([question, answer])

    for pair in (top_pairs or []):
        if len(pair) >= 2:
            add_pair(pair[0], pair[1])

    for row in all_rows:
        add_pair(row["question"], row["answer"])

    return catalog


def save_user_top(
    user_id: int,
    ordered_pairs: list[list[str]],
    intro_text: str = FAQ_LIST_INTRO,
) -> None:
    """Сохраняет для пользователя упорядоченный список вопросов и ответов."""
    items_map = {idx: (pair[0], pair[1]) for idx, pair in enumerate(ordered_pairs)}
    _USER_SESSIONS[user_id] = {
        "items": items_map,
        "remaining_ids": list(items_map.keys()),
        "intro": intro_text,
    }


def get_remaining_items(user_id: int) -> list[dict]:
    """Возвращает оставшиеся вопросы пользователя."""
    session = _USER_SESSIONS.get(user_id)
    if not session:
        return []

    result = []
    for item_id in session["remaining_ids"]:
        pair = session["items"].get(item_id)
        if pair:
            result.append({"id": item_id, "question": pair[0], "answer": pair[1]})
    return result


def pick_question_from_session(
    user_id: int,
    item_id: int,
) -> tuple[str, str, list[dict]] | None:
    """Достаёт выбранный вопрос и убирает его из оставшихся."""
    session = _USER_SESSIONS.get(user_id)
    if not session:
        return None

    pair = session["items"].get(item_id)
    if not pair:
        return None

    if item_id in session["remaining_ids"]:
        session["remaining_ids"].remove(item_id)

    session["intro"] = OTHER_QUESTIONS_INTRO
    remaining = get_remaining_items(user_id)
    return pair[0], pair[1], remaining


def _paginate_items(items: list[dict], page: int) -> tuple[list[dict], int, int]:
    """Разбивает список вопросов на страницы с учётом лимита inline-кнопок VK."""
    total = len(items)
    if total <= MAX_INLINE_WITHOUT_PAGING:
        return items, 0, 1

    total_pages = (total + QUESTIONS_PER_PAGE - 1) // QUESTIONS_PER_PAGE
    safe_page = max(0, min(page, total_pages - 1))
    start = safe_page * QUESTIONS_PER_PAGE
    end = start + QUESTIONS_PER_PAGE
    return items[start:end], safe_page, total_pages


def build_questions_message_and_keyboard(
    intro_text: str,
    items: list[dict],
    page: int = 0,
) -> tuple[str, str | None]:
    """
    Формирует сообщение перед кнопками и inline-клавиатуру:
    все кнопки пронумерованы; длинные вопросы (больше 40 символов)
    выносятся полным текстом перед кнопками с тем же номером.
    """
    if not items:
        return intro_text, None

    page_items, safe_page, total_pages = _paginate_items(items, page)
    start_num = safe_page * QUESTIONS_PER_PAGE + 1

    lines = [intro_text]
    long_question_lines: list[str] = []
    keyboard = VkKeyboard(inline=True)

    for idx_on_page, item in enumerate(page_items):
        display_num = start_num + idx_on_page
        clean_question = " ".join(item["question"].split())
        numbered_question = f"{display_num}. {clean_question}"

        if len(numbered_question) > MAX_BUTTON_LABEL_LEN:
            long_question_lines.append(numbered_question)

        btn_label = truncate_label(numbered_question)
        keyboard.add_callback_button(
            label=btn_label,
            color=VkKeyboardColor.SECONDARY,
            payload={"type": "faq_pick", "id": item["id"]},
        )

        if idx_on_page < len(page_items) - 1:
            keyboard.add_line()

    if long_question_lines:
        lines.append("")
        lines.append(LONG_QUESTIONS_HINT)
        lines.extend(long_question_lines)

    if total_pages > 1:
        lines.append(f"\nСтраница {safe_page + 1} из {total_pages}")
        keyboard.add_line()
        if safe_page > 0:
            keyboard.add_callback_button(
                label="◀️ Назад",
                color=VkKeyboardColor.PRIMARY,
                payload={"type": "faq_page", "page": safe_page - 1},
            )
        if safe_page < total_pages - 1:
            keyboard.add_callback_button(
                label="Далее ▶️",
                color=VkKeyboardColor.PRIMARY,
                payload={"type": "faq_page", "page": safe_page + 1},
            )

    return "\n".join(lines), keyboard.get_keyboard()


def send_text(vk, user_id: int, text: str, keyboard: str | None = None) -> None:
    """Безопасно отправляет текстовое сообщение (с клавиатурой или без)."""
    params = {
        "user_id": user_id,
        "message": text,
        "random_id": get_random_id(),
    }
    if keyboard:
        params["keyboard"] = keyboard

    try:
        vk.messages.send(**params)
    except Exception:
        print(f"[VK] Ошибка отправки сообщения пользователю {user_id}:")
        traceback.print_exc()


def send_qa_answer(
    vk,
    user_id: int,
    question: str,
    answer: str,
    specialist_phone: str | None = None,
    feedback_meta: dict | None = None,
) -> None:
    """
    Отправляет вопрос, ответ со ссылками на КонсультантПлюс,
    при необходимости телефон специалиста и кнопки оценки полезности.
    """
    linked_answer = add_consultant_links(answer)
    message = f"{question}\n\n{linked_answer}{format_specialist_note(specialist_phone)}"

    keyboard = None
    if feedback_meta is not None:
        fid = _register_feedback_item(feedback_meta, message)
        keyboard = build_rating_keyboard(fid)

    send_text(vk, user_id, message, keyboard=keyboard)


def send_direct_answer(
    vk,
    user_id: int,
    answer: str,
    specialist_phone: str | None = None,
    feedback_meta: dict | None = None,
) -> None:
    """
    Отправляет свободный ответ со ссылками на КонсультантПлюс,
    при необходимости телефон специалиста и кнопки оценки полезности.
    """
    linked_answer = add_consultant_links(answer)
    message = f"{linked_answer}{format_specialist_note(specialist_phone)}"

    keyboard = None
    if feedback_meta is not None:
        fid = _register_feedback_item(feedback_meta, message)
        keyboard = build_rating_keyboard(fid)

    send_text(vk, user_id, message, keyboard=keyboard)


def send_top_questions(
    vk,
    user_id: int,
    items: list[dict],
    intro_text: str = FAQ_LIST_INTRO,
    page: int = 0,
) -> None:
    """Отправляет вступительный текст и блок кнопок с вопросами."""
    if not items:
        return
    message, keyboard = build_questions_message_and_keyboard(intro_text, items, page)
    send_text(vk, user_id, message, keyboard=keyboard)


def update_top_questions_page(
    vk,
    user_id: int,
    peer_id: int,
    conversation_message_id: int | None,
    page: int,
) -> None:
    """Перелистывает страницу кнопок прямо в текущем сообщении."""
    session = _USER_SESSIONS.get(user_id)
    if not session:
        send_text(vk, user_id, "Список вопросов устарел. Напишите ваш вопрос заново.")
        return

    items = get_remaining_items(user_id)
    if not items:
        return

    intro = session.get("intro", FAQ_LIST_INTRO)
    message, keyboard = build_questions_message_and_keyboard(intro, items, page)

    if conversation_message_id:
        try:
            vk.messages.edit(
                peer_id=peer_id,
                conversation_message_id=conversation_message_id,
                message=message,
                keyboard=keyboard,
            )
            return
        except Exception:
            traceback.print_exc()

    send_text(vk, user_id, message, keyboard=keyboard)


def answer_callback_event(
    vk,
    event_id: str,
    user_id: int,
    peer_id: int,
    snackbar_text: str | None = None,
) -> None:
    """Подтверждает нажатие callback-кнопки (при необходимости показывает всплывающее уведомление)."""
    params = {
        "event_id": event_id,
        "user_id": user_id,
        "peer_id": peer_id,
    }
    if snackbar_text:
        params["event_data"] = json.dumps(
            {"type": "show_snackbar", "text": snackbar_text[:90]},
            ensure_ascii=False,
        )

    try:
        vk.messages.sendMessageEventAnswer(**params)
    except Exception:
        traceback.print_exc()