import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import notify
from notifier import Notifier, due_items, fmt_time, render
from settings_rules import normalize_channel, normalize_youtube

UTC = timezone.utc
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)  # 17:00 по Ташкенту


def row(**kw):
    base = dict(match_id=7, match_no=3, round=1, total_rounds=3, team_a_name="<b>Alpha</b>",
                team_b_name="Beta", cap_a=111, cap_b=222, winner_name=None, technical=False,
                starts_at=None, lobby_code=None, referee=None, lobby_at=None,
                time_sent="ok", reminder_sent="ok", lobby_sent=None, result_sent=None)
    base.update(kw)
    return base


def kinds(items):
    return [(i.kind, i.due) for i in items]


def test_time_and_reminder_due():
    start = NOW + timedelta(hours=3)
    items = due_items([row(starts_at=start, time_sent=None, reminder_sent=None)], NOW)
    assert kinds(items) == [("time", NOW), ("reminder", start - timedelta(hours=1))]


def test_sent_failed_skipped_never_repeat():
    start = NOW + timedelta(hours=3)
    for status in ("ok", "fail", "skip"):
        assert due_items([row(starts_at=start, time_sent=status, reminder_sent=status)], NOW) == []


def test_reminder_after_start_is_skipped():
    items = due_items([row(starts_at=NOW - timedelta(minutes=5), reminder_sent=None)], NOW)
    assert kinds(items) == [("reminder_skip", NOW)]


def test_lobby_now_or_scheduled():
    assert kinds(due_items([row(lobby_code="1", lobby_at=None)], NOW)) == [("lobby", NOW)]
    later = NOW + timedelta(minutes=30)
    assert kinds(due_items([row(lobby_code="1", lobby_at=later)], NOW)) == [("lobby", later)]


def test_cancel_goes_before_new_result():
    items = due_items([row(winner_name="Beta", result_sent=None)], NOW)
    assert [i.kind for i in items] == ["result"]


def test_fmt_time_tashkent():
    assert fmt_time(datetime(2026, 12, 5, 16, 40, tzinfo=UTC)) == "5 декабря, 21:40"


def test_render_texts_plain_and_specific():
    r = row(starts_at=datetime(2026, 12, 5, 16, 40, tzinfo=UTC), lobby_code="325554", referee=None,
            winner_name="Beta", technical=True)
    t = render("time", r)
    assert "Матч #3" in t and "<b>Alpha</b> vs Beta" in t and "5 декабря, 21:40" in t and "1/4 финала" in t
    assert "час" in render("reminder", r)
    lob = render("lobby", r)
    assert "325554" in lob and "Судья" not in lob
    assert "Судья: Тимур" in render("lobby", {**r, "referee": "Тимур"})
    assert "Техническ" in render("result", r) and "Beta" in render("result", r)
    assert "Beta" in render("result", {**r, "technical": False}) and "Техническ" not in render("result", {**r, "technical": False})
    assert "чемпион" in render("result", {**r, "round": 3, "technical": False}).lower()
    assert "отмен" in render("cancel", r).lower()


class FakeStore:
    def __init__(self, rows):
        self.rows, self.marks = rows, []

    def notify_queue(self):
        return [r for r in self.rows if not any(m[0] == r["match_id"] for m in self.marks)]

    def notify_mark(self, match_id, kind, status, fp):
        self.marks.append((match_id, kind, status))


def test_notifier_sends_to_both_captains_and_marks():
    sent = []
    store = FakeStore([row(lobby_code="999")])
    n = Notifier(store, lambda chat, text: sent.append((chat, text)) or True, clock=lambda: NOW)
    n.process()
    assert [c for c, _ in sent] == [111, 222]
    assert store.marks == [(7, "lobby", "ok")]
    assert n.process() is None


def test_notifier_marks_fail_when_any_captain_unreachable():
    store = FakeStore([row(lobby_code="999")])
    n = Notifier(store, lambda chat, text: chat != 222, clock=lambda: NOW)
    n.process()
    assert store.marks == [(7, "lobby", "fail")]


