from notify import parse_chat_ids


def test_parse_several_ids_with_spaces_and_junk():
    assert parse_chat_ids("123456, 789012 ;-100555") == ["123456", "789012", "-100555"]


def test_parse_empty_and_invalid():
    assert parse_chat_ids("") == []
    assert parse_chat_ids(None) == []
    assert parse_chat_ids("abc, 12x, 42") == ["42"]


def test_duplicates_removed_order_kept():
    assert parse_chat_ids("5,4,5") == ["5", "4"]
