"""Тексты профиля бота и ответы на сообщения (через вебхук, ответом прямо в теле HTTP)."""
import hashlib

NAME = "Exotic Cup"

SHORT_DESCRIPTION = "Регистрация команд на турнир Exotic Cup по Mobile Legends 5 на 5."

DESCRIPTION = (
    "🏆 Exotic Cup — турнир по Mobile Legends: Bang Bang в формате 5 на 5.\n\n"
    "Здесь капитан регистрирует команду за пару минут: название, контакт и пятеро игроков "
    "по линиям с игровым ID и сервером. Можно добавить до двух запасных.\n\n"
    "Нажмите «Старт», чтобы открыть форму регистрации."
)

BOT_COMMANDS = [
    {"command": "start", "description": "Зарегистрировать команду"},
    {"command": "rules", "description": "Правила турнира"},
]

START_TEXT = (
    "🏆 Добро пожаловать на Exotic Cup!\n\n"
    "Турнир по Mobile Legends в формате 5 на 5. Чтобы участвовать, капитан заполняет одну заявку:\n"
    "• название команды и контакт капитана;\n"
    "• пять игроков по линиям: Опыт, Лес, Мид, Золото, Роум;\n"
    "• у каждого ник, игровой ID и сервер, как в профиле MLBB;\n"
    "• до двух запасных — по желанию.\n\n"
    "Количество мест ограничено. Нажмите кнопку ниже 👇"
)

RULES_TEXT = (
    "📜 Правила регистрации Exotic Cup\n\n"
    "1. Один капитан регистрирует одну команду.\n"
    "2. В составе пять основных игроков и до двух запасных.\n"
    "3. Ник, игровой ID и сервер должны совпадать с профилем MLBB.\n"
    "4. Названия команд не повторяются.\n"
    "5. Чтобы изменить состав или отменить заявку, напишите организаторам.\n\n"
    "Подробный регламент организаторы опубликуют перед стартом."
)

HINT_TEXT = "Чтобы зарегистрировать команду, нажмите /start или кнопку «🏆 Регистрация» в меню."

BUTTON_TEXT = "🏆 Зарегистрировать команду"


def webhook_secret(bot_token: str) -> str:
    """Секрет, который Telegram присылает в заголовке X-Telegram-Bot-Api-Secret-Token."""
    return hashlib.sha256(f"exotic-webhook:{bot_token}".encode()).hexdigest()


def _command(text: str) -> str:
    if not text.startswith("/"):
        return ""
    return text.split()[0][1:].split("@")[0].lower()


def handle_update(update: dict, webapp_url: str, rules: str | None = None) -> dict | None:
    """Возвращает вызов Bot API для ответа или None. Работает только в личных чатах."""
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    if chat.get("type") != "private":
        return None
    reply = {"method": "sendMessage", "chat_id": chat["id"]}
    cmd = _command(message.get("text") or "")
    if cmd == "start":
        return {**reply, "text": START_TEXT, "reply_markup": {
            "inline_keyboard": [[{"text": BUTTON_TEXT, "web_app": {"url": webapp_url}}]]}}
    if cmd == "rules":
        return {**reply, "text": rules or RULES_TEXT}
    return {**reply, "text": HINT_TEXT}
