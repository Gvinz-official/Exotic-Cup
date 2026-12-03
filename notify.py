"""Уведомления админам в Telegram. ADMIN_CHAT_ID может содержать несколько ID через запятую."""
import json
import logging
import re
import urllib.request

log = logging.getLogger("exotic.notify")


def parse_chat_ids(raw: str | None) -> list[str]:
    ids: list[str] = []
    for part in re.split(r"[,;\s]+", raw or ""):
        if re.fullmatch(r"-?\d{1,20}", part) and part not in ids:
            ids.append(part)
    return ids


def send(bot_token: str, chat_ids: list[str], text: str) -> None:
    for chat_id in chat_ids:
        try:
            body = json.dumps({"chat_id": chat_id, "text": text}).encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendMessage", body,
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
        except Exception:
            log.warning("Не удалось отправить уведомление админу %s (он нажал /start в боте?)", chat_id)
