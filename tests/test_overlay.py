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
