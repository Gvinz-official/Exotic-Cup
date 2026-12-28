"""Отложенные посты в канал. База не опрашивается по таймеру: цикл спит до ближайшего поста
и просыпается раньше, когда админ запланировал или отменил пост (poke)."""
import asyncio
import logging
from datetime import datetime, timezone

log = logging.getLogger("exotic.scheduler")


def publish_due(store, channel_post, send_file, channel: str) -> int:
    """Публикует наступившие посты; возвращает, сколько обработано."""
    rows = store.sched_take_due()
    for r in rows:
        ok = False
        try:
            if not channel:
                ok = False
            elif r["file_id"]:
                body = r["body"] or ""
                if len(body) > 1024:
                    channel_post(channel, body)
                    body = ""
                ok = bool(send_file(channel, {"file_id": r["file_id"], "photo": r["file_photo"]}, body))
            else:
                ok = bool(channel_post(channel, r["body"]))
        except Exception:
            log.exception("Отложенный пост #%s", r["id"])
        store.sched_done(r["id"], ok)
        if ok:
            store.audit_add("бот", "отложенный пост опубликован", f"от {r['author']}: {(r['body'] or r['file_name'] or '')[:120]}")
        else:
            store.audit_add("бот", "отложенный пост не опубликован",
                            "канал не указан" if not channel else f"проверьте права бота в {channel}")
    return len(rows)


class Scheduler:
    def __init__(self, store, get_channel, channel_post, send_file, clock=None, max_sleep: float = 6 * 3600):
        self.store, self.get_channel = store, get_channel
        self.channel_post, self.send_file = channel_post, send_file
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.max_sleep = max_sleep
        self._wake: asyncio.Event | None = None
        self._loop = None

    def wait_seconds(self) -> float:
        nxt = self.store.sched_next()
        if nxt is None:
            return self.max_sleep
        return max(1.0, min(self.max_sleep, (nxt - self.clock()).total_seconds()))

    def tick(self) -> float:
        publish_due(self.store, self.channel_post, self.send_file, self.get_channel())
        return self.wait_seconds()

    def poke(self) -> None:
        """Из любого потока: пересчитать, когда следующий пост."""
        if self._loop and self._wake:
            self._loop.call_soon_threadsafe(self._wake.set)

    async def run(self) -> None:
        self._loop, self._wake = asyncio.get_running_loop(), asyncio.Event()
        while True:
            self._wake.clear()
            try:
                wait = await asyncio.to_thread(self.tick) or self.max_sleep
            except Exception:
                log.exception("Отложенные посты: ошибка, повтор через минуту")
                wait = 60.0
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
