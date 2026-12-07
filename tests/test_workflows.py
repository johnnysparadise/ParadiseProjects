"""Meaningful end-to-end request tests: real CSRF, SQLite, and optimization."""

import csv
import io
import json
import secrets
from datetime import timedelta

import pytest
from conftest import (
    close_and_publish,
    draft,
    login,
    post,
    settings_values,
)
from werkzeug.security import check_password_hash

import services
from app import create_app
from data import many, one
from domain import ValidationError, now_utc, parse_deadline, validate_assignments


def test_public_pages_and_friendly_errors(app):
    client = app.test_client()
    for path in ("/", "/login", "/register", "/guide", "/healthcheck"):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    assert client.get("/missing").status_code == 404
    assert "back on track" in client.get("/missing").text
    assert client.get("/dashboard").status_code == 302
    assert client.post("/register", data={}).status_code == 400


def test_secrets_required_and_not_hardcoded(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(
            {
                "SECRET_KEY": "replace-this-placeholder",
                "DATABASE": str(tmp_path / "bad.sqlite3"),
            }
        )


def test_role_dashboards_templates_and_saved_availability(app, team):
    gid, sup, emp = team["group_id"], team["supervisor"], team["employees"][0]
    for path in (
        "/dashboard",
        f"/groups/{gid}",
        f"/groups/{gid}/settings",
        f"/groups/{gid}/coverage",
        "/account",
    ):
        response = sup.get(path)
        assert response.status_code == 200, (path, response.text)
        assert "style.css" in response.text and "app.js" in response.text
    assert "SUPERVISOR WORKSPACE" in sup.get("/dashboard").text
    assert "EMPLOYEE WORKSPACE" in emp.get("/dashboard").text
    response = emp.get(f"/groups/{gid}/availability")
    assert response.status_code == 200
    assert 'value="0:1"' in response.text and "checked" in response.text
    assert "Saved submission" in response.text
    with app.app_context():
        user = one("SELECT * FROM users WHERE id = ?", (team["users"][0]["id"],))
        assert user["password_hash"] != team["password"]
        assert check_password_hash(user["password_hash"], team["password"])


def test_employee_signup_cannot_create_supervisor(app, team):
    client = app.test_client()
    response = post(
        client,
        "/register",
        {
            "username": "new_employee",
            "name": "New Employee",
            "role": "supervisor",
            "password": team["password"],
            "confirm_password": team["password"],
            "join_code": team["group"]["join_code"],
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert (
            one("SELECT role FROM users WHERE username = 'new_employee'")["role"]
            == "employee"
        )
    assert client.get("/groups/new").status_code == 403


@pytest.mark.parametrize(
    "values,expected",
    [
        ({"requested_hours": "nan"}, "half-hour"),
        ({"requested_hours": "infinity"}, "half-hour"),
        ({"requested_hours": "20.5"}, "half-hour"),
        ({"requested_hours": "8.1"}, "half-hour"),
        ({"available": ["99:1"]}, "invalid"),
        ({"available": ["0:1", "0:1"]}, "invalid"),
        ({"available": ["0:1"], "requested_hours": "1"}, "2-hour"),
        ({"available": ["0:1", "0:2"], "requested_hours": "8"}, "at least"),
    ],
)
def test_bad_availability_is_friendly_and_atomic(app, team, values, expected):
    gid, uid = team["group_id"], team["users"][0]["id"]
    form = {
        "availability_version": "1",
        "requested_hours": "8",
        "available": [f"{d}:{s}" for d in range(2) for s in range(1, 5)],
    }
    form.update(values)
    response = post(team["employees"][0], f"/groups/{gid}/availability", form)
    assert response.status_code == 400
    assert expected in response.text
    with app.app_context():
        assert (
            one(
                "SELECT availability_version FROM memberships WHERE group_id = ? AND user_id = ?",
                (gid, uid),
            )["availability_version"]
            == 1
        )
        assert (
            len(
                many(
                    "SELECT * FROM availability WHERE group_id = ? AND user_id = ?",
                    (gid, uid),
                )
            )
            == 8
        )


def test_expired_deadline_cannot_be_bypassed_by_old_form(app, team):
    gid = team["group_id"]
    assert team["employees"][0].get(f"/groups/{gid}/availability").status_code == 200
    with app.app_context(), services.transaction() as db:
        db.execute(
            "UPDATE groups SET deadline = ? WHERE id = ?",
            ((now_utc() - timedelta(seconds=1)).isoformat(), gid),
        )
    response = post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {"availability_version": "1", "requested_hours": "0"},
    )
    assert response.status_code == 400 and "Availability is closed" in response.text


def test_extend_deadline_reopens_and_preserves_data(app, team):
    gid = team["group_id"]
    post(team["supervisor"], f"/groups/{gid}/state", {"action": "close"})
    form = settings_values(team["group"])
    form["deadline"] = (now_utc() + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M")
    response = post(team["supervisor"], f"/groups/{gid}/settings", form)
    assert response.status_code == 302
    response = post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {"availability_version": "1", "requested_hours": "0"},
    )
    assert response.status_code == 302
    with app.app_context():
        assert len(services.employees(gid)) == 2


def test_old_tab_cannot_overwrite_new_submission(app, team):
    gid = team["group_id"]
    response = post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {"availability_version": "1", "requested_hours": "0"},
    )
    assert response.status_code == 302
    response = post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {"availability_version": "1", "requested_hours": "0"},
    )
    assert response.status_code == 400 and "another tab" in response.text