def test_notifier_returns_next_wake_and_skips_future():
    later = NOW + timedelta(hours=2)
    store = FakeStore([row(lobby_code="1", lobby_at=later)])
    n = Notifier(store, lambda *a: True, clock=lambda: NOW)
    assert n.process() == later and store.marks == []


def test_notifier_run_wakes_on_poke():
    calls = []

    class S(FakeStore):
        def notify_queue(self):
            calls.append(1)
            return []

    async def scenario():
        n = Notifier(S([]), lambda *a: True, clock=lambda: NOW, max_sleep=3600)
        task = asyncio.create_task(n.run())
        await asyncio.sleep(0.05)
        n.poke()
        await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(scenario())
    assert len(calls) == 2


def test_channel_member_statuses(monkeypatch):
    replies = {}
    monkeypatch.setattr(notify, "_api", lambda token, method, params: replies[method])
    for status, expected in (("member", True), ("administrator", True), ("creator", True),
                             ("left", False), ("kicked", False)):
        replies["getChatMember"] = {"ok": True, "result": {"status": status}}
        assert notify.channel_member("t", "@c", 1) is expected
    replies["getChatMember"] = {"ok": True, "result": {"status": "restricted", "is_member": False}}
    assert notify.channel_member("t", "@c", 1) is False
    replies["getChatMember"] = {"ok": False, "description": "member list is inaccessible"}
    assert notify.channel_member("t", "@c", 1) is None


def test_bot_admin_check(monkeypatch):
    replies = {"getMe": {"ok": True, "result": {"id": 42}}}
    monkeypatch.setattr(notify, "_api", lambda token, method, params: replies[method])
    replies["getChatMember"] = {"ok": True, "result": {"status": "administrator"}}
    assert notify.bot_channel_problem("t", "@c") is None
    replies["getChatMember"] = {"ok": True, "result": {"status": "left"}}
    assert "администратор" in notify.bot_channel_problem("t", "@c")
    replies["getChatMember"] = {"ok": False, "description": "chat not found"}
    assert "не найден" in notify.bot_channel_problem("t", "@c")


@pytest.mark.parametrize("raw,expected", [
    ("@exotic_cup", "@exotic_cup"), ("exotic_cup", "@exotic_cup"), ("https://t.me/exotic_cup", "@exotic_cup"),
    ("t.me/exotic_cup/", "@exotic_cup"), ("  ", ""), ("", "")])
def test_normalize_channel(raw, expected):
    assert normalize_channel(raw) == expected


@pytest.mark.parametrize("bad", ["@ab", "https://t.me/+invitehash", "javascript:alert(1)", "@имя_канала"])
def test_normalize_channel_rejects(bad):
    with pytest.raises(ValueError):
        normalize_channel(bad)


def test_normalize_youtube():
    assert normalize_youtube("https://youtube.com/@exotic") == "https://youtube.com/@exotic"
    assert normalize_youtube("https://www.youtube.com/channel/UC1") == "https://www.youtube.com/channel/UC1"
    assert normalize_youtube("https://youtu.be/x") == "https://youtu.be/x"
    assert normalize_youtube("") == ""
    for bad in ("http://youtube.com/@x", "https://evil.com/youtube.com", "javascript:alert(1)", "https://youtube.com.evil.io/x"):
        with pytest.raises(ValueError):
            normalize_youtube(bad)


def test_parse_local_and_back():
    from tz import parse_local, to_local_input
    ts = parse_local("2026-12-05T21:40")
    assert ts == datetime(2026, 12, 5, 16, 40, tzinfo=UTC)
    assert to_local_input(ts) == "2026-12-05T21:40"
    assert parse_local("") is None



def test_cancel_and_new_result_in_one_pass():
    items = due_items([row(winner_name="Beta", result_sent="undo")], NOW)
    assert [i.kind for i in items] == ["cancel", "result"]


