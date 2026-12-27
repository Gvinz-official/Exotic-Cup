from datetime import datetime, timezone

from archive import archive_view, build_archive, champion_nicks

T = datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)


def team(i, name):
    return {"id": i, "place": i, "team_name": name, "captain": f"cap{i}", "contact": "@x", "tg_id": 100 + i,
            "players": {"main": [{"nick": f"{name}{k}", "game_id": f"{i}{k}", "server": "1"} for k in range(5)],
                        "subs": []}, "note": "secret", "lang": "ru"}


TEAMS = [team(1, "A"), team(2, "B"), team(3, "C"), team(4, "D")]


def m(i, rnd, slot, a, b, w, sa=None, sb=None):
    names = {t["id"]: t["team_name"] for t in TEAMS}
    return {"id": i, "round": rnd, "slot": slot, "team_a": a, "team_b": b, "team_a_name": names.get(a),
            "team_b_name": names.get(b), "winner": w, "technical": False, "score_a": sa, "score_b": sb,
            "starts_at": T, "lobby_code": "SECRET", "post_ref": "@c:1"}


ROWS = [m(1, 1, 0, 1, 2, 1, 1, 0), m(2, 1, 1, 3, 4, 3, 1, 0), m(3, 2, 0, 1, 3, 1, 4, 2), m(4, 2, 1, 2, 4, 4, 3, 1)]


def test_build_archive_keeps_results_and_drops_private_fields():
    a = build_archive("  Exotic Cup #1 ", TEAMS, ROWS)
    assert a["title"] == "Exotic Cup #1"
    assert (a["champion"], a["second"], a["third"]) == ("A", "C", "D")
    assert [t["team_name"] for t in a["teams"]] == ["A", "B", "C", "D"]
    assert set(a["teams"][0]) == {"place", "team_name", "captain", "players"}
    assert "lobby_code" not in a["matches"][0] and "starts_at" not in a["matches"][0]
    import json
    json.dumps(a)  # всё сериализуется в jsonb


def test_build_archive_without_bracket():
    a = build_archive("", TEAMS, [])
    assert a["title"] == "EXOTIC CUP" and a["champion"] is None and a["matches"] == []


def test_archive_view_shapes_bracket_and_podium():
    v = archive_view({"id": 5, "finished": "27.12.2026 22:00", "title": "X", "data": build_archive("X", TEAMS, ROWS)})
    assert v["podium"] == {"first": "A", "second": "C", "third": "D"}
    assert v["bracket"]["rounds"][-1]["title"] == "Матч за 3-е место"
    assert v["teams"][0]["players"]["main"][0]["nick"] == "A0"


def test_champion_nicks():
    assert champion_nicks(TEAMS, "B") == ["B0", "B1", "B2", "B3", "B4"]
    assert champion_nicks(TEAMS, None) == []
