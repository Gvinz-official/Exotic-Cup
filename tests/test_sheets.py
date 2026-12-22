from roster import validate_roster
from sheets import HEADERS, team_to_row


def p(nick="Player", gid="123456789", server="1234"):
    return {"nick": nick, "game_id": gid, "server": server}


def test_team_to_row_columns():
    roster = validate_roster({"main": [p(f"N{i}x", f"12345678{i}") for i in range(5)], "subs": [p("Sub", "123456789")]})
    team = {"place": 3, "created": "03.12.2026 17:40", "team_name": "Alpha", "captain": "Cap",
            "contact": "@cap", "players": roster, "tg_id": 777, "tg_username": None}
    row = team_to_row(team)
    assert len(row) == len(HEADERS)
    assert row[:5] == [3, "03.12.2026 17:40", "Alpha", "Cap", "@cap"]
    assert row[5] == "N0x · 123456780 (1234)"
    assert row[10] == "Sub · 123456789 (1234)"
    assert row[11] == ""
    assert row[12] == "777"
    assert row[13] == ""


from sheets import Sheets, style_requests


def _ranges(obj):
    if isinstance(obj, dict):
        if "sheetId" in obj and ("startRowIndex" in obj or "endRowIndex" in obj):
            yield obj
        for v in obj.values():
            yield from _ranges(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _ranges(v)


def test_style_ranges_stay_inside_sheet_grid():
    reqs = style_requests(sid=0, band_ids=[7], rows=1000)
    assert {"deleteBanding": {"bandedRangeId": 7}} in reqs
    for r in _ranges(reqs):
        assert r.get("endRowIndex", 0) <= 1000, r


class FakeWs:
    def __init__(self, rows, fail_style=False):
        self.rows = [list(r) for r in rows]
        self.cleared = False
        self.id = 0
        self.row_count = 1000
        self.fail_style = fail_style
        self.spreadsheet = self

    def acell(self, label):
        class C:
            pass
        c = C()
        c.value = self.rows[0][0] if self.rows and self.rows[0] else None
        return c

    def clear(self):
        self.cleared = True
        self.rows = []

    def insert_row(self, values, index=1, value_input_option=None):
        self.rows.insert(index - 1, list(values))

    def update(self, values=None, range_name=None, value_input_option=None):
        self.rows[:len(values)] = [list(v) for v in values]

    def append_row(self, values, value_input_option=None, table_range=None):
        self.rows.append(list(values))

    def fetch_sheet_metadata(self):
        return {"sheets": []}

    def batch_update(self, body):
        if self.fail_style:
            raise RuntimeError("grid limits")


def _team():
    roster = validate_roster({"main": [p(f"N{i}x", f"12345678{i}") for i in range(5)], "subs": []})
    return {"place": 1, "created": "03.12.2026 17:40", "team_name": "Alpha", "captain": "Cap",
            "contact": "@cap", "players": roster, "tg_id": 1, "tg_username": "cap"}


def _sheets(ws):
    s = Sheets(None, None, None)
    s._ws = ws
    return s


def test_append_keeps_foreign_sheet_data():
    ws = FakeWs([["Дата", "Команда"], ["01.01", "Old team"]])
    _sheets(ws).append(_team())
    assert not ws.cleared
    assert ws.rows[0] == HEADERS
    assert ["01.01", "Old team"] in ws.rows
    assert ws.rows[-1][2] == "Alpha"


def test_append_to_empty_sheet_writes_header_then_team():
    ws = FakeWs([])
    _sheets(ws).append(_team())
    assert ws.rows[0] == HEADERS and ws.rows[1][2] == "Alpha" and len(ws.rows) == 2


def test_styling_failure_does_not_lose_the_team():
    ws = FakeWs([], fail_style=True)
    _sheets(ws).append(_team())
    assert ws.rows[-1][2] == "Alpha"


def test_sheets_connects_lazily_and_retries_after_failure():
    calls = []
    ws = FakeWs([])

    def connect():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("google down")
        return ws

    s = Sheets(None, None, "sheet", connect=connect, retry_after=0)
    assert s.enabled and calls == []
    s.append(_team())
    assert ws.rows == []
    s.append(_team())
    assert ws.rows[-1][2] == "Alpha" and len(calls) == 2


def test_sheets_disabled_without_config():
    assert not Sheets(None, None, None).enabled


from sheets import explain_google_error


class _Resp:
    def __init__(self, code):
        self.status_code = code


class APIError(Exception):
    def __init__(self, code):
        self.response = _Resp(code)


class SpreadsheetNotFound(Exception):
    pass


class RefreshError(Exception):
    pass


def test_explain_google_error_categories():
    assert "доступ" in explain_google_error(APIError(403))
    assert "SHEET_ID" in explain_google_error(APIError(404))
    assert "SHEET_ID" in explain_google_error(SpreadsheetNotFound())
    assert "GOOGLE_CREDS_JSON" in explain_google_error(ValueError("Expecting value"))
    assert "ключ" in explain_google_error(RefreshError("invalid_grant")).lower()
    assert "лимит" in explain_google_error(APIError(429))
    assert explain_google_error(RuntimeError("boom"))


def test_sheets_remembers_last_error_reason():
    def connect():
        raise SpreadsheetNotFound()
    s = Sheets(None, None, "x", connect=connect, retry_after=0)
    assert s.resync([]) is False
    assert "SHEET_ID" in s.last_error


def test_styling_never_renames_the_sheet():
    # переименование листа делало закешированный ws.title устаревшим → «Unable to parse range: 'Лист1'»
    import json
    reqs = style_requests(sid=0, band_ids=[], rows=1000)
    assert '"title"' not in json.dumps(reqs)
