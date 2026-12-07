"""APPLICATION TIER: account, semester, deadline, and schedule workflows.

Routes in app.py call these functions. Each multi-table change is an atomic
transaction; a failed validation rolls the whole change back.
"""

import json
import secrets
import sqlite3
import string
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import abort
from werkzeug.security import check_password_hash, generate_password_hash

import domain as rules
from data import get_db, many, one
from scheduler import generate


@contextmanager
def transaction():
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


def group_for_user(group_id, user):
    group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
    if not group:
        abort(404)
    if user["role"] == "supervisor":
        if group["supervisor_id"] != user["id"]:
            abort(404)
    elif not one(
        "SELECT 1 FROM memberships WHERE group_id = ? AND user_id = ? AND active = 1",
        (group_id, user["id"]),
    ):
        abort(404)
    return group


def require_active(group):
    if group["archived"]:
        raise rules.ValidationError(
            "This semester is archived. Restore it before making changes."
        )


def find_join_group(code):
    group = one(
        "SELECT * FROM groups WHERE join_code = ?", ((code or "").strip().upper(),)
    )
    if not group:
        raise rules.ValidationError(
            "That join code was not found. Ask your supervisor for the current code."
        )
    rules.require_open(group)
    return group


def add_membership(db, group, user_id):
    existing = one(
        "SELECT * FROM memberships WHERE group_id = ? AND user_id = ?",
        (group["id"], user_id),
    )
    if existing:
        if not existing["active"]:
            raise rules.ValidationError(
                "Your supervisor must restore your membership in this group."
            )
        return
    count = one(
        "SELECT COUNT(*) AS n FROM memberships WHERE group_id = ? AND active = 1",
        (group["id"],),
    )["n"]
    if count >= 50:
        raise rules.ValidationError("This group has reached its 50-employee limit.")
    db.execute(
        "INSERT INTO memberships (group_id, user_id) VALUES (?, ?)",
        (group["id"], user_id),
    )
    db.execute("UPDATE groups SET revision = revision + 1 WHERE id = ?", (group["id"],))


def create_user(form, role="employee", *, require_confirmation=False):
    """The route chooses the account role, never a submitted form field.

    Supervisor signup creates a private workspace without a join code. Employees
    still need the join code for an open semester. The optional CLI also uses this.
    """
    username = rules.username(form.get("username"))
    name = rules.text(form.get("name"), "Full name", maximum=80)
    confirmation = (
        form.get("confirm_password", "")
        if require_confirmation
        else form.get("confirm_password")
    )
    password = rules.password(form.get("password"), confirmation)
    if role not in ("employee", "supervisor"):
        raise rules.ValidationError("Invalid account type.")
    try:
        with transaction() as db:
            group = (
                find_join_group(form.get("join_code")) if role == "employee" else None
            )
            uid = db.execute(
                "INSERT INTO users (username, name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    username,
                    name,
                    generate_password_hash(password),
                    role,
                    rules.timestamp(),
                ),
            ).lastrowid
            if group:
                add_membership(db, group, uid)
        return uid
    except sqlite3.IntegrityError:
        raise rules.ValidationError(
            "That username is already in use. Log in or choose a different username."
        ) from None


def update_account(user_id, form):
    """Self-service settings for the authenticated user, preserving their ID.

    Ownership, memberships, and schedules remain attached to that ID when the
    username changes. Roles and another user's account ID cannot be edited.
    """
    action = form.get("action", "password")
    if action not in ("profile", "password"):
        raise rules.ValidationError("Choose a valid account setting to update.")
    try:
        with transaction() as db:
            user = one("SELECT * FROM users WHERE id = ?", (user_id,))
            if not user:
                raise rules.ValidationError(
                    "Your account is unavailable. Please log in again."
                )
            current_password = form.get("current_password", "")
            if len(current_password) > 128 or not check_password_hash(
                user["password_hash"], current_password
            ):
                raise rules.ValidationError("Your current password is incorrect.")
            if action == "profile":
                name = rules.text(form.get("name"), "Full name", maximum=80)
                username = rules.username(form.get("username"))
                db.execute(
                    "UPDATE users SET name = ?, username = ?, session_version = session_version + 1 WHERE id = ?",
                    (name, username, user_id),
                )
            else:
                new_password = rules.password(
                    form.get("password"), form.get("confirm_password", "")
                )
                db.execute(
                    "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                    (generate_password_hash(new_password), user_id),
                )
        return one("SELECT * FROM users WHERE id = ?", (user_id,))
    except sqlite3.IntegrityError:
        raise rules.ValidationError(
            "That username is already in use. Choose another username."
        ) from None


