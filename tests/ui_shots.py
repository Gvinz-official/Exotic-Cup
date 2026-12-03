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
     "tg_id": 11, "tg_username": "ravil"},
    {"id": 2, "place": 2, "created": "03.12.2026 18:02", "team_name": "<script>alert(1)</script>", "captain": "Xss",
     "contact": "@x", "players": {"main": [P("<img src=x onerror=alert(2)>", 1)] + [P("P", i) for i in range(4)], "subs": []},
     "tg_id": 22, "tg_username": None},
]
errors = []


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
    if path == "/admin":
        return route.fulfill(body=(ROOT / "pages/admin.html").read_bytes(), content_type="text/html")
    if path == "/login":
        return route.fulfill(body=(ROOT / "pages/login.html").read_bytes(), content_type="text/html")
    if path == "/api/status":
        return route.fulfill(json=STATE["status"])
    if path == "/api/register":
        return route.fulfill(json={"ok": True, "place": 13, "total": 13, "max_teams": 32})
    if path == "/api/admin/teams":
        return route.fulfill(json={"taken": 2, "max_teams": 32, "teams": TEAMS, "sheets": True})
    return route.fulfill(status=404, json={"detail": "nope"})


STATE = {"status": {"taken": 12, "max_teams": 32, "open": True, "my_team": None}}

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
    pg.screenshot(path=OUT / "1-form-top.png")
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

    STATE["status"] = {"taken": 32, "max_teams": 32, "open": False, "my_team": None}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "5-closed.png")

    STATE["status"] = {"taken": 5, "max_teams": 32, "open": True, "my_team": {**TEAMS[0]}}
    pg = page(**mobile)
    pg.goto("http://ec.test/")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "6-mine.png")

    pg = page(viewport={"width": 1280, "height": 800})
    pg.goto("http://ec.test/admin")
    pg.wait_for_timeout(400)
    pg.screenshot(path=OUT / "7-admin.png", full_page=True)
    assert "<script>alert(1)</script>" in pg.inner_text("#rows"), "xss text not shown literally"
    assert pg.query_selector("#rows script") is None and pg.query_selector("#rows img") is None, "markup injected"
    pg.click(".del")
    pg.wait_for_timeout(200)
    pg.screenshot(path=OUT / "8-admin-confirm.png")

    pg = page(**mobile)
    pg.goto("http://ec.test/admin")
    pg.wait_for_timeout(400)
    pg.screenshot(path=OUT / "9-admin-mobile.png", full_page=True)

    pg = page(**mobile)
    pg.goto("http://ec.test/login")
    pg.wait_for_timeout(300)
    pg.screenshot(path=OUT / "10-login.png")
    b.close()

print("page errors:", errors or "none")
