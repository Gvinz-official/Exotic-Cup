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
    actions = {"checkin": lambda tg, lang: calls.append(tg) or "✅ Отмечено"}
    for text in ("✅ Мы на месте", "/checkin", "мы на месте"):
        r = handle_update(msg(text), URL, actions=actions)
        assert r["text"] == "✅ Отмечено" and r["reply_markup"] == {"remove_keyboard": True}
    assert calls == [42, 42, 42]


def test_photo_goes_to_action_with_largest_size():
    got = []
    actions = {"photo": lambda tg, file_id, username, lang: got.append((tg, file_id, username)) or "Скрин отправлен"}
    r = handle_update(photo_msg(), URL, actions=actions)
    assert r["text"] == "Скрин отправлен" and got == [(42, "big", "cap")]


def test_without_actions_checkin_and_photo_get_hint():
    assert "/start" in handle_update(msg("/checkin"), URL)["text"]
    assert "/start" in handle_update(photo_msg(), URL)["text"]


def uz_msg(text):
    m = msg(text)
    m["message"]["from"] = {"id": 42, "language_code": "uz"}
    return m


def test_uzbek_user_gets_uzbek_start_and_hint():
    r = handle_update(uz_msg("/start"), URL)
    assert "xush kelibsiz" in r["text"]
    assert r["reply_markup"]["inline_keyboard"][0][0]["text"].startswith("🏆 Jamoani")
    assert "ro‘yxatdan" in handle_update(uz_msg("salom"), URL)["text"]


def test_team_language_wins_over_telegram_language():
    actions = {"lang": lambda user: "ru"}
    assert "Добро пожаловать" in handle_update(uz_msg("/start"), URL, actions=actions)["text"]


def test_rules_per_language_from_settings_then_env_then_default():
    texts = {"uz": "UZ qoidalar", "ru": None}
    actions = {"rules": lambda lang: texts.get(lang)}
    assert handle_update(uz_msg("/rules"), URL, rules="ENV", actions=actions)["text"] == "UZ qoidalar"
    assert handle_update(msg("/rules"), URL, rules="ENV", actions=actions)["text"] == "ENV"
    assert "Joydamiz" not in handle_update(msg("/rules"), URL)["text"]
    assert "qoidalari" in handle_update(uz_msg("/rules"), URL)["text"]


def test_uzbek_checkin_button_and_lang_passed_to_actions():
    calls = []
    actions = {"checkin": lambda tg, lang="ru": calls.append(lang) or "ok",
               "photo": lambda tg, f, u, lang="ru": calls.append(lang) or "ok"}
    handle_update(uz_msg("✅ Joydamiz"), URL, actions=actions)
    handle_update({"message": {**photo_msg()["message"], "from": {"id": 5, "language_code": "uz"}}}, URL,
                  actions=actions)
    assert calls == ["uz", "uz"]


def test_complaint_command_points_to_app():
    assert "Подать апелляцию" in handle_update(msg("/complaint"), URL)["text"]
    assert "Apellyatsiya" in handle_update(uz_msg("/complaint"), URL)["text"]


def test_rules_sends_regulation_file_when_uploaded():
    actions = {"rules_file": lambda: {"file_id": "FID", "name": "Reglament.pdf", "date": "27.12.2026"},
               "rules": lambda lang: "Текст"}
    r = handle_update(msg("/rules"), URL, actions=actions)
    assert r["method"] == "sendDocument" and r["document"] == "FID" and r["chat_id"] == 42
    assert "регламент" in r["caption"] and "27.12.2026" in r["caption"]
    assert "reglament" in handle_update(uz_msg("/rules"), URL, actions=actions)["caption"]


def test_rules_falls_back_to_text_without_file():
    r = handle_update(msg("/rules"), URL, actions={"rules_file": lambda: None})
    assert r["method"] == "sendMessage" and r["text"].startswith("📜")


def test_callback_query_goes_to_callback_action():
    cq = {"callback_query": {"id": "q1", "from": {"id": 5}, "data": "rep:a:7"}}
    assert handle_update(cq, URL) == {"method": "answerCallbackQuery", "callback_query_id": "q1"}
    got = []
    r = handle_update(cq, URL, actions={"callback": lambda q: got.append(q["data"]) or {"method": "answerCallbackQuery", "text": "ok"}})
    assert got == ["rep:a:7"] and r["text"] == "ok"


def group_msg(text, chat_type="supergroup"):
    return {"message": {"message_id": 31, "chat": {"id": -1001, "type": chat_type, "title": "Captains"},
                        "from": {"id": 900}, "text": text}}


def test_bind_in_group_is_silent_and_calls_action():
    got = []
    actions = {"bind_group": lambda chat, user, mid: got.append((chat["id"], chat["title"], user["id"], mid))}
    assert handle_update(group_msg("/bind@ExoticCupBot"), URL, actions=actions) is None
    assert got == [(-1001, "Captains", 900, 31)]
    assert handle_update(group_msg("привет всем"), URL, actions=actions) is None and len(got) == 1
    assert handle_update(group_msg("/start"), URL, actions=actions) is None and len(got) == 1
