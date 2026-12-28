import asyncio
from datetime import datetime, timedelta, timezone

from scheduler import Scheduler, publish_due

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


class Store:
    def __init__(self, due, nxt=None):
        self.due, self.done, self.audits, self.nxt = due, [], [], nxt

    def sched_take_due(self):
        d, self.due = self.due, []
        return d

    def sched_done(self, pid, ok):
        self.done.append((pid, ok))

    def sched_next(self):
        return self.nxt

    def audit_add(self, *a):
        self.audits.append(a)


def test_publish_due_text_file_and_long_text_with_file():
    posts, files = [], []
    store = Store([{"id": 1, "body": "Финал через час", "file_id": None, "file_photo": False, "file_name": None, "author": "boss"},
                   {"id": 2, "body": "Схема", "file_id": "F", "file_photo": True, "file_name": "a.png", "author": "boss"},
                   {"id": 3, "body": "x" * 1500, "file_id": "D", "file_photo": False, "file_name": "r.pdf", "author": "boss"},
                   {"id": 4, "body": "сломается", "file_id": None, "file_photo": False, "file_name": None, "author": "boss"}])
    post = lambda ch, text: posts.append((ch, text)) or (None if text == "сломается" else 5)
    send_file = lambda ch, f, cap: files.append((ch, f["file_id"], f["photo"], cap)) or {"message_id": 6}
    assert publish_due(store, post, send_file, "@res") == 4
    assert posts == [("@res", "Финал через час"), ("@res", "x" * 1500), ("@res", "сломается")]
    assert files == [("@res", "F", True, "Схема"), ("@res", "D", False, "")]
    assert store.done == [(1, True), (2, True), (3, True), (4, False)]
    assert any("не опубликован" in a[1] for a in store.audits)


def test_publish_due_without_channel_marks_failed():
    store = Store([{"id": 1, "body": "x", "file_id": None, "file_photo": False, "file_name": None, "author": "a"}])
    assert publish_due(store, lambda *a: 1, lambda *a: 1, "") == 1 and store.done == [(1, False)]


def test_scheduler_sleeps_until_next_post_without_polling():
    store = Store([], nxt=NOW + timedelta(minutes=5))
    s = Scheduler(store, lambda: "@res", lambda *a: 1, lambda *a: 1, clock=lambda: NOW, max_sleep=3600)
    assert s.wait_seconds() == 300
    store.nxt = None
    assert s.wait_seconds() == 3600
    store.nxt = NOW - timedelta(seconds=3)
    assert s.wait_seconds() == 1


def test_scheduler_poke_wakes_loop():
    store = Store([], nxt=None)
    calls = []
    s = Scheduler(store, lambda: "@res", lambda *a: 1, lambda *a: 1, clock=lambda: NOW, max_sleep=3600)
    s.tick = lambda: calls.append(1)

    async def go():
        task = asyncio.create_task(s.run())
        await asyncio.sleep(0.05)
        s.poke()
        await asyncio.sleep(0.05)
        task.cancel()
    asyncio.run(go())
    assert len(calls) >= 2
