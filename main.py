"""Exotic Cup: регистрация команд через Telegram Mini App + админка."""
import asyncio
import hashlib
import hmac
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import admin  # noqa: E402
from bracket import preview_bracket, shape_bracket  # noqa: E402
from settings_rules import requirements_from  # noqa: E402
import bot  # noqa: E402
import db  # noqa: E402
import keepalive  # noqa: E402
import notify  # noqa: E402
import overlay  # noqa: E402
from notifier import Notifier  # noqa: E402
from roster import clashes, clean_text, validate_roster  # noqa: E402
import captain  # noqa: E402
from i18n import t as tr  # noqa: E402
from uploads import decode_shots, report_caption  # noqa: E402
from tz import fmt_time  # noqa: E402
from scheduler import Scheduler  # noqa: E402
import backup  # noqa: E402
import time as _time  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from admin_service import AdminService  # noqa: E402
from auth import valid_admin_path  # noqa: E402
from security import BodyLimit, TTLCache, verify_init_data  # noqa: E402
from sheets import Sheets  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("exotic")

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_CHAT_IDS = notify.parse_chat_ids(os.getenv("ADMIN_CHAT_ID"))
WEBAPP_URL = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
WEBHOOK_SECRET = bot.webhook_secret(BOT_TOKEN)
SECRET = os.getenv("SESSION_SECRET") or hashlib.sha256(f"exotic:{BOT_TOKEN}".encode()).hexdigest()
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1") != "0"
ADMIN_PATH = (os.getenv("ADMIN_PATH") or "").rstrip("/")
if ADMIN_PATH and not valid_admin_path(ADMIN_PATH):
    log.error("ADMIN_PATH задан неверно (латиница, цифры, - и _, например /k7f3q9x2): админка выключена")
    ADMIN_PATH = ""
if ADMIN_PATH and len(os.getenv("SESSION_SECRET") or "") < 32:
    log.error("SESSION_SECRET не задан или короче 32 символов: админка выключена")
    ADMIN_PATH = ""

sheets = Sheets(os.getenv("GOOGLE_CREDS_FILE"), os.getenv("GOOGLE_CREDS_JSON"), os.getenv("SHEET_ID"))
admins = AdminService(db, SECRET, lambda chat, code, purpose:
                      notify.send_code(BOT_TOKEN, chat, code, purpose))


notifier = Notifier(db, lambda chat, text: notify.send_text(BOT_TOKEN, chat, text),
                    admin_send=lambda text, markup=None: notify.send(BOT_TOKEN, ADMIN_CHAT_IDS, text, markup)
                    if ADMIN_CHAT_IDS else None)


scheduler = Scheduler(db, lambda: db.get_settings()["post_channel"],
                      lambda ch, text: notify.post_message(BOT_TOKEN, ch, text),
                      lambda ch, file, caption: notify.send_file(BOT_TOKEN, ch, file, caption))


async def bootstrap_owner() -> None:
    """Создаёт главного админа из OWNER_LOGIN/OWNER_PASSWORD; если база спит или недоступна — повторяет."""
    flag = lambda name: os.getenv(name, "") == "1"  # noqa: E731
    while True:
        try:
            await asyncio.to_thread(admins.ensure_owner, os.getenv("OWNER_LOGIN"),
                                    os.getenv("OWNER_PASSWORD"), flag("OWNER_RESET_2FA"),
                                    flag("OWNER_RESET_PASSWORD"))
            return
        except Exception:
            log.exception("Не удалось создать главного админа, повтор через минуту")
            await asyncio.sleep(60)


