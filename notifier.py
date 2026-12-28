"""Уведомления капитанам по расписанию: время матча, напоминание, лобби, результат.

База не опрашивается: цикл спит до ближайшего события (максимум max_sleep) и просыпается раньше,
когда админ что-то поменял (poke). Статусы доставки хранятся в базе, поэтому перезапуск
не дублирует отправленное и досылает пропущенное."""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from bracket import round_title
from i18n import t
from tz import TASHKENT, fmt_time  # noqa: F401  (fmt_time реэкспортируется для тестов)

log = logging.getLogger("exotic.notifier")

REMINDER_BEFORE = timedelta(hours=1)
_ORDER = {"cancel": 0, "result": 1, "opponent": 2, "opponent_skip": 2, "time": 3, "lobby": 4, "reminder": 5,
          "reminder_skip": 6}


@dataclass
class Item:
    due: datetime
    kind: str
    row: dict


def due_items(rows: list[dict], now: datetime) -> list[Item]:
    items: list[Item] = []
    for r in rows:
        start = r.get("starts_at")
        fp_opp = r.get("fp_opponent")
        if fp_opp and r.get("opponent_sent") != fp_opp and not r.get("winner_name"):
            # время уже назначено — капитаны узнают соперника из сообщения о времени
            items.append(Item(now, "opponent_skip" if start else "opponent", r))
        if start and r.get("time_sent") is None:
            items.append(Item(now, "time", r))
        if start and r.get("reminder_sent") is None:
            if now >= start:
                items.append(Item(now, "reminder_skip", r))
            else:
                items.append(Item(max(now, start - REMINDER_BEFORE), "reminder", r))
        if r.get("lobby_code") and r.get("lobby_sent") is None:
            items.append(Item(max(now, r.get("lobby_at") or now), "lobby", r))
        if r.get("result_sent") == "undo":
            items.append(Item(now, "cancel", r))
        if r.get("winner_name") and r.get("result_sent") in (None, "undo"):
            items.append(Item(now, "result", r))  # после «отменён» — новый итог в том же проходе
    return sorted(items, key=lambda i: (i.due, _ORDER[i.kind]))


LATE_AFTER = timedelta(minutes=30)
TP_AFTER = timedelta(minutes=10)
LOBBY_BEFORE = timedelta(minutes=15)


def alert_items(rows: list[dict], now: datetime) -> list[Item]:
    """Напоминания админам: нет лобби за 15 минут до начала, нет результата через 30 минут после."""
    items: list[Item] = []
    for r in rows:
        start = r.get("starts_at")
        if not start:
            continue
        if not r.get("lobby_code") and r.get("alert_lobby") != r["fp"] and now < start:
            items.append(Item(max(now, start - LOBBY_BEFORE), "nolobby", r))
        if r.get("lobby_code") and r.get("alert_tp") != r["fp"]:
            items.append(Item(max(now, start + TP_AFTER), "tp", r))
        if r.get("alert_late") != r["fp"]:
            items.append(Item(max(now, start + LATE_AFTER), "late", r))
    return sorted(items, key=lambda i: (i.due, i.kind != "nolobby"))


def alert_markup(kind: str, r: dict) -> dict | None:
    """Кнопки «ТП» под напоминанием: нажать может только админ с подтверждённым Telegram."""
    if kind != "tp" or not r.get("team_a") or not r.get("team_b"):
        return None
    return {"inline_keyboard": [
        [{"text": f"🏳️ ТП — победа {r['team_a_name']}"[:60], "callback_data": f"tp:{r['match_id']}:{r['team_a']}"}],
        [{"text": f"🏳️ ТП — победа {r['team_b_name']}"[:60], "callback_data": f"tp:{r['match_id']}:{r['team_b']}"}]]}


def render_alert(kind: str, r: dict) -> str:
    head = f"Матч #{r['match_no']} ({round_title(r['round'], r['total_rounds'], 1 if r.get('is_third') else 0)}): {r['team_a_name']} vs {r['team_b_name']}"
    if kind == "nolobby":
        return f"⚠️ {head}\nНачало в {fmt_time(r['starts_at'])}, а код лобби ещё не назначен."
    if kind == "tp":
        return (f"🏳️ {head}\nПрошло 10 минут после начала ({fmt_time(r['starts_at'])}), результата нет. "
                "Если команда не пришла в полном составе — поставьте техническое поражение кнопкой ниже "
                "(нужен Telegram, привязанный в профиле панели).")
    return (f"⏳ {head}\nМатч начался в {fmt_time(r['starts_at'])}, прошло 30 минут, а результата нет. "
            "Отметьте победителя в сетке или проверьте, что случилось.")


