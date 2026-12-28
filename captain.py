"""Что видит и получает капитан: «мой матч», чек-ин, рассылки организаторов."""
from datetime import datetime, timedelta

from bracket import is_third, round_title
from i18n import t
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
    played = [x for x in mine if x["winner"] is not None and x["team_a"] and x["team_b"]]
    lp = max(played, key=lambda x: x["round"]) if played else None
    last = {"id": lp["id"], "no": numbers[lp["id"]], "opponent": _side(lp, team_id)[1]} if lp else None
    out = {"id": r["id"], "last": last, "no": numbers[r["id"]], "round": round_title(r["round"], total, r.get("slot", 0)), "opponent": opp_name,
           "starts": fmt_time(r["starts_at"]) if r.get("starts_at") else None, "lobby": None, "referee": None,
           "starts_iso": r["starts_at"].isoformat() if r.get("starts_at") else None}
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
        return {**out, "status": "second", "starts": None, "starts_iso": None}
    return {**out, "status": "lost", "starts": None, "starts_iso": None}


def checkin_prompt(team_name: str, lang: str = "ru") -> dict:
    """Сообщение чек-ина с кнопкой: нажатие отправляет боту обычный текст, отдельная настройка вебхука не нужна."""
    button = t(lang, "checkin_button")
    return {"text": t(lang, "checkin_prompt", team=team_name, button=button),
            "reply_markup": {"keyboard": [[{"text": button}]], "resize_keyboard": True,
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


def match_info(rows: list[dict], match_id: int, team_id: int) -> dict | None:
    """Номер, раунд, соперник и сторона (a/b) команды в матче — для подписи заявки и для «Засчитать»."""
    r = next((x for x in rows if x["id"] == match_id), None)
    if r is None or team_id not in (r["team_a"], r["team_b"]):
        return None
    total = max(x["round"] for x in rows)
    no = sorted(rows, key=lambda x: (x["round"], x["slot"])).index(r) + 1
    return {"no": no, "round": round_title(r["round"], total, r.get("slot", 0)), "opponent": _side(r, team_id)[1],
            "side": "a" if r["team_a"] == team_id else "b"}


def deliver_with_file(send_text, send_file, messages, file: dict, sleep=None, pause: float = 0.05) -> tuple[int, int]:
    """Файл каждому адресату: грузим один раз, дальше шлём по file_id. Текст длиннее подписи (1024) — отдельным сообщением."""
    import time
    sleep = sleep or time.sleep
    ok = fail = 0
    current = file
    for tg_id, text in messages:
        try:
            if len(text) > 1024:
                send_text(tg_id, text)
                res = send_file(tg_id, current, "")
            else:
                res = send_file(tg_id, current, text)
        except Exception:
            res = None
        if res:
            ok += 1
            if res.get("file_id") and "file_id" not in current:
                current = {"file_id": res["file_id"], "photo": file.get("photo")}
        else:
            fail += 1
        sleep(pause)
    return ok, fail


SWAP_DEADLINE = timedelta(hours=24)
APPEAL_WINDOW = timedelta(minutes=30)


def _active(rows: list[dict], team_id: int) -> dict | None:
    mine = [r for r in rows if team_id in (r["team_a"], r["team_b"])]
    return next((r for r in sorted(mine, key=lambda x: x["round"]) if r["winner"] is None), None)


def swap_window(rows: list[dict], team_id: int, now: datetime, locked: bool) -> dict:
    """Окно замен по регламенту: до турнира, перед 1/8 и перед полуфиналом; закрывается за 24 часа до стадии.
    reason: later — откроется перед следующей стадией с окном, late — срок прошёл, finished — команда выбыла."""
    if not locked or not rows:
        return {"open": True, "until": None, "stage": None, "reason": None}
    total = max(r["round"] for r in rows)
    windows = sorted({1, total - 3, total - 1} - {0, -1, -2})
    r = _active(rows, team_id)
    if r is None:
        return {"open": False, "until": None, "stage": None, "reason": "finished"}
    rnd = r["round"]
    if rnd not in windows:
        nxt = next((w for w in windows if w > rnd), None)
        return {"open": False, "until": None, "stage": round_title(nxt, total) if nxt else None,
                "reason": "later" if nxt else "finished"}
    starts = [x["starts_at"] for x in rows if x["round"] == rnd and x.get("starts_at")]
    deadline = min(starts) - SWAP_DEADLINE if starts else None
    stage = round_title(rnd, total)
    if deadline and now >= deadline:
        return {"open": False, "until": None, "stage": stage, "reason": "late"}
    return {"open": True, "until": deadline, "stage": stage, "reason": None}


def appeal_target(rows: list[dict], team_id: int, now: datetime) -> dict | None:
    """На какой матч сейчас можно подать апелляцию: 30 минут после результата и до начала своего следующего
    матча, либо на матч, который идёт прямо сейчас. None — окно закрыто."""
    if not rows:
        return None
    order = {x["id"]: i + 1 for i, x in enumerate(sorted(rows, key=lambda x: (x["round"], x["slot"])))}
    mine = [r for r in rows if team_id in (r["team_a"], r["team_b"])]
    active = _active(rows, team_id)
    next_started = bool(active and active.get("starts_at") and active["starts_at"] <= now)
    played = [r for r in mine if r["winner"] is not None and r.get("decided_at") and r["team_a"] and r["team_b"]]
    if played:
        last = max(played, key=lambda x: x["decided_at"])
        until = last["decided_at"] + APPEAL_WINDOW
        if now <= until and not next_started:
            return {"id": last["id"], "no": order[last["id"]], "opponent": _side(last, team_id)[1], "until": until}
    if next_started and active["team_a"] and active["team_b"]:
        return {"id": active["id"], "no": order[active["id"]], "opponent": _side(active, team_id)[1], "until": None}
    return None
