"""Read-only данные для оверлея трансляции: названия команд и ники. Без контактов, Telegram и игровых ID."""
import hmac

from roster import LANES

_LANE_NAMES = dict(LANES)
MIN_KEY = 24


def overlay_payload(teams: list[dict]) -> dict:
    out = []
    for t in teams:
        players = t.get("players") or {}
        out.append({
            "place": t["place"],
            "name": t["team_name"],
            "captain": t["captain"],
            "players": [{"lane": p.get("lane"), "lane_name": _LANE_NAMES.get(p.get("lane"), ""), "nick": p.get("nick")}
                        for p in players.get("main", [])],
            "subs": [{"nick": p.get("nick")} for p in players.get("subs", [])],
        })
    return {"count": len(out), "teams": out}


def key_ok(expected: str | None, headers) -> bool:
    """Ключ из `Authorization: Bearer <ключ>` или `X-Overlay-Key`. Пустой или короткий ключ — адрес выключен."""
    if not expected or len(expected) < MIN_KEY:
        return False
    auth = headers.get("authorization") or ""
    got = auth[7:].strip() if auth.lower().startswith("bearer ") else (headers.get("x-overlay-key") or "").strip()
    return hmac.compare_digest(got.encode("utf-8", "replace"), expected.encode())