def render(kind: str, r: dict, lang: str = "ru") -> str:
    third = bool(r.get("is_third"))
    title = round_title(r["round"], r["total_rounds"], 1 if third else 0, lang)
    head = t(lang, "head", no=r["match_no"], title=title)
    vs = f"⚔️ {r['team_a_name']} vs {r['team_b_name']}"
    when = fmt_time(r["starts_at"], lang) if r.get("starts_at") else ""
    if kind == "time":
        return t(lang, "n_time", head=head, vs=vs, when=when)
    if kind == "reminder":
        return t(lang, "n_reminder", head=head, vs=vs, when=when)
    if kind == "lobby":
        referee = t(lang, "n_referee", name=r["referee"]) if r.get("referee") else ""
        return t(lang, "n_lobby", head=head, vs=vs, code=r["lobby_code"], referee=referee)
    if kind == "result":
        if r.get("technical"):
            return t(lang, "n_technical", head=head, vs=vs, winner=r["winner_name"])
        if third:
            return t(lang, "n_third", vs=vs, winner=r["winner_name"])
        if r["round"] == r["total_rounds"]:
            return t(lang, "n_final", vs=vs, winner=r["winner_name"])
        return t(lang, "n_result", head=head, vs=vs, winner=r["winner_name"])
    if kind == "cancel":
        return t(lang, "n_cancel", head=head, vs=vs)
    if kind == "opponent":
        return t(lang, "n_opponent", head=head, vs=vs)
    raise ValueError(kind)


_FP = {"opponent": "fp_opponent", "time": "fp_time", "reminder": "fp_time", "lobby": "fp_lobby", "result": "fp_result",
       "cancel": "fp_cancel"}


class Notifier:
    def __init__(self, store, send, clock=lambda: datetime.now(timezone.utc), max_sleep: float = 6 * 3600,
                 admin_send=None):
        self.store, self.send, self.clock, self.max_sleep = store, send, clock, max_sleep
        self.admin_send = admin_send
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    def poke(self) -> None:
        """Вызывается после изменения сетки/расписания (из потоков FastAPI) — пересчитать события."""
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._wake.set)
        else:
            self._wake.set()

    def backoff(self, failures: int) -> float:
        """При повторяющейся ошибке не будить базу каждую минуту: 1, 2, 4… минут до max_sleep."""
        return min(self.max_sleep, 60.0 * 2 ** (failures - 1))

    def process(self) -> datetime | None:
        """Отправить всё, чей срок пришёл. Вернуть время следующего события или None."""
        now = self.clock()
        upcoming = None
        handled = False
        for item in due_items(self.store.notify_queue(), now):
            if item.due > now:
                upcoming = item.due if upcoming is None else min(upcoming, item.due)
                continue
            r = item.row
            handled = True
            if item.kind == "reminder_skip":
                self.store.notify_mark(r["match_id"], "reminder", "skip", r.get("fp_time"))
                continue
            if item.kind == "opponent_skip":
                self.store.notify_mark(r["match_id"], "opponent", "skip", r.get("fp_opponent"))
                continue
            results = [self.send(chat, render(item.kind, r, r.get(lang_key) or "ru"))
                       for chat, lang_key in ((r["cap_a"], "lang_a"), (r["cap_b"], "lang_b")) if chat]
            status = "ok" if results and all(results) else "fail"
            self.store.notify_mark(r["match_id"], item.kind, status, r.get(_FP[item.kind]))
            if status == "fail":
                log.warning("Матч #%s: «%s» доставлено не всем капитанам", r["match_no"], item.kind)
        if self.admin_send is not None:
            for item in alert_items(self.store.admin_alert_queue(), now):
                if item.due > now:
                    upcoming = item.due if upcoming is None else min(upcoming, item.due)
                    continue
                self.admin_send(render_alert(item.kind, item.row), alert_markup(item.kind, item.row))
                self.store.admin_alert_mark(item.row["match_id"],
                                            {"late": "late", "tp": "tp"}.get(item.kind, "lobby"), item.row["fp"])
        # что-то отправили — сразу ещё один проход (новый итог после «отменён», свежие данные)
        return now if handled else upcoming

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        failures = 0
        reruns = 0
        while True:
            self._wake.clear()
            try:
                before = self.clock()
                upcoming = await asyncio.to_thread(self.process)
                failures = 0
                # защита от шквала: не больше 3 немедленных повторов подряд
                reruns = reruns + 1 if upcoming is not None and upcoming <= before else 0
                if reruns > 3:
                    upcoming, reruns = self.clock() + timedelta(minutes=1), 0
            except Exception:
                failures += 1
                log.exception("Уведомления: ошибка, повтор через %d с", self.backoff(failures))
                upcoming = self.clock() + timedelta(seconds=self.backoff(failures))
            wait = self.max_sleep
            if upcoming is not None:
                wait = min(wait, max(1.0, (upcoming - self.clock()).total_seconds()))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
