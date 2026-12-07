"""APPLICATION TIER: actual Python schedule optimization, with no AI dependency.

Each binary decision selects one legal contiguous shift for one employee at one
workstation. The solver maximizes covered hours, then favors equitable fractions
of requested hours, and slightly favors fewer shifts. See docs/CODE_GUIDE.md.
"""

import math
from collections import defaultdict

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from domain import SLOTS, ValidationError, validate_assignments


def _score(chosen, candidates, requested):
    """The same coverage/fairness objective for comparing two feasible drafts."""
    assigned = dict.fromkeys(requested, 0)
    for index in chosen:
        uid, _day, _position, _slots, units = candidates[index]
        assigned[uid] += units
    fractions = {uid: assigned[uid] / units for uid, units in requested.items()}
    legal_people = {candidate[0] for candidate in candidates}
    return (
        10000 * sum(assigned.values()) / 2
        + 10 * sum(fractions.values())
        + 100 * min(fractions[uid] for uid in legal_people)
        - 0.001 * len(chosen)
    )


def _baseline(candidates, requested, daily_limit):
    """Construct several quick legal drafts before the time-limited solver.

    A good baseline prevents a slow solve from returning a worse schedule or no
    schedule. The different orders consider long, evening, and opening shifts.
    This is explicitly a heuristic, not a claim of mathematical optimality.
    """

    def order(index, variant):
        uid, day, position, slots, units = candidates[index]
        if variant == 1:
            return (slots[0] != 10, -units, uid, day, position, slots[0])
        if variant == 2:
            return (-units, -day, position, uid, slots[0])
        if variant == 3:
            return (day, position, slots[0], -units, uid)
        return (-units, uid, day, position, slots[0])

    best = []
    for variant in range(4):
        chosen, occupied, blocks = [], set(), set()
        weekly, daily = defaultdict(int), defaultdict(int)
        for index in sorted(range(len(candidates)), key=lambda i: order(i, variant)):
            uid, day, position, slots, units = candidates[index]
            block = (uid, day, slots[0] == 10)
            if (
                block in blocks
                or weekly[uid] + units > requested[uid]
                or daily[uid, day] + units > daily_limit * 2
                or any((day, s, position) in occupied for s in slots)
            ):
                continue
            chosen.append(index)
            blocks.add(block)
            occupied.update((day, s, position) for s in slots)
            weekly[uid] += units
            daily[uid, day] += units
        if _score(chosen, candidates, requested) > _score(best, candidates, requested):
            best = chosen
    return best


def _payload(
    chosen,
    candidates,
    employees,
    coverage,
    daily_limit,
    method,
    optimal=False,
    gap=None,
):
    assignments = []
    for index in chosen:
        uid, day, position, slots, _units = candidates[index]
        assignments.extend(
            {"user_id": uid, "day": day, "position": position, "slot": s} for s in slots
        )
    validate_assignments(assignments, employees, coverage, daily_limit)
    return {
        "assignments": sorted(
            assignments, key=lambda a: (a["day"], a["slot"], a["position"])
        ),
        "method": method,
        "optimal": optimal,
        "gap": float(gap) if gap is not None and math.isfinite(gap) else None,
        "notes": "Coverage first; balanced requested hours second. Unfilled positions remain visible.",
    }


