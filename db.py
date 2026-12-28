"""Доступ к Neon. Соединение на каждый запрос (без пула), чтобы база могла засыпать.
Вся логика — в функциях schema.sql, здесь только их вызовы с параметрами."""
import logging
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DATABASE_URL = os.environ.get("DATABASE_URL", "")

log = logging.getLogger("exotic.db")

_CODES = {"EC001": 409, "EC002": 409, "EC003": 409, "EC004": 422, "EC005": 404, "EC006": 409, "EC007": 409, "EC008": 409, "EC038": 422,
          "EC020": 403, "EC021": 409, "EC022": 409, "EC023": 404,
          "EC030": 409, "EC031": 409, "EC032": 409, "EC033": 409, "EC034": 409, "EC035": 409,
          "EC036": 409, "EC037": 409, "EC040": 422, "EC041": 422,
          "EC042": 409, "EC043": 409, "EC044": 409, "EC045": 422}


class DbError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def _connect():
    if not DATABASE_URL:
        log.error("Neon: переменная DATABASE_URL не задана")
        raise DbError(503, "База данных не настроена")
    kwargs = {} if "sslmode=" in DATABASE_URL else {"sslmode": "require"}
    try:
        return psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=15, prepare_threshold=None,
                               row_factory=dict_row, **kwargs)
    except psycopg.OperationalError as exc:
        # Текст ошибки подключения не содержит пароля (libpq его не выводит), но обрезаем на всякий случай
        log.error("Neon: не удалось подключиться: %s", str(exc).strip().splitlines()[0][:300])
        raise DbError(503, "База данных недоступна, попробуйте через минуту") from exc
    except psycopg.Error as exc:
        log.error("Neon: неверная строка DATABASE_URL (%s)", type(exc).__name__)
        raise DbError(503, "База данных не настроена") from exc


def _call(sql: str, params: tuple = ()) -> list[dict]:
    with _connect() as conn:
        try:
            return conn.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            code = getattr(exc, "sqlstate", None)
            if code in _CODES:
                raise DbError(_CODES[code], exc.diag.message_primary or "Ошибка", code) from exc
            if code == "23505":
                raise DbError(409, "Такая команда уже зарегистрирована") from exc
            if code == "23514":
                raise DbError(422, "Проверьте длину названия, имени капитана и контакта") from exc
            # Только код и главное сообщение: в DETAIL Postgres может быть содержимое строки (хэши, данные)
            log.error("Neon: ошибка запроса %s: %s", code, getattr(exc.diag, "message_primary", ""))
            if isinstance(exc, psycopg.OperationalError):
                raise DbError(503, "База данных недоступна, попробуйте через минуту") from exc
            raise


def register(team_name: str, captain: str, contact: str, players: dict,
             tg_id: int, tg_username: str | None) -> dict:
    return _call("SELECT * FROM register_team(%s, %s, %s, %s, %s, %s)",
                 (team_name, captain, contact, Jsonb(players), tg_id, tg_username or ""))[0]


def status() -> dict:
    return _call("SELECT * FROM tournament_status()")[0]


def list_teams() -> list[dict]:
    return _call("SELECT * FROM list_teams()")


def team_by_tg(tg_id: int) -> dict | None:
    rows = _call("SELECT * FROM list_teams() WHERE tg_id = %s", (tg_id,))
    return rows[0] if rows else None


def delete(team_id: int) -> int | None:
    return _call("SELECT delete_team(%s) AS tg_id", (team_id,))[0]["tg_id"]


def update_roster(team_id: int, players: dict) -> dict | None:
    """Новый состав; вернёт {team_name, tg_id} для сообщения капитану."""
    return _one(_call("SELECT * FROM update_team_roster(%s, %s)", (team_id, Jsonb(players))))


def set_max(n: int) -> int:
    return _call("SELECT set_max_teams(%s) AS n", (n,))[0]["n"]


# ---------- Администраторы ----------

def _one(rows: list[dict]) -> dict | None:
    return rows[0] if rows else None


def admin_bootstrap(login: str, pw_hash: str, reset_2fa: bool, reset_password: bool) -> None:
    _call("SELECT admin_bootstrap(%s, %s, %s, %s)", (login, pw_hash, reset_2fa, reset_password))


def admin_by_login(login: str) -> dict | None:
    return _one(_call("SELECT * FROM admin_by_login(%s)", (login,)))


def admin_by_id(admin_id: int) -> dict | None:
    return _one(_call("SELECT * FROM admin_by_id(%s)", (admin_id,)))


def admin_list() -> list[dict]:
    return _call("SELECT * FROM admin_list()")


def admin_create(actor: int, login: str, pw_hash: str) -> int:
    return _call("SELECT admin_create(%s, %s, %s) AS id", (actor, login, pw_hash))[0]["id"]


def admin_update(actor: int, admin_id: int, login: str | None, pw_hash: str | None,
                 active: bool | None, reset_2fa: bool | None) -> None:
    _call("SELECT admin_update(%s, %s, %s, %s, %s, %s)",
          (actor, admin_id, login, pw_hash, active, reset_2fa))


