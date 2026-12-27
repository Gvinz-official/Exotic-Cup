"""Время турнира — Ташкент (UTC+5, без перехода на летнее время)."""
from datetime import datetime, timedelta, timezone

TASHKENT = timezone(timedelta(hours=5))
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]


MONTHS_UZ = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
             "sentabr", "oktabr", "noyabr", "dekabr"]


def fmt_time(ts: datetime, lang: str = "ru") -> str:
    t = ts.astimezone(TASHKENT)
    if lang == "uz":
        return f"{t.day}-{MONTHS_UZ[t.month - 1]}, {t:%H:%M}"
    return f"{t.day} {MONTHS[t.month - 1]}, {t:%H:%M}"


def parse_local(value: str | None) -> datetime | None:
    """'2026-12-05T21:40' (по Ташкенту, из <input type=datetime-local>) → aware datetime. Пусто → None."""
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if not 2000 <= dt.year <= 2100:
        raise ValueError("date out of range")
    return dt.replace(tzinfo=TASHKENT) if dt.tzinfo is None else dt


def to_local_input(ts: datetime | None) -> str:
    return ts.astimezone(TASHKENT).strftime("%Y-%m-%dT%H:%M") if ts else ""
