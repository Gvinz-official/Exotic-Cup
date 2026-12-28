"""Проверка, кто из капитанов вступил в группу капитанов. В группу бот ничего не пишет."""
import time

IN_GROUP = {"creator", "administrator", "member", "restricted+"}


def parse_group(raw: str) -> dict | None:
    chat_id, sep, title = (raw or "").partition("|")
    return {"id": chat_id, "title": title} if sep and chat_id else None


def check_members(teams: list[dict], status_fn, sleep=time.sleep, pause: float = 0.05) -> dict:
    """status_fn(tg_id) → статус Telegram или None (ошибка). Пауза — чтобы не упереться в лимиты Telegram."""
    out = {}
    for t in teams:
        st = status_fn(t["tg_id"])
        out[t["id"]] = {"in": None, "status": "error"} if st is None else {"in": st in IN_GROUP, "status": st}
        sleep(pause)
    return out
