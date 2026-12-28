"""Скриншоты страниц Exotic Cup с подменой API (без сервера и сети)."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

P = lambda n, i: {"nick": n, "game_id": str(100000000 + i * 7919), "server": str(2000 + i)}
TEAMS = [
    {"id": 1, "place": 1, "created": "03.12.2026 17:40", "team_name": "Dawn Breakers", "captain": "Ravil",
     "contact": "@ravil", "players": {"main": [P(f"Hero{i}", i) for i in range(5)], "subs": [P("Bench", 9)]},
     "tg_id": 11, "tg_username": "ravil", "checked_in": "18:42", "note": "Опоздали на 10 минут <script>"},
    {"id": 2, "place": 2, "created": "03.12.2026 18:02", "team_name": "<script>alert(1)</script>", "captain": "Xss",
     "contact": "@x", "players": {"main": [P("<img src=x onerror=alert(2)>", 1)] + [P("P", i) for i in range(4)], "subs": []},
     "tg_id": 22, "tg_username": None, "checked_in": None, "note": ""},
]
errors = []


ROSTER_PUTS = []
POSTS = []


def handler(route, request):
    url = request.url
    path = "/" + url.split("/", 3)[3].split("?")[0] if url.startswith("http://ec.test") else None
    if path is None:
        return route.abort()
    if path.startswith("/static/"):
        f = ROOT / path.lstrip("/")
        ctype = {"css": "text/css", "svg": "image/svg+xml", "html": "text/html", "webp": "image/webp", "png": "image/png", "js": "text/javascript"}[f.suffix[1:]]
        return route.fulfill(body=f.read_bytes(), content_type=ctype)
    if path == "/":
        return route.fulfill(body=(ROOT / "static/index.html").read_bytes(), content_type="text/html")
    if path == "/panel-test":
        return route.fulfill(body=(ROOT / "pages/admin.html").read_bytes(), content_type="text/html")
    if path == "/login":
        return route.fulfill(body=(ROOT / "pages/login.html").read_bytes(), content_type="text/html")
    if path == "/login/api/login":
        return route.fulfill(json={"ok": True, "need_code": True})
    if path == "/panel-test/api/dashboard":
        return route.fulfill(json={"taken": 13, "max_teams": 32, "registration_open": False, "bracket_state": "locked",
                                   "by_day": [{"day": f"{d:02d}.12", "n": n} for d, n in zip(range(1, 15), [0, 1, 3, 2, 5, 4, 7, 6, 9, 8, 12, 10, 4, 2])],
                                   "recent": [{"place": 13, "team_name": "<img src=x onerror=alert(9)>", "captain": "Cap", "created": "04.12.2026 19:42"},
                                              {"place": 12, "team_name": "Frost Wolves", "captain": "Ravil", "created": "04.12.2026 19:37"}],
                                   "champion": None, "round": "Полуфинал"})
    if path == "/panel-test/api/bracket" and STATE.get("preview"):
        return route.fulfill(json={"state": "none", "preview": True, "teams": 18, "champion": None, "rounds": [
            {"title": t, "matches": [{"no": i + 1, "a": None, "b": None, "winner": None, "bye": False, "technical": False,
                                      "starts": None, "score": None} for i in range(n)]}
            for t, n in (("1/16 финала", 16), ("1/8 финала", 8), ("1/4 финала", 4), ("Полуфинал", 2), ("Финал", 1), ("Матч за 3-е место", 1))]})
    if path == "/panel-test/api/bracket":
        return route.fulfill(json={"state": "locked", "champion": None, "rounds": [
            {"title": "Полуфинал", "matches": [
                {"id": 1, "no": 1, "a": {"id": 10, "name": "Dawn Breakers"}, "b": {"id": 11, "name": "Frost Wolves"}, "winner": None, "bye": False,
                 "technical": False, "starts": "5 декабря, 21:40", "starts_input": "2026-12-05T21:40",
                 "lobby": {"code": "325554", "referee": None, "at": "5 декабря, 21:30", "at_input": "2026-12-05T21:30"},
                 "delivery": {"time": "ok", "reminder": None, "lobby": "fail", "result": None}},
                {"id": 2, "no": 2, "a": {"id": 12, "name": "Snow Owls"}, "b": {"id": 13, "name": "Ice Kings"}, "winner": "b", "bye": False, "score": [1, 2],
                 "technical": True, "starts": None, "starts_input": "", "lobby": {"code": None, "referee": None, "at": None, "at_input": ""},
                 "delivery": {"time": None, "reminder": None, "lobby": None, "result": "ok"}}]},
            {"title": "Финал", "matches": [{"id": 3, "no": 3, "a": None, "b": {"id": 13, "name": "Ice Kings"}, "winner": None, "bye": False,
                 "technical": False, "starts": None, "starts_input": "", "lobby": {"code": None, "referee": None, "at": None, "at_input": ""},
                 "delivery": {"time": None, "reminder": None, "lobby": None, "result": None}}]},
            {"title": "Матч за 3-е место", "matches": [{"id": 4, "no": 4, "a": None, "b": {"id": 12, "name": "Snow Owls"}, "winner": None, "bye": False,
                 "technical": False, "starts": None, "starts_input": "", "lobby": {"code": None, "referee": None, "at": None, "at_input": ""},
                 "delivery": {"time": None, "reminder": None, "lobby": None, "result": None}}]}],
            "podium": {"first": None, "second": None, "third": None}})
    if path == "/panel-test/api/streamer":
        body = json.loads(request.post_data or "{}")
        POSTS.append((path, body))
        return route.fulfill(json={"streamer": body.get("on")})
    if path == "/panel-test/api/channel" or (path.startswith("/panel-test/api/matches/") and path.endswith("publish")):
        if request.method == "POST":
            POSTS.append((path, json.loads(request.post_data or "null")))
        return route.fulfill(json={"channel": "@ExoticMLBB", "problem": None,
            "stats": {"members": 1250, "day": 14, "week": 96, "posted": 1, "played": 2,
                      "history": [{"day": f"{d:02d}.12", "members": 1150 + d * 5} for d in range(4, 24)]},
            "results": [{"id": 2, "no": 2, "round": "Полуфинал", "a": "Snow Owls", "b": "Ice <b>Kings</b>", "winner": "Ice <b>Kings</b>",
                         "score": [1, 2], "technical": False, "posted": True},
                        {"id": 4, "no": 4, "round": "Полуфинал", "a": "Dawn Breakers", "b": "Frost Wolves", "winner": "Dawn Breakers",
                         "score": [2, 0], "technical": False, "posted": False}],
            "preview": "⚔️ EXOTIC CUP — РЕЗУЛЬТАТ МАТЧА\n🏆 Матч завершён!\n🔥 Команда 1 2 : 1 Команда 2"})
    if path == "/panel-test/api/settings":
        if request.method == "POST":
            POSTS.append((path, json.loads(request.post_data or "null")))
        return route.fulfill(json={"tg_channel": "@exotic_cup", "youtube_url": "https://youtube.com/@exotic",
                                   "youtube_sponsor": "https://www.youtube.com/@HellDrinkersTV", "post_channel": "@ExoticMLBB"})
    if path == "/panel-test/api/me":
        return route.fulfill(json=STATE["me"])
    if path == "/api/report":
        body = json.loads(request.post_data or "null")
        POSTS.append((path, {**body, "shots": [x[:23] for x in body.get("shots", [])]}))
        return route.fulfill(json={"ok": True, "replaced": False})
    if path == "/panel-test/api/reports":
        return route.fulfill(json=STATE.get("reports", []))
    if path.startswith("/panel-test/api/reports/"):
        POSTS.append((path, json.loads(request.post_data or "null")))
        STATE["reports"] = []
        if path.endswith("/accept"):
            return route.fulfill(json={"reports": [], "bracket": {"state": "locked", "champion": None, "rounds": []}})
        return route.fulfill(json=[])
    if path.endswith("/group-mark"):
        body = json.loads(request.post_data)
        POSTS.append((path, body))
        tid = path.split("/")[-2]
        g = STATE["grp"]; g.setdefault("marks", {})
        if body["mark"]: g["marks"][tid] = body["mark"]
        else: g["marks"].pop(tid, None)
        return route.fulfill(json=g)
    if path == "/panel-test/api/captain-group":
        return route.fulfill(json=STATE.get("grp", {"group": {"id": "-1001", "title": "Captains Exotic Cup Winter Edition"},
                                                    "checked_at": None, "results": {}, "counts": {}}))
    if path == "/panel-test/api/captain-group/check":
        POSTS.append((path, None))
        ids = [t["id"] for t in TEAMS]
        STATE["grp"] = {"group": {"id": "-1001", "title": "Captains Exotic Cup Winter Edition"}, "checked_at": "28 декабря, 18:30",
                        "results": {str(i): {"in": n != 1, "status": "member" if n != 1 else "left"} for n, i in enumerate(ids)},
                        "counts": {"in": len(ids) - 1, "out": 1, "unknown": 0}}
        return route.fulfill(json=STATE["grp"])
    if path.startswith("/panel-test/api/channel/schedule"):
        sched = STATE.setdefault("sched", [])
        if request.method == "POST":
            body = json.loads(request.post_data)
            POSTS.append((path, {"text": body["text"], "post_at": body["post_at"], "file": body["file"]}))
            sched.append({"id": len(sched) + 1, "post_at": "28 декабря, 21:00", "body": body["text"], "file_name": None,
                          "author": "boss", "status": "pending"})
        if request.method == "DELETE":
            POSTS.append((path, "DELETE")); sched[0]["status"] = "cancelled"
        return route.fulfill(json=sched)
    if path == "/panel-test/api/rules-file":
        if request.method == "POST":
            body = json.loads(request.post_data)
            POSTS.append((path, {"name": body["name"], "pdf": body["data"].startswith("data:application/pdf;base64,")}))
            STATE["rf"] = {"file_id": "F1", "name": body["name"], "date": "27.12.2026"}
        if request.method == "DELETE":
            POSTS.append((path, "DELETE")); STATE["rf"] = {}
        return route.fulfill(json=STATE.get("rf", {}))
    if path == "/panel-test/api/texts":
        if request.method == "POST":
            POSTS.append((path, json.loads(request.post_data or "null")))
        return route.fulfill(json={"rules_ru": "📜 Регламент: BO1 до 1/16", "rules_uz": "", "prize_1": "", "prize_2": "", "prize_3": "1 500 💎"})
    if path.startswith("/panel-test/api/podium"):
        if request.method == "POST":
            POSTS.append((path, None))
        posted = path.endswith("/publish")
        return route.fulfill(json={"podium": {"first": "Dawn Breakers", "second": "Frost Wolves", "third": "Ice Kings"},
                                   "ready": True, "posted": posted, "prizes": ["", "", ""],
                                   "post": "🏆 EXOTIC CUP — ИТОГИ ТУРНИРА\n🥇 1 место — Dawn Breakers · 5 000 💎", "preview": "пример"})
    if path == "/panel-test/api/bracket/image":
        POSTS.append((path, {"png_ok": json.loads(request.post_data)["png"].startswith("data:image/png;base64,")}))
        return route.fulfill(json={"ok": True})
    if path == "/panel-test/api/archive":
        return route.fulfill(json=[{"id": 3, "finished": "27.12.2026 22:10", "title": "EXOTIC CUP #1", "champion": "Dawn Breakers",
                                    "second": "Frost Wolves", "third": "Ice Kings", "teams_count": 16}])
    if path == "/panel-test/api/archive/3":
        return route.fulfill(json={"id": 3, "finished": "27.12.2026 22:10", "title": "EXOTIC CUP #1",
                                   "podium": {"first": "Dawn Breakers", "second": "Frost Wolves", "third": "Ice Kings"},
                                   "teams": [{"place": 1, "team_name": "Dawn Breakers", "captain": "Cap", "players": {"main": [{"nick": "Hero1", "game_id": "1", "server": "1"}], "subs": []}}],
                                   "bracket": {"rounds": [{"title": "Финал", "matches": [{"no": 1, "a": {"name": "Dawn Breakers"}, "b": {"name": "Frost Wolves"},
                                                                                         "winner": "a", "score": [3, 1], "bye": False}]}]}})
    if path == "/panel-test/api/admins":
        return route.fulfill(json={"admins": [
            {"id": 1, "login": "boss", "is_owner": True, "active": True, "twofa": True, "created": "03.12.2026 22:10"},
            {"id": 2, "login": "<img src=x onerror=alert(3)>", "is_owner": False, "active": False, "twofa": True, "created": "03.12.2026 22:20"}]})
    if path == "/panel-test/api/audit":
        return route.fulfill(json={"entries": [{"at": "03.12.2026 22:30", "actor": "boss", "action": "лимит команд", "details": "32 → 48"}]})
    if path == "/api/status":
        return route.fulfill(json=STATE["status"])
    if path == "/api/check-sub":
        return route.fulfill(json={"ok": False, "checked": True})
    if path == "/api/bracket":
        return route.fulfill(json=BRACKET)
    if path == "/api/register":
        POSTS.append((path, json.loads(request.post_data or "null")))
        return route.fulfill(json={"ok": True, "place": 13, "total": 13, "max_teams": 32})
    if path.startswith("/panel-test/api/teams/") and path.endswith("/roster"):
        body = json.loads(request.post_data or "{}")
        ROSTER_PUTS.append(body)
        return route.fulfill(json={"ok": True, "changes": "Лес: Old → Fresh"})
    if path == "/panel-test/api/teams":
        return route.fulfill(json={"taken": 2, "max_teams": 32, "teams": TEAMS, "sheets": True, "checkin_open": True,
                                   "requests": [{"team_id": 1, "team_name": "Dawn Breakers", "created": "24.12 18:05",
                                                 "note": "Кого заменить: Hero1 (лес)\nНа кого: <i>New</i> · 123456789\nПричина: аккаунт продан"}],
                                   "duplicates": [{"game_id": "100007919", "entries": [{"team_id": 1, "team_name": "Dawn Breakers", "nick": "Hero1"},
                                                                                       {"team_id": 2, "team_name": "<b>X</b>", "nick": "P"}]}],
                                   "waitlist": [{"id": 5, "pos": 1, "team_name": "Snow <u>Owls</u>", "captain": "Cap", "contact": "@owl",
                                                 "created": "24.12.2026 19:00", "players": {"main": [{"nick": "Owl1"}]}, "tg_id": 55}],
                                   "judge": False})
    if path.startswith("/panel-test/api/") and request.method in ("POST", "PUT", "DELETE", "PATCH"):
        POSTS.append((path, json.loads(request.post_data or "null")))
        if path.endswith("/broadcast") or path.endswith("/checkin/start"):
            return route.fulfill(json={"queued": 2})
        if "/rounds/" in path or path.endswith("/win"):
            return route.fulfill(json={"state": "locked", "champion": None, "rounds": [], "scheduled": 1})
        if path.endswith("/promote"):
            return route.fulfill(json={"ok": True, "place": 3})
        return route.fulfill(json={"ok": True, "changes": "Лес: Hero1 → New", "warning": ""})
    if path in ("/api/checkin", "/api/roster-request"):
        POSTS.append((path, json.loads(request.post_data or "null")))
        return route.fulfill(json={"ok": True, "team": "Dawn Breakers", "changes": "Мид: Hero2 → Swap"})
    return route.fulfill(status=404, json={"detail": "nope"})


BRACKET = {"state": "locked", "champion": None, "rounds": [
    {"title": "Полуфинал", "matches": [
        {"a": {"name": "Dawn Breakers"}, "b": {"name": "Frost Wolves"}, "winner": "a", "bye": False},
        {"a": {"name": "<b>xss</b>"}, "b": None, "winner": "a", "bye": True}]},
    {"title": "Финал", "matches": [
        {"a": {"name": "Dawn Breakers"}, "b": {"name": "<b>xss</b>"}, "winner": None, "bye": False}]}]}
REQ = {"telegram": "@exotic_cup", "telegram_url": "https://t.me/exotic_cup", "youtube": "https://youtube.com/@exotic", "youtube_sponsor": "https://www.youtube.com/@HellDrinkersTV"}
STATE = {"status": {"taken": 12, "max_teams": 32, "open": True, "registration_open": True, "bracket_state": "none", "my_team": None, "requirements": REQ},
         "me": {"id": 1, "login": "boss", "is_owner": True, "twofa": False, "tg_chat_id": None}}

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    mobile = dict(viewport={"width": 390, "height": 844}, device_scale_factor=2)

    def page(**kw):
        pg = b.new_page(**kw)
        pg.route("**/*", handler)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("dialog", lambda d: (errors.append("DIALOG " + d.message), d.dismiss()))
        return pg

    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "1-home.png", full_page=True)
    assert pg.is_disabled("#startBtn"), "start must wait for subscriptions"
    pg.click("#tgCheck")
    pg.wait_for_timeout(200)
    assert pg.is_visible("#tgWarn")
    pg.evaluate("document.getElementById('ytOpen').click()")
    pg.click("#ytDone")
    assert pg.is_visible("#stepSp") and pg.is_disabled("#spDone"), "sponsor step waits for the channel to be opened"
    assert pg.is_disabled("#startBtn"), "start must wait for the sponsor subscription"
    assert pg.inner_text("#stepSp .num") == "3"
    pg.screenshot(path=OUT / "1a-steps.png", full_page=True)
    pg.evaluate("document.getElementById('spOpen').click()")
    pg.click("#spDone")
    pg.evaluate("document.getElementById('startBtn').disabled = false")
    pg.click("#startBtn")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "1b-form-top.png")
    pg.fill("#team_name", "Dawn Breakers")
    pg.fill("#captain", "Ravil")
    pg.fill("#contact", "@ravil")
    nicks = pg.query_selector_all('#mainSlots [data-f="nick"]')
    ids = pg.query_selector_all('#mainSlots [data-f="game_id"]')
    srv = pg.query_selector_all('#mainSlots [data-f="server"]')
    for i in range(3):
        if i:
            nicks[i].fill(f"Player{i}")
        ids[i].fill("12345678" + str(i))
        srv[i].fill("2101")
    pg.click("#addSub")
    pg.locator("#draft").scroll_into_view_if_needed()
    pg.screenshot(path=OUT / "2-form-draft.png", full_page=True)
    pg.click("#submit")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "3-validation.png")
    for i in range(3, 5):
        nicks[i].fill(f"Player{i}")
        ids[i].fill("12345678" + str(i))
        srv[i].fill("2101")
    pg.fill('#subSlots [data-f="nick"]', "")
    pg.click("#submit")
    pg.wait_for_timeout(900)
    pg.screenshot(path=OUT / "4-victory.png")
    assert POSTS[-1][0] == "/api/register" and POSTS[-1][1]["lang"] == "ru", POSTS[-1]
    # узбекский: переключатель, тексты формы и язык в заявке
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    pg.click('.lang-switch [data-lang="uz"]')
    pg.wait_for_timeout(150)
    assert pg.get_attribute("html", "lang") == "uz" and pg.get_attribute('.lang-switch [data-lang="uz"]', "aria-pressed") == "true"
    assert "obuna" in pg.inner_text("#stepTg b").lower() and pg.inner_text("#tgOpen") == "Kanalni ochish"
    pg.screenshot(path=OUT / "1c-home-uz.png", full_page=True)
    pg.evaluate("document.getElementById('startBtn').disabled = false")
    pg.click("#startBtn")
    pg.wait_for_timeout(150)
    assert pg.inner_text('label[for="team_name"]') == "Jamoa nomi" and pg.inner_text("#slot-jungle b") == "O‘rmon"
    assert pg.get_attribute('#slot-exp [data-f="game_id"]', "placeholder") == "O‘yin ID"
    pg.click("#submit")
    pg.wait_for_timeout(150)
    assert "maydonini to‘ldiring" in pg.inner_text("#toast"), pg.inner_text("#toast")
    pg.fill("#team_name", "Uz Team"); pg.fill("#captain", "Sardor"); pg.fill("#contact", "@sardor")
    for i, (nk, gi) in enumerate(zip(pg.query_selector_all('#mainSlots [data-f="nick"]'), pg.query_selector_all('#mainSlots [data-f="game_id"]'))):
        nk.fill(f"Uz{i}"); gi.fill("5550000" + str(i))
    pg.screenshot(path=OUT / "2b-form-uz.png", full_page=True)
    pg.click("#submit")
    pg.wait_for_timeout(600)
    assert POSTS[-1][0] == "/api/register" and POSTS[-1][1]["lang"] == "uz", POSTS[-1]
    assert "O‘rin" in pg.inner_text("#vSeat") and pg.inner_text("#vClose") == "Tayyor"

    STATE["status"] = {"taken": 32, "max_teams": 32, "open": False, "waitlist": True, "waiting": 2, "registration_open": True,
                       "bracket_state": "none", "my_team": None, "my_waitlist": None, "requirements": {}}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    assert pg.inner_text("#homeTitle") == "Все места заняты" and not pg.is_disabled("#startBtn")
    assert "резерв" in pg.inner_text("#startBtn"), pg.inner_text("#startBtn")
    pg.screenshot(path=OUT / "5a-waitlist-open.png", full_page=True)
    STATE["status"] = {**STATE["status"], "my_waitlist": {"pos": 2, "team_name": "Late <b>Team</b>"}}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    assert pg.is_visible("#waitCard") and "номер 2" in pg.inner_text("#waitText") and pg.query_selector("#waitText b") is None
    pg.screenshot(path=OUT / "5b-waitlist-mine.png", full_page=True)

    STATE["status"] = {"taken": 32, "max_teams": 32, "open": False, "registration_open": False, "bracket_state": "locked", "my_team": None}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "5-closed.png")

    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    _soon = (_dt.now(_tz.utc) + _td(hours=1, minutes=30)).isoformat()
    _appeal = (_dt.now(_tz.utc) + _td(minutes=12)).isoformat()
    MY = {**TEAMS[0], "match": {"id": 1, "last": None, "no": 1, "round": "Полуфинал", "status": "upcoming", "opponent": "<b>Frost</b> Wolves",
                                "starts": "25 декабря, 19:00", "lobby": "325554", "referee": "Ravil", "starts_iso": _soon,
                                "appeal": {"id": 1, "no": 1, "opponent": "<b>Frost</b> Wolves", "until": _appeal}},
          "checkin": {"open": True, "done": None}, "request": None,
          "swap": {"open": True, "until": None, "until_text": "30 декабря, 18:00", "stage": "Полуфинал", "reason": None}}
    STATE["status"] = {"taken": 5, "max_teams": 32, "open": False, "registration_open": False, "bracket_state": "locked", "my_team": MY}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    assert "<b>Frost</b>" in pg.inner_text("#matchCard") and pg.query_selector("#matchCard b") is None, "match xss"
    assert pg.is_visible("#checkinBtn") and "325554" in pg.inner_text("#matchCard")
    pg.wait_for_timeout(1100)
    card = pg.inner_text("#matchCard")
    assert "До начала: 1 ч 29 мин" in card or "До начала: 1 ч 30 мин" in card, card
    assert "осталось 11:" in card or "осталось 12:" in card, card
    assert "Замены — до 30 декабря, 18:00" in pg.inner_text("#swapInfo") and pg.is_enabled("#swapBtn")
    pg.click("#matchCard .copy-btn"); pg.wait_for_timeout(150)
    assert "скопирован" in pg.inner_text("#toast")
    pg.screenshot(path=OUT / "6-mine.png", full_page=True)
    pg.click('.lang-switch [data-lang="uz"]')
    pg.wait_for_timeout(150)
    card = pg.inner_text("#matchCard")
    assert "Sizning o‘yiningiz" in card and "Yarim final" in card and "25-dekabr, 19:00" in card and "Hakam: Ravil" in card, card
    assert pg.inner_text("#homeTitle") == "Siz turnirdasiz" and pg.inner_text("#checkinBtn") == "✅ Joydamiz"
    pg.screenshot(path=OUT / "6d-mine-uz.png", full_page=True)
    pg.click('.lang-switch [data-lang="ru"]')
    pg.wait_for_timeout(150)
    assert "Ваш матч" in pg.inner_text("#matchCard")
    # результат матча от капитана
    pg.click('#matchCard button:has-text("Отправить результат")')
    pg.wait_for_timeout(150)
    assert pg.is_visible("#viewReport") and "<b>Frost</b> Wolves" in pg.inner_text("#repThem")
    pg.click("#repSubmit"); pg.wait_for_timeout(100)
    assert "ничейным" in pg.inner_text("#toast")
    pg.click('[data-step="my:1"]'); pg.click('[data-step="my:1"]'); pg.click('[data-step="op:1"]')
    pg.click("#repSubmit"); pg.wait_for_timeout(100)
    assert "скриншот" in pg.inner_text("#toast")
    import base64 as _b, struct, zlib
    def _png(w, h):
        raw = b"".join(b"\x00" + b"\x80\x40\x20" * w for _ in range(h))
        ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")
    pg.set_input_files("#repFile", files=[{"name": "win.png", "mimeType": "image/png", "buffer": _png(40, 30)}])
    pg.wait_for_timeout(400)
    assert len(pg.query_selector_all("#repShots .shot")) == 1
    pg.screenshot(path=OUT / "6e-report-result.png", full_page=True)
    pg.click("#repSubmit"); pg.wait_for_timeout(400)
    assert POSTS[-1][0] == "/api/report" and POSTS[-1][1]["kind"] == "result" and POSTS[-1][1]["my"] == 2 and POSTS[-1][1]["op"] == 1, POSTS[-1]
    assert POSTS[-1][1]["shots"] == ["data:image/jpeg;base64,"] and POSTS[-1][1]["match_id"] == 1
    # апелляция
    pg.click('#matchCard button:has-text("апелляцию")')
    pg.wait_for_timeout(150)
    assert pg.is_hidden("#repScore") and "30 минут" in pg.inner_text("#repHint")
    pg.fill("#repNote", "коротко"); pg.click("#repSubmit"); pg.wait_for_timeout(100)
    assert "10 символов" in pg.inner_text("#toast")
    pg.fill("#repNote", "Соперник играл с чужого аккаунта во второй игре")
    pg.screenshot(path=OUT / "6f-report-appeal.png", full_page=True)
    pg.click("#repSubmit"); pg.wait_for_timeout(400)
    assert POSTS[-1][1]["kind"] == "appeal" and "чужого" in POSTS[-1][1]["note"] and "my" not in POSTS[-1][1], POSTS[-1]
    pg.click("#checkinBtn")
    pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/api/checkin"
    pg.click("#swapBtn")
    pg.wait_for_timeout(200)
    assert pg.is_visible("#viewSwap")
    n_posts = len(POSTS)
    pg.fill("#swWho", "Hero2 (мид)")
    pg.click("#swapSubmit")
    pg.wait_for_timeout(200)
    assert len(POSTS) == n_posts and pg.get_attribute("#swTo", "aria-invalid") == "true", "empty fields must block"
    pg.fill("#swTo", "Swap · 123456789 (2101)")
    pg.fill("#swWhy", "Аккаунт продан")
    pg.screenshot(path=OUT / "6a-swap.png", full_page=True)
    pg.click("#swapSubmit")
    pg.wait_for_timeout(400)
    assert POSTS[-1] == ("/api/roster-request", {"init_data": "", "who": "Hero2 (мид)", "to": "Swap · 123456789 (2101)",
                                                 "reason": "Аккаунт продан"}), POSTS[-1]
    assert pg.is_visible("#viewHome")
    MY.update(checkin={"open": True, "done": "18:42"}, request={"created": "24.12 18:45", "note": "Кого заменить: Hero2\nНа кого: Swap\nПричина: продан"},
              match={"no": 3, "round": "Финал", "status": "waiting", "opponent": None, "starts": None, "lobby": None, "referee": None})
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    assert not pg.is_visible("#checkinBtn") and pg.is_visible("#swapPending")
    pg.screenshot(path=OUT / "6c-mine-waiting.png", full_page=True)
    MY.update(match={"no": 4, "round": "Матч за 3-е место", "status": "third", "opponent": "Frost Wolves", "starts": None,
                     "lobby": None, "referee": None}, request=None)
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    assert "3-е место!" in pg.inner_text("#matchCard") and "бронзой" in pg.inner_text("#matchCard"), pg.inner_text("#matchCard")
    pg.click("#bracketBtn")
    pg.wait_for_timeout(300)
    assert "<b>xss</b>" in pg.inner_text("#bracket") and pg.query_selector("#bracket b") is None, "bracket xss"
    pg.screenshot(path=OUT / "6b-bracket.png", full_page=True)

    pg = page(viewport={"width": 1280, "height": 800})
    pg.goto("http://ec.test/panel-test")
    pg.wait_for_timeout(500)
    pg.screenshot(path=OUT / "7a-dashboard.png", full_page=True)
    assert pg.query_selector("#recent img") is None, "dashboard xss"
    STATE["reports"] = [
        {"id": 7, "created": "27.12 18:00", "kind": "result", "team_id": 10, "team_name": "Dawn Breakers", "match_id": 1,
         "score_my": 2, "score_op": 0, "note": "", "files": 1, "no": 1, "round": "Полуфинал", "opponent": "Frost Wolves", "decided": False},
        {"id": 8, "created": "27.12 18:05", "kind": "appeal", "team_id": 11, "team_name": "Frost Wolves", "match_id": 1,
         "score_my": None, "score_op": None, "note": "Соперник <b>играл</b> с чужого аккаунта", "files": 2, "no": 1,
         "round": "Полуфинал", "opponent": "Dawn Breakers", "decided": False}]
    pg.click('[data-tab="bracket"]')
    pg.wait_for_timeout(400)
    assert pg.is_visible("#repBox") and "Dawn Breakers 2 : 0 Frost Wolves" in pg.inner_text("#repList")
    assert "<b>играл</b>" in pg.inner_text("#repList") and pg.query_selector("#repList .rep-note b") is None, "report xss"
    pg.screenshot(path=OUT / "7b-admin-bracket.png", full_page=True)
    reports_saved = list(STATE["reports"])
    pg.click('#repList .mini-btn:text-is("Засчитать")'); pg.wait_for_timeout(200); pg.click("#okBtn"); pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/reports/7/accept", POSTS[-1]
    STATE["reports"] = reports_saved[1:]
    pg.click('[data-tab="home"]'); pg.wait_for_timeout(200); pg.click('[data-tab="bracket"]'); pg.wait_for_timeout(400)
    pg.click('#repList .mini-btn:text-is("Отклонить")'); pg.wait_for_timeout(150)
    pg.fill("#mdReply", "Нет доказательств"); pg.click("#mdOk"); pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/reports/8/close", {"status": "rejected", "reply": "Нет доказательств"}), POSTS[-1]
    assert "2" in pg.inner_text(".mscore >> nth=1"), "score shown"
    assert "Матч за 3-е место" in pg.inner_text("#bracket"), "third place column"
    assert pg.is_visible("#bImgTools")
    with pg.expect_download() as dl:
        pg.click("#bImgDownload")
    path_png = OUT / "21-bracket-image.png"
    dl.value.save_as(path_png)
    assert path_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and path_png.stat().st_size < 1_000_000
    pg.click("#bImgPost"); pg.wait_for_timeout(200); pg.click("#okBtn"); pg.wait_for_timeout(800)
    assert POSTS[-1] == ("/panel-test/api/bracket/image", {"png_ok": True}), POSTS[-1]
    pg.click('.win-btn:text-is("Победа") >> nth=1')
    pg.wait_for_timeout(300)
    assert pg.is_checked("#mdPub") and "@ExoticMLBB" in pg.inner_text("#mdFields")
    pg.fill("#mdWs", "2"); pg.fill("#mdLs", "1")
    pg.screenshot(path=OUT / "7f-win-dialog.png")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/matches/1/win", {"team_id": 11, "score_a": 1, "score_b": 2, "publish": True}), POSTS[-1]
    pg.click('[data-tab="bracket"]')
    pg.wait_for_timeout(300)
    pg.click('.round-time')
    pg.wait_for_timeout(200)
    pg.fill("#mdRStart", "2026-12-26T19:00")
    pg.screenshot(path=OUT / "7e-round-time.png")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/rounds/1/schedule", {"starts_at": "2026-12-26T19:00", "interval": 40}), POSTS[-1]
    pg.click('[data-tab="bracket"]')
    pg.wait_for_timeout(300)
    pg.click("button:text-is(\"Лобби\")")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "7c-lobby-dialog.png")
    pg.click("#mdCancel")
    pg.click('button:text-is("Написать командам")')
    pg.fill("#mdMsg", "Ждём в лобби")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/matches/1/message", {"text": "Ждём в лобби", "file": None}), POSTS[-1]
    pg.click('[data-tab="channel"]')
    pg.wait_for_timeout(400)
    assert pg.inner_text("#chMembers") == "1250" and pg.inner_text("#chDay") == "+14" and pg.inner_text("#chPosted") == "1 из 2"
    assert "Ice <b>Kings</b>" in pg.inner_text("#chResults") and pg.query_selector("#chResults b b") is None, "results xss"
    assert len(pg.query_selector_all("#chChart .bar")) == 20 and "Бот может публиковать" in pg.inner_text("#chStatus")
    assert "ИТОГИ ТУРНИРА" in pg.inner_text("#podPost") and "Dawn Breakers" in pg.inner_text("#podStatus")
    pg.screenshot(path=OUT / "17-channel.png", full_page=True)
    pg.click("#podPublish"); pg.wait_for_timeout(200); pg.click("#okBtn"); pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/podium/publish", None) and pg.is_visible("#podDelete") and not pg.is_visible("#podPublish")
    pg.click('#chResults .mini-btn:text-is("Опубликовать")')
    pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/matches/4/publish", POSTS[-1]
    pg.fill("#annText", "Плей-офф в 20:00")
    pg.click("#annForm .btn")
    pg.wait_for_timeout(200)
    pg.click("#okBtn")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/channel/announce", {"text": "Плей-офф в 20:00", "file": None}), POSTS[-1]
    pg.check("#annLater")
    assert pg.is_visible("#annAt") and pg.inner_text("#annSubmit") == "Запланировать пост" and pg.input_value("#annAt")
    pg.fill("#annAt", "2026-12-28T21:00"); pg.fill("#annText", "Финал через час")
    pg.click("#annSubmit"); pg.wait_for_timeout(200); pg.click("#okBtn"); pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/channel/schedule", {"text": "Финал через час", "post_at": "2026-12-28T21:00", "file": None}), POSTS[-1]
    assert "Финал через час" in pg.inner_text("#schedList") and "ждёт" in pg.inner_text("#schedList")
    pg.screenshot(path=OUT / "17b-channel-scheduled.png", full_page=True)
    pg.click('#schedList .mini-btn'); pg.wait_for_timeout(150); pg.click("#okBtn"); pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/channel/schedule/1", "DELETE") and "отменён" in pg.inner_text("#schedList")
    pg.uncheck("#annLater")
    pg.set_input_files("#annFile", files=[{"name": "schedule.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 test"}])
    assert "schedule.pdf" in pg.inner_text("#annFileName") and pg.is_visible("#annFileClear")
    pg.click("#annForm .btn"); pg.wait_for_timeout(200)
    assert "schedule.pdf" in pg.inner_text("#dlgText") if pg.query_selector("#dlgText") else True
    pg.click("#okBtn"); pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/channel/announce" and POSTS[-1][1]["text"] == "" and POSTS[-1][1]["file"]["name"] == "schedule.pdf"
    assert POSTS[-1][1]["file"]["data"].startswith("data:application/pdf;base64,"), POSTS[-1][1]["file"]["data"][:40]
    pg.click('[data-tab="settings"]')
    pg.wait_for_timeout(300)
    assert pg.query_selector("#sPost") is None, "post channel field moved to Канал tab"
    pg.click("#streamToggle")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/streamer", {"on": True}) and pg.is_visible("#streamBadge")
    pg.click("#streamToggle")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/streamer", {"on": False}) and not pg.is_visible("#streamBadge")
    assert pg.is_visible("#resetBtn"), "owner sees finish tournament"
    assert pg.input_value("#tRu").startswith("📜 Регламент") and pg.input_value("#tP3") == "1 500 💎"
    assert pg.inner_text("#tRuCount").endswith("/ 3500")
    assert "не загружен" in pg.inner_text("#rfStatus") and pg.is_hidden("#rfRemove")
    pg.set_input_files("#rfFile", files=[{"name": "Exotic Cup reglament.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 x"}])
    pg.wait_for_timeout(400)
    assert POSTS[-1] == ("/panel-test/api/rules-file", {"name": "Exotic Cup reglament.pdf", "pdf": True}), POSTS[-1]
    assert "Exotic Cup reglament.pdf" in pg.inner_text("#rfStatus") and pg.is_visible("#rfRemove")
    pg.screenshot(path=OUT / "7d-settings.png", full_page=True)
    pg.fill("#tUz", "Qoidalar"); pg.fill("#tP1", "6 000 💎")
    pg.click("#textsForm .btn"); pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/texts" and POSTS[-1][1]["rules_uz"] == "Qoidalar" and POSTS[-1][1]["prize_1"] == "6 000 💎", POSTS[-1]
    pg.click("#resetBtn")
    pg.fill("#mdTitle2", "Exotic Cup #1")
    pg.fill("#mdConfirm", "ЗАВЕРШИТЬ")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/tournament/reset", {"confirm": "ЗАВЕРШИТЬ", "title": "Exotic Cup #1"}), POSTS[-1]
    pg.click('[data-tab="archive"]')
    pg.wait_for_timeout(300)
    assert "EXOTIC CUP #1" in pg.inner_text("#arList") and "🥇 Dawn Breakers" in pg.inner_text("#arList")
    pg.click('#arList .mini-btn')
    pg.wait_for_timeout(300)
    assert "🥉 Ice Kings" in pg.inner_text("#arPodium") and "Hero1" in pg.inner_text("#arTeams") and "3" in pg.inner_text("#arBracket")
    pg.screenshot(path=OUT / "20-archive.png", full_page=True)
    pg.click('[data-tab="teams"]')
    pg.wait_for_timeout(400)
    pg.screenshot(path=OUT / "7-admin.png", full_page=True)
    assert "Captains Exotic Cup Winter Edition" in pg.inner_text("#grpStatus") and "Ещё не проверяли" in pg.inner_text("#grpCounts")
    pg.click("#grpCheck"); pg.wait_for_timeout(400)
    assert POSTS[-1] == ("/panel-test/api/captain-group/check", None)
    assert len(pg.query_selector_all("#rows .grp-badge.in")) == len(TEAMS) - 1 and len(pg.query_selector_all("#rows .grp-badge.out")) == 1
    assert "в группе %d, нет 1" % (len(TEAMS) - 1) in pg.inner_text("#grpCounts")
    pg.click('#tFilters [data-f="nogroup"]'); pg.wait_for_timeout(150)
    assert len(pg.query_selector_all("#rows .grp-badge")) == 1 and TEAMS[1]["team_name"] in pg.inner_text("#rows")
    pg.screenshot(path=OUT / "7h-captain-group.png", full_page=True)
    pg.click('#tFilters [data-f="all"]'); pg.wait_for_timeout(150)
    # «подал не капитан»: связь — чужой @ник
    cases = pg.evaluate("""() => [
      contactMismatch({contact: "@Suy0n", tg_username: "Texis_s"}),
      contactMismatch({contact: "@suy0n", tg_username: "Suy0n"}),
      contactMismatch({contact: "https://t.me/Suy0n", tg_username: null}),
      contactMismatch({contact: "+998 90 123 45 67", tg_username: "Texis_s"}),
      contactMismatch({contact: "@x", tg_username: null})]""")
    assert cases == ["Suy0n", None, "Suy0n", None, None], cases
    # ручная отметка: капитан «нет в группе» → отметили «в группе»
    out_row = [r for r in pg.query_selector_all("#rows > tr") if "✗ нет в группе" in r.inner_text()][0]
    out_row.query_selector('.grp-marks .mini-btn:text-is("✓ в группе")').click(); pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/teams/%d/group-mark" % TEAMS[1]["id"], {"mark": "in"}), POSTS[-1]
    assert not pg.query_selector_all("#rows .grp-badge.out") and "✓ в группе · вручную" in pg.inner_text("#rows")
    pg.screenshot(path=OUT / "7i-group-manual.png", full_page=True)
    pg.click('#rows .grp-marks .mini-btn:text-is("сбросить")'); pg.wait_for_timeout(300)
    assert POSTS[-1][1] == {"mark": None} and len(pg.query_selector_all("#rows .grp-badge.out")) == 1
    assert "подал не капитан" not in pg.inner_text("#rows")
    pg.click('#tFilters [data-f="notcap"]'); pg.wait_for_timeout(150)
    assert "Ничего не найдено" in pg.inner_text("#rows")
    pg.click('#tFilters [data-f="all"]'); pg.wait_for_timeout(150)
    rows_all = len(pg.query_selector_all("#rows tr.team-row")) or len(pg.query_selector_all("#rows > tr"))
    pg.click('#tFilters [data-f="nocheck"]'); pg.wait_for_timeout(150)
    assert "Dawn Breakers" not in pg.inner_text("#rows") and "<script>alert(1)</script>" in pg.inner_text("#rows"), "filter: not checked in"
    pg.click('#tFilters [data-f="note"]'); pg.wait_for_timeout(150)
    assert "Dawn Breakers" in pg.inner_text("#rows") and "<script>alert(1)</script>" not in pg.inner_text("#rows"), "filter: notes"
    pg.screenshot(path=OUT / "7g-team-filters.png", full_page=True)
    pg.click('#tFilters [data-f="all"]'); pg.wait_for_timeout(150)
    assert "<script>alert(1)</script>" in pg.inner_text("#rows"), "xss text not shown literally"
    assert pg.query_selector("#rows script") is None and pg.query_selector("#rows img") is None, "markup injected"
    assert "<i>New</i>" in pg.inner_text("#reqList") and pg.query_selector("#reqList i") is None, "request xss"
    assert "Отметились 1 из 2" in pg.inner_text("#ciState"), pg.inner_text("#ciState")
    assert "ID 100007919" in pg.inner_text("#dupList") and pg.query_selector("#dupList b") is None, "dup xss"
    assert "Snow <u>Owls</u>" in pg.inner_text("#waitList") and pg.query_selector("#waitList u") is None, "waitlist xss"
    assert "<script>" in pg.inner_text("#rows .tnote"), "note shown literally"
    pg.click('#waitList .mini-btn:text-is("В турнир")')
    pg.wait_for_timeout(150)
    pg.click("#okBtn")
    pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/waitlist/5/promote", POSTS[-1]
    pg.click('#rows .mini-btn:text-is("Изменить заметку")')
    pg.wait_for_timeout(150)
    pg.fill("#mdNote", "Предупреждение за опоздание")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/teams/1/note", {"note": "Предупреждение за опоздание"}), POSTS[-1]
    pg.fill("#bcText", "Матчи переносятся на 20:00")
    pg.click("#bcForm .btn")
    pg.wait_for_timeout(200)
    pg.click("#okBtn")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/broadcast", {"text": "Матчи переносятся на 20:00", "file": None}), POSTS[-1]
    pg.click('#reqList .mini-btn:text-is("Готово")')
    pg.wait_for_timeout(200)
    pg.click("#okBtn")
    pg.wait_for_timeout(300)
    assert POSTS[-1][0] == "/panel-test/api/roster-requests/1/done", POSTS[-1]
    pg.click(".mini-btn.danger")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "8-admin-confirm.png")
    pg.keyboard.press("Escape")
    pg.click('.mini-btn:text-is("Изменить состав")')
    pg.wait_for_timeout(200)
    assert pg.input_value("#rs-m0-nick"), "current roster prefilled"
    pg.fill("#rs-m1-nick", "Fresh")
    pg.fill("#rs-m1-id", "123456789")
    pg.screenshot(path=OUT / "8b-roster-edit.png")
    pg.click("#mdOk")
    pg.wait_for_timeout(300)
    sent = ROSTER_PUTS[-1]["players"]
    assert sent["main"][1]["nick"] == "Fresh" and len(sent["main"]) == 5, sent
    assert all(p["nick"] for p in sent["subs"]), "empty sub rows are dropped"
    pg.click('[data-tab="profile"]')
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "11-profile.png", full_page=True)
    pg.click('[data-tab="admins"]')
    pg.wait_for_timeout(300)
    assert "<img src=x" in pg.inner_text("#adminRows") and pg.query_selector("#adminRows img") is None, "admin xss"
    pg.select_option('#adminRows select', "senior")
    pg.wait_for_timeout(300)
    assert POSTS[-1] == ("/panel-test/api/admins/2", {"role": "senior"}), POSTS[-1]
    pg.click("#adminRows .mini-btn")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "12-admins.png", full_page=True)
    pg.click('[data-tab="audit"]')
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "13-audit.png")

    STATE["me"] = {"id": 3, "login": "ref", "is_owner": False, "is_judge": True, "twofa": False, "tg_chat_id": None, "streamer": True}
    pg = page(viewport={"width": 1280, "height": 800})
    pg.goto("http://ec.test/panel-test")
    pg.wait_for_timeout(400)
    assert pg.is_visible("#streamBadge"), "streamer badge for all roles"
    pg.click('[data-tab="teams"]')
    pg.wait_for_timeout(400)
    blur = pg.eval_on_selector("#rows .sens", "e => getComputedStyle(e).filter")
    assert "blur" in blur, blur
    assert "blur" not in pg.eval_on_selector("#rows .name", "e => getComputedStyle(e).filter"), "team names stay visible"
    pg.screenshot(path=OUT / "18-streamer-teams.png", full_page=True)
    STATE["preview"] = True
    pg.click('[data-tab="bracket"]')
    pg.wait_for_timeout(400)
    assert "Матч за 3-е место" in pg.inner_text("#bracket") and "примерная сетка на 18" in pg.inner_text("#bHint")
    pg.screenshot(path=OUT / "19-preview-bracket.png", full_page=True)
    STATE["preview"] = False

    STATE["me"] = {"id": 4, "login": "vice", "is_owner": False, "is_senior": True, "twofa": False, "tg_chat_id": None}
    pg = page(viewport={"width": 1280, "height": 800})
    pg.goto("http://ec.test/panel-test")
    pg.wait_for_timeout(400)
    assert pg.is_visible('[data-tab="audit"]') and pg.is_visible('[data-tab="admins"]'), "senior sees journal and admins"
    assert pg.inner_text("#whoRole") == "старший администратор"
    pg.click('[data-tab="admins"]')
    pg.wait_for_timeout(300)
    assert not pg.is_visible("#addAdmin") and pg.query_selector("#adminRows select") is None
    assert pg.query_selector("#adminRows .mini-btn") is None, "senior must not manage admins"
    pg.screenshot(path=OUT / "16-senior-admins.png", full_page=True)
    pg.click('[data-tab="settings"]')
    pg.wait_for_timeout(200)
    assert pg.is_visible("#resetBtn"), "senior can finish tournament"

    STATE["me"] = {"id": 3, "login": "ref", "is_owner": False, "is_judge": True, "twofa": False, "tg_chat_id": None}
    pg = page(viewport={"width": 1280, "height": 800})
    pg.goto("http://ec.test/panel-test")
    pg.wait_for_timeout(400)
    assert not pg.is_visible('[data-tab="settings"]') and not pg.is_visible("#regToggle"), "judge sees manager controls"
    pg.click('[data-tab="teams"]')
    pg.wait_for_timeout(400)
    assert not pg.is_visible("#bcForm") and not pg.is_visible("#ciStart") and not pg.is_visible('#rows .mini-btn:text-is("Удалить")')
    assert pg.is_visible('#rows .mini-btn:text-is("Изменить заметку")'), "judge can write notes"
    assert not pg.is_visible('#waitList .mini-btn:text-is("В турнир")')
    pg.screenshot(path=OUT / "15-judge-teams.png", full_page=True)
    pg.click('[data-tab="bracket"]')
    pg.wait_for_timeout(300)
    assert pg.is_visible('button:text-is("Написать командам")') and not pg.is_visible("#bBuild")

    STATE["me"] = {"id": 2, "login": "helper", "is_owner": False, "twofa": True, "tg_chat_id": 555}
    pg = page(**mobile)
    pg.goto("http://ec.test/panel-test")
    pg.wait_for_timeout(400)
    assert not pg.is_visible('[data-tab="admins"]'), "regular admin sees admins tab"
    pg.click('[data-tab="settings"]')
    pg.wait_for_timeout(200)
    assert not pg.is_visible("#resetBtn"), "regular admin sees finish tournament"
    pg.click('[data-tab="profile"]')
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "9-admin-mobile.png", full_page=True)

    pg = page(**mobile)
    pg.goto("http://ec.test/login")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "10-login.png")
    pg.fill("#login", "boss")
    pg.fill("#pw", "whatever-password")
    pg.click("#loginForm .btn")
    pg.wait_for_timeout(300)
    assert pg.is_visible("#codeForm"), "code step not shown"
    pg.screenshot(path=OUT / "14-login-code.png")
    b.close()

print("page errors:", errors or "none")
