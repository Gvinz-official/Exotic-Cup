"""HTTP-маршруты админки. Монтируются под секретным ADMIN_PATH, cookie живут только на этом пути."""
import csv
import io
import re
from datetime import datetime, timedelta, timezone
from typing import Literal, NoReturn

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

import db
from bracket import preview_bracket, round_title, shape_bracket
from roster import clashes, duplicate_ids, roster_changes, validate_roster
import captain
from i18n import t as tr
from backup import archive_csv
from announce import DEFAULT_PRIZES, channel_summary, parse_post_ref, podium_post, post_ref, result_post
from archive import archive_view, build_archive, champion_nicks
from bracket_image import decode_png
from uploads import decode_file
from groupcheck import check_members, parse_group
from tz import TASHKENT, fmt_time, parse_local
from settings_rules import normalize_channel, normalize_youtube
from tz import parse_local
from admin_service import CODE_TTL, SESSION_TTL, AdminService, AuthError
from security import client_ip
from sheets import HEADERS, team_to_row

SESSION_COOKIE = "ec_s"
TICKET_COOKIE = "ec_2fa"


class LoginIn(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=200)


class CodeIn(BaseModel):
    code: str = Field(max_length=64)


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class ChatIn(BaseModel):
    chat_id: int
    password: str = Field(max_length=200)


class ConfirmPasswordIn(BaseModel):
    password: str = Field(max_length=200)


class NewAdminIn(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=200)


class AdminPatchIn(BaseModel):
    login: str | None = Field(default=None, max_length=64)
    password: str | None = Field(default=None, max_length=200)
    active: bool | None = None
    reset_2fa: bool | None = None
    role: Literal["admin", "judge", "senior"] | None = None


class LimitIn(BaseModel):
    max_teams: int = Field(ge=1, le=1000)


class StreamerIn(BaseModel):
    on: bool


class ChannelIn(BaseModel):
    channel: str = Field(default="", max_length=200)


class FileIn(BaseModel):
    name: str = Field(default="file", max_length=200)
    data: str = Field(min_length=10, max_length=11_500_000)


class AnnounceIn(BaseModel):
    text: str = Field(default="", max_length=3500)
    file: FileIn | None = None


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=500)


class MatchMessageIn(BaseModel):
    text: str = Field(default="", max_length=1000)
    file: FileIn | None = None


class BroadcastIn(BaseModel):
    text: str = Field(default="", max_length=2000)
    file: FileIn | None = None


class SchedPostIn(BaseModel):
    text: str = Field(default="", max_length=3500)
    file: FileIn | None = None
    post_at: str = Field(max_length=32)


class GroupMarkIn(BaseModel):
    mark: Literal["in", "out"] | None = None


class GroupIn(BaseModel):
    chat: str = Field(default="", max_length=64)


class ReportCloseIn(BaseModel):
    status: Literal["done", "rejected"]
    reply: str = Field(default="", max_length=500)


class RoundScheduleIn(BaseModel):
    starts_at: str = Field(max_length=32)
    interval: int = Field(ge=0, le=600)


class ResetIn(BaseModel):
    confirm: str = Field(max_length=40)
    title: str = Field(default="", max_length=80)


class ImageIn(BaseModel):
    png: str = Field(min_length=10, max_length=1_400_000)


class TextsIn(BaseModel):
    rules_ru: str = Field(default="", max_length=3500)
    rules_uz: str = Field(default="", max_length=3500)
    prize_1: str = Field(default="", max_length=40)
    prize_2: str = Field(default="", max_length=40)
    prize_3: str = Field(default="", max_length=40)


class RosterIn(BaseModel):
    players: dict


class RegistrationIn(BaseModel):
    open: bool


class LockIn(BaseModel):
    token: str = Field(max_length=32)


class WinIn(BaseModel):
    team_id: int = Field(ge=1, le=2**62)
    technical: bool = False
    score_a: int | None = Field(default=None, ge=0, le=9)
    score_b: int | None = Field(default=None, ge=0, le=9)
    publish: bool = False


class SettingsIn(BaseModel):
    tg_channel: str = Field(default="", max_length=200)
    youtube_url: str = Field(default="", max_length=200)
    youtube_sponsor: str = Field(default="", max_length=200)


class ScheduleIn(BaseModel):
    starts_at: str | None = Field(default=None, max_length=32)


class LobbyIn(BaseModel):
    code: str | None = Field(default=None, max_length=64)
    referee: str | None = Field(default=None, max_length=60)
    send_at: str | None = Field(default=None, max_length=32)


class ResendIn(BaseModel):
    kind: str = Field(pattern="^(time|lobby|result)$")


