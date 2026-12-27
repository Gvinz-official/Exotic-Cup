"""Архив прошедших турниров: что сохраняем при завершении и как показываем потом."""
from bracket import shape_bracket

MATCH_FIELDS = ("id", "round", "slot", "team_a", "team_b", "team_a_name", "team_b_name",
                "winner", "technical", "score_a", "score_b")


def champion_nicks(teams: list[dict], champion: str | None) -> list[str]:
    team = next((t for t in teams if champion and t["team_name"] == champion), None)
    return [p["nick"] for p in team["players"].get("main", [])] if team else []


def build_archive(title: str, teams: list[dict], rows: list[dict]) -> dict:
    """Итоги без личных данных организаторов: без заметок, контактов, Telegram ID, кодов лобби и постов."""
    matches = [{k: r.get(k) for k in MATCH_FIELDS} for r in rows]
    podium = shape_bracket(matches, "locked", public=True).get("podium") or {} if matches else {}
    return {"title": " ".join((title or "").split())[:80] or "EXOTIC CUP",
            "champion": podium.get("first"), "second": podium.get("second"), "third": podium.get("third"),
            "teams": [{"place": t["place"], "team_name": t["team_name"], "captain": t["captain"],
                       "players": t["players"]} for t in sorted(teams, key=lambda x: x["place"])],
            "matches": matches}


def archive_view(record: dict) -> dict:
    data = record["data"]
    matches = data.get("matches") or []
    bracket = shape_bracket(matches, "locked", public=True) if matches else {"rounds": [], "champion": None}
    return {"id": record["id"], "finished": record["finished"], "title": record["title"],
            "podium": {"first": data.get("champion"), "second": data.get("second"), "third": data.get("third")},
            "teams": data.get("teams") or [], "bracket": bracket}