async def channel_stats_loop() -> None:
    """Раз в сутки (23:50 по Ташкенту) записываем число подписчиков канала результатов — для графика роста."""
    while True:
        at = backup.next_run(datetime.now(timezone.utc), hour=23).replace(minute=50)
        await asyncio.sleep(max(1.0, (at - datetime.now(timezone.utc)).total_seconds()))
        try:
            channel = await asyncio.to_thread(lambda: db.get_settings()["post_channel"])
            if channel:
                members = await asyncio.to_thread(notify.member_count, BOT_TOKEN, channel)
                if members is not None:
                    await asyncio.to_thread(db.channel_stats_put, channel, members)
        except Exception:
            log.exception("Не удалось записать статистику канала")
        await asyncio.sleep(120)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    tasks = [asyncio.create_task(keepalive.run(os.getenv("RENDER_EXTERNAL_URL"),
                                               int(os.getenv("KEEPALIVE_SECONDS", "600"))))]
    tasks.append(asyncio.create_task(notifier.run()))
    tasks.append(asyncio.create_task(channel_stats_loop()))
    tasks.append(asyncio.create_task(scheduler.run()))
    tasks.append(asyncio.create_task(backup.run(
        db, lambda chat, name, data, caption: notify.send_document(BOT_TOKEN, chat, name, data, caption),
        ADMIN_CHAT_IDS, int(os.getenv("BACKUP_HOUR", "4")))))
    if ADMIN_PATH:
        tasks.append(asyncio.create_task(bootstrap_owner()))
    else:
        log.warning("ADMIN_PATH не задан: админка выключена")
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(BodyLimit, limit=64 * 1024, big={"/api/bracket/image": 1_500_000, "/api/report": 4_500_000,
                                                     "/api/channel/announce": 12_000_000, "/api/broadcast": 12_000_000,
                                                     "/message": 12_000_000,
                                                     "/api/rules-file": 12_000_000,
                                                     "/api/channel/schedule": 12_000_000})
status_cache = TTLCache(10)
bracket_cache = TTLCache(15)
settings_cache = TTLCache(30)
texts_cache = TTLCache(30)
rules_file_cache = TTLCache(60)


def clear_public_caches() -> None:
    """После действий админа: свежие данные игрокам и пересчёт расписания уведомлений."""
    status_cache.clear()
    bracket_cache.clear()
    settings_cache.clear()
    texts_cache.clear()
    rules_file_cache.clear()
    overlay_cache.clear()
    overlay_matches_cache.clear()
    notifier.poke()


def requirements() -> dict:
    return requirements_from(settings_cache.get(db.get_settings))


def public_bracket() -> dict:
    info = db.info()
    if info["bracket_state"] != "locked":
        # до закрепления пары не показываем — только примерную пустую сетку под нынешнее число команд
        return {**preview_bracket(info["taken"]), "state": info["bracket_state"]}
    return shape_bracket(db.bracket_rows(), "locked", public=True)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if ADMIN_PATH and request.url.path.startswith(ADMIN_PATH):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' "
            "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return resp


@app.exception_handler(db.DbError)
async def db_error(_req: Request, exc: db.DbError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


def notify_admin(text: str) -> None:
    notify.send(BOT_TOKEN, ADMIN_CHAT_IDS, text)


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
    lang: Literal["ru", "uz"] = "ru"


class LangIn(BaseModel):
    init_data: str
    lang: Literal["ru", "uz"]


def public_team(t: dict) -> dict:
    return {"place": t["place"], "team_name": t["team_name"], "captain": t["captain"],
            "players": t["players"], "created": t["created"]}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"ok": True}


def captain_view(team: dict, bracket_state: str) -> dict:
    """Своя команда для Mini App: состав, текущий матч, чек-ин и запрос замены."""
    view = public_team(team)
    view["lang"] = team.get("lang") or "ru"
    now = datetime.now(timezone.utc)
    rows = db.bracket_rows() if bracket_state == "locked" else []
    view["match"] = captain.my_match(rows, team["id"], now) if bracket_state == "locked" else None
    iso = lambda d: d.isoformat() if d else None
    win = captain.swap_window(rows, team["id"], now, bracket_state == "locked")
    view["swap"] = {**win, "until": iso(win["until"]), "until_text": fmt_time(win["until"]) if win["until"] else None}
    target = captain.appeal_target(rows, team["id"], now) if rows else None
    if view["match"] is not None:
        view["match"]["appeal"] = {**target, "until": iso(target["until"])} if target else None
    view["checkin"] = {"open": settings_cache.get(db.get_settings)["checkin_open"] == "1",
                       "done": team.get("checked_in")}
    req = db.roster_request_mine(team["tg_id"])
    view["request"] = {"created": req["created"], "note": req["note"]} if req else None
    return view


