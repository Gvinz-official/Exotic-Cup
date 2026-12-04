"""Уведомления капитанам по расписанию: время матча, напоминание, лобби, результат.

База не опрашивается: цикл спит до ближайшего события (максимум max_sleep) и просыпается раньше,
когда админ что-то поменял (poke). Статусы доставки хранятся в базе, поэтому перезапуск
не дублирует отправленное и досылает пропущенное."""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from bracket import round_title

log = logging.getLogger("exotic.notifier")

TASHKENT = timezone(timedelta(hours=5))  # без летнего времени
REMINDER_BEFORE = timedelta(hours=1)
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]
_ORDER = {"cancel": 0, "result": 1, "time": 2, "lobby": 3, "reminder": 4, "reminder_skip": 5}


@dataclass
class Item:
    due: datetime
    kind: str
    row: dict


def fmt_time(ts: datetime) -> str:
    t = ts.astimezone(TASHKENT)
    return f"{t.day} {MONTHS[t.month - 1]}, {t:%H:%M}"


def due_items(rows: list[dict], now: datetime) -> list[Item]:
    items: list[Item] = []
    for r in rows:
        start = r.get("starts_at")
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
        elif r.get("winner_name") and r.get("result_sent") is None:
            items.append(Item(now, "result", r))
    return sorted(items, key=lambda i: (i.due, _ORDER[i.kind]))


def render(kind: str, r: dict) -> str:
    title = round_title(r["round"], r["total_rounds"])
    head = f"Матч #{r['match_no']} ({title})"
    vs = f"⚔️ {r['team_a_name']} vs {r['team_b_name']}"
    if kind == "time":
        return (f"⏰ Время матча назначено!\n\n🏆 Exotic Cup — {head}\n{vs}\n"
                f"📅 {fmt_time(r['starts_at'])} (по Ташкенту)\n\nЗа час до игры я пришлю напоминание.")
    if kind == "reminder":
        return (f"⏰ До матча остался час! {head}\n{vs} — в {fmt_time(r['starts_at'])}\n\n"
                "Проверьте MLBB, интернет и заряд. Код лобби пришлю перед игрой.")
    if kind == "lobby":
        referee = f"\n👮 Судья: {r['referee']}" if r.get("referee") else ""
        return (f"🔑 Лобби открыто! {head}\n{vs}\n\n🎮 Код лобби: {r['lobby_code']}{referee}\n\n"
                "Заходите вовремя и проверьте, что ваш игровой ID совпадает с заявкой.")
    if kind == "result":
        final = r["round"] == r["total_rounds"]
        if r.get("technical"):
            return (f"🏳️ {head} — техническое поражение\n{vs}\n\n"
                    f"Техническая победа: {r['winner_name']}.\nРезультат отражён в сетке турнира.")
        if final:
            return f"🏆 Финал Exotic Cup завершён!\n{vs}\n\n{r['winner_name']} — чемпион турнира! Поздравляем!"
        return f"🏁 {head} — итог\n{vs}\n\nДальше проходит: {r['winner_name']}.\nРезультат отражён в сетке турнира."
    if kind == "cancel":
        return f"↩️ {head}: результат отменён организаторами.\n{vs}\n\nИтог будет объявлен заново."
    raise ValueError(kind)


class Notifier:
    def __init__(self, store, send, clock=lambda: datetime.now(timezone.utc), max_sleep: float = 6 * 3600):
        self.store, self.send, self.clock, self.max_sleep = store, send, clock, max_sleep
        self._wake = asyncio.Event()

    def poke(self) -> None:
        """Вызывается после любого изменения сетки/расписания — пересчитать ближайшее событие."""
        self._wake.set()

    def process(self) -> datetime | None:
        """Отправить всё, чей срок пришёл. Вернуть время следующего события или None."""
        now = self.clock()
        upcoming = None
        for item in due_items(self.store.notify_queue(), now):
            if item.due > now:
                upcoming = item.due if upcoming is None else min(upcoming, item.due)
                continue
            r = item.row
            if item.kind == "reminder_skip":
                self.store.notify_mark(r["match_id"], "reminder", "skip")
                continue
            text = render(item.kind, r)
            results = [self.send(chat, text) for chat in (r["cap_a"], r["cap_b"]) if chat]
            status = "ok" if results and all(results) else "fail"
            self.store.notify_mark(r["match_id"], item.kind, status)
            if status == "fail":
                log.warning("Матч #%s: «%s» доставлено не всем капитанам", r["match_no"], item.kind)
        return upcoming

    async def run(self) -> None:
        while True:
            self._wake.clear()
            try:
                upcoming = await asyncio.to_thread(self.process)
            except Exception:
                log.exception("Уведомления: ошибка, повтор через минуту")
                upcoming = self.clock() + timedelta(minutes=1)
            wait = self.max_sleep
            if upcoming is not None:
                wait = min(wait, max(1.0, (upcoming - self.clock()).total_seconds()))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
