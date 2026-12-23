"""Что видит и получает капитан: «мой матч», чек-ин, рассылки организаторов."""
from datetime import datetime

from bracket import is_third, round_title
from tz import fmt_time

CHECKIN_BUTTON = "✅ Мы на месте"


def _side(r: dict, team_id: int) -> tuple[int | None, str | None]:
    """ID и название соперника в матче r."""
    if r["team_a"] == team_id:
        return r["team_b"], r["team_b_name"]
    return r["team_a"], r["team_a_name"]


def my_match(rows: list[dict], team_id: int, now: datetime) -> dict | None:
    """Текущий матч команды; код лобби и судья — только когда лобби уже пора открыть."""
    mine = [r for r in rows if team_id in (r["team_a"], r["team_b"])]
    if not mine:
        return None
    total = max(r["round"] for r in rows)
    numbers = {r["id"]: i + 1 for i, r in enumerate(sorted(rows, key=lambda x: (x["round"], x["slot"])))}
    active = [r for r in mine if r["winner"] is None]
    r = min(active, key=lambda x: x["round"]) if active else max(mine, key=lambda x: x["round"])
    opp_id, opp_name = _side(r, team_id)
    out = {"no": numbers[r["id"]], "round": round_title(r["round"], total, r.get("slot", 0)), "opponent": opp_name,
           "starts": fmt_time(r["starts_at"]) if r.get("starts_at") else None, "lobby": None, "referee": None}
    if active:
        if opp_id is None:
            return {**out, "status": "waiting", "opponent": None}
        lobby_due = r.get("lobby_code") and (r.get("lobby_at") is None or r["lobby_at"] <= now)
        if lobby_due:
            out.update(lobby=r["lobby_code"], referee=r.get("referee"))
        return {**out, "status": "upcoming"}
    third, final = is_third(r, total), r["round"] == total
    if r["winner"] == team_id:
        if third:
            return {**out, "status": "third"}
        return {**out, "status": "champion" if final else "waiting"}
    if final and not third:
        return {**out, "status": "second", "starts": None}
    return {**out, "status": "lost", "starts": None}


def checkin_prompt(team_name: str) -> dict:
    """Сообщение чек-ина с кнопкой: нажатие отправляет боту обычный текст, отдельная настройка вебхука не нужна."""
    return {"text": (f"📋 Чек-ин Exotic Cup\n\nКоманда «{team_name}», подтвердите, что вы на месте и готовы играть. "
                     f"Нажмите кнопку «{CHECKIN_BUTTON}» ниже или отправьте /checkin."),
            "reply_markup": {"keyboard": [[{"text": CHECKIN_BUTTON}]], "resize_keyboard": True,
                             "one_time_keyboard": True}}


def broadcast_text(text: str) -> str:
    return f"📢 Exotic Cup\n\n{text.strip()}"


def deliver_all(send, messages, sleep=None, pause: float = 0.05) -> tuple[int, int]:
    """Отправляет (tg_id, текст, разметка) по одному с паузой: Telegram пускает ~30 сообщений в секунду."""
    import time
    sleep = sleep or time.sleep
    ok = fail = 0
    for tg_id, text, markup in messages:
        try:
            if send(tg_id, text, markup):
                ok += 1
            else:
                fail += 1
        except Exception:
            fail += 1
        sleep(pause)
    return ok, fail


def screenshot_caption(team_name: str, username: str | None, match: dict | None) -> str:
    if match and match.get("opponent"):
        line = f"Матч #{match['no']} · {match['round']}: {team_name} vs {match['opponent']}"
    elif match:
        line = f"Матч #{match['no']} · {match['round']}: {team_name} (соперник ещё не известен)"
    else:
        line = "Активного матча нет"
    who = f"От капитана «{team_name}»" + (f" (@{username})" if username else "")
    return f"📷 Скрин результата\n{line}\n{who}"


class PhotoLimiter:
    """Не больше limit скринов от одного капитана за window секунд — чтобы не заспамить чат админов."""

    def __init__(self, limit: int = 5, window: float = 600):
        self.limit, self.window, self.hits = limit, window, {}

    def allow(self, key: int, now: float) -> bool:
        recent = [t for t in self.hits.get(key, []) if now - t < self.window]
        if len(recent) >= self.limit:
            self.hits[key] = recent
            return False
        self.hits[key] = recent + [now]
        if len(self.hits) > 5000:
            self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
        return True


def request_note(who: str, to: str, reason: str) -> str:
    """Запрос замены от капитана: три поля в одну заметку для админа."""
    def clean(value, lo, hi, label):
        text = " ".join(str(value or "").split())
        if not lo <= len(text) <= hi:
            raise ValueError(f"{label}: от {lo} до {hi} символов")
        return text
    return (f"Кого заменить: {clean(who, 1, 200, 'Кого заменить')}\n"
            f"На кого: {clean(to, 1, 200, 'На кого')}\n"
            f"Причина: {clean(reason, 3, 300, 'Причина')}")
