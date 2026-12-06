import json
import time
import traceback

import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
from exelDataTable import *


KEYWORDS = {
    "привет": "Привет! Чем могу помочь?",
    "помощь": "Доступные команды: привет, помощь",
    "оплата": "По вопросам оплаты труда студентов: работодатель обязан выплачивать заработную плату не реже чем каждые полмесяца (ст. 136 ТК РФ). При работе по трудовому договору студент имеет те же права на оплату, что и остальные работники.",
    "отпуск": "Студенту, совмещающему работу с учёбой, работодатель обязан предоставить учебный отпуск для сдачи экзаменов и защиты диплома (ст. 173-174 ТК РФ). Учебный отпуск оплачивается при получении первого высшего образования.",
    "увольнение": "Студент может уволиться по собственному желанию, предупредив работодателя за 2 недели (ст. 80 ТК РФ). В период испытательного срока — за 3 дня. Работодатель обязан произвести полный расчёт в день увольнения.",
    "договор": "При трудоустройстве студента обязательно заключается трудовой договор в письменной форме (ст. 67 ТК РФ). Если договор не оформлен, но студент фактически допущен к работе, договор считается заключённым.",
    "испытательный": "Для студентов, впервые поступающих на работу по специальности в течение года после окончания учёбы, испытательный срок не устанавливается (ст. 70 ТК РФ). Максимальный испытательный срок — 3 месяца, для руководителей — 6 месяцев.",
    "стажировка": "Стажировка должна быть оформлена трудовым договором, если студент выполняет трудовые функции. Неоплачиваемая стажировка без договора — нарушение трудового законодательства.",
}

pending_choices = {}


def find_keywords(text):
    text_lower = text.lower()
    return [word for word in KEYWORDS if word in text_lower]


def build_keyboard(options):
    keyboard = VkKeyboard(one_time=True)
    for i, option in enumerate(options):
        keyboard.add_button(option, color=VkKeyboardColor.PRIMARY)
        if i < len(options) - 1:
            keyboard.add_line()
    return keyboard.get_keyboard()


def main():
    token, group_id = api_settings.load_token_and_id()

    if token is None or group_id is None:
        return

    vk_session = vk_api.VkApi(token=token)
    vk = vk_session.get_api()
    longpoll = VkBotLongPoll(vk_session, group_id)

    print("Бот запущен. Ожидание сообщений...")

    greeted_users: set[int] = set()

    while True:
        try:
            for event in longpoll.listen():

        if event.type == VkBotEventType.MESSAGE_NEW:

            message = event.obj.message

            user_id = message.get('from_id')
            text = message.get('text', '')

            print(f'Новое сообщение от {user_id}: {text}')

            if user_id in pending_choices and text in pending_choices[user_id]:
                chosen_keyword = text
                pending_choices.pop(user_id, None)
                try:
                    vk.messages.send(
                        user_id=user_id,
                        message=KEYWORDS[chosen_keyword],
                        random_id=0,
                    )
                except Exception as e:
                    print(f'Ошибка при отправке ответа: {e}')
                continue

            try:
                found = find_keywords(text)
            except Exception as e:
                print(f'Ошибка при поиске ключевых слов: {e}')
                continue

            if not found:
                continue

            print(f'Найдены ключевые слова: {found}')

            if len(found) == 1:
                try:
                    vk.messages.send(
                        user_id=user_id,
                        message=KEYWORDS[found[0]],
                        random_id=0,
                    )
                except Exception as e:
                    print(f'Ошибка при отправке ответа: {e}')
            else:
                pending_choices[user_id] = found
                try:
                    vk.messages.send(
                        user_id=user_id,
                        message='Нашёл несколько подходящих тем. Выберите нужную:',
                        keyboard=build_keyboard(found),
                        random_id=0,
                    )
                except Exception as e:
                    print(f'Ошибка при отправке вариантов: {e}')


if __name__ == '__main__':
    main()