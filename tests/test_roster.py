import pytest

from roster import LANES, format_player, validate_roster


def p(nick="Player", gid="123456789", server="1234"):
    return {"nick": nick, "game_id": gid, "server": server}


def test_valid_roster_gets_lanes_in_order():
    r = validate_roster({"main": [p(f"Nick{i}") for i in range(5)], "subs": [p("Sub")]})
    assert [x["lane"] for x in r["main"]] == [code for code, _ in LANES]
    assert r["subs"][0]["nick"] == "Sub"
    assert "lane" not in r["subs"][0]


def test_whitespace_normalised():
    r = validate_roster({"main": [p("  Ace  ", " 123456 ", " 12 ")] + [p()] * 4, "subs": []})
    assert r["main"][0] == {"lane": "exp", "nick": "Ace", "game_id": "123456", "server": "12"}


@pytest.mark.parametrize("data", [
    {"main": [p()] * 4, "subs": []},
    {"main": [p()] * 6, "subs": []},
    {"main": [p()] * 5, "subs": [p()] * 3},
    {"main": [p(gid="12ab5")] + [p()] * 4, "subs": []},
    {"main": [p(gid="1234")] + [p()] * 4, "subs": []},
    {"main": [p(server="12a")] + [p()] * 4, "subs": []},
    {"main": [p(nick="A")] + [p()] * 4, "subs": []},
    {"main": [p(nick="x" * 25)] + [p()] * 4, "subs": []},
    {"main": "nope", "subs": []},
    {"main": [None] + [p()] * 4, "subs": []},
])
def test_invalid_roster_rejected(data):
    with pytest.raises(ValueError):
        validate_roster(data)


def test_subs_optional():
    assert validate_roster({"main": [p()] * 5})["subs"] == []


def test_format_player():
    assert format_player(p("Ace", "123456789", "1234")) == "Ace · 123456789 (1234)"


from roster import clean_text


def test_clean_text_strips_unicode_whitespace_and_checks_trimmed_length():
    assert clean_text("A1\t", 2, 40, "Название") == "A1"
    assert clean_text(" A1 ", 2, 40, "Название") == "A1"
    assert clean_text("Dawn   Breakers", 2, 40, "Название") == "Dawn Breakers"
    with pytest.raises(ValueError, match="Контакт"):
        clean_text("  ab ", 3, 60, "Контакт")
    with pytest.raises(ValueError):
        clean_text("x" * 41, 2, 40, "Название")


def test_server_is_optional():
    r = validate_roster({"main": [p(server="")] + [p()] * 4, "subs": [p(server=" ")]})
    assert r["main"][0]["server"] == "" and r["subs"][0]["server"] == ""
    assert format_player(r["main"][0]) == "Player · 123456789"


def _p(nick, gid="12345", server=""):
    return {"nick": nick, "game_id": gid, "server": server}


def test_roster_changes_lists_only_replaced_players():
    from roster import roster_changes
    old = {"main": [{"lane": c, **_p(f"P{i}")} for i, c in enumerate(["exp", "jungle", "mid", "gold", "roam"])],
           "subs": [_p("S1")]}
    new = {"main": [dict(p) for p in old["main"]], "subs": []}
    new["main"][1] = {"lane": "jungle", **_p("Fresh", "99999")}
    assert roster_changes(old, new) == "Лес: P1 → Fresh; Запасной 1: S1 → —"
    assert roster_changes(old, old) == "без изменений"


def test_roster_changes_detects_new_game_id_with_same_nick():
    from roster import roster_changes
    old = {"main": [{"lane": "exp", **_p("Same", "11111")}], "subs": []}
    new = {"main": [{"lane": "exp", **_p("Same", "22222")}], "subs": []}
    assert roster_changes(old, new) == "Опыт: Same · 11111 → Same · 22222"