def tournament_state() -> dict:
    return {**db.info(), "waiting": db.waitlist_count()}


@app.post("/api/status")
def api_status(data: StatusIn):
    st = status_cache.get(tournament_state)
    my_team = my_wait = None
    if data.init_data:
        try:
            user = verify_init_data(data.init_data, BOT_TOKEN)
            team = db.team_by_tg(int(user["id"]))
            my_team = captain_view(team, st["bracket_state"]) if team else None
            my_wait = None if team else db.waitlist_mine(int(user["id"]))
        except ValueError:
            pass
    accepting = st["registration_open"] and st["bracket_state"] == "none"
    is_open = accepting and st["taken"] < st["max_teams"] and not st["waiting"]
    return {"taken": st["taken"], "max_teams": st["max_teams"], "open": is_open,
            "waitlist": accepting and not is_open, "waiting": st["waiting"],
            "registration_open": st["registration_open"], "bracket_state": st["bracket_state"],
            "my_team": my_team, "my_waitlist": my_wait, "requirements": requirements()}


class RosterRequestIn(BaseModel):
    init_data: str
    who: str = Field(max_length=400)
    to: str = Field(max_length=400)
    reason: str = Field(max_length=600)


def _captain_tg(init_data: str) -> int:
    try:
        return int(verify_init_data(init_data, BOT_TOKEN)["id"])
    except ValueError as exc:
        raise HTTPException(403, str(exc))


@app.post("/api/lang")
def api_lang(data: LangIn):
    """Капитан переключил язык в Mini App: бот будет писать ему на этом языке."""
    db.team_set_lang(_captain_tg(data.init_data), data.lang)
    return {"ok": True}


@app.post("/api/checkin")
def api_checkin(data: StatusIn):
    tg_id = _captain_tg(data.init_data)
    name = db.team_checkin(tg_id)
    return {"ok": True, "team": name}


@app.post("/api/roster-request")
def api_roster_request(data: RosterRequestIn, bg: BackgroundTasks):
    """Капитан описывает замену словами; состав меняет организатор в панели."""
    tg_id = _captain_tg(data.init_data)
    team = db.team_by_tg(tg_id)
    if team:
        state = db.info()["bracket_state"]
        win = captain.swap_window(db.bracket_rows() if state == "locked" else [], team["id"],
                                  datetime.now(timezone.utc), state == "locked")
        if not win["open"]:
            raise HTTPException(409, {"later": f"Замены сейчас закрыты. Окно откроется перед стадией «{win['stage']}».",
                                      "late": f"Окно замен перед стадией «{win['stage']}» закрылось за 24 часа до её начала.",
                                      "finished": "Команда завершила турнир — замены больше не нужны."}[win["reason"]])
    try:
        note = captain.request_note(data.who, data.to, data.reason)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    name = db.roster_request_put(tg_id, note)
    bg.add_task(notify_admin, f"✏️ Запрос замены от «{name}»:\n{note}\n\nРешение — в панели, раздел «Команды».")
    return {"ok": True}


# ---------- Заявки капитанов: результат матча и апелляция ----------
class ReportIn(BaseModel):
    init_data: str
    kind: Literal["result", "appeal"]
    match_id: int = Field(ge=1, le=2**62)
    my: int | None = Field(default=None, ge=0, le=4)
    op: int | None = Field(default=None, ge=0, le=4)
    note: str = Field(default="", max_length=1000)
    shots: list[str] = Field(default_factory=list, max_length=3)


