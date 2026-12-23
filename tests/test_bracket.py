from bracket import ROUND_NAMES, round_title, shape_bracket


def row(i, r, s, a=None, an=None, b=None, bn=None, w=None):
    return {"id": i, "round": r, "slot": s, "team_a": a, "team_a_name": an,
            "team_b": b, "team_b_name": bn, "winner": w}


ROWS = [
    row(1, 1, 0, 10, "Alpha", 11, "Beta", 10),
    row(2, 1, 1, 12, "Gamma", None, None, 12),
    row(3, 2, 0, 10, "Alpha", 12, "Gamma", 12),
]


def test_shape_groups_rounds_and_marks_champion():
    b = shape_bracket(ROWS, "locked")
    assert b["state"] == "locked"
    assert [len(r["matches"]) for r in b["rounds"]] == [2, 1]
    assert b["rounds"][-1]["title"] == "Финал"
    m = b["rounds"][0]["matches"][0]
    assert m["a"] == {"id": 10, "name": "Alpha"} and m["b"] == {"id": 11, "name": "Beta"}
    assert m["winner"] == "a" and m["bye"] is False
    assert b["rounds"][0]["matches"][1]["bye"] is True
    assert b["champion"] == "Gamma"


def test_public_shape_hides_ids():
    b = shape_bracket(ROWS, "locked", public=True)
    m = b["rounds"][0]["matches"][0]
    assert m["a"] == {"name": "Alpha"} and "id" not in m
    assert m["winner"] == "a"


def test_empty_and_unfinished():
    assert shape_bracket([], "none") == {"state": "none", "rounds": [], "champion": None}
    b = shape_bracket([row(1, 1, 0, 1, "A", 2, "B")], "draft")
    assert b["champion"] is None and b["rounds"][0]["matches"][0]["winner"] is None


def test_round_titles():
    assert round_title(1, 1) == "Финал"
    assert round_title(1, 2) == "Полуфинал"
    assert round_title(1, 3) == "1/4 финала"
    assert round_title(1, 5) == "1/16 финала"
    assert round_title(1, 7) == "Раунд 1"
    assert ROUND_NAMES[0] == "Финал"


def test_admin_shape_carries_draft_token_public_does_not():
    assert shape_bracket(ROWS, "draft")["token"] == "3"
    assert "token" not in shape_bracket(ROWS, "locked", public=True)


def test_shape_includes_schedule_tp_and_hides_lobby_from_public():
    from datetime import datetime, timezone
    rows = [dict(r, technical=False, starts_at=None, lobby_code=None, referee=None, lobby_at=None,
                 time_sent=None, reminder_sent=None, lobby_sent=None, result_sent=None) for r in ROWS]
    rows[0].update(technical=True, starts_at=datetime(2026, 12, 5, 16, 40, tzinfo=timezone.utc),
                   lobby_code="325554", referee="Тимур", time_sent="ok", lobby_sent="fail")
    admin = shape_bracket(rows, "locked")
    m = admin["rounds"][0]["matches"][0]
    assert m["no"] == 1 and m["technical"] is True and m["starts"] == "5 декабря, 21:40"
    assert m["lobby"]["code"] == "325554" and m["delivery"]["lobby"] == "fail"
    assert admin["rounds"][1]["matches"][0]["no"] == 3
    pub = shape_bracket(rows, "locked", public=True)["rounds"][0]["matches"][0]
    assert pub["starts"] == "5 декабря, 21:40" and pub["technical"] is True
    assert "lobby" not in pub and "delivery" not in pub


