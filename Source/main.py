import vk_api
import api_settings
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType

KEYWORDS = {
    "привет": "Привет! Чем могу помочь?",
    "помощь": "Доступные команды: привет, помощь"}
def find_keywords(text):
    text_lower = text.lower()
    return [word for word in KEYWORDS if word in text_lower]


def main():

    token, group_id = api_settings.load_token_and_id()

    if(token == None or group_id == None):
        return

    vk_session = vk_api.VkApi(token=token)
    vk = vk_session.get_api()
    longpoll = VkBotLongPoll(vk_session, group_id)

    print('Бот запущен. Ожидание сообщений...')

    for event in longpoll.listen():

        if event.type == VkBotEventType.MESSAGE_NEW:

            message = event.obj.message

            user_id = message.get('from_id')
            text = message.get('text', '')

            print(f'Новое сообщение от {user_id}: {text}')
            try:
                found = find_keywords(text)
            except Exception as e:
                print(f'Ошибка при поиске ключевых слов: {e}')
                continue

            if not found:
                continue

            print(f'Найдены ключевые слова: {found}')
            try:
                vk.messages.send(
                    user_id=user_id,
                    message=KEYWORDS[found[0]],
                    random_id=0,
                )
            except Exception as e:
                print(f'Ошибка при отправке ответа: {e}')


if __name__ == '__main__':
    main()