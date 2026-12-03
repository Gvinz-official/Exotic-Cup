"""Доступ к Neon. Соединение на каждый запрос (без пула), чтобы база могла засыпать.
Вся логика — в функциях schema.sql, здесь только их вызовы с параметрами."""
import logging
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DATABASE_URL = os.environ.get("DATABASE_URL", "")

log = logging.getLogger("exotic.db")

_CODES = {"EC001": 409, "EC002": 409, "EC003": 409, "EC004": 422}


class DbError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _connect():
    if not DATABASE_URL:
        log.error("Neon: переменная DATABASE_URL не задана")
        raise DbError(503, "База данных не настроена")
    kwargs = {} if "sslmode=" in DATABASE_URL else {"sslmode": "require"}
    try:
        return psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=15, prepare_threshold=None,
                               row_factory=dict_row, **kwargs)
    except psycopg.OperationalError as exc:
        log.error("Neon: не удалось подключиться: %s", str(exc).strip())
        raise DbError(503, "База данных недоступна, попробуйте через минуту") from exc


def _call(sql: str, params: tuple = ()) -> list[dict]:
    with _connect() as conn:
        try:
            return conn.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            code = getattr(exc, "sqlstate", None)
            if code in _CODES:
                raise DbError(_CODES[code], exc.diag.message_primary or "Ошибка") from exc
            if code == "23505":
                raise DbError(409, "Такая команда уже зарегистрирована") from exc
            if code == "23514":
                raise DbError(422, "Проверьте длину названия, имени капитана и контакта") from exc
            log.error("Neon: ошибка запроса %s: %s", code, str(exc).strip())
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


def set_max(n: int) -> int:
    return _call("SELECT set_max_teams(%s) AS n", (n,))[0]["n"]
