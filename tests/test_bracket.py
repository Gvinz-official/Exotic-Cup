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
