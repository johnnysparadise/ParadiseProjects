"""APPLICATION TIER: shared scheduling rules and server-side validation.

Times below preserve the starter's Monday-Friday OIT desk grid. No passwords,
API keys, or secret keys belong in this file (or any other source file).
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
POSITIONS = ("P1", "P2", "P3", "P4", "P5", "Print Desk")
SLOTS = (
    {"label": "7:30–8 AM", "start": "07:30", "end": "08:00", "units": 1},
    {"label": "8–9 AM", "start": "08:00", "end": "09:00", "units": 2},
    {"label": "9–10 AM", "start": "09:00", "end": "10:00", "units": 2},
    {"label": "10–11 AM", "start": "10:00", "end": "11:00", "units": 2},
    {"label": "11 AM–12 PM", "start": "11:00", "end": "12:00", "units": 2},
    {"label": "12–1 PM", "start": "12:00", "end": "13:00", "units": 2},
    {"label": "1–2 PM", "start": "13:00", "end": "14:00", "units": 2},
    {"label": "2–3 PM", "start": "14:00", "end": "15:00", "units": 2},
    {"label": "3–4 PM", "start": "15:00", "end": "16:00", "units": 2},
    {"label": "4–5 PM", "start": "16:00", "end": "17:00", "units": 2},
    {"label": "5–10 PM", "start": "17:00", "end": "22:00", "units": 10},
)
TIMEZONES = (
    "America/Chicago",
    "America/New_York",
    "America/Denver",
    "America/Los_Angeles",
    "UTC",
)


class ValidationError(ValueError):
    """A business rule failure that can safely be shown to a user."""


def now_utc():
    return datetime.now(UTC)


def timestamp():
    return now_utc().isoformat(timespec="microseconds")


def text(value, label, minimum=1, maximum=100):
    value = (value or "").strip()
    if not minimum <= len(value) <= maximum:
        raise ValidationError(f"{label} must contain {minimum}–{maximum} characters.")
    if any(ord(c) < 32 for c in value):
        raise ValidationError(f"{label} contains an unsupported control character.")
    return value


def username(value):
    value = (value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,40}", value):
        raise ValidationError(
            "Username must be 3–40 letters, numbers, dots, dashes, or underscores."
        )
    return value


def password(value, confirmation=None):
    if not value or not 10 <= len(value) <= 128:
        raise ValidationError("Use a password between 10 and 128 characters.")
    if confirmation is not None and value != confirmation:
        raise ValidationError("The passwords do not match.")
    return value


def hours(value, label="Requested hours", low=0, high=20):
    try:
        result = Decimal(str(value))
        if (
            not result.is_finite()
            or result < low
            or result > high
            or result * 2 != (result * 2).to_integral_value()
        ):
            raise InvalidOperation
        return float(result)
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(
            f"{label} must be {low}–{high} in half-hour increments."
        ) from None


def integer(value, label="Version"):
    try:
        return int(value)
    except (ValueError, TypeError):
        raise ValidationError(
            f"{label} is invalid. Reload the page and try again."
        ) from None


def parse_deadline(value, zone_name):
    """Turn the supervisor's local datetime into an unambiguous UTC instant."""
    try:
        if zone_name not in TIMEZONES:
            raise ValueError
        local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        zone = ZoneInfo(zone_name)
        aware = local.replace(tzinfo=zone)
        utc = aware.astimezone(UTC)
        if utc.astimezone(zone).replace(tzinfo=None) != local:
            raise ValidationError(
                "That deadline falls in a daylight-saving clock change. Choose another time."
            )
        if aware.utcoffset() != local.replace(tzinfo=zone, fold=1).utcoffset():
            raise ValidationError(
                "That deadline occurs twice during a clock change. Choose another time."
            )
        if utc <= now_utc():
            raise ValidationError(
                "Choose a future deadline. Use Close availability to close submissions now."
            )
        return utc.isoformat()
    except ValidationError:
        raise
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise ValidationError(
            "Enter a valid deadline and choose a listed time zone."
        ) from None


