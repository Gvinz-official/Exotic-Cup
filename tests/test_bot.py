from bot import (BOT_COMMANDS, DESCRIPTION, SHORT_DESCRIPTION, handle_update, webhook_secret)

URL = "https://exotic.example"


def msg(text, chat_type="private"):
    return {"update_id": 1, "message": {"message_id": 5, "text": text,
                                        "chat": {"id": 42, "type": chat_type}}}


def test_start_replies_with_webapp_button():
    r = handle_update(msg("/start"), URL)
    assert r["method"] == "sendMessage" and r["chat_id"] == 42
    assert "Exotic Cup" in r["text"]
    button = r["reply_markup"]["inline_keyboard"][0][0]
    assert button["web_app"]["url"] == URL


def test_start_with_payload_and_botname_suffix():
    assert handle_update(msg("/start ref123"), URL)["method"] == "sendMessage"
    assert handle_update(msg("/start@ExoticCupBot"), URL)["method"] == "sendMessage"


def test_rules_uses_override_text():
    r = handle_update(msg("/rules"), URL, rules="Свои правила")
    assert r["text"] == "Свои правила"
    assert handle_update(msg("/rules"), URL)["text"].startswith("📜")


def test_unknown_text_gets_hint_and_groups_ignored():
    assert "/start" in handle_update(msg("привет"), URL)["text"]
    assert handle_update(msg("/start", chat_type="group"), URL) is None
    assert handle_update({"update_id": 2}, URL) is None
    assert handle_update({"update_id": 3, "message": {"chat": {"id": 1, "type": "private"}}}, URL) is not None


def test_texts_fit_telegram_limits():
    assert len(DESCRIPTION) <= 512 and len(SHORT_DESCRIPTION) <= 120
    assert all(1 <= len(c["description"]) <= 256 for c in BOT_COMMANDS)


def test_webhook_secret_is_stable_and_telegram_safe():
    s = webhook_secret("123:abc")
    assert s == webhook_secret("123:abc") != webhook_secret("123:abd")
    assert 1 <= len(s) <= 256 and s.replace("_", "").replace("-", "").isalnum()


def photo_msg(user_id=42):
    return {"update_id": 9, "message": {"message_id": 7, "chat": {"id": user_id, "type": "private"},
                                        "from": {"id": user_id, "username": "cap"},
                                        "photo": [{"file_id": "small"}, {"file_id": "big"}]}}


def test_checkin_text_and_command_call_action():
    calls = []
    actions = {"checkin": lambda tg: calls.append(tg) or "✅ Отмечено"}
    for text in ("✅ Мы на месте", "/checkin", "мы на месте"):
        r = handle_update(msg(text), URL, actions=actions)
        assert r["text"] == "✅ Отмечено" and r["reply_markup"] == {"remove_keyboard": True}
    assert calls == [42, 42, 42]


def test_photo_goes_to_action_with_largest_size():
    got = []
    actions = {"photo": lambda tg, file_id, username: got.append((tg, file_id, username)) or "Скрин отправлен"}
    r = handle_update(photo_msg(), URL, actions=actions)
    assert r["text"] == "Скрин отправлен" and got == [(42, "big", "cap")]


def test_without_actions_checkin_and_photo_get_hint():
    assert "/start" in handle_update(msg("/checkin"), URL)["text"]
    assert "/start" in handle_update(photo_msg(), URL)["text"]