report_limiter = captain.PhotoLimiter(limit=6, window=600)


def report_buttons(kind: str, report_id: int) -> dict:
    first = ("✅ Засчитать", "a") if kind == "result" else ("✔️ Рассмотрено", "d")
    return {"inline_keyboard": [[{"text": first[0], "callback_data": f"rep:{first[1]}:{report_id}"},
                                 {"text": "❌ Отклонить", "callback_data": f"rep:r:{report_id}"}]]}


def send_report(caption: str, shots: list[bytes], markup: dict | None = None) -> None:
    """Заявка в чаты админов: сначала скрины, затем текст заявки с кнопками решения."""
    for chat in ADMIN_CHAT_IDS:
        for i, data in enumerate(shots):
            notify.send_file(BOT_TOKEN, chat, {"data": data, "name": f"proof-{i + 1}.jpg", "photo": True}, "")
        notify.send(BOT_TOKEN, [chat], caption, markup)


@app.post("/api/report")
def api_report(data: ReportIn, bg: BackgroundTasks):
    """Капитан отправляет результат своего матча или апелляцию; решение принимает админ в панели."""
    try:
        user = verify_init_data(data.init_data, BOT_TOKEN)
    except ValueError as exc:
        raise HTTPException(403, str(exc))
    tg_id = int(user["id"])
    try:
        shots = decode_shots(data.shots)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not report_limiter.allow(tg_id, _time.monotonic()):
        raise HTTPException(429, "Слишком много заявок подряд. Подождите несколько минут.")
    team = db.team_by_tg(tg_id)
    if not team:
        raise HTTPException(403, "Отправлять может только капитан зарегистрированной команды")
    note = " ".join(data.note.split()) if data.kind == "result" else data.note.strip()
    if data.kind == "appeal":
        target = captain.appeal_target(db.bracket_rows(), team["id"], datetime.now(timezone.utc))
        if not target or target["id"] != data.match_id:
            raise HTTPException(409, "Срок апелляции прошёл: её подают в течение 30 минут после результата "
                                     "и до начала вашего следующего матча")
    res = db.report_put(tg_id, data.kind, data.match_id, data.my, data.op, note, len(shots))
    info = captain.match_info(db.bracket_rows(), data.match_id, team["id"])
    caption = report_caption(data.kind, team["team_name"], user.get("username"), info, data.my, data.op, note)
    bg.add_task(send_report, caption, shots, report_buttons(data.kind, res["id"]))
    return {"ok": True, "replaced": res["replaced"]}


# ---------- Бот: чек-ин и скрины результатов ----------
photo_limiter = captain.PhotoLimiter()


def bot_checkin(tg_id: int, lang: str = "ru") -> str:
    try:
        name = db.team_checkin(tg_id)
    except db.DbError as exc:
        return tr(lang, "checkin_no_team" if exc.status == 404 else "checkin_closed")
    return tr(lang, "checkin_ok", team=name)


def bot_photo(tg_id: int, file_id: str, username: str | None, lang: str = "ru") -> str:
    team = db.team_by_tg(tg_id)
    if not team:
        return tr(lang, "photo_no_team")
    if not ADMIN_CHAT_IDS:
        return tr(lang, "photo_no_admin")
    if not photo_limiter.allow(tg_id, _time.monotonic()):
        return tr(lang, "photo_too_many")
    match = captain.my_match(db.bracket_rows(), team["id"], datetime.now(timezone.utc)) \
        if db.info()["bracket_state"] == "locked" else None
    caption = captain.screenshot_caption(team["team_name"], username, match)
    sent = sum(notify.send_photo(BOT_TOKEN, chat, file_id, caption) for chat in ADMIN_CHAT_IDS)
    return tr(lang, "photo_ok" if sent else "photo_failed")


