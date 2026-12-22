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
    roster = {
        "main": [{"lane": code, **_player(raw, name)} for (code, name), raw in zip(LANES, main)],
        "subs": [_player(raw, f"Запасной {i + 1}") for i, raw in enumerate(subs)],
    }
    seen = set()
    for p in roster["main"] + roster["subs"]:
        if p["game_id"] in seen:
            raise ValueError(f"Игровой ID {p['game_id']} указан дважды")
        seen.add(p["game_id"])
    return roster


def clean_text(value, lo: int, hi: int, label: str) -> str:
    """Убирает любые пробельные символы по краям и схлопывает их внутри."""
    text = " ".join(str(value or "").split())
    if not lo <= len(text) <= hi:
        raise ValueError(f"{label}: от {lo} до {hi} символов")
    return text


def format_player(p: dict) -> str:
    server = f" ({p['server']})" if p.get("server") else ""
    return f"{p['nick']} · {p['game_id']}{server}"


def roster_changes(old: dict, new: dict) -> str:
    """Короткое описание замен для журнала и сообщения капитану: «Лес: Old → New; …»."""
    def label(p, show_id):
        if not p:
            return "—"
        return f"{p.get('nick', '')} · {p.get('game_id', '')}" if show_id else p.get("nick", "")

    names = dict(LANES)
    pairs = []
    old_main, new_main = (old or {}).get("main") or [], (new or {}).get("main") or []
    for i in range(max(len(old_main), len(new_main))):
        a = old_main[i] if i < len(old_main) else None
        b = new_main[i] if i < len(new_main) else None
        lane = (b or a or {}).get("lane", "")
        pairs.append((names.get(lane, f"Игрок {i + 1}"), a, b))
    old_subs, new_subs = (old or {}).get("subs") or [], (new or {}).get("subs") or []
    for i in range(max(len(old_subs), len(new_subs))):
        pairs.append((f"Запасной {i + 1}", old_subs[i] if i < len(old_subs) else None,
                      new_subs[i] if i < len(new_subs) else None))

    def key(p):
        p = p or {}
        return p.get("nick"), p.get("game_id"), p.get("server") or ""

    out = []
    for name, a, b in pairs:
        if key(a) == key(b):
            continue
        same_nick = bool(a and b and a.get("nick") == b.get("nick"))
        out.append(f"{name}: {label(a, same_nick)} → {label(b, same_nick)}")
    return "; ".join(out) or "без изменений"


def _players(team: dict) -> list[dict]:
    pl = team.get("players") or {}
    return [p for p in (pl.get("main") or []) + (pl.get("subs") or []) if isinstance(p, dict) and p.get("game_id")]


def duplicate_ids(teams: list[dict]) -> list[dict]:
    """Игровые ID, которые стоят сразу в нескольких командах."""
    seen: dict[str, list[dict]] = {}
    for t in teams:
        for p in _players(t):
            seen.setdefault(str(p["game_id"]), []).append({"team_id": t["id"], "team_name": t["team_name"],
                                                         "nick": p.get("nick", "")})
    return [{"game_id": gid, "entries": e} for gid, e in sorted(seen.items())
            if len({x["team_id"] for x in e}) > 1]


def clashes(roster: dict, teams: list[dict], skip_team: int | None = None) -> list[str]:
    """Кто из нового состава уже заявлен в другой команде — для предупреждения админам."""
    owner = {}
    for t in teams:
        if t["id"] == skip_team:
            continue
        for p in _players(t):
            owner.setdefault(str(p["game_id"]), t["team_name"])
    return [f"{p['nick']} (ID {p['game_id']}) уже в «{owner[str(p['game_id'])]}»"
            for p in _players({"players": roster}) if str(p["game_id"]) in owner]
