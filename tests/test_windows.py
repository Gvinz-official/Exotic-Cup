from datetime import timedelta

from captain import appeal_target, swap_window
from test_captain import NOW, row


def bracket16():
    """16 команд: 1/8 (r1), 1/4 (r2), 1/2 (r3), финал и матч за 3-е место (r4)."""
    rows = [row(i + 1, 1, i, 2 * i + 1, 2 * i + 2) for i in range(8)]
    rows += [row(10 + i, 2, i, None, None) for i in range(4)]
    rows += [row(20 + i, 3, i, None, None) for i in range(2)]
    rows += [row(30, 4, 0, None, None), row(31, 4, 1, None, None)]
    return rows


def test_swap_open_before_tournament_and_before_first_round_deadline():
    assert swap_window([], 1, NOW, locked=False) == {"open": True, "until": None, "stage": None, "reason": None}
    rows = bracket16()
    assert swap_window(rows, 1, NOW, True)["open"] is True
    rows[0]["starts_at"] = NOW + timedelta(hours=30)
    w = swap_window(rows, 1, NOW, True)
    assert w["open"] and w["until"] == NOW + timedelta(hours=6) and w["stage"] == "1/8 финала"
    rows[0]["starts_at"] = NOW + timedelta(hours=23)
    w = swap_window(rows, 3, NOW, True)  # другая пара той же стадии: срок по самому раннему матчу стадии
    assert w == {"open": False, "until": None, "stage": "1/8 финала", "reason": "late"}


def test_swap_closed_in_quarterfinal_and_open_before_semifinal():
    rows = bracket16()
    rows[0].update(winner=1); rows[1].update(winner=3)
    rows[8].update(team_a=1, team_b=3, team_a_name="Alpha", team_b_name="Charlie")
    w = swap_window(rows, 1, NOW, True)
    assert w == {"open": False, "until": None, "stage": "Полуфинал", "reason": "later"}
    rows[8].update(winner=1)
    rows[12].update(team_a=1, team_a_name="Alpha", starts_at=NOW + timedelta(days=2))
    w = swap_window(rows, 1, NOW, True)
    assert w["open"] and w["stage"] == "Полуфинал" and w["until"] == NOW + timedelta(days=1)


def test_swap_closed_for_eliminated_team():
    rows = bracket16()
    rows[0].update(winner=1)
    assert swap_window(rows, 2, NOW, True)["reason"] == "finished"


def test_appeal_window_30_minutes_after_result_and_until_next_match():
    rows = [row(1, 1, 0, 1, 2, winner=1, decided_at=NOW - timedelta(minutes=10)), row(2, 1, 1, 3, 4),
            row(3, 2, 0, 1, None)]
    t = appeal_target(rows, 2, NOW)
    assert t == {"id": 1, "no": 1, "opponent": "Alpha", "until": NOW + timedelta(minutes=20)}
    assert appeal_target(rows, 1, NOW)["id"] == 1
    assert appeal_target(rows, 2, NOW + timedelta(minutes=25)) is None
    rows[2].update(starts_at=NOW - timedelta(minutes=1))   # следующий матч Alpha уже начался
    assert appeal_target(rows, 1, NOW) is None and appeal_target(rows, 2, NOW)["id"] == 1


def test_appeal_during_match_in_progress():
    rows = [row(1, 1, 0, 1, 2, starts_at=NOW - timedelta(minutes=5)), row(2, 1, 1, 3, 4, starts_at=NOW + timedelta(hours=1))]
    assert appeal_target(rows, 1, NOW) == {"id": 1, "no": 1, "opponent": "Bravo", "until": None}
    assert appeal_target(rows, 3, NOW) is None