def test_score_is_shown_when_set():
    from bracket import shape_bracket
    rows = [{"id": 1, "round": 1, "slot": 0, "team_a": 1, "team_a_name": "A", "team_b": 2, "team_b_name": "B",
             "winner": 2, "technical": False, "starts_at": None, "score_a": 1, "score_b": 2},
            {"id": 2, "round": 1, "slot": 1, "team_a": 3, "team_a_name": "C", "team_b": 4, "team_b_name": "D",
             "winner": None, "technical": False, "starts_at": None, "score_a": None, "score_b": None},
            {"id": 3, "round": 2, "slot": 0, "team_a": 2, "team_a_name": "B", "team_b": None, "team_b_name": None,
             "winner": None, "technical": False, "starts_at": None}]
    for public in (True, False):
        b = shape_bracket(rows, "locked", public=public)
        assert b["rounds"][0]["matches"][0]["score"] == [1, 2]
        assert b["rounds"][0]["matches"][1]["score"] is None
        assert b["rounds"][1]["matches"][0]["score"] is None
    assert shape_bracket(rows, "locked")["rounds"][0]["matches"][0]["posted"] is False


def _r(i, rnd, slot, a=None, an=None, b=None, bn=None, w=None):
    return {"id": i, "round": rnd, "slot": slot, "team_a": a, "team_a_name": an, "team_b": b, "team_b_name": bn,
            "winner": w, "technical": False, "starts_at": None}


FOUR = [_r(1, 1, 0, 1, "A", 2, "B", 1), _r(2, 1, 1, 3, "C", 4, "D", 4),
        _r(3, 2, 0, 1, "A", 4, "D", 4), _r(4, 2, 1, 2, "B", 3, "C", 3)]


def test_third_place_is_its_own_column_and_podium():
    from bracket import shape_bracket
    b = shape_bracket(FOUR, "locked")
    assert [r["title"] for r in b["rounds"]] == ["Полуфинал", "Финал", "Матч за 3-е место"]
    assert [m["no"] for m in b["rounds"][1]["matches"]] == [3] and b["rounds"][2]["matches"][0]["no"] == 4
    assert b["champion"] == "D" and b["podium"] == {"first": "D", "second": "A", "third": "C"}
    pub = shape_bracket(FOUR, "locked", public=True)
    assert pub["podium"]["third"] == "C" and pub["rounds"][2]["title"] == "Матч за 3-е место"


def test_podium_partial_and_without_third_match():
    from bracket import shape_bracket
    rows = [dict(r) for r in FOUR]
    rows[3]["winner"] = None
    b = shape_bracket(rows, "locked")
    assert b["podium"] == {"first": "D", "second": "A", "third": None}
    three = [_r(1, 1, 0, 1, "A", None, None, 1), _r(2, 1, 1, 3, "C", 4, "D", 4), _r(3, 2, 0, 1, "A", 4, "D", 1)]
    b = shape_bracket(three, "locked")
    assert [r["title"] for r in b["rounds"]] == ["Полуфинал", "Финал"] and b["podium"]["third"] is None


def test_round_title_for_third_place():
    from bracket import round_title
    assert round_title(2, 2, 1) == "Матч за 3-е место" and round_title(2, 2, 0) == "Финал" and round_title(2, 2) == "Финал"


def test_preview_bracket_for_18_teams():
    from bracket import preview_bracket
    p = preview_bracket(18)
    assert p["preview"] is True and p["teams"] == 18 and p["champion"] is None
    assert [r["title"] for r in p["rounds"]] == ["1/16 финала", "1/8 финала", "1/4 финала", "Полуфинал", "Финал",
                                                "Матч за 3-е место"]
    assert [len(r["matches"]) for r in p["rounds"]] == [16, 8, 4, 2, 1, 1]
    m = p["rounds"][0]["matches"][0]
    assert m["a"] is None and m["b"] is None and m["winner"] is None and m["no"] == 1
    assert p["rounds"][-1]["matches"][0]["no"] == 32


def test_preview_bracket_small():
    from bracket import preview_bracket
    assert [r["title"] for r in preview_bracket(0)["rounds"]] == ["Финал"]
    assert [r["title"] for r in preview_bracket(3)["rounds"]] == ["Полуфинал", "Финал"]
    assert preview_bracket(4)["rounds"][-1]["title"] == "Матч за 3-е место"
