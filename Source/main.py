import json
import time
import traceback

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
from vk_api.utils import get_random_id

import api_settings

# ==========================================================
# ПРИВЕТСТВИЕ
# ==========================================================
WELCOME_TEXT = (
    "Здравствуйте! Я бот-помощник по трудовым правам студентов. "
    "Выберите интересующий вас вопрос или напишите свой запрос — "
    "подскажу, что говорит ТК РФ по вашему вопросу ."
)

# Триггеры
WELCOME_TRIGGERS = {"привет", "начать"}

# ==========================================================
# КЛЮЧЕВЫЕ СЛОВА И ОТВЕТЫ (заглушка. убрать после получения бд)
# ==========================================================
KEYWORDS = {
    "приём на работу": [
        "Студента очной формы можно принять на работу. С ним может быть заключён срочный трудовой договор по соглашению сторон (абз. 9 ч. 2 ст. 59 ТК РФ). Также возможен договор на неопределённый срок или неполное рабочее время (ст. 93 ТК РФ).",
    ],
    "возраст": [
        "Заключить трудовой договор можно с 16 лет (ч. 1 ст. 63 ТК РФ). С 15 лет — для лёгкого труда, если получено общее образование. С 14 лет — с письменного согласия одного из родителей (попечителя) и для лёгкого труда, не причиняющего вреда здоровью (ч. 3, 4 ст. 63 ТК РФ).",
    ],
    "испытательный срок": [
        "Выпускникам, впервые поступающим на работу по специальности в течение одного года после получения среднего профессионального или высшего образования по аккредитованной программе, испытательный срок не устанавливается (ч. 4 ст. 70 ТК РФ).",
    ],
    "учебный отпуск": [
        "Студентам-заочникам и очно-заочникам работодатель предоставляет дополнительный оплачиваемый учебный отпуск: 40 календарных дней на 1-2 курсах и 50 дней на последующих курсах для промежуточной аттестации; до 4 месяцев — для государственной итоговой аттестации (ст. 173 ТК РФ).",
    ],
    "сокращённое время": [
        "Несовершеннолетним студентам, совмещающим учёбу с работой, работодатель обязан установить сокращённое рабочее время (ст. 92, 94 ТК РФ). Например, в возрасте от 16 до 18 лет — не более 4 часов в день в период учебного года (ч. 1 ст. 94 ТК РФ).",
    ],
    "первое образование": [
        "Гарантии и компенсации работающим студентам (учебные отпуска и др.) предоставляются, только если образование соответствующего уровня получается впервые (ч. 1 ст. 177 ТК РФ).",
    ],
}
# ==========================================================
# КЛЮЧЕВЫЕ СЛОВА(заглушка. убрать после получения бд)
# ==========================================================
QUESTIONS = [
    ("приём на работу", "Приём на работу"),
    ("возраст", "Возраст"),
    ("испытательный срок", "Испытательный срок"),
    ("учебный отпуск", "Учебный отпуск"),
    ("сокращённое время", "Сокращённое время"),
    ("первое образование", "Первое образование"),
]


def find_keywords(text: str) -> list[str]:
    text_lower = text.lower()
    return [word for word in KEYWORDS if word in text_lower]


def build_keyword_keyboard(words: list[str]) -> str:
    keyboard = VkKeyboard(one_time=True)
    for i, word in enumerate(words):
        keyboard.add_callback_button(
            label=word,
            color=VkKeyboardColor.PRIMARY,
            payload={"type": "keyword", "value": word},
        )
        if i < len(words) - 1:
            keyboard.add_line()
    return keyboard.get_keyboard()


def build_questions_keyboard() -> str:
    keyboard = VkKeyboard(one_time=False)
    for i, (payload_word, label) in enumerate(QUESTIONS):
        keyboard.add_callback_button(
            label=label,
            color=VkKeyboardColor.SECONDARY,
            payload={"type": "keyword", "value": payload_word},
        )
        if i < len(QUESTIONS) - 1:
            keyboard.add_line()
    return keyboard.get_keyboard()