def _csv_safe(v) -> str:
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def create_router(base: str, svc: AdminService, sheets, mirror_all, cookie_secure: bool,
                  on_change=lambda: None, channel_problem=lambda channel: None,
                  tell_captain=lambda tg_id, text: None,
                  channel_post=lambda channel, text: None, channel_delete=lambda chat, message_id: None,
                  post_problem=lambda channel: None, member_count=lambda channel: None,
                  channel_photo=lambda channel, data, caption: None,
                  send_file=lambda chat, file, caption: None,
                  store_file=lambda file, caption: None, sched_poke=lambda: None,
                  member_status=lambda chat, user: None, chat_info=lambda chat: None) -> APIRouter:
    r = APIRouter()

    def set_cookie(resp: Response, name: str, value: str, ttl: int) -> None:
        resp.set_cookie(name, value, max_age=ttl, httponly=True, secure=cookie_secure,
                        samesite="strict", path=base)

    def fail(exc: AuthError) -> NoReturn:
        raise HTTPException(exc.status, exc.message)

    def guard_csrf(request: Request) -> None:
        if request.method != "GET" and request.headers.get("x-requested-with") != "exotic":
            raise HTTPException(403, "Запрос отклонён")

    def me(request: Request) -> dict:
        guard_csrf(request)
        try:
            return svc.current(request.cookies.get(SESSION_COOKIE))
        except AuthError as exc:
            fail(exc)

    def manager(admin: dict = Depends(me)) -> dict:
        """Всё, кроме судейских действий: судья не удаляет, не меняет составы и не рассылает."""
        if admin.get("is_judge"):
            raise HTTPException(403, "Судье это недоступно")
        return admin

    def owner(admin: dict = Depends(me)) -> dict:
        if not admin["is_owner"]:
            raise HTTPException(403, "Это может только главный администратор")
        return admin

    def senior(admin: dict = Depends(me)) -> dict:
        """Главный или старший админ: журнал, список админов, завершение турнира."""
        if not (admin["is_owner"] or admin.get("is_senior")):
            raise HTTPException(403, "Это может только главный или старший администратор")
        return admin

    # ---------- страница ----------

    @r.get(base)
    def page(request: Request):
        try:
            svc.current(request.cookies.get(SESSION_COOKIE))
            return FileResponse("pages/admin.html")
        except AuthError:
            return FileResponse("pages/login.html")
        except db.DbError:
            return FileResponse("pages/login.html")

    # ---------- вход ----------

    @r.post(base + "/api/login")
    def login(data: LoginIn, request: Request):
        guard_csrf(request)
        ip = client_ip(request.headers, request.client.host if request.client else "?")
        try:
            kind, token = svc.login(data.login, data.password, ip)
        except AuthError as exc:
            fail(exc)
        resp = JSONResponse({"ok": True, "need_code": kind == "code"})
        if kind == "code":
            set_cookie(resp, TICKET_COOKIE, token, CODE_TTL)
        else:
            set_cookie(resp, SESSION_COOKIE, token, SESSION_TTL)
        return resp

    @r.post(base + "/api/verify")
    def verify(data: CodeIn, request: Request):
        guard_csrf(request)
        try:
            token = svc.verify(request.cookies.get(TICKET_COOKIE), data.code)
        except AuthError as exc:
            if exc.status == 429:
                resp = JSONResponse({"detail": exc.message}, status_code=429)
                resp.delete_cookie(TICKET_COOKIE, path=base)
                return resp
            fail(exc)
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(TICKET_COOKIE, path=base)
        set_cookie(resp, SESSION_COOKIE, token, SESSION_TTL)
        return resp

    @r.post(base + "/api/logout")
    def logout(request: Request):
        guard_csrf(request)
        try:
            svc.logout(svc.current(request.cookies.get(SESSION_COOKIE)))
        except AuthError:
            pass
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path=base)
        return resp

    # ---------- профиль ----------

    @r.get(base + "/api/me")
    def profile(admin: dict = Depends(me)):
        return {**{k: admin[k] for k in ("id", "login", "is_owner", "twofa", "tg_chat_id")},
                "is_judge": bool(admin.get("is_judge")), "is_senior": bool(admin.get("is_senior")),
                "streamer": db.get_settings().get("streamer_mode") == "1"}

    @r.post(base + "/api/me/password")
    def change_password(data: PasswordIn, admin: dict = Depends(me)):
        try:
            token = svc.change_password(admin, data.current, data.new)
        except AuthError as exc:
            fail(exc)
        resp = JSONResponse({"ok": True})
        set_cookie(resp, SESSION_COOKIE, token, SESSION_TTL)
        return resp

    @r.post(base + "/api/me/2fa/start")
    def twofa_start(data: ChatIn, admin: dict = Depends(me)):
        try:
            svc.twofa_start(admin, data.chat_id, data.password)
        except AuthError as exc:
            fail(exc)
        return {"ok": True}

    @r.post(base + "/api/me/2fa/confirm")
    def twofa_confirm(data: CodeIn, admin: dict = Depends(me)):
        try:
            token = svc.twofa_confirm(admin, data.code)
        except AuthError as exc:
            fail(exc)
        resp = JSONResponse({"ok": True})
        set_cookie(resp, SESSION_COOKIE, token, SESSION_TTL)
        return resp

    @r.post(base + "/api/me/2fa/disable")
    def twofa_disable(data: ConfirmPasswordIn, admin: dict = Depends(me)):
        try:
            token = svc.twofa_disable(admin, data.password)
        except AuthError as exc:
            fail(exc)
        resp = JSONResponse({"ok": True})
        set_cookie(resp, SESSION_COOKIE, token, SESSION_TTL)
        return resp

    # ---------- администраторы (только главный) ----------

    @r.get(base + "/api/admins")
    def list_admins(actor: dict = Depends(senior)):
        try:
            return {"admins": svc.list_admins(actor)}
        except AuthError as exc:
            fail(exc)

    @r.post(base + "/api/admins")
    def create_admin(data: NewAdminIn, actor: dict = Depends(owner)):
        try:
            return {"id": svc.create_admin(actor, data.login, data.password)}
        except AuthError as exc:
            fail(exc)

    @r.patch(base + "/api/admins/{admin_id}")
    def update_admin(data: AdminPatchIn, admin_id: int = Path(ge=1, le=2**62),
                     actor: dict = Depends(owner)):
        try:
            if data.login is not None or data.password is not None or data.active is not None or data.reset_2fa:
                svc.update_admin(actor, admin_id, data.login, data.password, data.active, data.reset_2fa)
        except AuthError as exc:
            fail(exc)
        if data.role is not None:
            db.admin_set_role(actor["id"], admin_id, data.role)
            target = db.admin_by_id(admin_id)
            label = {"admin": "администратор", "judge": "судья", "senior": "старший администратор"}[data.role]
            db.audit_add(actor["login"], "сменил роль", f"{target['login'] if target else '#' + str(admin_id)}: {label}")
        return {"ok": True}

    @r.delete(base + "/api/admins/{admin_id}")
    def delete_admin(admin_id: int = Path(ge=1, le=2**62), actor: dict = Depends(owner)):
        try:
            svc.delete_admin(actor, admin_id)
        except AuthError as exc:
            fail(exc)
        return {"ok": True}

    @r.get(base + "/api/audit")
    def audit(actor: dict = Depends(senior)):
        try:
            return {"entries": svc.audit_log(actor)}
        except AuthError as exc:
            fail(exc)

    # ---------- команды ----------

    @r.get(base + "/api/teams")
    def teams(admin: dict = Depends(me)):
        st = db.info()
        requests = db.roster_request_list()
        teams_all = db.list_teams()
        notes = db.team_notes()
        for t in teams_all:
            t["note"] = notes.get(t["id"], "")
        return {**st, "teams": teams_all, "sheets": sheets.enabled,
                "checkin_open": db.get_settings()["checkin_open"] == "1", "requests": requests,
                "duplicates": duplicate_ids(teams_all), "waitlist": db.waitlist_list(),
                "judge": bool(admin.get("is_judge"))}

    @r.put(base + "/api/teams/{team_id}/note")
    def team_note(data: NoteIn, team_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        db.set_team_note(team_id, data.note)
        name = next((t["team_name"] for t in db.list_teams() if t["id"] == team_id), f"#{team_id}")
        db.audit_add(admin["login"], "заметка к команде", f"{name}: {data.note.strip()[:200] or '— удалена'}")
        return {"ok": True}

    # ---------- лист ожидания ----------

    @r.post(base + "/api/waitlist/{entry_id}/promote")
    def waitlist_promote(bg: BackgroundTasks, entry_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        res = db.waitlist_promote(entry_id)
        db.audit_add(admin["login"], "перевёл из резерва", f"{res['team_name']} → место {res['place']}")
        on_change()
        bg.add_task(mirror_all)
        bg.add_task(tell_in_lang, res["tg_id"], "waitlist_promoted", team=res["team_name"], place=res["place"])
        return {"ok": True, "place": res["place"]}

    @r.delete(base + "/api/waitlist/{entry_id}")
    def waitlist_remove(bg: BackgroundTasks, entry_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        try:
            entry = next((w for w in db.waitlist_list() if w["id"] == entry_id), None)
            lang = db.lang_of(entry["tg_id"]) if entry else "ru"
        except Exception:
            lang = "ru"
        res = db.waitlist_remove(entry_id)
        db.audit_add(admin["login"], "убрал из резерва", res["team_name"])
        on_change()
        bg.add_task(tell_captain, res["tg_id"], tr(lang, "waitlist_removed", team=res["team_name"]))
        return {"ok": True}

    # ---------- рассылка и чек-ин ----------

    def _file_or_422(data) -> dict | None:
        try:
            return decode_file(data.file.model_dump() if data.file else None)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    def _deliver_any(messages: list, file: dict | None, actor: str, action: str) -> None:
        """Текст или файл с подписью каждому капитану; итог доставки — в журнал."""
        if file:
            ok, fail = captain.deliver_with_file(lambda tg, text: tell_captain(tg, text), send_file,
                                                 [(tg, text) for tg, text, _ in messages], file)
        else:
            ok, fail = captain.deliver_all(tell_captain, messages)
        db.audit_add(actor, action, f"доставлено {ok}, не доставлено {fail}")

    def tell_in_lang(tg_id: int, key: str, **kw) -> None:
        """Сообщение капитану на его языке (фоновая задача, поэтому лишний запрос к базе не мешает)."""
        try:
            lang = db.lang_of(tg_id)
        except Exception:
            lang = "ru"
        tell_captain(tg_id, tr(lang, key, **kw))

    def _deliver(messages: list, actor: str, action: str) -> None:
        ok, fail = captain.deliver_all(tell_captain, messages)
        db.audit_add(actor, action, f"доставлено {ok}, не доставлено {fail}")

    @r.post(base + "/api/broadcast")
    def broadcast(data: BroadcastIn, bg: BackgroundTasks, admin: dict = Depends(manager)):
        text, file = data.text.strip(), _file_or_422(data)
        if not text and not file:
            raise HTTPException(422, "Напишите текст или прикрепите файл")
        ids = [t["tg_id"] for t in db.list_teams()]
        if not ids:
            raise HTTPException(409, "Пока нет ни одной команды")
        db.audit_add(admin["login"], "рассылка капитанам", (text[:300] or "—") + (f" + файл {file['name']}" if file else ""))
        bg.add_task(_deliver_any, [(i, captain.broadcast_text(text) if text else "📢 Exotic Cup", None) for i in ids],
                    file, admin["login"], "рассылка: итог")
        return {"queued": len(ids)}

    @r.post(base + "/api/checkin/start")
    def checkin_start(bg: BackgroundTasks, admin: dict = Depends(manager)):
        teams_all = db.list_teams()
        if not teams_all:
            raise HTTPException(409, "Пока нет ни одной команды")
        db.checkin_start()
        db.audit_add(admin["login"], "открыл чек-ин", f"команд: {len(teams_all)}")
        on_change()
        msgs = []
        for t in teams_all:
            prompt = captain.checkin_prompt(t["team_name"], t.get("lang") or "ru")
            msgs.append((t["tg_id"], prompt["text"], prompt["reply_markup"]))
        bg.add_task(_deliver, msgs, admin["login"], "чек-ин: сообщения")
        return {"queued": len(msgs)}

    @r.post(base + "/api/checkin/stop")
    def checkin_stop(admin: dict = Depends(manager)):
        db.checkin_stop()
        done = sum(1 for t in db.list_teams() if t["checked_in"])
        db.audit_add(admin["login"], "закрыл чек-ин", f"отметились: {done}")
        on_change()
        return {"ok": True}

    # ---------- запросы замены от капитанов ----------

    @r.post(base + "/api/roster-requests/{team_id}/done")
    def request_done(bg: BackgroundTasks, team_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        res = db.roster_request_close(team_id)
        if res is None:
            raise HTTPException(404, "Команда не найдена")
        db.audit_add(admin["login"], "выполнил запрос замены", res["team_name"])
        on_change()
        bg.add_task(tell_in_lang, res["tg_id"], "request_done", team=res["team_name"])
        return {"ok": True}

    @r.post(base + "/api/roster-requests/{team_id}/reject")
    def request_reject(bg: BackgroundTasks, team_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        res = db.roster_request_close(team_id)
        if res is None:
            raise HTTPException(404, "Команда не найдена")
        db.audit_add(admin["login"], "отклонил запрос замены", res["team_name"])
        on_change()
        bg.add_task(tell_in_lang, res["tg_id"], "request_rejected", team=res["team_name"])
        return {"ok": True}

    # ---------- завершение турнира ----------

    @r.get(base + "/api/archive.csv")
    def archive(admin: dict = Depends(manager)):
        return Response(archive_csv(db.list_teams(), db.bracket_rows()), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="exotic-cup-archive.csv"'})

    @r.post(base + "/api/tournament/reset")
    def tournament_reset(data: ResetIn, bg: BackgroundTasks, actor: dict = Depends(senior)):
        if data.confirm.strip().upper() != "ЗАВЕРШИТЬ":
            raise HTTPException(422, "Впишите слово ЗАВЕРШИТЬ, чтобы подтвердить")
        teams_all = db.list_teams()
        archive = build_archive(data.title, teams_all, db.bracket_rows())
        db.tournament_reset(actor["id"], archive)
        db.audit_add(actor["login"], "завершил турнир",
                     f"«{archive['title']}» в архиве, удалено команд: {len(teams_all)}")
        on_change()
        bg.add_task(mirror_all)
        return {"ok": True}

    @r.post(base + "/api/limit")
    def set_limit(data: LimitIn, admin: dict = Depends(manager)):
        old = db.status()["max_teams"]
        new = db.set_max(data.max_teams)
        db.audit_add(admin["login"], "лимит команд", f"{old} → {new}")
        on_change()
        return {"max_teams": new}

    @r.delete(base + "/api/teams/{team_id}")
    def delete_team(bg: BackgroundTasks, team_id: int = Path(ge=1, le=2**62),
                    admin: dict = Depends(manager)):
        name = next((t["team_name"] for t in db.list_teams() if t["id"] == team_id), None)
        if db.delete(team_id) is None:
            raise HTTPException(404, "Команда не найдена")
        db.audit_add(admin["login"], "удалил команду", name or f"#{team_id}")
        on_change()
        bg.add_task(mirror_all)
        return {"ok": True}

    @r.put(base + "/api/teams/{team_id}/roster")
    def edit_roster(data: RosterIn, bg: BackgroundTasks, team_id: int = Path(ge=1, le=2**62),
                    admin: dict = Depends(manager)):
        try:
            players = validate_roster(data.players)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        old = next((t for t in db.list_teams() if t["id"] == team_id), None)
        if old is None:
            raise HTTPException(404, "Команда не найдена")
        changes = roster_changes(old["players"], players)
        if changes == "без изменений":
            return {"ok": True, "changes": changes}
        team = db.update_roster(team_id, players)
        if team is None:
            raise HTTPException(404, "Команда не найдена")
        db.audit_add(admin["login"], "изменил состав", f"{team['team_name']}: {changes}"[:500])
        on_change()
        bg.add_task(mirror_all)
        warning = clashes(players, db.list_teams(), skip_team=team_id)
        bg.add_task(tell_in_lang, team["tg_id"], "roster_updated", team=team["team_name"],
                    changes=changes.replace("; ", "\n"))
        return {"ok": True, "changes": changes, "warning": "; ".join(warning)}

    @r.post(base + "/api/resync")
    def resync(admin: dict = Depends(manager)):
        if not sheets.enabled:
            raise HTTPException(503, "Google Таблица не настроена")
        if not mirror_all():
            raise HTTPException(502, "Google Таблица: " + (sheets.last_error or "не ответил, попробуйте позже"))
        return {"ok": True}

    @r.get(base + "/api/export.csv")
    def export(admin: dict = Depends(manager)):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(HEADERS)
        for t in db.list_teams():
            w.writerow([_csv_safe(v) for v in team_to_row(t)])
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="exotic-cup-teams.csv"'})

    # ---------- дашборд, регистрация, сетка ----------

    @r.get(base + "/api/dashboard")
    def dashboard(admin: dict = Depends(me)):
        teams_all = db.list_teams()
        info = db.info()
        b = shape_bracket(db.bracket_rows(), info["bracket_state"])
        return {**info, "by_day": db.registrations_by_day(14),
                "recent": [{k: t[k] for k in ("place", "team_name", "captain", "created")}
                           for t in reversed(teams_all[-5:])],
                "champion": b["champion"],
                "round": next((rd["title"] for rd in b["rounds"]
                               if any(m["winner"] is None and m["a"] and m["b"] for m in rd["matches"])),
                              None)}

    @r.post(base + "/api/registration")
    def registration(data: RegistrationIn, admin: dict = Depends(manager)):
        before = db.info()["bracket_state"]
        state = db.set_registration(data.open)
        details = "черновик сетки удалён" if before == "draft" and state == "none" else ""
        db.audit_add(admin["login"], "открыл регистрацию" if data.open else "закрыл регистрацию", details)
        on_change()
        return {"ok": True, "bracket_state": state}

    @r.get(base + "/api/bracket")
    def bracket_view(admin: dict = Depends(me)):
        rows, info = db.bracket_rows(), db.info()
        if not rows:
            return preview_bracket(info["taken"])
        return shape_bracket(rows, info["bracket_state"])

    @r.post(base + "/api/bracket/build")
    def bracket_build(admin: dict = Depends(manager)):
        db.bracket_build()
        db.audit_add(admin["login"], "перемешал сетку")
        on_change()
        return shape_bracket(db.bracket_rows(), "draft")

    @r.post(base + "/api/bracket/lock")
    def bracket_lock(data: LockIn, admin: dict = Depends(manager)):
        db.bracket_lock(data.token)
        pairs = [f"{m['team_a_name'] or '—'} vs {m['team_b_name'] or 'пропуск'}"
                 for m in db.bracket_rows() if m["round"] == 1]
        db.audit_add(admin["login"], "закрепил сетку", "; ".join(pairs))
        on_change()
        return shape_bracket(db.bracket_rows(), "locked")

    def _match_label(match_id: int, team_id: int | None = None) -> str:
        row = next((m for m in db.bracket_rows() if m["id"] == match_id), None)
        if not row:
            return f"матч #{match_id}"
        names = f"{row['team_a_name'] or '—'} vs {row['team_b_name'] or '—'}"
        if team_id is not None:
            win = row["team_a_name"] if team_id == row["team_a"] else row["team_b_name"]
            return f"{names}: победила {win}"
        return names

    def _publish(match_id: int, channel: str, text: str) -> None:
        message_id = channel_post(channel, text)
        if message_id:
            db.match_post_set(match_id, post_ref(channel, message_id))
        else:
            db.audit_add("бот", "пост не опубликован", f"матч id {match_id}: проверьте права бота в {channel}")

    def _unpublish(ref: str | None) -> None:
        where = parse_post_ref(ref)
        if where:
            channel_delete(*where)

    @r.post(base + "/api/matches/{match_id}/win")
    def match_win(data: WinIn, bg: BackgroundTasks, match_id: int = Path(ge=1, le=2**62),
                  admin: dict = Depends(me)):
        has_score = data.score_a is not None and data.score_b is not None
        if (data.score_a is None) != (data.score_b is None):
            raise HTTPException(422, "Укажите счёт обеих команд")
        channel = db.get_settings()["post_channel"] if data.publish else ""
        if data.publish and not channel:
            raise HTTPException(422, "Канал для результатов не задан: Настройки → «Канал для результатов»")
        if data.publish and not has_score:
            raise HTTPException(422, "Для поста в канале укажите счёт")
        row = next((x for x in db.bracket_rows() if x["id"] == match_id), None)
        if has_score and row is not None:
            win_a = data.team_id == row["team_a"]
            if (win_a and data.score_a <= data.score_b) or (not win_a and data.score_b <= data.score_a):
                raise HTTPException(422, "У победителя счёт должен быть больше")
        db.match_win(match_id, data.team_id, data.technical)
        if has_score:
            db.match_score(match_id, data.score_a, data.score_b)
        label = _match_label(match_id, data.team_id)
        score = f" ({data.score_a}:{data.score_b})" if has_score else ""
        db.audit_add(admin["login"], "тех. победа" if data.technical else "результат матча", label + score)
        on_change()
        if channel and row is not None:
            winner = row["team_a_name"] if data.team_id == row["team_a"] else row["team_b_name"]
            bg.add_task(_publish, match_id, channel,
                        result_post(row["team_a_name"], row["team_b_name"], data.score_a, data.score_b, winner))
            bg.add_task(_post_podium, channel)  # после последнего матча — сразу пост с итогами
        return shape_bracket(db.bracket_rows(), "locked")

    @r.post(base + "/api/matches/{match_id}/undo")
    def match_undo(bg: BackgroundTasks, match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        label = _match_label(match_id)
        ref = next((x.get("post_ref") for x in db.bracket_rows() if x["id"] == match_id), None)
        db.match_undo(match_id)
        db.audit_add(admin["login"], "отменил результат", label + (" и удалил пост в канале" if ref else ""))
        on_change()
        if ref:
            bg.add_task(_unpublish, ref)
        return shape_bracket(db.bracket_rows(), "locked")

    @r.post(base + "/api/streamer")
    def streamer(data: StreamerIn, admin: dict = Depends(manager)):
        db.set_setting("streamer_mode", "1" if data.on else "0")
        db.audit_add(admin["login"], "режим стримера", "включён" if data.on else "выключен")
        return {"streamer": data.on}

    # ---------- канал результатов ----------

    def _results(rows: list[dict]) -> list[dict]:
        numbers = {x["id"]: i + 1 for i, x in enumerate(sorted(rows, key=lambda y: (y["round"], y["slot"])))}
        total = max((x["round"] for x in rows), default=1)
        out = []
        for x in sorted(rows, key=lambda y: (y["round"], y["slot"])):
            if x["winner"] is None or x["team_a"] is None or x["team_b"] is None:
                continue
            out.append({"id": x["id"], "no": numbers[x["id"]], "round": round_title(x["round"], total, x.get("slot", 0)),
                        "a": x["team_a_name"], "b": x["team_b_name"],
                        "winner": x["team_a_name"] if x["winner"] == x["team_a"] else x["team_b_name"],
                        "score": [x["score_a"], x["score_b"]] if x.get("score_a") is not None else None,
                        "technical": bool(x.get("technical")), "posted": bool(x.get("post_ref"))})
        return out

    def _stats(channel: str) -> dict:
        today = datetime.now(TASHKENT).date()
        members = member_count(channel) if channel else None
        if members is not None:
            db.channel_stats_put(channel, members)
        history = db.channel_stats_list(channel, 30) if channel else []
        return channel_summary(history, members, today)

    @r.get(base + "/api/channel")
    def channel_view(admin: dict = Depends(manager)):
        channel = db.get_settings()["post_channel"]
        results = _results(db.bracket_rows())
        return {"channel": channel, "problem": post_problem(channel) if channel else None,
                "results": results, "stats": {**_stats(channel), "posted": sum(r["posted"] for r in results),
                                              "played": len(results)},
                "preview": result_post("Команда 1", "Команда 2", 2, 1, "Команда 1")}

    @r.post(base + "/api/channel")
    def channel_save(data: ChannelIn, admin: dict = Depends(manager)):
        try:
            channel = normalize_channel(data.channel)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if channel:
            problem = post_problem(channel)
            if problem:
                raise HTTPException(422, problem)
        db.set_setting("post_channel", channel)
        db.audit_add(admin["login"], "канал результатов", channel or "— выключен")
        return channel_view(admin)

    @r.post(base + "/api/channel/announce")
    def channel_announce(data: AnnounceIn, admin: dict = Depends(manager)):
        channel = db.get_settings()["post_channel"]
        if not channel:
            raise HTTPException(422, "Сначала укажите канал")
        text, file = data.text.strip(), _file_or_422(data)
        if not text and not file:
            raise HTTPException(422, "Напишите текст объявления или прикрепите файл")
        fail = f"Telegram не принял пост. Проверьте, что бот — администратор {channel} с правом публиковать"
        if file:
            if len(text) > 1024 and not channel_post(channel, text):
                raise HTTPException(502, fail)
            if not send_file(channel, file, text if len(text) <= 1024 else ""):
                raise HTTPException(502, fail)
        elif not channel_post(channel, text):
            raise HTTPException(502, fail)
        db.audit_add(admin["login"], "объявление в канале", (text[:200] or "—") + (f" + файл {file['name']}" if file else ""))
        return {"ok": True}

    @r.post(base + "/api/matches/{match_id}/publish")
    def match_publish(match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        channel = db.get_settings()["post_channel"]
        if not channel:
            raise HTTPException(422, "Сначала укажите канал")
        res = next((x for x in _results(db.bracket_rows()) if x["id"] == match_id), None)
        if res is None:
            raise HTTPException(409, "Результат этого матча ещё не отмечен")
        if res["posted"]:
            raise HTTPException(409, "Результат уже опубликован")
        if not res["score"]:
            raise HTTPException(422, "У матча нет счёта: отмените результат и отметьте победителя со счётом")
        message_id = channel_post(channel, result_post(res["a"], res["b"], res["score"][0], res["score"][1], res["winner"]))
        if not message_id:
            raise HTTPException(502, f"Telegram не принял пост. Проверьте, что бот — администратор {channel} с правом публиковать")
        db.match_post_set(match_id, post_ref(channel, message_id))
        db.audit_add(admin["login"], "опубликовал результат", f"матч #{res['no']}: {res['a']} vs {res['b']}")
        return channel_view(admin)

    @r.post(base + "/api/matches/{match_id}/unpublish")
    def match_unpublish(match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        row = next((x for x in db.bracket_rows() if x["id"] == match_id), None)
        if row is None or not row.get("post_ref"):
            raise HTTPException(409, "Этот результат не опубликован")
        _unpublish(row["post_ref"])
        db.match_post_set(match_id, "")
        db.audit_add(admin["login"], "удалил пост результата", f"{row['team_a_name']} vs {row['team_b_name']}")
        return channel_view(admin)

    # ---------- заявки капитанов ----------

    def _reports() -> list[dict]:
        rows = db.bracket_rows()
        out = []
        for rp in db.report_list():
            info = captain.match_info(rows, rp["match_id"], rp["team_id"]) if rp["match_id"] else None
            row = next((x for x in rows if x["id"] == rp["match_id"]), None)
            out.append({**rp, "no": info and info["no"], "round": info and info["round"],
                        "opponent": info and info["opponent"], "decided": bool(row and row["winner"] is not None)})
        return out

    def _reply(lang: str, text: str) -> str:
        text = " ".join((text or "").split())
        return tr(lang, "reply_line", text=text) if text else ""

    @r.get(base + "/api/reports")
    def reports_view(admin: dict = Depends(me)):
        return _reports()

    @r.post(base + "/api/reports/{report_id}/accept")
    def report_accept(bg: BackgroundTasks, report_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        """«Засчитать»: счёт капитана становится результатом матча (с постом в канал, если канал задан)."""
        rp = next((x for x in db.report_list() if x["id"] == report_id), None)
        if rp is None or rp["kind"] != "result":
            raise HTTPException(404, "Заявка с результатом не найдена")
        rows = db.bracket_rows()
        row = next((x for x in rows if x["id"] == rp["match_id"]), None)
        info = captain.match_info(rows, rp["match_id"], rp["team_id"]) if row else None
        if row is None or info is None:
            raise HTTPException(409, "Матч из заявки больше не в сетке")
        if row["winner"] is not None:
            raise HTTPException(409, "Результат матча уже отмечен — отклоните заявку или отмените результат")
        mine, theirs = rp["team_id"], row["team_b"] if info["side"] == "a" else row["team_a"]
        winner = mine if rp["score_my"] > rp["score_op"] else theirs
        sa, sb = (rp["score_my"], rp["score_op"]) if info["side"] == "a" else (rp["score_op"], rp["score_my"])
        publish = bool(db.get_settings()["post_channel"])
        bracket = match_win(WinIn(team_id=winner, score_a=sa, score_b=sb, publish=publish), bg, rp["match_id"], admin)
        res = db.report_close(report_id, "done")
        db.audit_add(admin["login"], "засчитал результат капитана", f"{res['team_name']}: {sa}:{sb}")
        win_name = row["team_a_name"] if winner == row["team_a"] else row["team_b_name"]
        bg.add_task(tell_captain, res["tg_id"], tr(res["lang"], "result_accepted", no=info["no"],
                                                   team=win_name, score=f"{max(sa, sb)}:{min(sa, sb)}"))
        return {"reports": _reports(), "bracket": bracket}

    @r.post(base + "/api/reports/{report_id}/close")
    def report_close(data: ReportCloseIn, bg: BackgroundTasks, report_id: int = Path(ge=1, le=2**62),
                     admin: dict = Depends(me)):
        res = db.report_close(report_id, data.status)
        key = {("result", "done"): "result_rejected", ("result", "rejected"): "result_rejected",
               ("appeal", "done"): "appeal_done", ("appeal", "rejected"): "appeal_rejected"}[(res["kind"], data.status)]
        what = "апелляция" if res["kind"] == "appeal" else "заявка с результатом"
        db.audit_add(admin["login"], f"{what}: {'рассмотрена' if data.status == 'done' else 'отклонена'}",
                     f"{res['team_name']}" + (f" — {data.reply.strip()[:200]}" if data.reply.strip() else ""))
        bg.add_task(tell_captain, res["tg_id"], tr(res["lang"], key, reply=_reply(res["lang"], data.reply)))
        return _reports()

    # ---------- решения из Telegram (кнопки в чате админов) ----------

    def _run_now(bg) -> None:
        for task in getattr(bg, "tasks", []):
            fn, args, kwargs = task if isinstance(task, tuple) else (task.func, task.args, task.kwargs)
            fn(*args, **kwargs)

    def tg_report(report_id: int, action: str, actor: dict) -> str:
        bg = BackgroundTasks()
        if action == "a":
            report_accept(bg, report_id=report_id, admin=actor)
            note = "✅ Результат засчитан"
        else:
            report_close(ReportCloseIn(status="done" if action == "d" else "rejected"), bg, report_id=report_id,
                         admin=actor)
            note = "✔️ Апелляция рассмотрена" if action == "d" else "❌ Отклонено"
        _run_now(bg)
        return note

    def tg_tp(match_id: int, team_id: int, actor: dict) -> str:
        bg = BackgroundTasks()
        match_win(WinIn(team_id=team_id, technical=True), bg, match_id=match_id, admin=actor)
        _run_now(bg)
        row = next((x for x in db.bracket_rows() if x["id"] == match_id), {})
        winner = row.get("team_a_name") if row.get("team_a") == team_id else row.get("team_b_name")
        return f"🏳️ Техническая победа: {winner}"

    r.tg_actions = {"report": tg_report, "tp": tg_tp}

    # ---------- итоги турнира в канале ----------

    def _podium_state() -> dict:
        rows = db.bracket_rows()
        texts = db.get_texts()
        prizes = [texts[f"prize_{i}"] for i in (1, 2, 3)]
        podium = (shape_bracket(rows, "locked").get("podium") if rows else None) or {}
        has_third = any(x["round"] == max(y["round"] for y in rows) and x["slot"] == 1 for x in rows) if rows else False
        ready = bool(podium.get("first") and podium.get("second") and (podium.get("third") or not has_third))
        post = podium_post(podium, prizes, champion_nicks(db.list_teams(), podium.get("first"))) if ready else None
        return {"podium": podium, "ready": ready, "posted": bool(texts["podium_ref"]), "post": post,
                "prizes": prizes, "default_prizes": list(DEFAULT_PRIZES),
                "preview": podium_post({"first": "Команда 1", "second": "Команда 2", "third": "Команда 3"},
                                       prizes, ["Ник1", "Ник2", "Ник3", "Ник4", "Ник5"])}

    def _post_podium(channel: str) -> bool:
        state = _podium_state()
        if not state["ready"] or state["posted"]:
            return False
        message_id = channel_post(channel, state["post"])
        if not message_id:
            db.audit_add("бот", "итоги не опубликованы", f"проверьте права бота в {channel}")
            return False
        db.set_setting("podium_ref", post_ref(channel, message_id))
        db.audit_add("бот", "опубликовал итоги турнира", f"чемпион: {state['podium']['first']}")
        return True

    @r.get(base + "/api/podium")
    def podium_view(admin: dict = Depends(manager)):
        return _podium_state()

    @r.post(base + "/api/podium/publish")
    def podium_publish(admin: dict = Depends(manager)):
        channel = db.get_settings()["post_channel"]
        if not channel:
            raise HTTPException(422, "Сначала укажите канал")
        state = _podium_state()
        if not state["ready"]:
            raise HTTPException(409, "Итоги ещё не известны: сыграйте финал и матч за 3-е место")
        if state["posted"]:
            raise HTTPException(409, "Итоги уже опубликованы")
        message_id = channel_post(channel, state["post"])
        if not message_id:
            raise HTTPException(502, f"Telegram не принял пост. Проверьте, что бот — администратор {channel} с правом публиковать")
        db.set_setting("podium_ref", post_ref(channel, message_id))
        db.audit_add(admin["login"], "опубликовал итоги турнира", f"чемпион: {state['podium']['first']}")
        return _podium_state()

    @r.post(base + "/api/podium/unpublish")
    def podium_unpublish(admin: dict = Depends(manager)):
        ref = db.get_texts()["podium_ref"]
        if not ref:
            raise HTTPException(409, "Итоги не опубликованы")
        _unpublish(ref)
        db.set_setting("podium_ref", "")
        db.audit_add(admin["login"], "удалил пост с итогами", "")
        return _podium_state()

    @r.post(base + "/api/bracket/image")
    def bracket_image(data: ImageIn, admin: dict = Depends(manager)):
        """PNG сетки, нарисованный в панели, — в канал результатов."""
        channel = db.get_settings()["post_channel"]
        if not channel:
            raise HTTPException(422, "Сначала укажите канал во вкладке «Канал»")
        try:
            png = decode_png(data.png)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if not channel_photo(channel, png, "🏆 EXOTIC CUP — сетка турнира\n#EXOTIC #EXOTICCUP #MLBB"):
            raise HTTPException(502, f"Telegram не принял картинку. Проверьте, что бот — администратор {channel} с правом публиковать")
        db.audit_add(admin["login"], "картинка сетки в канале", channel)
        return {"ok": True}

    # ---------- правила и призы ----------

    @r.get(base + "/api/texts")
    def texts_view(admin: dict = Depends(me)):
        texts = db.get_texts()
        return {k: texts[k] for k in ("rules_ru", "rules_uz", "prize_1", "prize_2", "prize_3")}

    @r.post(base + "/api/texts")
    def texts_save(data: TextsIn, admin: dict = Depends(manager)):
        values = {k: (v or "").strip() for k, v in data.model_dump().items()}
        old = texts_view(admin)
        for key, value in values.items():
            if value != old[key]:
                db.set_setting(key, value)
        changed = [k for k in values if values[k] != old[k]]
        if changed:
            db.audit_add(admin["login"], "правила и призы", ", ".join(changed))
        on_change()
        return texts_view(admin)

    # ---------- отложенные посты ----------

    def _sched_view() -> list[dict]:
        return [{**p, "post_at": fmt_time(p["post_at"])} for p in db.sched_list()]

    @r.get(base + "/api/channel/schedule")
    def sched_view(admin: dict = Depends(manager)):
        return _sched_view()

    @r.post(base + "/api/channel/schedule")
    def sched_create(data: SchedPostIn, admin: dict = Depends(manager)):
        if not db.get_settings()["post_channel"]:
            raise HTTPException(422, "Сначала укажите канал")
        try:
            at = parse_local(data.post_at)
        except ValueError:
            at = None
        if at is None:
            raise HTTPException(422, "Укажите дату и время публикации")
        text, file = data.text.strip(), _file_or_422(data)
        if not text and not file:
            raise HTTPException(422, "Напишите текст или прикрепите файл")
        file_id = None
        if file:
            # файл кладём в Telegram сейчас (через чат админов), к нужному времени остаётся только переслать его
            file_id = store_file(file, f"🕒 Файл для поста в канале на {fmt_time(at)}: {file['name']}")
            if not file_id:
                raise HTTPException(502, "Telegram не принял файл. Проверьте ADMIN_CHAT_ID: файл сохраняется через чат админов")
        db.sched_add(at, text, file_id, bool(file and file["photo"]), file and file["name"], admin["login"])
        db.audit_add(admin["login"], "запланировал пост в канале",
                     f"{fmt_time(at)}: {text[:150] or '—'}" + (f" + файл {file['name']}" if file else ""))
        sched_poke()
        return _sched_view()

    @r.delete(base + "/api/channel/schedule/{post_id}")
    def sched_delete(post_id: int = Path(ge=1, le=2**62), admin: dict = Depends(manager)):
        db.sched_cancel(post_id)
        db.audit_add(admin["login"], "отменил отложенный пост", f"#{post_id}")
        sched_poke()
        return _sched_view()

    # ---------- группа капитанов: кто вступил ----------
    group_cache: dict = {"group": None, "at": None, "results": {}}

    def _group_view() -> dict:
        group = parse_group(db.get_captain_group())
        if not group or group_cache["group"] != group["id"]:
            group_cache.update(group=group and group["id"], at=None, results={})
        res = group_cache["results"]
        marks = db.group_marks()
        # итог для счётчика: ручная отметка важнее проверки
        final = {**{k: v["in"] for k, v in res.items()}, **{k: m == "in" for k, m in marks.items()}}
        return {"group": group, "checked_at": fmt_time(group_cache["at"]) if group_cache["at"] else None,
                "results": {str(k): v for k, v in res.items()}, "marks": {str(k): m for k, m in marks.items()},
                "counts": {"in": sum(1 for v in final.values() if v), "out": sum(1 for v in final.values() if v is False),
                           "unknown": sum(1 for v in final.values() if v is None)}}

    @r.post(base + "/api/teams/{team_id}/group-mark")
    def group_mark(data: GroupMarkIn, team_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        db.team_group_mark(team_id, data.mark)
        name = next((t["team_name"] for t in db.list_teams() if t["id"] == team_id), f"#{team_id}")
        db.audit_add(admin["login"], "отметка группы капитанов",
                     f"{name}: " + {"in": "в группе (вручную)", "out": "нет в группе (вручную)", None: "сброшена"}[data.mark])
        return _group_view()

    @r.get(base + "/api/captain-group")
    def group_view(admin: dict = Depends(me)):
        return _group_view()

    @r.post(base + "/api/captain-group")
    def group_save(data: GroupIn, admin: dict = Depends(manager)):
        chat = data.chat.strip()
        if not chat:
            db.set_setting("captain_group", "")
            db.audit_add(admin["login"], "группа капитанов", "отвязана")
            return _group_view()
        if not re.fullmatch(r"-?\d{5,20}|@[A-Za-z0-9_]{5,32}", chat):
            raise HTTPException(422, "Укажите ID группы (например -1001234567890) или @username")
        info = chat_info(chat)
        if not info or info.get("type") not in ("group", "supergroup"):
            raise HTTPException(422, "Бот не видит эту группу. Добавьте бота в группу или напишите там /bind")
        db.set_setting("captain_group", f"{info['id']}|{info['title'].replace('|', '/')[:120]}")
        db.audit_add(admin["login"], "группа капитанов", info["title"])
        return _group_view()

    @r.post(base + "/api/captain-group/check")
    def group_check(admin: dict = Depends(me)):
        """Спрашиваем Telegram про каждого капитана. В группу ничего не отправляется."""
        group = parse_group(db.get_captain_group())
        if not group:
            raise HTTPException(409, "Сначала привяжите группу капитанов")
        teams_all = db.list_teams()
        if not teams_all:
            raise HTTPException(409, "Пока нет ни одной команды")
        results = check_members(teams_all, lambda tg: member_status(group["id"], tg))
        if all(v["in"] is None for v in results.values()):
            raise HTTPException(502, "Telegram не показывает участников. Сделайте бота администратором группы капитанов")
        group_cache.update(group=group["id"], at=datetime.now(timezone.utc), results=results)
        view = _group_view()
        db.audit_add(admin["login"], "проверил группу капитанов",
                     f"в группе {view['counts']['in']}, нет {view['counts']['out']}")
        return view

    # ---------- файл регламента ----------

    @r.get(base + "/api/rules-file")
    def rules_file_view(admin: dict = Depends(me)):
        return db.get_rules_file() or {}

    @r.post(base + "/api/rules-file")
    def rules_file_upload(data: FileIn, admin: dict = Depends(manager)):
        """Регламент (PDF или Word) кладём в Telegram один раз; бот потом отвечает на /rules этим файлом."""
        try:
            file = decode_file(data.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if not file["name"].lower().endswith((".pdf", ".docx", ".doc")):
            raise HTTPException(422, "Нужен файл PDF или Word (.pdf, .docx, .doc)")
        file["photo"] = False
        today = datetime.now(TASHKENT).strftime("%d.%m.%Y")
        file_id = store_file(file, f"📜 Регламент обновлён ({today}): {file['name']}. Теперь бот отвечает этим файлом на /rules.")
        if not file_id:
            raise HTTPException(502, "Telegram не принял файл. Проверьте ADMIN_CHAT_ID: файл сохраняется через чат админов")
        db.set_setting("rules_file", f"{file_id}|{file['name'].replace('|', '_')}|{today}")
        db.audit_add(admin["login"], "файл регламента", file["name"])
        on_change()
        return db.get_rules_file()

    @r.delete(base + "/api/rules-file")
    def rules_file_remove(admin: dict = Depends(manager)):
        db.set_setting("rules_file", "")
        db.audit_add(admin["login"], "файл регламента", "убран — /rules снова отвечает текстом")
        on_change()
        return {}

    # ---------- архив турниров ----------

    @r.get(base + "/api/archive")
    def archive_index(admin: dict = Depends(me)):
        return db.archive_list()

    @r.get(base + "/api/archive/{archive_id}")
    def archive_item(archive_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        record = db.archive_get(archive_id)
        if record is None:
            raise HTTPException(404, "Турнир не найден в архиве")
        return archive_view(record)

    # ---------- каналы, расписание, лобби ----------

    @r.get(base + "/api/settings")
    def get_settings(admin: dict = Depends(me)):
        return db.get_settings()

    @r.post(base + "/api/settings")
    def save_settings(data: SettingsIn, admin: dict = Depends(manager)):
        try:
            channel, youtube = normalize_channel(data.tg_channel), normalize_youtube(data.youtube_url)
            sponsor = normalize_youtube(data.youtube_sponsor)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if channel and channel != db.get_settings()["tg_channel"]:
            problem = channel_problem(channel)
            if problem:
                raise HTTPException(422, problem)
        db.set_setting("tg_channel", channel)
        db.set_setting("youtube_url", youtube)
        db.set_setting("youtube_sponsor", sponsor)
        db.audit_add(admin["login"], "условия регистрации",
                     f"Telegram: {channel or '—'}; YouTube: {youtube or '—'}; спонсор: {sponsor or '—'}")
        on_change()
        return db.get_settings()

    def _time_or_422(value: str | None):
        try:
            return parse_local(value)
        except ValueError:
            raise HTTPException(422, "Неверная дата и время")

    @r.post(base + "/api/matches/{match_id}/schedule")
    def match_schedule(data: ScheduleIn, match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        starts = _time_or_422(data.starts_at)
        db.match_schedule(match_id, starts)
        db.audit_add(admin["login"], "время матча" if starts else "снял время матча",
                     f"{_match_label(match_id)}{': ' + data.starts_at.replace('T', ' ') if starts and data.starts_at else ''}")
        on_change()
        return shape_bracket(db.bracket_rows(), "locked")

    @r.post(base + "/api/rounds/{round_no}/schedule")
    def round_schedule(data: RoundScheduleIn, round_no: int = Path(ge=1, le=20), admin: dict = Depends(me)):
        start = _time_or_422(data.starts_at)
        if start is None:
            raise HTTPException(422, "Укажите время начала")
        if start < datetime.now(timezone.utc) - timedelta(minutes=5):
            raise HTTPException(422, "Время должно быть в будущем")
        rows = db.bracket_rows()
        total = max((x["round"] for x in rows), default=0)
        # в последнем раунде матч за 3-е место (слот 1) играют перед финалом
        ready = sorted((x for x in rows if x["round"] == round_no and x["winner"] is None
                        and x["team_a"] is not None and x["team_b"] is not None),
                       key=lambda x: (0 if round_no == total and x["slot"] == 1 else 1, x["slot"]))
        if not ready:
            raise HTTPException(409, "В этом раунде нет матчей, где уже известны обе команды")
        for i, x in enumerate(ready):
            db.match_schedule(x["id"], start + timedelta(minutes=data.interval * i))
        db.audit_add(admin["login"], "время раунда",
                     f"раунд {round_no}: {len(ready)} матч(ей) с {data.starts_at.replace('T', ' ')}, шаг {data.interval} мин")
        on_change()
        return {**shape_bracket(db.bracket_rows(), "locked"), "scheduled": len(ready)}

    @r.post(base + "/api/matches/{match_id}/message")
    def match_message(data: MatchMessageIn, bg: BackgroundTasks, match_id: int = Path(ge=1, le=2**62),
                      admin: dict = Depends(me)):
        text, file = data.text.strip(), _file_or_422(data)
        if not text and not file:
            raise HTTPException(422, "Напишите текст или прикрепите файл")
        rows = db.bracket_rows()
        row = next((x for x in rows if x["id"] == match_id), None)
        if row is None or row["team_a"] is None or row["team_b"] is None:
            raise HTTPException(409, "В матче ещё нет обеих команд")
        teams_by_id = {x["id"]: x for x in db.list_teams()}
        no = sorted(rows, key=lambda x: (x["round"], x["slot"])).index(row) + 1
        msgs = []
        for side in ("team_a", "team_b"):
            team = teams_by_id[row[side]]
            msgs.append((team["tg_id"], tr(team.get("lang"), "match_message", no=no, a=row["team_a_name"],
                                           b=row["team_b_name"], text=text), None))
        db.audit_add(admin["login"], "сообщение командам матча",
                     f"#{no}: {text[:200] or '—'}" + (f" + файл {file['name']}" if file else ""))
        bg.add_task(_deliver_any, msgs, file, admin["login"], f"сообщение матча #{no}: итог")
        return {"ok": True}

    @r.post(base + "/api/matches/{match_id}/lobby")
    def match_lobby(data: LobbyIn, match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        send_at = _time_or_422(data.send_at)
        db.match_lobby(match_id, data.code, data.referee, send_at)
        db.audit_add(admin["login"], "лобби" if (data.code or "").strip() else "снял лобби", _match_label(match_id))
        on_change()
        return shape_bracket(db.bracket_rows(), "locked")

    @r.post(base + "/api/matches/{match_id}/resend")
    def match_resend(data: ResendIn, match_id: int = Path(ge=1, le=2**62), admin: dict = Depends(me)):
        db.match_resend(match_id, data.kind)
        on_change()
        return shape_bracket(db.bracket_rows(), "locked")

    return r