CALLBACK_RE = re.compile(r"rep:([adr]):(\d{1,18})|tp:(\d{1,18}):(\d{1,18})")


def bot_callback(cq: dict) -> dict:
    """Кнопка в чате админов. Решает только админ, чей Telegram подтверждён 2FA в панели."""
    def answer(text: str, alert: bool = False) -> dict:
        return {"method": "answerCallbackQuery", "callback_query_id": cq.get("id"), "text": text[:190], "show_alert": alert}

    m = CALLBACK_RE.fullmatch(cq.get("data") or "")
    if not m:
        return answer("Кнопка устарела")
    actor = db.admin_by_tg(int((cq.get("from") or {}).get("id", 0)))
    if not actor:
        return answer("Решать из Telegram может только админ, который включил 2FA через этот Telegram (Профиль в панели).", True)
    actions = getattr(globals().get("ADMIN_ROUTER"), "tg_actions", None)
    if not actions:
        return answer("Панель отключена на сервере", True)
    try:
        note = (actions["report"](int(m.group(2)), m.group(1), actor) if m.group(1)
                else actions["tp"](int(m.group(3)), int(m.group(4)), actor))
    except HTTPException as exc:
        return answer(str(exc.detail), True)
    except db.DbError as exc:
        return answer(str(exc), True)
    db.audit_add(actor["login"], "решение из Telegram", note)
    msg = cq.get("message") or {}
    if msg.get("message_id"):
        notify.edit_text(BOT_TOKEN, msg["chat"]["id"], msg["message_id"],
                         f"{msg.get('text') or ''}\n\n{note} — {actor['login']}")
    return answer(note)


def bot_bind_group(chat: dict, user: dict, message_id: int | None) -> None:
    """/bind в группе от админа (с 2FA через этот Telegram): запоминаем группу капитанов.
    В саму группу бот ничего не пишет; подтверждение уходит в чат админов."""
    actor = db.admin_by_tg(int(user.get("id") or 0))
    if not actor or actor.get("is_judge"):
        log.info("/bind в группе %s от не-админа — пропускаю", chat.get("id"))
        return
    title = (chat.get("title") or "").replace("|", "/")[:120]
    db.set_setting("captain_group", f"{chat['id']}|{title}")
    db.audit_add(actor["login"], "группа капитанов", f"{title} (через /bind)")
    if message_id:
        notify.delete_quietly(BOT_TOKEN, chat["id"], message_id)
    if ADMIN_CHAT_IDS:
        notify.send(BOT_TOKEN, ADMIN_CHAT_IDS, f"👥 Группа капитанов привязана: {title} ({chat['id']}) — {actor['login']}.\n"
                    "Проверить, кто вступил: панель → Команды → «Проверить, кто в группе».")


def bot_lang(user: dict) -> str | None:
    """Язык, выбранный капитаном в приложении; для остальных — None (решит язык Telegram)."""
    team = db.team_by_tg(int(user["id"])) if user.get("id") else None
    return team.get("lang") if team else None


def bot_rules_file() -> dict | None:
    return rules_file_cache.get(db.get_rules_file)


def store_rules_file(file: dict, caption: str) -> str | None:
    """Загружает файл в первый доступный чат админов и возвращает его file_id (остальным — пересылкой)."""
    file_id = None
    for chat in ADMIN_CHAT_IDS:
        res = notify.send_file(BOT_TOKEN, chat, {"file_id": file_id, "photo": file.get("photo")} if file_id else file, caption)
        if res and not file_id:
            file_id = res.get("file_id")
    return file_id


def bot_rules(lang: str) -> str | None:
    texts = texts_cache.get(db.get_texts)
    return texts.get(f"rules_{lang}") or None


