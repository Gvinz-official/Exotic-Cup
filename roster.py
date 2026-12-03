"""Состав команды: 5 игроков по линиям + до 2 запасных."""
import re

LANES = [("exp", "Опыт"), ("jungle", "Лес"), ("mid", "Мид"), ("gold", "Золото"), ("roam", "Роум")]
MAX_SUBS = 2
_GAME_ID = re.compile(r"^\d{5,12}$")
_SERVER = re.compile(r"^\d{0,6}$")  # сервер необязателен


def _player(raw, label: str) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"{label}: заполните ник, ID и сервер")
    nick = " ".join(str(raw.get("nick") or "").split())
    game_id = str(raw.get("game_id") or "").strip()
    server = str(raw.get("server") or "").strip()
    if not 2 <= len(nick) <= 24:
        raise ValueError(f"{label}: ник от 2 до 24 символов")
    if not _GAME_ID.match(game_id):
        raise ValueError(f"{label}: игровой ID — от 5 до 12 цифр")
    if not _SERVER.match(server):
        raise ValueError(f"{label}: сервер — только цифры, до 6")
    return {"nick": nick, "game_id": game_id, "server": server}


def validate_roster(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Неверный формат состава")
    main, subs = data.get("main"), data.get("subs") or []
    if not isinstance(main, list) or len(main) != len(LANES):
        raise ValueError("Нужно ровно 5 игроков основного состава")
    if not isinstance(subs, list) or len(subs) > MAX_SUBS:
        raise ValueError(f"Запасных не больше {MAX_SUBS}")
    return {
        "main": [{"lane": code, **_player(raw, name)} for (code, name), raw in zip(LANES, main)],
        "subs": [_player(raw, f"Запасной {i + 1}") for i, raw in enumerate(subs)],
    }


def clean_text(value, lo: int, hi: int, label: str) -> str:
    """Убирает любые пробельные символы по краям и схлопывает их внутри."""
    text = " ".join(str(value or "").split())
    if not lo <= len(text) <= hi:
        raise ValueError(f"{label}: от {lo} до {hi} символов")
    return text


def format_player(p: dict) -> str:
    server = f" ({p['server']})" if p.get("server") else ""
    return f"{p['nick']} · {p['game_id']}{server}"