def test_marks_pass_fingerprint_of_snapshot():
    got = []

    class S(FakeStore):
        def notify_mark(self, match_id, kind, status, fp):
            got.append((kind, fp))
            super().notify_mark(match_id, kind, status, fp)

    store = S([row(lobby_code="1", fp_lobby="1|", fp_time="t", fp_result="r", fp_cancel="c")])
    Notifier(store, lambda *a: True, clock=lambda: NOW).process()
    assert got == [("lobby", "1|")]


def test_process_asks_to_rerun_after_sending():
    store = FakeStore([row(lobby_code="1")])
    assert Notifier(store, lambda *a: True, clock=lambda: NOW).process() == NOW


def test_backoff_grows_and_caps():
    n = Notifier(FakeStore([]), lambda *a: True, clock=lambda: NOW, max_sleep=600)
    assert [n.backoff(i) for i in (1, 2, 3, 10)] == [60, 120, 240, 600]


def test_parse_local_rejects_absurd_dates():
    from tz import parse_local
    for bad in ("0001-01-01T00:00", "3000-01-01T00:00", "nonsense"):
        with pytest.raises(ValueError):
            parse_local(bad)


def test_youtube_rejects_userinfo_and_backslash():
    for bad in ("https://evil.com\\@youtube.com/x", "https://user@youtube.com/x"):
        with pytest.raises(ValueError):
            normalize_youtube(bad)


def arow(**kw):
    base = dict(match_id=9, match_no=4, round=1, total_rounds=2, team_a_name="Alpha", team_b_name="Beta",
                starts_at=NOW + timedelta(hours=1), lobby_code=None, alert_late=None, alert_lobby=None, fp="fp1")
    base.update(kw)
    return base


def test_admin_alert_items_lobby_and_late():
    from notifier import alert_items
    start = NOW + timedelta(hours=1)
    items = alert_items([arow(starts_at=start)], NOW)
    assert [(i.kind, i.due) for i in items] == [("nolobby", start - timedelta(minutes=15)), ("late", start + timedelta(minutes=30))]
    assert [i.kind for i in alert_items([arow(starts_at=start, lobby_code="X", alert_tp="fp1")], NOW)] == ["late"]
    assert alert_items([arow(starts_at=start, lobby_code="X", alert_late="fp1", alert_tp="fp1")], NOW) == []
    # перенос матча: другой отпечаток — напоминание снова в силе
    assert [i.kind for i in alert_items([arow(starts_at=start, lobby_code="X", alert_late="old", alert_tp="fp1")], NOW)] == ["late"]
    # матч уже начался без лобби: про лобби не пишем, остаётся «нет результата»
    assert [i.kind for i in alert_items([arow(starts_at=NOW - timedelta(minutes=5))], NOW)] == ["late"]


def test_notifier_sends_admin_alerts_once_and_marks():
    class AStore(FakeStore):
        def __init__(self, alerts):
            super().__init__([])
            self.alerts, self.amarks = alerts, []

        def admin_alert_queue(self):
            return [a for a in self.alerts if (a["match_id"], "late") not in {(m, k) for m, k, _ in self.amarks}]

        def admin_alert_mark(self, match_id, kind, fp):
            self.amarks.append((match_id, kind, fp))

    store = AStore([arow(starts_at=NOW - timedelta(minutes=40), lobby_code="X", alert_tp="fp1")])
    told = []
    n = Notifier(store, lambda *a: True, clock=lambda: NOW, admin_send=lambda text, markup=None: told.append(text))
    n.process()
    assert store.amarks == [(9, "late", "fp1")] and "Матч #4" in told[0] and "Alpha vs Beta" in told[0]
    n.process()
    assert len(told) == 1


def test_notifier_without_admin_send_ignores_alerts():
    store = FakeStore([])
    assert Notifier(store, lambda *a: True, clock=lambda: NOW).process() is None


