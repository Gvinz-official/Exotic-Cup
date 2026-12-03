from roster import validate_roster
from sheets import HEADERS, team_to_row


def p(nick="Player", gid="123456789", server="1234"):
    return {"nick": nick, "game_id": gid, "server": server}


def test_team_to_row_columns():
    roster = validate_roster({"main": [p(f"N{i}x") for i in range(5)], "subs": [p("Sub")]})
    team = {"place": 3, "created": "03.12.2026 17:40", "team_name": "Alpha", "captain": "Cap",
            "contact": "@cap", "players": roster, "tg_id": 777, "tg_username": None}
    row = team_to_row(team)
    assert len(row) == len(HEADERS)
    assert row[:5] == [3, "03.12.2026 17:40", "Alpha", "Cap", "@cap"]
    assert row[5] == "N0x · 123456789 (1234)"
    assert row[10] == "Sub · 123456789 (1234)"
    assert row[11] == ""
    assert row[12] == "777"
    assert row[13] == ""