def test_zero_hours_opt_out_and_no_submissions_generate_friendly(app, team):
    gid = team["group_id"]
    for client in team["employees"]:
        assert (
            post(
                client,
                f"/groups/{gid}/availability",
                {"availability_version": "1", "requested_hours": "0"},
            ).status_code
            == 302
        )
    response = post(
        team["supervisor"], f"/groups/{gid}/generate", follow_redirects=True
    )
    assert "request hours before generation" in response.text


def test_generator_fills_known_feasible_demand_without_conflicts(app, team):
    sid = draft(team)
    response = team["supervisor"].get(f"/schedules/{sid}")
    assert response.status_code == 200 and "100.0" in response.text
    with app.app_context():
        user = one("SELECT * FROM users WHERE id = ?", (team["supervisor_id"],))
        row, group = services.schedule_for_user(sid, user)
        summary = services.schedule_summary(row)
        assert summary["assigned_hours"] == 16
        assert summary["unfilled_hours"] == 0
        assert all(e["assigned_hours"] == 8 for e in summary["people"].values())
        validate_assignments(
            row["data"]["assignments"],
            services.employees(group["id"]),
            services.coverage(group["id"]),
            8,
        )


def test_infeasible_coverage_is_visible_without_overbooking(app, team):
    gid = team["group_id"]
    with app.app_context():
        rev = one("SELECT revision FROM groups WHERE id = ?", (gid,))["revision"]
    # Three concurrent workstations but only two available employees.
    needed = [f"{d}:{s}:{p}" for d in range(2) for s in range(1, 5) for p in range(3)]
    post(
        team["supervisor"],
        f"/groups/{gid}/coverage",
        {"revision": str(rev), "needed": needed},
    )
    sid = draft(team)
    response = team["supervisor"].get(f"/schedules/{sid}")
    assert "8 person-hours still need coverage" in response.text
    assert "Unfilled" in response.text


def test_publish_waits_for_close_then_employee_can_view_and_export(app, team):
    sid = draft(team)
    for route in (f"/schedules/{sid}", f"/schedules/{sid}/schedule.csv"):
        assert team["employees"][0].get(route).status_code == 404
    response = post(
        team["supervisor"], f"/schedules/{sid}/publish", follow_redirects=True
    )
    assert "Close availability" in response.text
    response = close_and_publish(team, sid)
    assert "Schedule published" in response.text
    assert team["employees"][0].get(f"/schedules/{sid}").status_code == 200
    response = team["employees"][0].get(f"/schedules/{sid}/schedule.csv?scope=mine")
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert (
        response.mimetype == "text/csv"
        and "attachment" in response.headers["Content-Disposition"]
    )
    assert len(rows) == 9
    assert all(r[11] == "Alex Employee" for r in rows[1:])


def test_changed_availability_blocks_stale_publish(app, team):
    sid, gid = draft(team), team["group_id"]
    post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {"availability_version": "1", "requested_hours": "0"},
    )
    response = close_and_publish(team, sid)
    assert "draft is outdated" in response.text
    assert team["employees"][0].get(f"/schedules/{sid}").status_code == 404


def test_changes_during_generation_are_detected(app, team, monkeypatch):
    original = services.generate

    def change_during_generation(*args, **kwargs):
        result = original(*args, **kwargs)
        with services.transaction() as db:
            db.execute(
                "UPDATE groups SET revision = revision + 1 WHERE id = ?",
                (team["group_id"],),
            )
        return result

    monkeypatch.setattr(services, "generate", change_during_generation)
    response = post(
        team["supervisor"],
        f"/groups/{team['group_id']}/generate",
        follow_redirects=True,
    )
    assert "changed during generation" in response.text
    with app.app_context():
        assert not many("SELECT * FROM schedules")


