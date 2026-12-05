import json
import time
import traceback

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
from vk_api.utils import get_random_id

import api_settings
import api_settings_Alisa
from Alisa_gpt import classify_question

# ==========================================================
# ПРИВЕТСТВИЕ
# ==========================================================
WELCOME_TEXT = (
    "Здравствуйте! Я бот-помощник по трудовым правам студентов. "
    "Выберите интересующий вас вопрос или напишите свой запрос — "
    "подскажу, что говорит ТК РФ по вашему вопросу."
)

WELCOME_TRIGGERS = {"привет", "начать"}

# ==========================================================
# БАНК ВОПРОСОВ И ОТВЕТОВ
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

QUESTIONS = [
    ("приём на работу", "Приём на работу"),
    ("возраст", "Возраст"),
    ("испытательный срок", "Испытательный срок"),
    ("учебный отпуск", "Учебный отпуск"),
    ("сокращённое время", "Сокращённое время"),
    ("первое образование", "Первое образование"),
]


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


def get_bank_answer(keyword: str) -> str | None:
    """Возвращает текст ответа из банка по ключу темы."""
    answers = KEYWORDS.get(keyword, [])
    if not answers:
        return None
    return "\n\n".join(answers)


def main():
    token, group_id = api_settings.load_token_and_id()
    if token is None or group_id is None:
        return

    api_key, folder_id = api_settings_Alisa.load_api_key_and_folder()
    if api_key is None or folder_id is None:
        print("ВНИМАНИЕ: ключи YandexGPT не загружены. "
              "Бот сможет отвечать только по нажатию кнопок.")
    else:
        print("YandexGPT подключён. Бот будет анализировать текстовые вопросы.")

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

                    # Отправляем «печатает…», чтобы пользователь подождал
                    try:
                        vk.messages.send(
                            user_id=user_id,
                            message="Анализирую ваш вопрос…",
                            random_id=get_random_id(),
                        )
                    except Exception:
                        traceback.print_exc()

                    # ИИ определяет тему по свободному тексту
                    matched_topic = None
                    if api_key and folder_id:
                        matched_topic = classify_question(
                            api_key, folder_id, text, list(KEYWORDS.keys())
                        )
                    else:
                        print("Пропуск ИИ: ключи не загружены.")

                    if matched_topic is None:
                        try:
                            vk.messages.send(
                                user_id=user_id,
                                message=(
                                    "К сожалению, я не смог подобрать подходящую тему. "
                                    "Выберите вопрос из списка:"
                                ),
                                keyboard=build_questions_keyboard(),
                                random_id=get_random_id(),
                            )
                        except Exception:
                            traceback.print_exc()
                        continue

                    answer_text = get_bank_answer(matched_topic)
                    if answer_text is None:
                        continue

                    print(f"ИИ определил тему: {matched_topic}")

                    try:
                        vk.messages.send(
                            user_id=user_id,
                            message=f"По теме «{matched_topic}»:\n\n{answer_text}",
                            keyboard=build_questions_keyboard(),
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
                                {"type": "show_snackbar", "text": "Обрабатываю…"}
                            ),
                        )
                    except Exception:
                        traceback.print_exc()

                    payload = obj.payload
                    user_id = obj.user_id

                    if payload.get("type") == "keyword":
                        keyword = payload["value"]
                        answer_text = get_bank_answer(keyword)

                        if answer_text is None:
                            continue

                        try:
                            vk.messages.send(
                                user_id=user_id,
                                message=f"По теме «{keyword}»:\n\n{answer_text}",
                                keyboard=build_questions_keyboard(),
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