"""Превращает строки bracket_full() в структуру для страниц: раунды, матчи, чемпион."""
from tz import fmt_time, to_local_input

ROUND_NAMES = ["Финал", "Полуфинал", "1/4 финала", "1/8 финала", "1/16 финала", "1/32 финала"]


THIRD_PLACE = "Матч за 3-е место"
ROUND_NAMES_UZ = ["Final", "Yarim final", "Chorak final", "1/8 final", "1/16 final", "1/32 final"]
THIRD_PLACE_UZ = "3-o‘rin uchun o‘yin"


def is_third(r: dict, total: int) -> bool:
    """Матч за 3-е место — второй матч последнего раунда (рядом с финалом)."""
    return r["round"] == total and r.get("slot") == 1


def round_title(round_no: int, total: int, slot: int = 0, lang: str = "ru") -> str:
    uz = lang == "uz"
    if round_no == total and slot == 1:
        return THIRD_PLACE_UZ if uz else THIRD_PLACE
    left = total - round_no  # 0 = финал
    names = ROUND_NAMES_UZ if uz else ROUND_NAMES
    return names[left] if left < len(names) else (f"Raund {round_no}" if uz else f"Раунд {round_no}")


def _winner_name(r: dict | None) -> str | None:
    if not r or r["winner"] is None:
        return None
    return r["team_a_name"] if r["winner"] == r["team_a"] else r["team_b_name"]


def _loser_name(r: dict | None) -> str | None:
    if not r or r["winner"] is None or r["team_a"] is None or r["team_b"] is None:
        return None
    return r["team_b_name"] if r["winner"] == r["team_a"] else r["team_a_name"]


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
    columns = [(round_title(no, total), [x for x in rows if x["round"] == no and not is_third(x, total)])
               for no in range(1, total + 1)]
    third_rows = [x for x in rows if is_third(x, total)]
    if third_rows:
        columns.append((THIRD_PLACE, third_rows))
    for title, col in columns:
        no = col[0]["round"] if col else 0
        matches = []
        for r in col:
            winner = None
            if r["winner"] is not None:
                winner = "a" if r["winner"] == r["team_a"] else "b"
            m = {"a": _team(r["team_a"], r["team_a_name"], public),
                 "b": _team(r["team_b"], r["team_b_name"], public),
                 "winner": winner,
                 "bye": r["round"] == 1 and (r["team_a"] is None) != (r["team_b"] is None),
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
        rounds.append({"title": title, "matches": matches})
    final = next(r for r in rows if r["round"] == total and not is_third(r, total))
    third = third_rows[0] if third_rows else None
    champion = _winner_name(final)
    podium = {"first": champion, "second": _loser_name(final), "third": _winner_name(third)}
    shaped = {"state": state, "rounds": rounds, "champion": champion, "podium": podium}
    if not public:
        shaped["token"] = str(max(r["id"] for r in rows))  # какой черновик видит админ
    return shaped


def preview_bracket(teams: int) -> dict:
    """Примерная пустая сетка до сборки: раунды и места под нынешнее число команд, без пар."""
    n = max(teams, 2)
    size, total = 2, 1
    while size < n:
        size, total = size * 2, total + 1
    empty = {"a": None, "b": None, "winner": None, "bye": False, "technical": False, "starts": None, "score": None}
    rounds, no = [], 0
    for rnd in range(1, total + 1):
        matches = []
        for _ in range(size // 2 ** rnd):
            no += 1
            matches.append({**empty, "no": no})
        rounds.append({"title": round_title(rnd, total), "matches": matches})
    if n >= 4:
        rounds.append({"title": THIRD_PLACE, "matches": [{**empty, "no": no + 1}]})
    return {"state": "none", "rounds": rounds, "champion": None, "preview": True, "teams": teams}
