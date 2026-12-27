from datetime import datetime, timedelta, timezone

from captain import my_match, checkin_prompt, broadcast_text

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def row(mid, rnd, slot, a, b, winner=None, **kw):
    names = {1: "Alpha", 2: "Bravo", 3: "Charlie", 4: "Delta"}
    base = {"id": mid, "round": rnd, "slot": slot, "team_a": a, "team_a_name": names.get(a),
            "team_b": b, "team_b_name": names.get(b), "winner": winner, "technical": False,
            "starts_at": None, "lobby_code": None, "referee": None, "lobby_at": None}
    base.update(kw)
    return base


def test_upcoming_match_shows_opponent_time_and_hides_future_lobby():
    rows = [row(1, 1, 0, 1, 2, starts_at=NOW + timedelta(hours=2), lobby_code="ABC", referee="Ref",
                lobby_at=NOW + timedelta(hours=1)),
            row(2, 1, 1, 3, 4), row(3, 2, 0, None, None)]
    m = my_match(rows, 2, NOW)
    assert m["status"] == "upcoming" and m["no"] == 1 and m["round"] == "Полуфинал"
    assert m["opponent"] == "Alpha" and m["starts"] == "25 декабря, 19:00"
    assert m["lobby"] is None and m["referee"] is None


def test_lobby_revealed_once_due():
    rows = [row(1, 1, 0, 1, 2, lobby_code="ABC", referee="Ref", lobby_at=NOW - timedelta(minutes=1)),
            row(2, 1, 1, 3, 4), row(3, 2, 0, None, None)]
    m = my_match(rows, 1, NOW)
    assert m["lobby"] == "ABC" and m["referee"] == "Ref"
    rows[0]["lobby_at"] = None
    assert my_match(rows, 1, NOW)["lobby"] == "ABC"


def test_waiting_for_opponent_after_win():
    rows = [row(1, 1, 0, 1, 2, winner=1), row(2, 1, 1, 3, 4), row(3, 2, 0, 1, None)]
    m = my_match(rows, 1, NOW)
    assert m["status"] == "waiting" and m["opponent"] is None and m["no"] == 3


def test_eliminated_and_champion():
    rows = [row(1, 1, 0, 1, 2, winner=1), row(2, 1, 1, 3, 4, winner=3), row(3, 2, 0, 1, 3, winner=1)]
    assert my_match(rows, 2, NOW)["status"] == "lost"
    assert my_match(rows, 2, NOW)["opponent"] == "Alpha"
    assert my_match(rows, 3, NOW)["status"] == "second"  # проиграл финал — 2-е место
    assert my_match(rows, 1, NOW)["status"] == "champion"


def test_no_bracket_or_team_not_in_bracket():
    assert my_match([], 1, NOW) is None
    assert my_match([row(1, 1, 0, 1, 2)], 9, NOW) is None


def test_bye_counts_as_waiting():
    rows = [row(1, 1, 0, 1, None, winner=1), row(2, 1, 1, 3, 4), row(3, 2, 0, 1, None)]
    assert my_match(rows, 1, NOW)["status"] == "waiting"


def test_texts():
    assert "Мы на месте" in checkin_prompt("Alpha")["reply_markup"]["keyboard"][0][0]["text"]
    assert broadcast_text("  Перенос на 20:00  ") == "📢 Exotic Cup\n\nПеренос на 20:00"


def test_deliver_all_counts_and_paces():
    from captain import deliver_all
    sent, sleeps = [], []
    ok, fail = deliver_all(lambda tg, text, markup=None: sent.append((tg, text, markup)) or tg != 2,
                           [(1, "a", None), (2, "b", {"k": 1}), (3, "c", None)], sleep=sleeps.append)
    assert (ok, fail) == (2, 1) and [s[0] for s in sent] == [1, 2, 3] and sent[1][2] == {"k": 1}
    assert len(sleeps) == 3 and all(0 < s <= 0.1 for s in sleeps)


def test_deliver_all_survives_exceptions():
    from captain import deliver_all

    def boom(tg, text, markup=None):
        raise RuntimeError("net")
    assert deliver_all(boom, [(1, "a", None)], sleep=lambda s: None) == (0, 1)