def admin_delete(actor: int, admin_id: int) -> None:
    _call("SELECT admin_delete(%s, %s)", (actor, admin_id))


def admin_set_password(admin_id: int, pw_hash: str) -> None:
    _call("SELECT admin_set_password(%s, %s)", (admin_id, pw_hash))


def admin_set_2fa(admin_id: int, enabled: bool, chat_id: int | None) -> None:
    _call("SELECT admin_set_2fa(%s, %s, %s)", (admin_id, enabled, chat_id))


def admin_logout(admin_id: int) -> None:
    _call("SELECT admin_logout(%s)", (admin_id,))


def code_issue(admin_id: int, purpose: str, code_hash: str, chat_id: int | None, ttl: int) -> None:
    _call("SELECT code_issue(%s, %s, %s, %s, %s)", (admin_id, purpose, code_hash, chat_id, ttl))


def code_check(admin_id: int, purpose: str, code_hash: str) -> dict:
    """{'status': ok|wrong|exhausted|missing, 'chat_id': int|None}"""
    return _call("SELECT * FROM code_check(%s, %s, %s)", (admin_id, purpose, code_hash))[0]


def audit_add(actor: str, action: str, details: str = "") -> None:
    try:
        _call("SELECT audit_add(%s, %s, %s)", (actor, action, details))
    except Exception:
        log.exception("Не удалось записать в журнал: %s %s", actor, action)


def audit_list(limit: int = 200) -> list[dict]:
    return _call("SELECT * FROM audit_list(%s)", (limit,))


# ---------- Регистрация и сетка ----------

def info() -> dict:
    """taken, max_teams, registration_open, bracket_state"""
    return _call("SELECT * FROM tournament_info()")[0]


def set_registration(is_open: bool) -> str:
    return _call("SELECT set_registration(%s) AS state", (is_open,))[0]["state"]


def bracket_build() -> None:
    _call("SELECT bracket_build()")


def bracket_lock(token: str) -> None:
    _call("SELECT bracket_lock(%s)", (token,))


def bracket_rows() -> list[dict]:
    return _call("SELECT * FROM bracket_full()")


def match_win(match_id: int, team_id: int, technical: bool = False) -> None:
    _call("SELECT match_win(%s, %s, %s)", (match_id, team_id, technical))


def match_undo(match_id: int) -> None:
    _call("SELECT match_undo(%s)", (match_id,))


def registrations_by_day(days: int = 14) -> list[dict]:
    return _call("SELECT * FROM registrations_by_day(%s)", (days,))


# ---------- Каналы и уведомления ----------

def get_settings() -> dict:
    return _call("SELECT * FROM get_settings()")[0]


def set_setting(key: str, value: str) -> None:
    _call("SELECT set_setting(%s, %s)", (key, value))


def match_schedule(match_id: int, starts_at) -> None:
    _call("SELECT match_schedule(%s, %s)", (match_id, starts_at))


def match_lobby(match_id: int, code: str | None, referee: str | None, send_at) -> None:
    _call("SELECT match_lobby(%s, %s, %s, %s)", (match_id, code, referee, send_at))


def match_resend(match_id: int, kind: str) -> None:
    _call("SELECT match_resend(%s, %s)", (match_id, kind))


def notify_queue() -> list[dict]:
    return _call("SELECT * FROM notify_queue()")


def notify_mark(match_id: int, kind: str, status: str, fp: str | None) -> None:
    """Отметка пишется, только если сообщение всё ещё о том же (fp — отпечаток из очереди)."""
    _call("SELECT notify_mark(%s, %s, %s, %s)", (match_id, kind, status, fp))


# ---------- чек-ин, запросы замены, завершение турнира ----------

def checkin_start() -> None:
    _call("SELECT checkin_start()")


def checkin_stop() -> None:
    _call("SELECT checkin_stop()")


def team_checkin(tg_id: int) -> str:
    return _call("SELECT team_checkin(%s) AS name", (tg_id,))[0]["name"]


def roster_request_put(tg_id: int, note: str) -> str:
    return _call("SELECT roster_request_put(%s, %s) AS name", (tg_id, note))[0]["name"]


def roster_request_mine(tg_id: int) -> dict | None:
    return _one(_call("SELECT * FROM roster_request_mine(%s)", (tg_id,)))


def roster_request_list() -> list[dict]:
    return _call("SELECT * FROM roster_request_list()")


def roster_request_close(team_id: int) -> dict | None:
    return _one(_call("SELECT * FROM roster_request_close(%s)", (team_id,)))


def tournament_reset(actor_id: int, archive: dict | None = None) -> None:
    """Очищает турнир; если передан archive, сначала сохраняет итоги в архив (в той же транзакции)."""
    _call("SELECT tournament_reset(%s, %s)", (actor_id, Jsonb(archive) if archive is not None else None))


# ---------- судья, заметки, лист ожидания, напоминания админам ----------

def admin_set_role(actor_id: int, admin_id: int, role: str) -> None:
    _call("SELECT admin_set_role(%s, %s, %s)", (actor_id, admin_id, role))