def join_group(code, user_id):
    with transaction() as db:
        group = find_join_group(code)
        add_membership(db, group, user_id)
    return group["id"]


def create_group(form, supervisor_id):
    name = rules.text(form.get("name"), "Group name", maximum=100)
    semester = rules.text(form.get("semester"), "Semester", maximum=60)
    start, end = rules.parse_dates(form.get("start_date"), form.get("end_date"))
    zone = form.get("timezone", "America/Chicago")
    deadline = rules.parse_deadline(form.get("deadline"), zone)
    daily = rules.hours(form.get("max_daily_hours", 8), "Daily limit", 2, 10)
    alphabet = string.ascii_uppercase + string.digits
    with transaction() as db:
        while True:
            code = "".join(secrets.choice(alphabet) for _ in range(10))
            if not one("SELECT 1 FROM groups WHERE join_code = ?", (code,)):
                break
        gid = db.execute(
            """INSERT INTO groups (supervisor_id, name, semester, start_date, end_date,
               timezone, deadline, join_code, max_daily_hours, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                supervisor_id,
                name,
                semester,
                start,
                end,
                zone,
                deadline,
                code,
                daily,
                rules.timestamp(),
            ),
        ).lastrowid
        db.executemany(
            "INSERT INTO coverage (group_id, day, slot, position) VALUES (?, ?, ?, ?)",
            ((gid, d, s, p) for d in range(5) for s in range(11) for p in range(6)),
        )
    return gid


def employees(group_id, active_only=True):
    rows = many(
        """SELECT u.id, u.name, u.username, m.requested_hours, m.submitted_at,
                   m.availability_version, m.active FROM memberships m
                   JOIN users u ON u.id = m.user_id
                   WHERE m.group_id = ? ORDER BY u.name COLLATE NOCASE, u.id""",
        (group_id,),
    )
    cells = many(
        "SELECT user_id, day, slot FROM availability WHERE group_id = ?", (group_id,)
    )
    availability = {}
    for c in cells:
        availability.setdefault(c["user_id"], set()).add((c["day"], c["slot"]))
    for e in rows:
        e["availability"] = availability.get(e["id"], set())
        e["available_hours"] = rules.total_hours(e["availability"])
    return [e for e in rows if e["active"] or not active_only]


def coverage(group_id):
    return {
        (r["day"], r["slot"], r["position"])
        for r in many(
            "SELECT day, slot, position FROM coverage WHERE group_id = ?", (group_id,)
        )
    }


def save_availability(group_id, user_id, form):
    requested = rules.hours(form.get("requested_hours"))
    cells = rules.parse_cells(form.getlist("available"), (5, 11))
    rules.validate_availability(cells, requested)
    expected = rules.integer(form.get("availability_version"))
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        rules.require_open(group)  # Check the real server clock INSIDE the write.
        member = one(
            "SELECT * FROM memberships WHERE group_id = ? AND user_id = ? AND active = 1",
            (group_id, user_id),
        )
        if not member:
            raise rules.ValidationError("Your membership is no longer active.")
        if member["availability_version"] != expected:
            raise rules.ValidationError(
                "Your availability changed in another tab. Reload before saving again."
            )
        db.execute(
            "DELETE FROM availability WHERE group_id = ? AND user_id = ?",
            (group_id, user_id),
        )
        db.executemany(
            "INSERT INTO availability (group_id, user_id, day, slot) VALUES (?, ?, ?, ?)",
            ((group_id, user_id, d, s) for d, s in sorted(cells)),
        )
        db.execute(
            """UPDATE memberships SET requested_hours = ?, submitted_at = ?,
                      availability_version = availability_version + 1 WHERE group_id = ? AND user_id = ?""",
            (requested, rules.timestamp(), group_id, user_id),
        )
        db.execute(
            "UPDATE groups SET revision = revision + 1 WHERE id = ?", (group_id,)
        )


def update_settings(group_id, form):
    name = rules.text(form.get("name"), "Group name", maximum=100)
    semester = rules.text(form.get("semester"), "Semester", maximum=60)
    start, end = rules.parse_dates(form.get("start_date"), form.get("end_date"))
    announcement = rules.text(
        form.get("announcement"), "Message", minimum=0, maximum=500
    )
    daily = rules.hours(form.get("max_daily_hours"), "Daily limit", 2, 10)
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        require_active(group)
        zone = form.get("timezone")
        old_local = (
            datetime.fromisoformat(group["deadline"])
            .astimezone(ZoneInfo(group["timezone"]))
            .strftime("%Y-%m-%dT%H:%M")
        )
        changed_deadline = (
            zone != group["timezone"] or form.get("deadline") != old_local
        )
        deadline = (
            rules.parse_deadline(form.get("deadline"), zone)
            if changed_deadline
            else group["deadline"]
        )
        # Metadata edits do not stale schedules; a daily-hour rule change does.
        revision_change = int(daily != group["max_daily_hours"])
        db.execute(
            """UPDATE groups SET name = ?, semester = ?, start_date = ?, end_date = ?,
                      timezone = ?, deadline = ?, max_daily_hours = ?, announcement = ?,
                      manual_closed = ?, revision = revision + ? WHERE id = ?""",
            (
                name,
                semester,
                start,
                end,
                zone,
                deadline,
                daily,
                announcement,
                0 if changed_deadline else group["manual_closed"],
                revision_change,
                group_id,
            ),
        )


def update_coverage(group_id, form):
    cells = rules.parse_cells(form.getlist("needed"), (5, 11, 6))
    expected = rules.integer(form.get("revision"))
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        require_active(group)
        if group["revision"] != expected:
            raise rules.ValidationError(
                "This group's inputs changed. Reload Coverage settings and try again."
            )
        if cells != coverage(group_id):
            db.execute("DELETE FROM coverage WHERE group_id = ?", (group_id,))
            db.executemany(
                "INSERT INTO coverage (group_id, day, slot, position) VALUES (?, ?, ?, ?)",
                ((group_id, d, s, p) for d, s, p in sorted(cells)),
            )
            db.execute(
                "UPDATE groups SET revision = revision + 1 WHERE id = ?", (group_id,)
            )


def toggle_group(group_id, action):
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        if action == "archive":
            db.execute(
                "UPDATE groups SET archived = 1, manual_closed = 1 WHERE id = ?",
                (group_id,),
            )
        elif action == "restore":
            db.execute("UPDATE groups SET archived = 0 WHERE id = ?", (group_id,))
        elif action == "close":
            require_active(group)
            db.execute("UPDATE groups SET manual_closed = 1 WHERE id = ?", (group_id,))
        elif action == "reopen":
            require_active(group)
            if datetime.fromisoformat(group["deadline"]) <= rules.now_utc():
                raise rules.ValidationError(
                    "Extend the deadline in Settings before reopening availability."
                )
            db.execute("UPDATE groups SET manual_closed = 0 WHERE id = ?", (group_id,))
        else:
            raise rules.ValidationError("Choose a valid group action.")


def set_member_active(group_id, user_id, active):
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        require_active(group)
        member = one(
            "SELECT * FROM memberships WHERE group_id = ? AND user_id = ?",
            (group_id, user_id),
        )
        if not member:
            abort(404)
        if active and not member["active"] and len(employees(group_id)) >= 50:
            raise rules.ValidationError("This group already has 50 active employees.")
        db.execute(
            "UPDATE memberships SET active = ? WHERE group_id = ? AND user_id = ?",
            (int(active), group_id, user_id),
        )
        db.execute(
            "UPDATE groups SET revision = revision + 1 WHERE id = ?", (group_id,)
        )


def schedule_for_user(schedule_id, user):
    row = one("SELECT * FROM schedules WHERE id = ?", (schedule_id,))
    if not row:
        abort(404)
    group = group_for_user(row["group_id"], user)
    if user["role"] == "employee" and row["state"] == "draft":
        abort(404)
    row["data"] = json.loads(row["payload"])
    return row, group


def add_schedule(db, group, payload):
    version = one(
        "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM schedules WHERE group_id = ?",
        (group["id"],),
    )["v"]
    return db.execute(
        """INSERT INTO schedules
                      (group_id, version, source_revision, state, payload, created_at)
                      VALUES (?, ?, ?, 'draft', ?, ?)""",
        (
            group["id"],
            version,
            group["revision"],
            json.dumps(payload),
            rules.timestamp(),
        ),
    ).lastrowid


def snapshot(payload, people, needed, group):
    payload["employees"] = [
        {k: e[k] for k in ("id", "name", "requested_hours", "available_hours")}
        for e in people
    ]
    payload["coverage"] = [list(c) for c in sorted(needed)]
    payload["daily_limit"] = group["max_daily_hours"]
    return payload


def generate_schedule(group_id, time_limit=20):
    group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
    require_active(group)
    people, needed = employees(group_id), coverage(group_id)
    payload = snapshot(
        generate(people, needed, group["max_daily_hours"], time_limit),
        people,
        needed,
        group,
    )
    with transaction() as db:
        current = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        require_active(current)
        if current["revision"] != group["revision"]:
            raise rules.ValidationError(
                "Availability or coverage changed during generation. Generate again using the new inputs."
            )
        return add_schedule(db, current, payload)


def save_manual_schedule(schedule_id, user, form):
    with transaction() as db:
        row, group = schedule_for_user(schedule_id, user)
        require_active(group)
        if row["source_revision"] != group["revision"]:
            raise rules.ValidationError(
                "This draft is outdated. Generate a new draft from current availability first."
            )
        people, needed = employees(group["id"]), coverage(group["id"])
        assignments = []
        for d, s, p in sorted(needed):
            key = f"cell_{d}_{s}_{p}"
            if key not in form:
                raise rules.ValidationError(
                    "The schedule form is incomplete. Reload and try again."
                )
            if form[key]:
                assignments.append(
                    {
                        "day": d,
                        "slot": s,
                        "position": p,
                        "user_id": rules.integer(form[key], "Employee"),
                    }
                )
        rules.validate_assignments(
            assignments, people, needed, group["max_daily_hours"]
        )
        payload = snapshot(
            {
                "assignments": assignments,
                "method": "Supervisor edited",
                "optimal": False,
                "gap": None,
                "notes": f"Edited from version {row['version']}; all scheduling rules validated.",
            },
            people,
            needed,
            group,
        )
        return add_schedule(db, group, payload)


def publish_schedule(schedule_id, user):
    with transaction() as db:
        row, group = schedule_for_user(schedule_id, user)
        require_active(group)
        if rules.is_open(group):
            raise rules.ValidationError(
                "Close availability or wait for the deadline before publishing this schedule."
            )
        if row["source_revision"] != group["revision"]:
            raise rules.ValidationError(
                "This draft is outdated. Generate a new draft before publishing."
            )
        rules.validate_assignments(
            row["data"]["assignments"],
            employees(group["id"]),
            coverage(group["id"]),
            group["max_daily_hours"],
        )
        db.execute(
            "UPDATE schedules SET state = 'superseded' WHERE group_id = ? AND state = 'published'",
            (group["id"],),
        )
        db.execute(
            "UPDATE schedules SET state = 'published', published_at = ? WHERE id = ?",
            (rules.timestamp(), schedule_id),
        )


def delete_group(group_id, confirmation):
    with transaction() as db:
        group = one("SELECT * FROM groups WHERE id = ?", (group_id,))
        if confirmation != group["name"]:
            raise rules.ValidationError(
                "Type the exact group name to permanently delete its records."
            )
        db.execute("DELETE FROM groups WHERE id = ?", (group_id,))


def schedule_summary(row):
    payload = row["data"]
    lookup = {
        (a["day"], a["slot"], a["position"]): a["user_id"]
        for a in payload["assignments"]
    }
    people = {e["id"]: dict(e, assigned_hours=0) for e in payload["employees"]}
    for a in payload["assignments"]:
        people[a["user_id"]]["assigned_hours"] += rules.SLOTS[a["slot"]]["units"] / 2
    needed = {tuple(c) for c in payload["coverage"]}
    required_hours = sum(rules.SLOTS[s]["units"] / 2 for d, s, p in needed)
    assigned_hours = sum(e["assigned_hours"] for e in people.values())
    return {
        "lookup": lookup,
        "people": people,
        "needed": needed,
        "required_hours": required_hours,
        "assigned_hours": assigned_hours,
        "unfilled_hours": required_hours - assigned_hours,
        "percent": round(100 * assigned_hours / required_hours, 1)
        if required_hours
        else 0,
        "unfilled_count": len(needed - lookup.keys()),
    }
