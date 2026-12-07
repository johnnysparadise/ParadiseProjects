"""Boundary cases for actual staffing calculations, including half-hour periods."""

import pytest

from domain import SLOTS, ValidationError, validate_assignments
from scheduler import generate


def employee(uid, requested, cells, name="Employee"):
    return {
        "id": uid,
        "name": name,
        "requested_hours": requested,
        "submitted_at": "submitted",
        "availability": set(cells),
    }


def assigned_hours(payload, uid):
    return sum(
        SLOTS[a["slot"]]["units"] / 2
        for a in payload["assignments"]
        if a["user_id"] == uid
    )


def test_opening_exception_keeps_half_hour_math_exact():
    people = [employee(1, 1.5, {(0, 0), (0, 1)})]
    payload = generate(people, {(0, 0, 0), (0, 1, 0)}, daily_limit=8, time_limit=3)
    assert len(payload["assignments"]) == 2
    assert assigned_hours(payload, 1) == 1.5


def test_evenings_are_complete_five_hour_shifts_and_fairly_distributed():
    people = [employee(1, 5, {(0, 10), (1, 10)}), employee(2, 5, {(0, 10), (1, 10)})]
    payload = generate(people, {(0, 10, 0), (1, 10, 0)}, daily_limit=8, time_limit=3)
    assert len(payload["assignments"]) == 2
    assert assigned_hours(payload, 1) == assigned_hours(payload, 2) == 5


def test_daily_limit_never_squeezes_in_an_overlong_evening():
    people = [employee(1, 10, {(0, 10), (1, 10)})]
    with pytest.raises(ValidationError, match="No legal shifts"):
        generate(people, {(0, 10, 0), (1, 10, 0)}, daily_limit=4, time_limit=3)


def test_daily_limit_spreads_hours_over_multiple_days():
    cells = {(d, s) for d in range(2) for s in (1, 2)}
    people = [employee(1, 4, cells)]
    needed = {(d, s, 0) for d, s in cells}
    payload = generate(people, needed, daily_limit=2, time_limit=3)
    assert assigned_hours(payload, 1) == 4
    assert {a["day"] for a in payload["assignments"]} == {0, 1}


def test_same_name_employees_are_distinct_by_user_id():
    cells = {(0, 1), (0, 2)}
    people = [employee(1, 2, cells, "Same Name"), employee(2, 2, cells, "Same Name")]
    needed = {(0, s, p) for s in (1, 2) for p in range(2)}
    payload = generate(people, needed, daily_limit=8, time_limit=3)
    assert assigned_hours(payload, 1) == assigned_hours(payload, 2) == 2


@pytest.mark.parametrize(
    "slots, message", [([1], "2-hour daytime"), ([1, 3], "split daytime")]
)
def test_manual_schedule_rejects_short_or_split_daytime_work(slots, message):
    people = [employee(1, 8, {(0, s) for s in range(1, 5)})]
    assignments = [{"day": 0, "slot": s, "position": 0, "user_id": 1} for s in slots]
    with pytest.raises(ValidationError, match=message):
        validate_assignments(
            assignments, people, {(0, s, 0) for s in range(1, 5)}, daily_limit=8
        )


def test_twenty_fully_available_staff_receive_all_fifteen_requested_hours():
    cells = {(d, s) for d in range(5) for s in range(11)}
    people = [employee(uid, 15, cells) for uid in range(1, 21)]
    needed = {(d, s, p) for d, s in cells for p in range(6)}
    payload = generate(people, needed, daily_limit=8, time_limit=3)
    assert all(assigned_hours(payload, uid) == 15 for uid in range(1, 21))
    assert sum(assigned_hours(payload, uid) for uid in range(1, 21)) == 300


@pytest.mark.parametrize("has_incumbent", [False, True])
def test_baseline_survives_solver_timeout_or_worse_incumbent(
    monkeypatch, has_incumbent
):
    from types import SimpleNamespace

    import scheduler

    cells = {(d, s) for d in range(2) for s in (1, 2)}
    people = [employee(1, 4, cells), employee(2, 4, cells)]
    needed = {(0, 1, 0), (0, 2, 0)}

    def timed_out(**kwargs):
        return SimpleNamespace(
            status=1, x=[0] * len(kwargs["c"]) if has_incumbent else None, mip_gap=1.0
        )

    monkeypatch.setattr(scheduler, "milp", timed_out)
    payload = generate(people, needed, daily_limit=8, time_limit=3)
    assert "baseline" in payload["method"].lower()
    assert not payload["optimal"]
    assert sum(SLOTS[a["slot"]]["units"] / 2 for a in payload["assignments"]) == 2
    validate_assignments(payload["assignments"], people, needed, daily_limit=8)
