from datetime import datetime, timedelta, timezone

from backup import archive_csv, next_run, backup_caption

TASHKENT = timezone(timedelta(hours=5))


def test_next_run_is_next_4am_tashkent():
    now = datetime(2026, 12, 23, 3, 30, tzinfo=TASHKENT)
    assert next_run(now, hour=4) == datetime(2026, 12, 23, 4, 0, tzinfo=TASHKENT)
    now = datetime(2026, 12, 23, 4, 0, tzinfo=TASHKENT)
    assert next_run(now, hour=4) == datetime(2026, 12, 24, 4, 0, tzinfo=TASHKENT)
    utc = datetime(2026, 12, 22, 23, 30, tzinfo=timezone.utc)  # 04:30 по Ташкенту
    assert next_run(utc, hour=4) == datetime(2026, 12, 24, 4, 0, tzinfo=TASHKENT)


def _team(i, name):
    return {"place": i, "created": "x", "team_name": name, "captain": "Cap", "contact": "@c",
            "players": {"main": [], "subs": []}, "tg_id": i, "tg_username": None}


def test_archive_has_teams_and_results_and_is_formula_safe():
    rows = [{"id": 1, "round": 1, "slot": 0, "team_a": 1, "team_a_name": "Alpha", "team_b": 2, "team_b_name": "=HYPERLINK()",
             "winner": 1, "technical": True, "starts_at": datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)}]
    data = archive_csv([_team(1, "Alpha"), _team(2, "=HYPERLINK()")], rows).decode("utf-8-sig")
    assert "Alpha" in data and "Команда A" in data and ";да;" in data
    assert "'=HYPERLINK()" in data and ";=HYPERLINK" not in data


def test_archive_without_bracket():
    data = archive_csv([_team(1, "Alpha")], []).decode("utf-8-sig")
    assert "Alpha" in data and "Команда A" not in data


def test_caption():
    assert backup_caption(18, 31, datetime(2026, 12, 23, 4, 0, tzinfo=TASHKENT)) == \
        "🗂 Ночная копия Exotic Cup на 23.12.2026 04:00: команд 18, матчей 31."


def test_send_document_builds_multipart(monkeypatch):
    import json
    import notify
    seen = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"ok": True}).encode()

    def fake_urlopen(req, timeout=0):
        seen["url"], seen["body"], seen["ctype"] = req.full_url, req.data, req.headers["Content-type"]
        return Resp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    assert notify.send_document("1:x", "-100", "a.csv", b"\xef\xbb\xbfdata;1", "Копия") is True
    assert seen["url"].endswith("/sendDocument") and seen["ctype"].startswith("multipart/form-data; boundary=")
    assert b'name="document"; filename="a.csv"' in seen["body"] and b"data;1" in seen["body"]
    assert "Копия".encode() in seen["body"] and b'name="chat_id"\r\n\r\n-100' in seen["body"]


def test_run_sends_once_per_night_and_skips_empty(monkeypatch):
    import asyncio
    import backup

    class Store:
        def __init__(self, teams): self.teams = teams
        def list_teams(self): return self.teams
        def bracket_rows(self): return []

    sleeps = []

    async def fake_sleep(sec):
        sleeps.append(sec)
        if len(sleeps) > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(backup.asyncio, "sleep", fake_sleep)
    sent = []
    now = datetime(2026, 12, 23, 3, 0, tzinfo=TASHKENT)
    try:
        asyncio.run(backup.run(Store([_team(1, "Alpha")]), lambda *a: sent.append(a) or True, ["-1", "-2"], 4, clock=lambda: now))
    except asyncio.CancelledError:
        pass
    assert sleeps[0] == 3600 and [s[0] for s in sent] == ["-1", "-2"] and sent[0][1] == "exotic-cup-2026-12-23.csv"
    sleeps.clear(); sent.clear()
    try:
        asyncio.run(backup.run(Store([]), lambda *a: sent.append(a), ["-1"], 4, clock=lambda: now))
    except asyncio.CancelledError:
        pass
    assert sent == []
    assert asyncio.run(backup.run(Store([]), lambda *a: None, [], 4)) is None
