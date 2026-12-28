"""Тексты профиля бота и ответы на сообщения (через вебхук, ответом прямо в теле HTTP)."""
import hashlib

from i18n import TEXTS, lang_of_user, t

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
    {"command": "checkin", "description": "Отметиться на чек-ине"},
    {"command": "complaint", "description": "Как подать апелляцию"},
]

# Тексты ответов живут в i18n.py; русские копии оставлены для совместимости.
START_TEXT = TEXTS["start"]["ru"]
RULES_TEXT = TEXTS["rules_default"]["ru"]
HINT_TEXT = TEXTS["hint"]["ru"]
BUTTON_TEXT = TEXTS["start_button"]["ru"]


def webhook_secret(bot_token: str) -> str:
    """Секрет, который Telegram присылает в заголовке X-Telegram-Bot-Api-Secret-Token."""
    return hashlib.sha256(f"exotic-webhook:{bot_token}".encode()).hexdigest()


def _command(text: str) -> str:
    if not text.startswith("/"):
        return ""
    return text.split()[0][1:].split("@")[0].lower()


def _is_checkin(text: str) -> bool:
    plain = text.replace("✅", "").strip().lower()
    return _command(text) == "checkin" or plain in ("мы на месте", "joydamiz")


def handle_update(update: dict, webapp_url: str, rules: str | None = None,
                  actions: dict | None = None) -> dict | None:
    """Возвращает вызов Bot API для ответа или None. Работает только в личных чатах.

    actions (всё необязательно): "lang": f(user) -> язык команды или None; "checkin": f(tg_id, lang) -> текст;
    "photo": f(tg_id, file_id, username, lang) -> текст; "rules": f(lang) -> правила из настроек или None.
    """
    if update.get("callback_query"):
        cq = update["callback_query"]
        if "callback" in (actions or {}):
            return actions["callback"](cq)
        return {"method": "answerCallbackQuery", "callback_query_id": cq.get("id")}
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    if chat.get("type") != "private":
        # в группах бот молчит; /bind от админа только запоминает группу капитанов
        if (chat.get("type") in ("group", "supergroup") and "bind_group" in (actions or {})
                and _command(message.get("text") or "") == "bind"):
            actions["bind_group"](chat, message.get("from") or {}, message.get("message_id"))
        return None
    reply = {"method": "sendMessage", "chat_id": chat["id"]}
    actions = actions or {}
    text = message.get("text") or ""
    user = message.get("from") or {}
    user_id = user.get("id", chat["id"])
    team_lang = actions["lang"](user) if "lang" in actions else None
    lang = lang_of_user(user, team_lang)

    if "checkin" in actions and _is_checkin(text):
        return {**reply, "text": actions["checkin"](user_id, lang), "reply_markup": {"remove_keyboard": True}}
    if "photo" in actions and message.get("photo"):
        file_id = message["photo"][-1]["file_id"]
        return {**reply, "text": actions["photo"](user_id, file_id, user.get("username"), lang)}

    cmd = _command(text)
    if cmd == "start":
        return {**reply, "text": t(lang, "start"), "reply_markup": {
            "inline_keyboard": [[{"text": t(lang, "start_button"), "web_app": {"url": webapp_url}}]]}}
    if cmd in ("complaint", "appeal"):
        return {**reply, "text": t(lang, "complaint_hint")}
    if cmd == "rules":
        doc = actions["rules_file"]() if "rules_file" in actions else None
        if doc:
            return {"method": "sendDocument", "chat_id": chat["id"], "document": doc["file_id"],
                    "caption": t(lang, "rules_file_caption", date=doc.get("date", ""))}
        custom = actions["rules"](lang) if "rules" in actions else None
        return {**reply, "text": custom or rules or t(lang, "rules_default")}
    return {**reply, "text": t(lang, "hint")}
