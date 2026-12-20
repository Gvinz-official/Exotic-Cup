from overlay import key_ok, overlay_payload

TEAMS = [{"id": 5, "place": 1, "created": "04.12.2026 15:13", "team_name": "Negri", "captain": "goblin",
          "contact": "@amirjon", "tg_id": 512, "tg_username": "amirjon",
          "players": {"main": [{"lane": "exp", "nick": "goblin", "game_id": "12345", "server": ""},
                               {"lane": "jungle", "nick": "ee", "game_id": "12346", "server": "2001"}],
                      "subs": [{"nick": "bench", "game_id": "1", "server": ""}]}}]


def test_payload_has_names_and_nicks_only():
    p = overlay_payload(TEAMS)
    t = p["teams"][0]
    assert t == {"place": 1, "name": "Negri", "captain": "goblin",
                 "players": [{"lane": "exp", "lane_name": "Опыт", "nick": "goblin"},
                             {"lane": "jungle", "lane_name": "Лес", "nick": "ee"}],
                 "subs": [{"nick": "bench"}]}
    text = str(p)
    for secret in ("@amirjon", "512", "12345", "game_id", "contact", "tg_"):
        assert secret not in text
    assert p["count"] == 1


def test_key_check():
    good = "k" * 32
    assert key_ok(good, {"authorization": "Bearer " + good})
    assert key_ok(good, {"x-overlay-key": good})
    assert not key_ok(good, {"authorization": "Bearer wrong"})
    assert not key_ok(good, {})
    assert not key_ok("", {"x-overlay-key": ""})            # ключ не задан — выключено
    assert not key_ok("short", {"x-overlay-key": "short"})  # слабый ключ — выключено
    assert not key_ok(good, {"x-overlay-key": "ж" * 32})


from datetime import datetime, timezone

from overlay import matches_payload


def _m(i, rnd, slot, a, b, w=None, starts=None):
    return {"id": i, "round": rnd, "slot": slot, "team_a": a, "team_b": b, "winner": w,
            "team_a_name": None, "team_b_name": None, "technical": False, "starts_at": starts}


TEAMS2 = TEAMS + [{"id": 6, "place": 2, "team_name": "Snow Owls", "captain": "cap2",
                   "players": {"main": [{"lane": "exp", "nick": "Owl1", "game_id": "9"}], "subs": []}},
                  {"id": 7, "place": 3, "team_name": "Ice Kings", "captain": "cap3",
                   "players": {"main": [{"lane": "exp", "nick": "King1", "game_id": "9"}], "subs": []}}]


def test_matches_payload_lists_only_ready_pairs_in_time_order():
    t = datetime(2026, 12, 5, 16, 40, tzinfo=timezone.utc)
    rows = [_m(1, 1, 0, 5, 6, w=5), _m(2, 1, 1, 7, None, w=7),           # сыгран и пропуск — не готовы
            _m(3, 2, 0, 5, 7, starts=t)]
    p = matches_payload(rows, TEAMS2, "locked")
    assert p["state"] == "locked" and len(p["matches"]) == 1
    m = p["matches"][0]
    assert m["no"] == 3 and m["round"] == "Финал" and m["starts"] == "5 декабря, 21:40"
    assert m["blue"]["name"] == "Negri" and m["red"]["name"] == "Ice Kings"
    assert m["blue"]["players"][0] == {"lane": "exp", "lane_name": "Опыт", "nick": "goblin"}
    assert "12345" not in str(p) and "@amirjon" not in str(p)


def test_matches_payload_empty_unless_locked():
    assert matches_payload([_m(1, 1, 0, 5, 6)], TEAMS2, "draft") == {"state": "draft", "matches": []}


def test_requirements_include_sponsor_youtube():
    from settings_rules import requirements_from
    req = requirements_from({"tg_channel": "@exotic_cup", "youtube_url": "https://youtube.com/@exotic",
                             "youtube_sponsor": "https://www.youtube.com/@HellDrinkersTV"})
    assert req == {"telegram": "@exotic_cup", "telegram_url": "https://t.me/exotic_cup",
                   "youtube": "https://youtube.com/@exotic",
                   "youtube_sponsor": "https://www.youtube.com/@HellDrinkersTV"}
    empty = requirements_from({"tg_channel": "", "youtube_url": "", "youtube_sponsor": ""})
    assert empty == {"telegram": None, "telegram_url": None, "youtube": None, "youtube_sponsor": None}