def _safe(fn, fallback):
    """fallback: строка, None или f(*args) — что ответить, если база недоступна."""
    def run(*args):
        try:
            return fn(*args)
        except Exception:
            log.exception("Ошибка в обработчике бота")
            return fallback(*args) if callable(fallback) else fallback
    return run


BOT_ACTIONS = {"checkin": _safe(bot_checkin, lambda tg, lang="ru": tr(lang, "retry_later")),
               "photo": _safe(bot_photo, lambda *a: tr(a[3] if len(a) > 3 else "ru", "retry_later")),
               "lang": _safe(bot_lang, None),
               "rules": _safe(bot_rules, None),
               "rules_file": _safe(bot_rules_file, None),
               "bind_group": _safe(bot_bind_group, None),
               "callback": _safe(bot_callback, lambda cq: {"method": "answerCallbackQuery",
                                                            "callback_query_id": cq.get("id"),
                                                            "text": "Не получилось, попробуйте ещё раз"})}


@app.post("/api/check-sub")
def api_check_sub(data: StatusIn):
    try:
        user = verify_init_data(data.init_data, BOT_TOKEN)
    except ValueError as exc:
        raise HTTPException(403, str(exc))
    channel = requirements()["telegram"]
    if not channel:
        return {"ok": True, "checked": False}
    member = notify.channel_member(BOT_TOKEN, channel, int(user["id"]))
    return {"ok": member is not False, "checked": member is not None}


OVERLAY_KEY = os.getenv("OVERLAY_KEY", "")
overlay_cache = TTLCache(30)
_OVERLAY_CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS",
                 "Access-Control-Allow-Headers": "Authorization, X-Overlay-Key", "Cache-Control": "no-store"}


@app.options("/api/overlay/teams")
def overlay_preflight():
    return Response(status_code=204, headers=_OVERLAY_CORS)


@app.get("/api/overlay/teams")
def overlay_teams(request: Request):
    """Для оверлея трансляции: только чтение, отдельный ключ OVERLAY_KEY, ответ кэшируется на 30 с."""
    if not overlay.key_ok(OVERLAY_KEY, request.headers):
        return JSONResponse({"detail": "Нужен ключ оверлея"}, status_code=401, headers=_OVERLAY_CORS)
    data = overlay_cache.get(lambda: overlay.overlay_payload(db.list_teams()))
    return JSONResponse(data, headers=_OVERLAY_CORS)


overlay_matches_cache = TTLCache(30)


@app.options("/api/overlay/matches")
def overlay_matches_preflight():
    return Response(status_code=204, headers=_OVERLAY_CORS)


@app.get("/api/overlay/matches")
def overlay_matches(request: Request):
    """Готовые пары из закреплённой сетки для оверлея (тот же ключ OVERLAY_KEY)."""
    if not overlay.key_ok(OVERLAY_KEY, request.headers):
        return JSONResponse({"detail": "Нужен ключ оверлея"}, status_code=401, headers=_OVERLAY_CORS)
    data = overlay_matches_cache.get(lambda: overlay.matches_payload(
        db.bracket_rows(), db.list_teams(), db.info()["bracket_state"]))
    return JSONResponse(data, headers=_OVERLAY_CORS)


@app.get("/api/bracket")
def api_bracket():
    return bracket_cache.get(public_bracket)


def save_lang(tg_id: int, lang: str) -> None:
    """Язык капитана — не повод сорвать регистрацию: при ошибке бот просто пишет по-русски."""
    try:
        db.team_set_lang(tg_id, lang)
    except Exception:
        log.exception("Не удалось сохранить язык капитана")