def edit_form(app, sid):
    with app.app_context():
        row = one("SELECT payload FROM schedules WHERE id = ?", (sid,))
        payload = json.loads(row["payload"])
        assigned = {
            (a["day"], a["slot"], a["position"]): str(a["user_id"])
            for a in payload["assignments"]
        }
        return {
            f"cell_{d}_{s}_{p}": assigned.get((d, s, p), "")
            for d, s, p in payload["coverage"]
        }


def test_manual_edit_creates_new_version_and_keeps_history(app, team):
    sid = draft(team)
    assert team["supervisor"].get(f"/schedules/{sid}/edit").status_code == 200
    response = post(team["supervisor"], f"/schedules/{sid}/edit", edit_form(app, sid))
    assert response.status_code == 302
    newer = int(response.location.rsplit("/", 1)[1])
    assert newer != sid
    close_and_publish(team, sid)
    post(team["supervisor"], f"/schedules/{newer}/publish")
    with app.app_context():
        rows = many("SELECT state FROM schedules ORDER BY id")
        assert [r["state"] for r in rows] == ["superseded", "published"]
    assert team["employees"][0].get(f"/schedules/{sid}").status_code == 200


def test_manual_edit_rejects_double_booking_and_does_not_save(app, team):
    sid = draft(team)
    form = edit_form(app, sid)
    form["cell_0_1_0"] = form["cell_0_1_1"] = str(team["users"][0]["id"])
    response = post(team["supervisor"], f"/schedules/{sid}/edit", form)
    assert response.status_code == 400 and "two positions" in response.text
    with app.app_context():
        assert len(many("SELECT id FROM schedules")) == 1


def test_manual_edit_rejects_weekly_over_request(app, team):
    sid = draft(team)
    form = edit_form(app, sid)
    for key in form:
        form[key] = str(team["users"][0]["id"]) if key.endswith("_0") else ""
    # Add P2 assignments at other slots would collide, so use a stricter request
    # through a real new employee availability submission, then generate fresh.
    gid = team["group_id"]
    post(
        team["employees"][0],
        f"/groups/{gid}/availability",
        {
            "availability_version": "1",
            "requested_hours": "4",
            "available": [f"{d}:{s}" for d in range(2) for s in range(1, 5)],
        },
    )
    sid = draft(team)
    form = edit_form(app, sid)
    for key in form:
        form[key] = str(team["users"][0]["id"]) if key.endswith("_0") else ""
    response = post(team["supervisor"], f"/schedules/{sid}/edit", form)
    assert (
        response.status_code == 400
        and "exceed their requested weekly hours" in response.text
    )


def test_cross_account_routes_and_exports_are_protected(app, team):
    gid, sid = team["group_id"], draft(team)
    other = app.test_client()
    with app.app_context():
        services.create_user(
            {
                "username": "other_supervisor",
                "name": "Other Supervisor",
                "password": team["password"],
            },
            "supervisor",
        )
    login(other, "other_supervisor", team["password"])
    for path in (
        f"/groups/{gid}",
        f"/groups/{gid}/settings",
        f"/groups/{gid}/coverage",
        f"/groups/{gid}/availability.csv",
        f"/schedules/{sid}",
        f"/schedules/{sid}/edit",
        f"/schedules/{sid}/schedule.csv",
    ):
        assert other.get(path).status_code == 404, path
    for path in (
        f"/groups/{gid}/generate",
        f"/groups/{gid}/delete",
        f"/schedules/{sid}/publish",
    ):
        assert post(other, path).status_code == 404, path
    assert (
        team["employees"][0].get(f"/groups/{gid}/availability.csv").status_code == 403
    )
    assert post(team["employees"][0], f"/schedules/{sid}/publish").status_code == 403


def test_archive_remove_restore_keep_records(app, team):
    gid, uid, sup = team["group_id"], team["users"][0]["id"], team["supervisor"]
    sid = draft(team)
    post(sup, f"/groups/{gid}/members/{uid}", {"action": "remove"})
    assert team["employees"][0].get(f"/groups/{gid}").status_code == 404
    post(sup, f"/groups/{gid}/members/{uid}", {"action": "restore"})
    assert (
        "Saved submission"
        in team["employees"][0].get(f"/groups/{gid}/availability").text
    )
    post(sup, f"/groups/{gid}/state", {"action": "archive"})
    response = post(sup, f"/groups/{gid}/generate", follow_redirects=True)
    assert "semester is archived" in response.text
    assert sup.get(f"/schedules/{sid}").status_code == 200
    post(sup, f"/groups/{gid}/state", {"action": "restore"})
    assert team["employees"][0].get(f"/groups/{gid}").status_code == 200


def test_csv_sanitizes_spreadsheet_formulas(app, team):
    gid = team["group_id"]
    form = settings_values(team["group"])
    form["name"] = "=2+2"
    post(team["supervisor"], f"/groups/{gid}/settings", form)
    response = team["supervisor"].get(f"/groups/{gid}/availability.csv")
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert rows[1][0] == "'=2+2"
    assert "password_hash" not in response.text