def parse_dates(start, end):
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first > last:
            raise ValueError
        return first.isoformat(), last.isoformat()
    except (ValueError, TypeError):
        raise ValidationError(
            "Enter semester dates with the end on or after the start."
        ) from None


def is_open(group):
    return (
        not group["archived"]
        and not group["manual_closed"]
        and now_utc() < datetime.fromisoformat(group["deadline"])
    )


def require_open(group):
    if not is_open(group):
        raise ValidationError(
            "Availability is closed. Your supervisor can extend the deadline or reopen submissions."
        )


def parse_cells(values, dimensions):
    """Decode checkbox names. Reject unexpected values, rather than trusting JS."""
    result = set()
    for value in values:
        try:
            cell = tuple(int(x) for x in value.split(":"))
            if len(cell) != len(dimensions) or any(
                x < 0 or x >= n for x, n in zip(cell, dimensions)
            ):
                raise ValueError
            if cell in result:
                raise ValueError
            result.add(cell)
        except (ValueError, AttributeError):
            raise ValidationError(
                "A selected time is invalid. Reload the form and try again."
            ) from None
    return result


def total_hours(cells):
    return sum(SLOTS[s]["units"] for d, s in cells) / 2


def daytime_blocks(slots):
    blocks = []
    for s in sorted(s for s in slots if s < 10):
        if not blocks or blocks[-1][-1] + 1 != s:
            blocks.append([s])
        else:
            blocks[-1].append(s)
    return blocks


def validate_availability(cells, requested):
    if requested > total_hours(cells):
        raise ValidationError(
            "Select at least as many available hours as the weekly hours you request."
        )
    for d in range(5):
        for block in daytime_blocks(s for day, s in cells if day == d):
            units = sum(SLOTS[s]["units"] for s in block)
            minimum = 3 if block[0] == 0 else 4
            if units < minimum:
                raise ValidationError(
                    f"{DAYS[d]}: daytime availability needs a 2-hour block, or 7:30–9 AM at opening."
                )


def validate_assignments(assignments, employees, coverage, daily_limit):
    """Independent check used after optimization, manual edits, and at publish.

    An assignment is {day, slot, position, user_id}. Hours use integer half-hour
    units, so floating-point rounding cannot hide an overtime violation.
    """
    people = {e["id"]: e for e in employees}
    occupied, employee_cells = set(), set()
    weekly = {e["id"]: 0 for e in employees}
    daily = {}
    for a in assignments:
        d, s, p, uid = (a[k] for k in ("day", "slot", "position", "user_id"))
        cell = (d, s, p)
        if cell not in coverage or uid not in people:
            raise ValidationError(
                "Assign only current employees to positions marked as needed."
            )
        if cell in occupied or (uid, d, s) in employee_cells:
            raise ValidationError(
                "An employee cannot work two positions at the same time."
            )
        person = people[uid]
        if (d, s) not in person["availability"] or not person["submitted_at"]:
            raise ValidationError(
                f"{person['name']} is unavailable for {DAYS[d]}, {SLOTS[s]['label']}."
            )
        occupied.add(cell)
        employee_cells.add((uid, d, s))
        weekly[uid] += SLOTS[s]["units"]
        daily.setdefault((uid, d), []).append(s)
    for uid, units in weekly.items():
        if units > min(20, people[uid]["requested_hours"]) * 2:
            raise ValidationError(
                f"{people[uid]['name']} would exceed their requested weekly hours (maximum 20)."
            )
    for (uid, d), slots in daily.items():
        if sum(SLOTS[s]["units"] for s in slots) > daily_limit * 2:
            raise ValidationError(
                f"{people[uid]['name']} would exceed the {daily_limit:g}-hour daily limit on {DAYS[d]}."
            )
        blocks = daytime_blocks(slots)
        if len(blocks) > 1:
            raise ValidationError(
                f"{people[uid]['name']} has a split daytime shift on {DAYS[d]}."
            )
        if blocks:
            block = blocks[0]
            if sum(SLOTS[s]["units"] for s in block) < (3 if block[0] == 0 else 4):
                raise ValidationError(
                    f"{people[uid]['name']} needs a 2-hour daytime shift, or 7:30–9 AM at opening."
                )
    return weekly
