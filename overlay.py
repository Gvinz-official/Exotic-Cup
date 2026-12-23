"""Read-only данные для оверлея трансляции: названия команд и ники. Без контактов, Telegram и игровых ID."""
import hmac

from bracket import round_title
from roster import LANES
from tz import fmt_time

_LANE_NAMES = dict(LANES)
MIN_KEY = 24


def _team(t: dict) -> dict:
    players = t.get("players") or {}
    return {
        "place": t["place"],
        "name": t["team_name"],
        "captain": t["captain"],
        "players": [{"lane": p.get("lane"), "lane_name": _LANE_NAMES.get(p.get("lane"), ""), "nick": p.get("nick")}
                    for p in players.get("main", [])],
        "subs": [{"nick": p.get("nick")} for p in players.get("subs", [])],
    }


def overlay_payload(teams: list[dict]) -> dict:
    out = [_team(t) for t in teams]
    return {"count": len(out), "teams": out}


def matches_payload(rows: list[dict], teams: list[dict], state: str) -> dict:
    """Готовые к игре пары закреплённой сетки (обе команды известны, победителя нет):
    сначала по назначенному времени, потом по номеру матча. Синие — команда A, красные — B."""
    if state != "locked" or not rows:
        return {"state": state, "matches": []}
    by_id = {t["id"]: t for t in teams}
    total = max(r["round"] for r in rows)
    numbers = {r["id"]: i + 1 for i, r in enumerate(sorted(rows, key=lambda x: (x["round"], x["slot"])))}
    ready = [r for r in rows if r["team_a"] in by_id and r["team_b"] in by_id and r["winner"] is None]
    ready.sort(key=lambda r: (r["starts_at"] is None, r["starts_at"] or 0, numbers[r["id"]]))
    return {"state": state, "matches": [{
        "no": numbers[r["id"]],
        "round": round_title(r["round"], total, r.get("slot", 0)),
        "starts": fmt_time(r["starts_at"]) if r.get("starts_at") else None,
        "blue": _team(by_id[r["team_a"]]),
        "red": _team(by_id[r["team_b"]]),
    } for r in ready]}


def key_ok(expected: str | None, headers) -> bool:
    """Ключ из `Authorization: Bearer <ключ>` или `X-Overlay-Key`. Пустой или короткий ключ — адрес выключен."""
    if not expected or len(expected) < MIN_KEY:
        return False
    auth = headers.get("authorization") or ""
    got = auth[7:].strip() if auth.lower().startswith("bearer ") else (headers.get("x-overlay-key") or "").strip()
    return hmac.compare_digest(got.encode("utf-8", "replace"), expected.encode())
