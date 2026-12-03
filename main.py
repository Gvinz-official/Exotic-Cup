"""Exotic Cup: регистрация команд через Telegram Mini App + админка."""
import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import urllib.request
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import db  # noqa: E402
import keepalive  # noqa: E402
from roster import validate_roster  # noqa: E402
from security import LoginLimiter, check_session, make_session, verify_init_data  # noqa: E402
from sheets import Sheets  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("exotic")

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "")
SESSION_SECRET = os.getenv("SESSION_SECRET") or hashlib.sha256(
    f"exotic:{ADMIN_PASSWORD}:{BOT_TOKEN}".encode()).hexdigest()
COOKIE = "ec_admin"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1") != "0"
SESSION_TTL = 12 * 3600

sheets = Sheets(os.getenv("GOOGLE_CREDS_FILE"), os.getenv("GOOGLE_CREDS_JSON"), os.getenv("SHEET_ID"))
limiter = LoginLimiter(max_fails=5, window=900)
global_limiter = LoginLimiter(max_fails=50, window=900)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(keepalive.run(os.getenv("RENDER_EXTERNAL_URL"),
                                             int(os.getenv("KEEPALIVE_SECONDS", "600"))))
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    path = request.url.path
    if path.startswith("/admin") or path.startswith("/api/admin"):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(db.DbError)
async def db_error(_req: Request, exc: db.DbError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


def notify_admin(text: str) -> None:
    if not ADMIN_CHAT_ID:
        return
    try:
        body = json.dumps({"chat_id": ADMIN_CHAT_ID, "text": text}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", body,
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        log.warning("Не удалось отправить уведомление админу")


def mirror_new_team(tg_id: int) -> None:
    team = db.team_by_tg(tg_id)
    if team:
        sheets.append(team)


def mirror_all() -> bool:
    return sheets.resync(db.list_teams())


# ---------- Публичная часть ----------

class StatusIn(BaseModel):
    init_data: str = ""


class Registration(BaseModel):
    init_data: str
    team_name: str = Field(min_length=2, max_length=40)
    captain: str = Field(min_length=2, max_length=60)
    contact: str = Field(min_length=3, max_length=60)
    players: dict


def public_team(t: dict) -> dict:
    return {"place": t["place"], "team_name": t["team_name"], "captain": t["captain"],
            "players": t["players"], "created": t["created"]}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"ok": True}


@app.post("/api/status")
def api_status(data: StatusIn):
    st = db.status()
    my_team = None
    if data.init_data:
        try:
            user = verify_init_data(data.init_data, BOT_TOKEN)
            team = db.team_by_tg(int(user["id"]))
            my_team = public_team(team) if team else None
        except ValueError:
            pass
    return {"taken": st["taken"], "max_teams": st["max_teams"],
            "open": st["taken"] < st["max_teams"], "my_team": my_team}


@app.post("/api/register")
def api_register(data: Registration, bg: BackgroundTasks):
    try:
        user = verify_init_data(data.init_data, BOT_TOKEN)
    except ValueError as exc:
        raise HTTPException(403, str(exc))
    try:
        players = validate_roster(data.players)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    for field, value in (("Название", data.team_name), ("Капитан", data.captain),
                         ("Контакт", data.contact)):
        if len(value.strip()) < 2:
            raise HTTPException(422, f"{field}: слишком коротко")
    tg_id = int(user["id"])
    res = db.register(data.team_name, data.captain, data.contact, players, tg_id,
                      user.get("username"))
    bg.add_task(mirror_new_team, tg_id)
    bg.add_task(notify_admin, f"🛡 Новая команда #{res['place']}/{res['max_teams']}: "
                              f"{data.team_name.strip()} (капитан {data.captain.strip()}, "
                              f"{data.contact.strip()})")
    return {"ok": True, "place": res["place"], "total": res["total"], "max_teams": res["max_teams"]}


# ---------- Админка ----------

def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def is_admin(request: Request) -> bool:
    return bool(ADMIN_PASSWORD) and check_session(request.cookies.get(COOKIE, ""), SESSION_SECRET)


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "Войдите заново")
    if request.method != "GET" and request.headers.get("x-requested-with") != "exotic":
        raise HTTPException(403, "Запрос отклонён")


class LoginIn(BaseModel):
    password: str = Field(max_length=200)


class LimitIn(BaseModel):
    max_teams: int


@app.get("/admin")
def admin_page(request: Request):
    page = "admin.html" if is_admin(request) else "login.html"
    return FileResponse(f"static/{page}")


@app.post("/api/admin/login")
def admin_login(data: LoginIn, request: Request):
    ip = client_ip(request)
    if not ADMIN_PASSWORD or len(ADMIN_PASSWORD) < 12:
        raise HTTPException(503, "Админка выключена: задайте ADMIN_PASSWORD (от 12 символов)")
    if limiter.blocked(ip) or global_limiter.blocked("*"):
        raise HTTPException(429, "Слишком много попыток. Подождите 15 минут")
    if not hmac.compare_digest(data.password.encode(), ADMIN_PASSWORD.encode()):
        limiter.fail(ip)
        global_limiter.fail("*")
        raise HTTPException(401, "Неверный пароль")
    limiter.reset(ip)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(COOKIE, make_session(SESSION_SECRET, SESSION_TTL), max_age=SESSION_TTL,
                    httponly=True, secure=COOKIE_SECURE, samesite="strict", path="/")
    return resp


@app.post("/api/admin/logout")
def admin_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/admin/teams", dependencies=[Depends(require_admin)])
def admin_teams():
    st = db.status()
    return {"taken": st["taken"], "max_teams": st["max_teams"], "teams": db.list_teams(),
            "sheets": sheets.enabled}


@app.post("/api/admin/limit", dependencies=[Depends(require_admin)])
def admin_limit(data: LimitIn):
    return {"max_teams": db.set_max(data.max_teams)}


@app.delete("/api/admin/teams/{team_id}", dependencies=[Depends(require_admin)])
def admin_delete(team_id: int, bg: BackgroundTasks):
    if db.delete(team_id) is None:
        raise HTTPException(404, "Команда не найдена")
    bg.add_task(mirror_all)
    return {"ok": True}


@app.post("/api/admin/resync", dependencies=[Depends(require_admin)])
def admin_resync():
    if not sheets.enabled:
        raise HTTPException(503, "Google Таблица не настроена")
    if not mirror_all():
        raise HTTPException(502, "Google не ответил, попробуйте позже")
    return {"ok": True}


@app.get("/api/admin/export.csv", dependencies=[Depends(require_admin)])
def admin_export():
    from sheets import HEADERS, team_to_row
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(HEADERS)
    for t in db.list_teams():
        w.writerow([_csv_safe(v) for v in team_to_row(t)])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="exotic-cup-teams.csv"'})


def _csv_safe(v):
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@app.get("/")
def index():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
