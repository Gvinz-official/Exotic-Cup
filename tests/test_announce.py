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
