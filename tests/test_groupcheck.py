import json

import notify
from groupcheck import check_members, parse_group


def test_parse_group_setting():
    assert parse_group("-1001|Captains | Winter") == {"id": "-1001", "title": "Captains | Winter"}
    assert parse_group("") is None and parse_group("garbage") is None


def test_check_members_marks_each_team():
    status = {11: "member", 22: "left", 33: "administrator", 44: None, 55: "kicked", 66: "restricted+", 77: "restricted"}
    teams = [{"id": i, "tg_id": tg} for i, tg in enumerate(status, 1)]
    got = check_members(teams, lambda tg: status[tg], sleep=lambda s: None)
    assert got[1]["in"] is True and got[3]["in"] is True and got[6]["in"] is True
    assert got[2]["in"] is False and got[5]["in"] is False and got[7]["in"] is False
    assert got[4] == {"in": None, "status": "error"}


def test_member_status_maps_telegram_answers(monkeypatch):
    answers = {}

    class Resp:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.body).encode()

    def fake(req, timeout=0):
        uid = json.loads(req.data)["user_id"]
        return Resp(answers[uid])

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake)
    answers.update({1: {"ok": True, "result": {"status": "member"}},
                    2: {"ok": True, "result": {"status": "restricted", "is_member": True}},
                    3: {"ok": True, "result": {"status": "restricted", "is_member": False}},
                    4: {"ok": False, "description": "Bad Request: PARTICIPANT_ID_INVALID"},
                    5: {"ok": False, "description": "Bad Request: user not found"},
                    6: {"ok": False, "description": "Forbidden: bot is not a member of the supergroup chat"}})
    assert [notify.member_status("1:x", -100, u) for u in range(1, 7)] == \
        ["member", "restricted+", "restricted", "left", "left", None]
