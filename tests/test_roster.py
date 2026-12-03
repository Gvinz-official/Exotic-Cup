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
    {"main": [p(server="")] + [p()] * 4, "subs": []},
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