def team_notes() -> dict[int, str]:
    return {r["team_id"]: r["note"] for r in _call("SELECT * FROM team_notes()")}


def set_team_note(team_id: int, note: str) -> None:
    _call("SELECT set_team_note(%s, %s)", (team_id, note))


def waitlist_count() -> int:
    return _call("SELECT waitlist_count() AS n")[0]["n"]


def waitlist_join(team_name: str, captain: str, contact: str, players: dict,
                  tg_id: int, tg_username: str | None) -> int:
    return _call("SELECT waitlist_join(%s, %s, %s, %s, %s, %s) AS pos",
                 (team_name, captain, contact, Jsonb(players), tg_id, tg_username or ""))[0]["pos"]


def waitlist_list() -> list[dict]:
    return _call("SELECT * FROM waitlist_list()")


def waitlist_mine(tg_id: int) -> dict | None:
    return _one(_call("SELECT * FROM waitlist_mine(%s)", (tg_id,)))


def waitlist_promote(entry_id: int) -> dict:
    return _call("SELECT * FROM waitlist_promote(%s)", (entry_id,))[0]


def waitlist_remove(entry_id: int) -> dict:
    return _call("SELECT * FROM waitlist_remove(%s)", (entry_id,))[0]


def admin_alert_queue() -> list[dict]:
    return _call("SELECT * FROM admin_alert_queue()")


def admin_alert_mark(match_id: int, kind: str, fp: str) -> None:
    _call("SELECT admin_alert_mark(%s, %s, %s)", (match_id, kind, fp))


def match_score(match_id: int, score_a: int, score_b: int) -> None:
    _call("SELECT match_score(%s, %s, %s)", (match_id, score_a, score_b))


def match_post_set(match_id: int, ref: str) -> None:
    _call("SELECT match_post_set(%s, %s)", (match_id, ref))


def channel_stats_put(channel: str, members: int) -> None:
    _call("SELECT channel_stats_put(%s, %s)", (channel, members))


def channel_stats_list(channel: str, days: int = 30) -> list[dict]:
    return _call("SELECT * FROM channel_stats_list(%s, %s)", (channel, days))


# ---------- язык, тексты, архив ----------

def team_set_lang(tg_id: int, lang: str) -> None:
    _call("SELECT team_set_lang(%s, %s)", (tg_id, lang))


def get_texts() -> dict:
    """rules_ru, rules_uz, prize_1..3, podium_ref (пустая строка, если не задано)."""
    return _call("SELECT * FROM get_texts()")[0]


def archive_list() -> list[dict]:
    return _call("SELECT * FROM archive_list()")


def archive_get(archive_id: int) -> dict | None:
    rows = _call("SELECT * FROM archive_get(%s)", (archive_id,))
    return rows[0] if rows else None


def lang_of(tg_id: int) -> str:
    return _call("SELECT lang_of(%s) AS lang", (tg_id,))[0]["lang"]


# ---------- заявки капитанов ----------

def report_put(tg_id: int, kind: str, match_id: int, my: int | None, op: int | None, note: str, files: int) -> dict:
    return _call("SELECT * FROM report_put(%s, %s, %s, %s, %s, %s, %s)", (tg_id, kind, match_id, my, op, note, files))[0]


def report_list() -> list[dict]:
    return _call("SELECT * FROM report_list()")


def report_close(report_id: int, status: str) -> dict:
    return _call("SELECT * FROM report_close(%s, %s)", (report_id, status))[0]


def get_rules_file() -> dict | None:
    """Файл регламента в Telegram: {file_id, name, date} или None."""
    raw = _call("SELECT get_rules_file() AS v")[0]["v"] or ""
    parts = raw.split("|", 2)
    return {"file_id": parts[0], "name": parts[1], "date": parts[2]} if len(parts) == 3 and parts[0] else None


def admin_by_tg(tg_id: int) -> dict | None:
    rows = _call("SELECT * FROM admin_by_tg(%s)", (tg_id,))
    return rows[0] if rows else None


# ---------- отложенные посты ----------

def sched_add(at, body: str, file_id: str | None, photo: bool, name: str | None, author: str) -> int:
    return _call("SELECT sched_add(%s, %s, %s, %s, %s, %s) AS id", (at, body, file_id, photo, name, author))[0]["id"]


def sched_list() -> list[dict]:
    return _call("SELECT * FROM sched_list()")


def sched_cancel(post_id: int) -> None:
    _call("SELECT sched_cancel(%s)", (post_id,))


def sched_take_due() -> list[dict]:
    return _call("SELECT * FROM sched_take_due()")


def sched_done(post_id: int, ok: bool) -> None:
    _call("SELECT sched_done(%s, %s)", (post_id, ok))


def sched_next():
    return _call("SELECT sched_next() AS at")[0]["at"]


def get_captain_group() -> str:
    return _call("SELECT get_captain_group() AS v")[0]["v"] or ""


def team_group_mark(team_id: int, mark: str | None) -> None:
    _call("SELECT team_group_mark(%s, %s)", (team_id, mark))


def group_marks() -> dict:
    return {r["team_id"]: r["mark"] for r in _call("SELECT * FROM group_marks()")}