def test_restart_keeps_users_availability_and_schedules(app, team):
    sid = draft(team)
    restarted = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": app.config["SECRET_KEY"],
            "DATABASE": app.config["DATABASE"],
        }
    )
    new_client = restarted.test_client()
    login(new_client, "supervisor", team["password"])
    assert "OIT Service Desk" in new_client.get("/dashboard").text
    assert new_client.get(f"/schedules/{sid}").status_code == 200
    with restarted.app_context():
        assert len(services.employees(team["group_id"])) == 2
        assert len(many("SELECT * FROM availability")) == 16


def test_delete_requires_exact_confirmation_and_cascades_only_group(app, team):
    gid, sup = team["group_id"], team["supervisor"]
    draft(team)
    response = post(
        sup, f"/groups/{gid}/delete", {"confirmation": "wrong"}, follow_redirects=True
    )
    assert "exact group name" in response.text
    response = post(
        sup, f"/groups/{gid}/delete", {"confirmation": team["group"]["name"]}
    )
    assert response.status_code == 302
    with app.app_context():
        assert one("SELECT COUNT(*) AS n FROM users")["n"] == 3
        for table in ("groups", "memberships", "availability", "coverage", "schedules"):
            assert one(f"SELECT COUNT(*) AS n FROM {table}")["n"] == 0


def test_wrong_password_throttle_and_password_change_revokes_sessions(app, team):
    extra = app.test_client()
    login(extra, "employee0", team["password"])
    changed = "New!" + secrets.token_urlsafe(14)
    response = post(
        team["employees"][0],
        "/account",
        {
            "current_password": team["password"],
            "password": changed,
            "confirm_password": changed,
        },
    )
    assert response.status_code == 302
    assert extra.get("/dashboard").status_code == 302
    unknown = app.test_client()
    for _ in range(10):
        assert (
            post(
                unknown, "/login", {"username": "unknown", "password": "wrong"}
            ).status_code
            == 400
        )
    assert (
        post(
            unknown, "/login", {"username": "unknown", "password": "wrong"}
        ).status_code
        == 429
    )


def test_csrf_token_required_even_for_authenticated_actions(app, team):
    response = team["supervisor"].post(
        f"/groups/{team['group_id']}/state", data={"action": "close"}
    )
    assert response.status_code == 400 and "form expired" in response.text


def test_cli_backup_and_reset_password(app, team, tmp_path):
    runner = app.test_cli_runner()
    target = tmp_path / "backup.sqlite3"
    result = runner.invoke(args=["backup-db", str(target)])
    assert result.exit_code == 0, result.output
    assert target.exists() and target.stat().st_size > 0
    assert runner.invoke(args=["backup-db", str(target)]).exit_code != 0
    password = "Reset!" + secrets.token_urlsafe(12)
    result = runner.invoke(args=["reset-password", "employee0", "--password", password])
    assert result.exit_code == 0, result.output
    assert team["employees"][0].get("/dashboard").status_code == 302
    client = app.test_client()
    login(client, "employee0", password)


def test_daylight_saving_deadline_validation():
    # Future years keep the test independent of the day it is run.
    with pytest.raises(ValidationError, match="clock change"):
        parse_deadline("2030-03-10T02:30", "America/Chicago")
    with pytest.raises(ValidationError, match="occurs twice"):
        parse_deadline("2030-11-03T01:30", "America/Chicago")


def test_non_ascii_bad_csrf_is_a_friendly_error(app, team):
    response = team["supervisor"].post(
        f"/groups/{team['group_id']}/state",
        data={"csrf_token": "invalid-é-token", "action": "close"},
    )
    assert response.status_code == 400 and "form expired" in response.text


def test_existing_employee_joins_new_semester_with_same_account(app, team):
    from conftest import group_values

    values = group_values()
    values["name"] = "Next Semester Desk"
    response = post(team["supervisor"], "/groups/new", values)
    gid = int(response.location.rsplit("/", 1)[1])
    with app.app_context():
        code = one("SELECT join_code FROM groups WHERE id = ?", (gid,))["join_code"]
    response = post(team["employees"][0], "/groups/join", {"join_code": code})
    assert response.status_code == 302
    assert "Next Semester Desk" in team["employees"][0].get("/dashboard").text
    with app.app_context():
        assert one("SELECT COUNT(*) AS n FROM users")["n"] == 3
        assert (
            one(
                "SELECT COUNT(*) AS n FROM memberships WHERE user_id = ?",
                (team["users"][0]["id"],),
            )["n"]
            == 2
        )
