from datetime import datetime, timezone

import i18n
from i18n import t, lang_of_user


def test_every_text_has_both_languages_and_same_placeholders():
    import string
    for key, versions in i18n.TEXTS.items():
        assert set(versions) == {"ru", "uz"}, key
        fields = [{f for _, f, _, _ in string.Formatter().parse(v) if f} for v in versions.values()]
        assert fields[0] == fields[1], key


def test_t_formats_and_falls_back_to_ru():
    assert t("uz", "checkin_ok", team="Alpha").startswith("✅")
    assert "Alpha" in t("uz", "checkin_ok", team="Alpha")
    assert t("xx", "checkin_ok", team="A") == t("ru", "checkin_ok", team="A")


def test_lang_of_user():
    assert lang_of_user({"language_code": "uz"}) == "uz"
    assert lang_of_user({"language_code": "ru"}) == "ru"
    assert lang_of_user({}) == "ru"
    assert lang_of_user({"language_code": "uz"}, team_lang="ru") == "ru"


def test_time_and_round_titles_in_uzbek():
    from bracket import round_title
    from tz import fmt_time
    ts = datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)
    assert fmt_time(ts) == "25 декабря, 19:00" and fmt_time(ts, "uz") == "25-dekabr, 19:00"
    assert round_title(2, 2, 0, "uz") == "Final" and round_title(1, 2, 0, "uz") == "Yarim final"
    assert round_title(2, 2, 1, "uz") == "3-o‘rin uchun o‘yin" and round_title(1, 9, 0, "uz") == "Raund 1"
