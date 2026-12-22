"""Вход в админку, подтверждение кодом из Telegram и управление админами.
Не зависит от FastAPI: store — модуль db (или подделка в тестах), send_code — отправка в Telegram."""
import logging
from typing import Callable

from auth import (DUMMY_HASH, code_digest, gen_code, hash_password, make_token, read_token,
                  validate_login, validate_password, verify_password)
from security import LoginLimiter

log = logging.getLogger("exotic.admin")

SESSION_TTL = 12 * 3600
CODE_TTL = 300
BAD_LOGIN = "Неверный логин или пароль"


class AuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class AdminService:
    def __init__(self, store, secret: str, send_code: Callable[[int, str, str], bool]):
        self.store, self.secret, self.send_code = store, secret, send_code
        # Жёсткая блокировка — по паре логин+IP (5 ошибок). По одному логину — 30 ошибок со всех IP,
        # чтобы подделкой IP нельзя было перебирать пароль, но и запереть админа было дорого.
        self.pair_limiter = LoginLimiter(max_fails=5, window=900)
        self.login_limiter = LoginLimiter(max_fails=30, window=900)
        self.global_limiter = LoginLimiter(max_fails=1000, window=900)
        self.send_limiter = LoginLimiter(max_fails=5, window=900)

    # ---------- вспомогательное ----------

    def _store(self, fn, *args):
        """Ошибки базы (DbError: status, message) превращаются в AuthError."""
        try:
            return fn(*args)
        except AuthError:
            raise
        except Exception as exc:
            if hasattr(exc, "status") and hasattr(exc, "message"):
                raise AuthError(getattr(exc, "status"), getattr(exc, "message")) from exc
            raise

    def _session(self, admin: dict) -> str:
        return make_token(self.secret, "session", admin["id"], admin["session_version"], SESSION_TTL)

    def _require_owner(self, actor: dict) -> None:
        if not actor.get("is_owner"):
            raise AuthError(403, "Это может только главный администратор")

    def _require_senior(self, actor: dict) -> None:
        """Главный или старший: журнал, список админов (только чтение), завершение турнира."""
        if not (actor.get("is_owner") or actor.get("is_senior")):
            raise AuthError(403, "Это может только главный или старший администратор")

    def _audit(self, actor: dict | str, action: str, details: str = "") -> None:
        name = actor if isinstance(actor, str) else actor["login"]
        try:
            self.store.audit_add(name, action, details)
        except Exception:
            log.exception("Журнал недоступен")

    # ---------- главный админ из переменных окружения ----------

    def ensure_owner(self, login: str | None, password: str | None,
                     reset_2fa: bool, reset_password: bool) -> bool:
        if not login or not password:
            log.info("OWNER_LOGIN/OWNER_PASSWORD не заданы: главный админ не создаётся и не сбрасывается")
            return False
        try:
            login = validate_login(login or "")
            password = validate_password(password or "")
        except ValueError as exc:
            log.warning("Главный админ не создан: %s (OWNER_LOGIN / OWNER_PASSWORD)", exc)
            return False
        self._store(self.store.admin_bootstrap, login, hash_password(password), reset_2fa,
                    reset_password)
        if reset_2fa or reset_password:
            log.warning("Аварийный сброс главного админа выполнен. Удалите OWNER_RESET_* в Render.")
        return True

    # ---------- вход ----------

    def login(self, login: str, password: str, ip: str) -> tuple[str, str]:
        """('session', токен) или ('code', билет на ввод кода)."""
        key = (login or "").strip().lower()[:64]
        pair = f"{key}|{ip}"
        if (self.pair_limiter.blocked(pair) or self.login_limiter.blocked(key)
                or self.global_limiter.blocked("*")):
            raise AuthError(429, "Слишком много попыток. Подождите 15 минут")
        try:
            row = self._store(self.store.admin_by_login, validate_login(login))
        except ValueError:
            row = None
        ok = verify_password(password or "", row["pw_hash"] if row else DUMMY_HASH)
        if not (row and ok and row["active"]):
            self.pair_limiter.fail(pair)
            self.login_limiter.fail(key)
            self.global_limiter.fail("*")
            raise AuthError(401, BAD_LOGIN)
        self.pair_limiter.reset(pair)
        if row["twofa"]:
            if not row["tg_chat_id"]:
                raise AuthError(503, "Вход с кодом включён без чата. Попросите главного админа сбросить его")
            self._spend_send(row["id"])
            code = gen_code()
            self._store(self.store.code_issue, row["id"], "login", code_digest(self.secret, code),
                        None, CODE_TTL)
            if not self.send_code(row["tg_chat_id"], code, "login"):
                raise AuthError(502, "Не удалось отправить код в Telegram. Попробуйте ещё раз")
            return "code", make_token(self.secret, "2fa", row["id"], row["session_version"], CODE_TTL)
        self._audit(row["login"], "вход")
        return "session", self._session(row)

    def _spend_send(self, admin_id: int) -> None:
        key = str(admin_id)
        if self.send_limiter.blocked(key):
            raise AuthError(429, "Слишком много кодов подряд. Подождите 15 минут")
        self.send_limiter.fail(key)

    def verify(self, ticket: str | None, code: str) -> str:
        parsed = read_token(self.secret, "2fa", ticket)
        if not parsed:
            raise AuthError(401, "Время на ввод кода вышло, войдите заново")
        admin_id, version = parsed
        res = self._store(self.store.code_check, admin_id, "login", code_digest(self.secret, code))
        if res["status"] == "wrong":
            raise AuthError(401, "Неверный код")
        if res["status"] == "exhausted":
            raise AuthError(429, "Слишком много неверных кодов, войдите заново")
        if res["status"] != "ok":
            raise AuthError(401, "Код истёк, войдите заново")
        admin = self._store(self.store.admin_by_id, admin_id)
        if not admin or not admin["active"] or admin["session_version"] != version:
            raise AuthError(401, "Войдите заново")
        self._audit(admin, "вход", "с кодом из Telegram")
        return self._session(admin)

    def current(self, session: str | None) -> dict:
        parsed = read_token(self.secret, "session", session)
        if not parsed:
            raise AuthError(401, "Войдите заново")
        admin = self._store(self.store.admin_by_id, parsed[0])
        if not admin or not admin["active"] or admin["session_version"] != parsed[1]:
            raise AuthError(401, "Войдите заново")
        return admin

    def logout(self, admin: dict) -> None:
        self._store(self.store.admin_logout, admin["id"])

    # ---------- свой профиль ----------

    def _check_own_password(self, admin: dict, password: str) -> None:
        row = self._store(self.store.admin_by_login, admin["login"])
        if not row or not verify_password(password or "", row["pw_hash"]):
            raise AuthError(403, "Неверный текущий пароль")

    def change_password(self, admin: dict, current: str, new: str) -> str:
        self._check_own_password(admin, current)
        try:
            new = validate_password(new)
        except ValueError as exc:
            raise AuthError(422, str(exc))
        self._store(self.store.admin_set_password, admin["id"], hash_password(new))
        self._audit(admin, "смена пароля")
        return self._session(self._store(self.store.admin_by_id, admin["id"]))

    def twofa_start(self, admin: dict, chat_id: int, password: str) -> None:
        if not isinstance(chat_id, int) or not 0 < chat_id < 10 ** 15:
            raise AuthError(422, "Chat id — положительное число из @userinfobot")
        self._check_own_password(admin, password)
        self._spend_send(admin["id"])
        code = gen_code()
        self._store(self.store.code_issue, admin["id"], "enable", code_digest(self.secret, code),
                    chat_id, CODE_TTL)
        if not self.send_code(chat_id, code, "enable"):
            raise AuthError(502, "Бот не смог написать в этот чат. Нажмите /start в боте "
                                 "и проверьте chat id")

    def twofa_confirm(self, admin: dict, code: str) -> str:
        res = self._store(self.store.code_check, admin["id"], "enable",
                          code_digest(self.secret, code))
        if res["status"] == "wrong":
            raise AuthError(401, "Неверный код")
        if res["status"] != "ok":
            raise AuthError(401, "Код истёк, запросите новый")
        self._store(self.store.admin_set_2fa, admin["id"], True, res["chat_id"])
        self._audit(admin, "включил вход с кодом")
        return self._session(self._store(self.store.admin_by_id, admin["id"]))

    def twofa_disable(self, admin: dict, password: str) -> str:
        self._check_own_password(admin, password)
        self._store(self.store.admin_set_2fa, admin["id"], False, None)
        self._audit(admin, "выключил вход с кодом")
        return self._session(self._store(self.store.admin_by_id, admin["id"]))

    # ---------- управление админами (только главный) ----------

    def list_admins(self, actor: dict) -> list[dict]:
        self._require_senior(actor)
        return self._store(self.store.admin_list)

    def create_admin(self, actor: dict, login: str, password: str) -> int:
        self._require_owner(actor)
        try:
            login, password = validate_login(login), validate_password(password)
        except ValueError as exc:
            raise AuthError(422, str(exc))
        new_id = self._store(self.store.admin_create, actor["id"], login, hash_password(password))
        self._audit(actor, "добавил админа", login)
        return new_id

    def update_admin(self, actor: dict, admin_id: int, login: str | None = None,
                     password: str | None = None, active: bool | None = None,
                     reset_2fa: bool | None = None) -> None:
        self._require_owner(actor)
        if admin_id == actor["id"] and active is False:
            raise AuthError(409, "Нельзя отключить самого себя")
        try:
            login = validate_login(login) if login else None
            pw_hash = hash_password(validate_password(password)) if password else None
        except ValueError as exc:
            raise AuthError(422, str(exc))
        self._store(self.store.admin_update, actor["id"], admin_id, login, pw_hash, active,
                    bool(reset_2fa))
        changes = [x for x, on in (("логин", login), ("пароль", pw_hash),
                                   ("включён" if active else "отключён", active is not None),
                                   ("сброс входа с кодом", reset_2fa)) if on]
        self._audit(actor, "изменил админа", f"#{admin_id}: {', '.join(changes)}")

    def delete_admin(self, actor: dict, admin_id: int) -> None:
        self._require_owner(actor)
        if admin_id == actor["id"]:
            raise AuthError(409, "Нельзя удалить самого себя")
        self._store(self.store.admin_delete, actor["id"], admin_id)
        self._audit(actor, "удалил админа", f"#{admin_id}")

    def audit_log(self, actor: dict) -> list[dict]:
        self._require_senior(actor)
        return self._store(self.store.audit_list, 200)
