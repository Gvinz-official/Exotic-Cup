"""HTTP-маршруты админки. Монтируются под секретным ADMIN_PATH, cookie живут только на этом пути."""
import csv
import io
from typing import NoReturn

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

import db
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


class LimitIn(BaseModel):
    max_teams: int = Field(ge=1, le=1000)


def _csv_safe(v) -> str:
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def create_router(base: str, svc: AdminService, sheets, mirror_all, cookie_secure: bool) -> APIRouter:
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

    def owner(admin: dict = Depends(me)) -> dict:
        if not admin["is_owner"]:
            raise HTTPException(403, "Это может только главный администратор")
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
        return {k: admin[k] for k in ("id", "login", "is_owner", "twofa", "tg_chat_id")}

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
    def list_admins(actor: dict = Depends(owner)):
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
            svc.update_admin(actor, admin_id, data.login, data.password, data.active, data.reset_2fa)
        except AuthError as exc:
            fail(exc)
        return {"ok": True}

    @r.delete(base + "/api/admins/{admin_id}")
    def delete_admin(admin_id: int = Path(ge=1, le=2**62), actor: dict = Depends(owner)):
        try:
            svc.delete_admin(actor, admin_id)
        except AuthError as exc:
            fail(exc)
        return {"ok": True}

    @r.get(base + "/api/audit")
    def audit(actor: dict = Depends(owner)):
        try:
            return {"entries": svc.audit_log(actor)}
        except AuthError as exc:
            fail(exc)

    # ---------- команды ----------

    @r.get(base + "/api/teams")
    def teams(admin: dict = Depends(me)):
        st = db.status()
        return {"taken": st["taken"], "max_teams": st["max_teams"], "teams": db.list_teams(),
                "sheets": sheets.enabled}

    @r.post(base + "/api/limit")
    def set_limit(data: LimitIn, admin: dict = Depends(me)):
        old = db.status()["max_teams"]
        new = db.set_max(data.max_teams)
        db.audit_add(admin["login"], "лимит команд", f"{old} → {new}")
        return {"max_teams": new}

    @r.delete(base + "/api/teams/{team_id}")
    def delete_team(bg: BackgroundTasks, team_id: int = Path(ge=1, le=2**62),
                    admin: dict = Depends(me)):
        name = next((t["team_name"] for t in db.list_teams() if t["id"] == team_id), None)
        if db.delete(team_id) is None:
            raise HTTPException(404, "Команда не найдена")
        db.audit_add(admin["login"], "удалил команду", name or f"#{team_id}")
        bg.add_task(mirror_all)
        return {"ok": True}

    @r.post(base + "/api/resync")
    def resync(admin: dict = Depends(me)):
        if not sheets.enabled:
            raise HTTPException(503, "Google Таблица не настроена")
        if not mirror_all():
            raise HTTPException(502, "Google не ответил, попробуйте позже")
        return {"ok": True}

    @r.get(base + "/api/export.csv")
    def export(admin: dict = Depends(me)):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(HEADERS)
        for t in db.list_teams():
            w.writerow([_csv_safe(v) for v in team_to_row(t)])
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="exotic-cup-teams.csv"'})

    return r
