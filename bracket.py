"""Превращает строки bracket_full() в структуру для страниц: раунды, матчи, чемпион."""
from tz import fmt_time, to_local_input

ROUND_NAMES = ["Финал", "Полуфинал", "1/4 финала", "1/8 финала", "1/16 финала", "1/32 финала"]


def round_title(round_no: int, total: int) -> str:
    left = total - round_no  # 0 = финал
    return ROUND_NAMES[left] if left < len(ROUND_NAMES) else f"Раунд {round_no}"


def _team(team_id, name, public: bool):
    if team_id is None:
        return None
    return {"name": name} if public else {"id": team_id, "name": name}


def shape_bracket(rows: list[dict], state: str, public: bool = False) -> dict:
    if not rows:
        return {"state": state, "rounds": [], "champion": None}
    total = max(r["round"] for r in rows)
    rounds = []
    numbers = {r["id"]: i + 1 for i, r in enumerate(sorted(rows, key=lambda x: (x["round"], x["slot"])))}
    for no in range(1, total + 1):
        matches = []
        for r in (x for x in rows if x["round"] == no):
            winner = None
            if r["winner"] is not None:
                winner = "a" if r["winner"] == r["team_a"] else "b"
            m = {"a": _team(r["team_a"], r["team_a_name"], public),
                 "b": _team(r["team_b"], r["team_b_name"], public),
                 "winner": winner,
                 "bye": no == 1 and (r["team_a"] is None) != (r["team_b"] is None),
                 "no": numbers[r["id"]],
                 "technical": bool(r.get("technical")),
                 "score": [r["score_a"], r["score_b"]] if r.get("score_a") is not None and r.get("score_b") is not None else None,
                 "starts": fmt_time(r["starts_at"]) if r.get("starts_at") else None}
            if not public:
                m["id"] = r["id"]
                m["starts_input"] = to_local_input(r.get("starts_at"))
                m["lobby"] = {"code": r.get("lobby_code"), "referee": r.get("referee"),
                              "at": fmt_time(r["lobby_at"]) if r.get("lobby_at") else None,
                              "at_input": to_local_input(r.get("lobby_at"))}
                m["delivery"] = {k: r.get(f"{k}_sent") for k in ("time", "reminder", "lobby", "result")}
                m["posted"] = bool(r.get("post_ref"))
            matches.append(m)
        rounds.append({"title": round_title(no, total), "matches": matches})
    final = rows[-1] if rows[-1]["round"] == total else next(r for r in rows if r["round"] == total)
    champion = None
    if final["winner"] is not None:
        champion = final["team_a_name"] if final["winner"] == final["team_a"] else final["team_b_name"]
    shaped = {"state": state, "rounds": rounds, "champion": champion}
    if not public:
        shaped["token"] = str(max(r["id"] for r in rows))  # какой черновик видит админ
    return shaped