def generate(employees, coverage, daily_limit, time_limit=20):
    eligible = [e for e in employees if e["submitted_at"] and e["requested_hours"] > 0]
    if not eligible:
        raise ValidationError(
            "At least one employee must submit availability and request hours before generation."
        )
    if not coverage:
        raise ValidationError(
            "Mark at least one required workstation in Coverage settings first."
        )

    # 1. Enumerate only shifts wholly inside availability AND needed coverage.
    candidates = []
    for e in eligible:
        for day in range(5):
            for position in range(6):
                available = {
                    s
                    for d, s in e["availability"]
                    if d == day and (d, s, position) in coverage
                }
                for start in sorted(available):
                    if start == 10:
                        blocks = [(10,)]
                    else:
                        blocks, block = [], []
                        for end in range(start, 10):
                            if end not in available:
                                break
                            block.append(end)
                            units = sum(SLOTS[s]["units"] for s in block)
                            if units >= (3 if start == 0 else 4):
                                blocks.append(tuple(block))
                    for slots in blocks:
                        units = sum(SLOTS[s]["units"] for s in slots)
                        if units <= min(daily_limit, e["requested_hours"]) * 2:
                            candidates.append((e["id"], day, position, slots, units))
    if not candidates:
        raise ValidationError(
            "No legal shifts fit the submitted availability and required coverage. Review those settings."
        )

    # 2. Keep the best quick baseline. If every request fits, no coverage/fairness
    # improvement is possible; return immediately without claiming minimum shifts.
    requested = {e["id"]: e["requested_hours"] * 2 for e in eligible}
    baseline = _baseline(candidates, requested, daily_limit)
    assigned_units = sum(candidates[i][4] for i in baseline)
    if assigned_units == sum(requested.values()):
        return _payload(
            baseline,
            candidates,
            employees,
            coverage,
            daily_limit,
            "All requested hours fitted",
        )

    # 3. Build sparse linear constraints, keeping the model small in memory.
    terms = defaultdict(dict)
    upper = {}
    objectives = []
    for i, (uid, day, position, slots, units) in enumerate(candidates):
        hours = units / 2
        objectives.append(-10000 * hours - 10 * units / requested[uid] + 0.001)
        for s in slots:
            key = ("desk", day, s, position)
            terms[key][i], upper[key] = 1, 1
        # Daytime and evening are separate non-overlapping periods.
        key = ("block", uid, day, int(slots[0] == 10))
        terms[key][i], upper[key] = 1, 1
        key = ("daily", uid, day)
        terms[key][i], upper[key] = units, daily_limit * 2
        key = ("weekly", uid)
        terms[key][i], upper[key] = units, requested[uid]
        key = ("fair", uid)
        terms[key][i], upper[key] = -units, 0

    # t is the lowest fulfillment fraction among employees with legal shifts.
    # Coverage is dominant: even 0.5 extra covered hour outweighs all fairness.
    t_index = len(candidates)
    objectives.append(-100)
    for key in list(terms):
        if key[0] == "fair":
            terms[key][t_index] = requested[key[1]]
    rr, cc, vv, limits = [], [], [], []
    for row, (key, coefficients) in enumerate(terms.items()):
        for col, value in coefficients.items():
            rr.append(row)
            cc.append(col)
            vv.append(value)
        limits.append(upper[key])
    matrix = coo_matrix((vv, (rr, cc)), shape=(len(terms), t_index + 1)).tocsc()

    # 4. Solve and compare against the baseline using the SAME objective.
    result = milp(
        c=np.array(objectives),
        integrality=np.array([1] * t_index + [0]),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(matrix, -np.inf, limits),
        options={"time_limit": float(time_limit), "mip_rel_gap": 0.0},
    )
    if result.x is None or result.status not in (0, 1):
        return _payload(
            baseline,
            candidates,
            employees,
            coverage,
            daily_limit,
            "Validated baseline draft · optimizer did not finish",
        )
    chosen = [i for i, value in enumerate(result.x[:t_index]) if value > 0.5]
    if (
        _score(baseline, candidates, requested)
        > _score(chosen, candidates, requested) + 1e-5
    ):
        return _payload(
            baseline,
            candidates,
            employees,
            coverage,
            daily_limit,
            "Best validated draft within time limit · baseline selected",
        )
    gap = getattr(result, "mip_gap", None)
    return _payload(
        chosen,
        candidates,
        employees,
        coverage,
        daily_limit,
        "Optimized" if result.status == 0 else "Best draft found within time limit",
        optimal=result.status == 0,
        gap=gap,
    )
