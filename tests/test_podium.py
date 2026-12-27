from announce import DEFAULT_PRIZES, podium_post


PODIUM = {"first": "Alpha", "second": "Beta", "third": "Gamma"}


def test_podium_post_has_places_prizes_and_champion_roster():
    text = podium_post(PODIUM, ["5 000 💎", "3 000 💎", "2 000 💎"], ["Ace", "Bolt", "Cid", "Dax", "Eve"])
    lines = text.splitlines()
    assert lines[0] == "🏆 EXOTIC CUP — ИТОГИ ТУРНИРА"
    assert "🥇 1 место — Alpha · 5 000 💎" in lines
    assert "🥈 2 место — Beta · 3 000 💎" in lines
    assert "🥉 3 место — Gamma · 2 000 💎" in lines
    assert "Состав чемпиона: Ace, Bolt, Cid, Dax, Eve" in text
    assert lines[-1] == "#EXOTIC #EXOTICCUP #MLBB #RESULT"


def test_podium_post_defaults_and_missing_parts():
    text = podium_post({"first": "Alpha", "second": "Beta", "third": None}, ["", "", ""], [])
    assert "🥇 1 место — Alpha · 5 000 💎" in text and "Состав чемпиона" not in text
    assert "3 место" not in text
    assert DEFAULT_PRIZES == ("5 000 💎", "3 000 💎", "2 000 💎")


def test_podium_post_needs_champion():
    import pytest
    with pytest.raises(ValueError):
        podium_post({"first": None, "second": None, "third": None}, ["", "", ""], [])