@app.post("/api/register")
def api_register(data: Registration, bg: BackgroundTasks):
    try:
        user = verify_init_data(data.init_data, BOT_TOKEN)
    except ValueError as exc:
        raise HTTPException(403, str(exc))
    try:
        players = validate_roster(data.players)
        team_name = clean_text(data.team_name, 2, 40, "Название команды")
        captain = clean_text(data.captain, 2, 60, "Капитан")
        contact = clean_text(data.contact, 3, 60, "Связь с капитаном")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    tg_id = int(user["id"])
    channel = requirements()["telegram"]
    if channel and notify.channel_member(BOT_TOKEN, channel, tg_id) is False:
        raise HTTPException(403, f"Подпишитесь на канал {channel} и нажмите «Проверить»")
    try:
        res = db.register(team_name, captain, contact, players, tg_id, user.get("username"))
    except db.DbError as exc:
        if exc.code != "EC001":
            raise
        pos = db.waitlist_join(team_name, captain, contact, players, tg_id, user.get("username"))
        save_lang(tg_id, data.lang)
        clear_public_caches()
        bg.add_task(notify.send_text, BOT_TOKEN, tg_id, tr(data.lang, "waitlist_joined", team=team_name, pos=pos))
        bg.add_task(notify_admin, f"🕒 Лист ожидания #{pos}: {team_name} (капитан {captain}, {contact})")
        return {"ok": True, "waitlist": pos}
    save_lang(tg_id, data.lang)
    clear_public_caches()
    teams_all = db.list_teams()
    mine = next((t["id"] for t in teams_all if t["tg_id"] == tg_id), None)
    dupes = clashes(players, teams_all, skip_team=mine)
    if dupes:
        bg.add_task(notify_admin, f"⚠️ В заявке «{team_name}» игроки уже есть в других командах:\n" + "\n".join(dupes))
    bg.add_task(mirror_new_team, tg_id)
    bg.add_task(notify.send_text, BOT_TOKEN, tg_id,
                tr(data.lang, "registered", team=team_name, place=res["place"], total=res["max_teams"]))
    bg.add_task(notify_admin, f"🛡 Новая команда #{res['place']}/{res['max_teams']}: "
                              f"{team_name} (капитан {captain}, {contact})")
    return {"ok": True, "place": res["place"], "total": res["total"], "max_teams": res["max_teams"]}


# ---------- Админка (по секретному адресу) ----------

if ADMIN_PATH:
    ADMIN_ROUTER = admin.create_router(ADMIN_PATH, admins, sheets, mirror_all, COOKIE_SECURE,
                                           clear_public_caches,
                                           lambda ch: notify.bot_channel_problem(BOT_TOKEN, ch),
                                           lambda tg_id, text, markup=None: notify.send_text(BOT_TOKEN, tg_id, text, markup),
                                           lambda ch, text: notify.post_message(BOT_TOKEN, ch, text),
                                           lambda chat, mid: notify.delete_message(BOT_TOKEN, chat, mid),
                                           lambda ch: notify.bot_post_problem(BOT_TOKEN, ch),
                                           lambda ch: notify.member_count(BOT_TOKEN, ch),
                                           lambda ch, png, caption: notify.upload_photo(BOT_TOKEN, ch, png, caption),
                                           lambda chat, file, caption: notify.send_file(BOT_TOKEN, chat, file, caption),
                                           store_rules_file, scheduler.poke,
                                           lambda chat, user: notify.member_status(BOT_TOKEN, chat, user),
                                           lambda chat: notify.chat_info(BOT_TOKEN, chat))
    app.include_router(ADMIN_ROUTER)


@app.post("/tg/webhook")
async def tg_webhook(request: Request):
    """Сообщения боту. Telegram подписывает запрос секретом, заданным в setup_bot.py."""
    got = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not hmac.compare_digest(got.encode(), WEBHOOK_SECRET.encode()):
        raise HTTPException(403, "Нет доступа")
    try:
        update = await request.json()
    except ValueError:
        return {}
    if not isinstance(update, dict) or not WEBAPP_URL:
        return {}
    return await asyncio.to_thread(bot.handle_update, update, WEBAPP_URL,
                                   os.getenv("TOURNAMENT_RULES"), BOT_ACTIONS) or {}


@app.get("/")
def index():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