def test_screenshot_caption():
    from captain import screenshot_caption
    m = {"no": 3, "round": "Финал", "opponent": "Bravo", "status": "upcoming"}
    assert screenshot_caption("Alpha", "cap", m) == "📷 Скрин результата\nМатч #3 · Финал: Alpha vs Bravo\nОт капитана «Alpha» (@cap)"
    assert screenshot_caption("Alpha", None, None) == "📷 Скрин результата\nАктивного матча нет\nОт капитана «Alpha»"


def test_photo_limiter():
    from captain import PhotoLimiter
    lim = PhotoLimiter(limit=2, window=600)
    assert lim.allow(1, 0) and lim.allow(1, 1) and not lim.allow(1, 2)
    assert lim.allow(2, 2) and lim.allow(1, 601)


def test_request_note_builds_three_lines():
    from captain import request_note
    assert request_note(" Hero1 (лес) ", "NewGuy · 123456789", "  аккаунт\nпродан ") == \
        "Кого заменить: Hero1 (лес)\nНа кого: NewGuy · 123456789\nПричина: аккаунт продан"


def test_request_note_requires_each_field():
    import pytest
    from captain import request_note
    for args in (("", "B", "причина"), ("A", " ", "причина"), ("A", "B", "x"), ("A" * 201, "B", "причина")):
        with pytest.raises(ValueError):
            request_note(*args)


def test_third_place_statuses():
    rows = [row(1, 1, 0, 1, 2, winner=1), row(2, 1, 1, 3, 4, winner=4),
            row(3, 2, 0, 1, 4), row(4, 2, 1, 2, 3)]
    m = my_match(rows, 2, NOW)
    assert m["status"] == "upcoming" and m["round"] == "Матч за 3-е место" and m["opponent"] == "Charlie"
    rows[2]["winner"], rows[3]["winner"] = 4, 3
    assert my_match(rows, 4, NOW)["status"] == "champion"
    assert my_match(rows, 1, NOW)["status"] == "second"
    assert my_match(rows, 3, NOW)["status"] == "third"
    assert my_match(rows, 2, NOW)["status"] == "lost"


def test_match_ids_for_result_and_appeal():
    rows = [row(1, 1, 0, 1, 2, winner=1), row(2, 1, 1, 3, 4), row(3, 2, 0, 1, None)]
    m = my_match(rows, 1, NOW)
    assert m["id"] == 3 and m["last"] == {"id": 1, "no": 1, "opponent": "Bravo"}
    up = my_match(rows, 3, NOW)
    assert up["id"] == 2 and up["status"] == "upcoming" and up["last"] is None
    lost = my_match(rows, 2, NOW)
    assert lost["id"] == 1 and lost["last"] == {"id": 1, "no": 1, "opponent": "Alpha"}


def test_match_info():
    from captain import match_info
    rows = [row(1, 1, 0, 1, 2, winner=1), row(2, 1, 1, 3, 4), row(3, 2, 0, 1, None)]
    assert match_info(rows, 2, 4) == {"no": 2, "round": "Полуфинал", "opponent": "Charlie", "side": "b"}
    assert match_info(rows, 2, 3)["side"] == "a" and match_info(rows, 99, 1) is None


def test_deliver_with_file_uploads_once_then_reuses_file_id():
    from captain import deliver_with_file
    sent = []
    send_text = lambda tg, text: sent.append(("text", tg, text)) or True
    def send_file(tg, f, cap):
        sent.append(("file", tg, "file_id" in f, cap))
        return None if tg == 3 else {"message_id": 1, "file_id": "F1"}
    f = {"data": b"x", "name": "a.png", "photo": True}
    ok, fail = deliver_with_file(send_text, send_file, [(1, "short"), (2, "x" * 1500), (3, "hi")], f, sleep=lambda s: None)
    assert (ok, fail) == (2, 1)
    assert sent[0] == ("file", 1, False, "short")
    assert sent[1] == ("text", 2, "x" * 1500) and sent[2] == ("file", 2, True, "")
    assert sent[3] == ("file", 3, True, "hi")
