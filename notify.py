"""Уведомления админам в Telegram. ADMIN_CHAT_ID может содержать несколько ID через запятую."""
import json
import logging
import re
import urllib.error
import urllib.request

log = logging.getLogger("exotic.notify")


def parse_chat_ids(raw: str | None) -> list[str]:
    ids: list[str] = []
    for part in re.split(r"[,;\s]+", raw or ""):
        if re.fullmatch(r"-?\d{1,20}", part) and part not in ids:
            ids.append(part)
    return ids


def send(bot_token: str, chat_ids: list[str], text: str, markup: dict | None = None) -> None:
    for chat_id in chat_ids:
        try:
            msg = {"chat_id": chat_id, "text": text}
            if markup:
                msg["reply_markup"] = markup
            body = json.dumps(msg).encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendMessage", body,
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
        except Exception:
            log.warning("Не удалось отправить уведомление админу %s (он нажал /start в боте?)", chat_id)


def send_code(bot_token: str, chat_id: int, code: str, purpose: str) -> bool:
    """Код подтверждения: моноширинный, копируется одним касанием. В алфавите кода нет & < >."""
    title = "Код входа в панель Exotic Cup" if purpose == "login" else "Код подтверждения Exotic Cup"
    text = (f"🔐 {title}:\n\n<code>{code}</code>\n\nДействует 5 минут. "
            "Если вы его не запрашивали, смените пароль в панели.")
    try:
        body = json.dumps({"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendMessage", body,
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return bool(json.load(resp).get("ok"))
    except Exception:
        log.warning("Не удалось отправить код в чат %s", chat_id)
        return False


def _api(bot_token: str, method: str, params: dict) -> dict:
    """Вызов Bot API. Ошибки Telegram возвращаются как {'ok': False, 'description': ...}."""
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/{method}",
                                 json.dumps(params).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode())
        except Exception:
            return {"ok": False, "description": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "description": type(exc).__name__}


def send_text(bot_token: str, chat_id: int, text: str, reply_markup: dict | None = None) -> bool:
    """Обычный текст без разметки — названия команд выводятся как есть."""
    params = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_markup:
        params["reply_markup"] = reply_markup
    res = _api(bot_token, "sendMessage", params)
    if not res.get("ok"):
        log.warning("Не удалось написать в чат %s: %s", chat_id, res.get("description"))
    return bool(res.get("ok"))


def channel_member(bot_token: str, channel: str, user_id: int) -> bool | None:
    """True — подписан, False — нет, None — проверить нельзя (бот не админ, сбой Telegram)."""
    res = _api(bot_token, "getChatMember", {"chat_id": channel, "user_id": user_id})
    if not res.get("ok"):
        log.warning("Проверка подписки на %s недоступна: %s", channel, res.get("description"))
        return None
    member = res["result"]
    status = member.get("status")
    if status in ("creator", "administrator", "member"):
        return True
    if status == "restricted":
        return bool(member.get("is_member"))
    return False


def bot_channel_problem(bot_token: str, channel: str) -> str | None:
    """None, если бот — администратор канала; иначе понятная причина."""
    me = _api(bot_token, "getMe", {})
    if not me.get("ok"):
        return "Не удалось связаться с ботом, попробуйте позже"
    res = _api(bot_token, "getChatMember", {"chat_id": channel, "user_id": me["result"]["id"]})
    if not res.get("ok"):
        return f"Канал {channel} не найден или бот в нём не состоит"
    if res["result"].get("status") not in ("administrator", "creator"):
        return f"Сделайте бота администратором канала {channel}, иначе он не сможет проверять подписку"
    return None


def post_message(bot_token: str, chat_id, text: str) -> int | None:
    """Пост в канал; вернёт номер сообщения, чтобы его можно было удалить."""
    res = _api(bot_token, "sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
    if not res.get("ok"):
        log.warning("Не удалось опубликовать в %s: %s", chat_id, res.get("description"))
        return None
    return res["result"]["message_id"]


def member_count(bot_token: str, channel: str) -> int | None:
    """Число подписчиков канала (getChatMemberCount); None, если Telegram не ответил."""
    res = _api(bot_token, "getChatMemberCount", {"chat_id": channel})
    return res["result"] if res.get("ok") and isinstance(res.get("result"), int) else None


def delete_message(bot_token: str, chat_id, message_id: int) -> bool:
    res = _api(bot_token, "deleteMessage", {"chat_id": chat_id, "message_id": message_id})
    if not res.get("ok"):
        log.warning("Не удалось удалить пост %s в %s: %s", message_id, chat_id, res.get("description"))
    return bool(res.get("ok"))


def bot_post_problem(bot_token: str, channel: str) -> str | None:
    """None, если бот может публиковать в канале; иначе понятная причина."""
    me = _api(bot_token, "getMe", {})
    if not me.get("ok"):
        return "Не удалось связаться с ботом, попробуйте позже"
    res = _api(bot_token, "getChatMember", {"chat_id": channel, "user_id": me["result"]["id"]})
    if not res.get("ok"):
        return f"Канал {channel} не найден или бот в нём не состоит"
    member = res["result"]
    if member.get("status") == "creator":
        return None
    if member.get("status") != "administrator" or member.get("can_post_messages") is False:
        return f"Сделайте бота администратором канала {channel} с правом публиковать сообщения"
    return None


def send_photo(bot_token: str, chat_id, file_id: str, caption: str) -> bool:
    """Пересылка скрина по file_id: Telegram не скачивает файл заново."""
    res = _api(bot_token, "sendPhoto", {"chat_id": chat_id, "photo": file_id, "caption": caption[:1000]})
    if not res.get("ok"):
        log.warning("Не удалось переслать скрин в чат %s: %s", chat_id, res.get("description"))
    return bool(res.get("ok"))


def send_document(bot_token: str, chat_id, filename: str, data: bytes, caption: str = "") -> bool:
    """Файл в чат (multipart/form-data): ночная копия турнира."""
    import secrets
    boundary = "exotic" + secrets.token_hex(12)
    parts = []
    for name, value in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    safe = re.sub(r'[^A-Za-z0-9._-]', "_", filename) or "file.csv"
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{safe}"\r\n'
                 "Content-Type: text/csv\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendDocument", b"".join(parts),
                                 {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            ok = bool(json.loads(resp.read()).get("ok"))
    except Exception as exc:
        log.warning("Не удалось отправить файл в чат %s: %s", chat_id, type(exc).__name__)
        return False
    if not ok:
        log.warning("Telegram не принял файл для чата %s", chat_id)
    return ok


def upload_photo(bot_token: str, chat_id, data: bytes, caption: str = "") -> int | None:
    """Картинка из памяти в канал (multipart/form-data). Возвращает message_id или None."""
    import secrets
    boundary = "exotic" + secrets.token_hex(12)
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
             for name, value in (("chat_id", str(chat_id)), ("caption", caption[:1000]))]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="bracket.png"\r\n'
                 "Content-Type: image/png\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendPhoto", b"".join(parts),
                                 {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            res = json.loads(resp.read())
    except Exception as exc:
        log.warning("Не удалось отправить картинку в %s: %s", chat_id, type(exc).__name__)
        return None
    if not res.get("ok"):
        log.warning("Telegram не принял картинку для %s: %s", chat_id, res.get("description"))
        return None
    return res["result"]["message_id"]


def send_file(bot_token: str, chat_id, file: dict, caption: str = "") -> dict | None:
    """Картинка (sendPhoto) или документ (sendDocument). file: {"data", "name", "photo"} или {"file_id", "photo"}
    — второй вариант повторно шлёт уже загруженный файл без новой загрузки. Возвращает {message_id, file_id}."""
    method, field = ("sendPhoto", "photo") if file.get("photo") else ("sendDocument", "document")
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    if file.get("file_id"):
        req = urllib.request.Request(url, json.dumps({"chat_id": chat_id, field: file["file_id"],
                                                      "caption": caption[:1024]}).encode(),
                                     {"Content-Type": "application/json"})
    else:
        import secrets
        boundary = "exotic" + secrets.token_hex(12)
        name = re.sub(r'["\r\n]', "_", file.get("name") or "file")
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                 for k, v in (("chat_id", str(chat_id)), ("caption", caption[:1024]))]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                     "Content-Type: application/octet-stream\r\n\r\n".encode() + file["data"] + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(url, b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            res = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        try:
            res = json.loads(exc.read().decode())
        except Exception:
            res = {"ok": False, "description": f"HTTP {exc.code}"}
    except Exception as exc:
        res = {"ok": False, "description": type(exc).__name__}
    if not res.get("ok"):
        log.warning("Telegram не принял файл для %s: %s", chat_id, res.get("description"))
        return None
    msg = res["result"]
    fid = msg["photo"][-1]["file_id"] if msg.get("photo") else (msg.get("document") or msg.get("video") or {}).get("file_id")
    return {"message_id": msg["message_id"], "file_id": fid}


def edit_text(bot_token: str, chat_id, message_id: int, text: str) -> bool:
    """Заменить текст сообщения бота и убрать кнопки (после решения из Telegram)."""
    res = _api(bot_token, "editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text[:4096],
                                              "reply_markup": {"inline_keyboard": []}})
    if not res.get("ok"):
        log.warning("Не удалось обновить сообщение %s: %s", message_id, res.get("description"))
    return bool(res.get("ok"))



def member_status(bot_token: str, chat_id, user_id: int) -> str | None:
    """Статус пользователя в группе: member/administrator/creator/left/kicked/restricted(+ — состоит).
    'left' и для тех, кто ни разу не заходил. None — Telegram не ответил или у бота нет доступа к группе."""
    res = _api(bot_token, "getChatMember", {"chat_id": chat_id, "user_id": user_id})
    if not res.get("ok"):
        desc = str(res.get("description", ""))
        if "PARTICIPANT_ID_INVALID" in desc or "user not found" in desc.lower():
            return "left"
        log.warning("Проверка участника группы недоступна: %s", desc)
        return None
    m = res["result"]
    if m.get("status") == "restricted":
        return "restricted+" if m.get("is_member") else "restricted"
    return m.get("status")


def chat_info(bot_token: str, chat_id) -> dict | None:
    """Название и тип чата; None, если бот в нём не состоит."""
    res = _api(bot_token, "getChat", {"chat_id": chat_id})
    if not res.get("ok"):
        return None
    c = res["result"]
    return {"id": str(c["id"]), "title": c.get("title") or "", "type": c.get("type")}


def delete_quietly(bot_token: str, chat_id, message_id: int) -> None:
    """Убрать служебную команду (/bind) из группы, если у бота есть право удалять."""
    _api(bot_token, "deleteMessage", {"chat_id": chat_id, "message_id": message_id})