def build_answers_keyboard(keyword: str, answers: list[str]) -> str:
    keyboard = VkKeyboard(one_time=True)
    for i, answer in enumerate(answers):
        keyboard.add_callback_button(
            label=f"Ответ {i + 1}",
            color=VkKeyboardColor.PRIMARY,
            payload={"type": "answer", "keyword": keyword, "index": i},
        )
        if i < len(answers) - 1:
            keyboard.add_line()
    return keyboard.get_keyboard()


def send_welcome(vk, user_id: int) -> None:
    try:
        vk.messages.send(
            user_id=user_id,
            message=WELCOME_TEXT,
            keyboard=build_questions_keyboard(),
            random_id=get_random_id(),
        )
    except Exception:
        traceback.print_exc()


def main():
    token, group_id = api_settings.load_token_and_id()
    if token is None or group_id is None:
        return

    try:
        vk_session = vk_api.VkApi(token=token, api_version="5.131")
        vk = vk_session.get_api()
        longpoll = VkBotLongPoll(vk_session, group_id)
    except Exception:
        print("Ошибка инициализации VK API.")
        traceback.print_exc()
        return

    print("Бот запущен. Ожидание сообщений...")

    greeted_users: set[int] = set()

    while True:
        try:
            for event in longpoll.listen():

                # ---------- 1. Текстовое сообщение ----------
                if event.type == VkBotEventType.MESSAGE_NEW:
                    message = event.obj.message
                    user_id = message.get("from_id")
                    text = message.get("text", "")

                    if user_id is None:
                        continue

                    text_normalized = text.lower().strip()
                    is_welcome_trigger = text_normalized in WELCOME_TRIGGERS
                    is_first_message = user_id not in greeted_users

                    if is_first_message or is_welcome_trigger:
                        send_welcome(vk, user_id)
                        greeted_users.add(user_id)
                        continue

                    try:
                        found = find_keywords(text)
                    except Exception:
                        traceback.print_exc()
                        continue

                    if not found:
                        try:
                            vk.messages.send(
                                user_id=user_id,
                                message="Я не нашёл знакомых ключевых слов. Выберите вопрос из списка:",
                                keyboard=build_questions_keyboard(),
                                random_id=get_random_id(),
                            )
                        except Exception:
                            traceback.print_exc()
                        continue

                    try:
                        vk.messages.send(
                            user_id=user_id,
                            message="Я нашёл подходящие темы. Выберите нужную:",
                            keyboard=build_keyword_keyboard(found),
                            random_id=get_random_id(),
                        )
                    except Exception:
                        traceback.print_exc()

                # ---------- 2. Нажатие callback-кнопки ----------
                elif event.type == VkBotEventType.MESSAGE_EVENT:
                    obj = event.object

                    try:
                        vk.messages.sendMessageEventAnswer(
                            event_id=obj.event_id,
                            user_id=obj.user_id,
                            peer_id=obj.peer_id,
                            event_data=json.dumps(
                                {"type": "show_snackbar", "text": "Обрабатываю..."}
                            ),
                        )
                    except Exception:
                        traceback.print_exc()

                    payload = obj.payload
                    user_id = obj.user_id

                    if payload.get("type") == "keyword":
                        keyword = payload["value"]
                        answers = KEYWORDS.get(keyword, [])
                        if not answers:
                            continue
                        try:
                            vk.messages.send(
                                user_id=user_id,
                                message=f"По теме «{keyword}»:",
                                keyboard=build_answers_keyboard(keyword, answers),
                                random_id=get_random_id(),
                            )
                        except Exception:
                            traceback.print_exc()

                    elif payload.get("type") == "answer":
                        keyword = payload["keyword"]
                        index = payload["index"]
                        try:
                            answer_text = KEYWORDS[keyword][index]
                        except (KeyError, IndexError):
                            continue
                        try:
                            vk.messages.send(
                                user_id=user_id,
                                message=answer_text,
                                random_id=get_random_id(),
                            )
                        except Exception:
                            traceback.print_exc()

        except Exception:
            print("LongPoll перестал работать, переподключение через 5 секунд...")
            traceback.print_exc()
            time.sleep(5)


if __name__ == "__main__":
    main()