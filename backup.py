"""Архив турнира в CSV (команды + результаты) и ночная копия в Telegram-чат админов."""
import asyncio
import csv
import io
import logging
from datetime import datetime, timedelta, timezone

from bracket import round_title
from sheets import HEADERS, team_to_row
from tz import TASHKENT

log = logging.getLogger("exotic.backup")


def csv_safe(v) -> str:
    """Не даём Excel/Sheets выполнить формулу из названия команды или ника."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def archive_csv(teams: list[dict], rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(HEADERS)
    for t in teams:
        w.writerow([csv_safe(v) for v in team_to_row(t)])
    if rows:
        total = max(x["round"] for x in rows)
        w.writerow([])
        w.writerow(["Матч", "Раунд", "Команда A", "Команда B", "Победитель", "Техническое", "Время"])
        for no, x in enumerate(sorted(rows, key=lambda y: (y["round"], y["slot"])), 1):
            win = ""
            if x["winner"] is not None:
                win = x["team_a_name"] if x["winner"] == x["team_a"] else x["team_b_name"]
            starts = x["starts_at"].astimezone(TASHKENT).strftime("%d.%m.%Y %H:%M") if x.get("starts_at") else ""
            w.writerow([csv_safe(v) for v in (no, round_title(x["round"], total, x.get("slot", 0)), x["team_a_name"] or "",
                                              x["team_b_name"] or "", win or "", "да" if x.get("technical") else "",
                                              starts)])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def next_run(now: datetime, hour: int = 4) -> datetime:
    """Ближайшие hour:00 по Ташкенту строго после now."""
    local = now.astimezone(TASHKENT)
    run = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    return run if run > local else run + timedelta(days=1)


def backup_caption(teams: int, matches: int, at: datetime) -> str:
    return f"🗂 Ночная копия Exotic Cup на {at.astimezone(TASHKENT):%d.%m.%Y %H:%M}: команд {teams}, матчей {matches}."


async def run(store, send_document, chat_ids: list[str], hour: int = 4,
              clock=lambda: datetime.now(timezone.utc)) -> None:
    """Раз в сутки: база просыпается один раз, копия уходит в чаты админов (если есть команды)."""
    if not chat_ids:
        log.info("Ночная копия выключена: не задан ADMIN_CHAT_ID")
        return
    while True:
        at = next_run(clock(), hour)
        await asyncio.sleep(max(1.0, (at - clock()).total_seconds()))
        try:
            teams, rows = await asyncio.to_thread(lambda: (store.list_teams(), store.bracket_rows()))
            if not teams:
                continue
            data = archive_csv(teams, rows)
            name = f"exotic-cup-{at.astimezone(TASHKENT):%Y-%m-%d}.csv"
            caption = backup_caption(len(teams), len(rows), at)
            for chat in chat_ids:
                await asyncio.to_thread(send_document, chat, name, data, caption)
        except Exception:
            log.exception("Ночная копия не отправлена")
