from announce import result_post, post_ref, parse_post_ref


def test_result_post_exact_format():
    assert result_post("Alpha", "Bravo", 2, 1, "Alpha") == (
        "⚔️ EXOTIC CUP — РЕЗУЛЬТАТ МАТЧА\n"
        "🏆 Матч завершён!\n"
        "🔥 Alpha 2 : 1 Bravo\n"
        "Поздравляем Alpha с заслуженной победой! 👏\n"
        "Спасибо обеим командам за игру и достойное противостояние!\n"
        "Следим за дальнейшим развитием турнира. Впереди ещё больше жарких матчей! 🔥\n"
        "#EXOTIC #EXOTICCUP #MLBB #RESULT")


def test_result_post_winner_second():
    assert "🔥 Alpha 0 : 2 Bravo\nПоздравляем Bravo" in result_post("Alpha", "Bravo", 0, 2, "Bravo")


def test_post_ref_roundtrip():
    assert post_ref("@exotic", 42) == "@exotic:42"
    assert parse_post_ref("@exotic:42") == ("@exotic", 42)
    assert parse_post_ref("-1001234:7") == ("-1001234", 7)
    assert parse_post_ref(None) is None and parse_post_ref("garbage") is None


def test_channel_summary_deltas():
    from datetime import date
    from announce import channel_summary
    hist = [{"day": date(2026, 12, 10), "members": 80}, {"day": date(2026, 12, 16), "members": 100},
            {"day": date(2026, 12, 22), "members": 118}, {"day": date(2026, 12, 23), "members": 125}]
    s = channel_summary(hist, 125, date(2026, 12, 23))
    assert s["members"] == 125 and s["day"] == 7 and s["week"] == 25
    assert s["history"][-1] == {"day": "23.12", "members": 125} and len(s["history"]) == 4


def test_channel_summary_without_history():
    from datetime import date
    from announce import channel_summary
    s = channel_summary([], None, date(2026, 12, 23))
    assert s == {"members": None, "day": None, "week": None, "history": []}
    s = channel_summary([{"day": date(2026, 12, 23), "members": 50}], 50, date(2026, 12, 23))
    assert s["day"] is None and s["week"] is None