def test_third_place_title_in_messages():
    from notifier import render, render_alert
    r = {**row(starts_at=NOW), "round": 2, "total_rounds": 2, "is_third": True}
    assert "Матч за 3-е место" in render("time", r)
    a = {"match_no": 4, "round": 2, "total_rounds": 2, "team_a_name": "A", "team_b_name": "B",
         "starts_at": NOW, "is_third": True}
    assert "Матч за 3-е место" in render_alert("late", a)


def test_third_place_result_is_not_called_final():
    from notifier import render
    r = {**row(starts_at=NOW), "round": 2, "total_rounds": 2, "is_third": True, "winner_name": "Gamma"}
    text = render("result", r)
    assert "чемпион" not in text and "бронзовый призёр" in text and "Gamma" in text
    assert "Финал" in render("result", {**r, "is_third": False})


def test_render_in_uzbek():
    from notifier import render
    r = {**row(starts_at=NOW), "lobby_code": "XYZ", "referee": "Ravil"}
    assert "O‘yin vaqti belgilandi" in render("time", r, "uz") and "Toshkent" in render("time", r, "uz")
    assert "Hakam: Ravil" in render("lobby", r, "uz")


def test_each_captain_gets_own_language():
    sent = []
    store = FakeStore([{**row(lobby_code="999"), "lang_a": "uz", "lang_b": "ru"}])
    Notifier(store, lambda chat, text: sent.append((chat, text)) or True, clock=lambda: NOW).process()
    by_chat = dict(sent)
    assert "Lobbi ochildi" in by_chat[111] and "Лобби открыто" in by_chat[222]



def test_tp_alert_ten_minutes_after_start_with_buttons():
    from notifier import alert_items, alert_markup, render_alert
    start = NOW - timedelta(minutes=2)
    r = arow(starts_at=start, lobby_code="X", team_a=5, team_b=6, alert_late="fp1")
    items = alert_items([r], NOW)
    assert [(i.kind, i.due) for i in items] == [("tp", start + timedelta(minutes=10))]
    assert alert_items([arow(starts_at=start, alert_late="fp1")], NOW) == [], "no lobby — no tp question"
    text = render_alert("tp", r)
    assert "10 минут" in text and "Alpha vs Beta" in text
    kb = alert_markup("tp", r)["inline_keyboard"]
    assert kb[0][0]["callback_data"] == "tp:9:5" and "Alpha" in kb[0][0]["text"]
    assert kb[1][0]["callback_data"] == "tp:9:6" and "Beta" in kb[1][0]["text"]
    assert alert_markup("late", r) is None


def test_opponent_known_message_and_skip_when_time_already_set():
    from notifier import due_items, render
    r = row(fp_opponent="1:2", opponent_sent=None)
    assert [i.kind for i in due_items([r], NOW)] == ["opponent"]
    assert [i.kind for i in due_items([{**r, "starts_at": NOW + timedelta(hours=3), "time_sent": "ok",
                                         "reminder_sent": "ok"}], NOW)] == ["opponent_skip"]
    assert due_items([{**r, "opponent_sent": "1:2"}], NOW) == []
    assert due_items([{**r, "winner_name": "Beta", "result_sent": "ok"}], NOW) == []
    text = render("opponent", r)
    assert "Соперник определился" in text and "<b>Alpha</b> vs Beta" in text
    assert "Raqib aniqlandi" in render("opponent", r, "uz")


def test_notifier_marks_opponent_with_fingerprint():
    sent, marks = [], []

    class S(FakeStore):
        def notify_mark(self, match_id, kind, status, fp):
            marks.append((kind, status, fp)); self.marks.append((match_id, kind, status))

    Notifier(S([row(fp_opponent="1:2", opponent_sent=None)]), lambda c, t: sent.append(c) or True, clock=lambda: NOW).process()
    assert sent == [111, 222] and marks == [("opponent", "ok", "1:2")]
    marks.clear()
    Notifier(S([row(fp_opponent="1:2", opponent_sent=None, starts_at=NOW + timedelta(hours=2))]), lambda c, t: True,
             clock=lambda: NOW).process()
    assert ("opponent", "skip", "1:2") in marks
