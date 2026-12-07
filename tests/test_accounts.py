"""Self-service supervisor signup and account management, without a setup account."""

import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import draft, group_values, login, post
from werkzeug.security import check_password_hash

import services
from data import many, one


def supervisor_values(secret, **overrides):
    return {
        "name": "New Supervisor",
        "username": "new_supervisor",
        "password": secret,
        "confirm_password": secret,
        **overrides,
    }


def test_home_and_login_offer_supervisor_signup_without_join_code(app):
    client = app.test_client()
    for route in ("/", "/login"):
        page = client.get(route)
        assert 'href="/register/supervisor"' in page.text
    page = client.get("/register/supervisor")
    assert page.status_code == 200
    assert "Create supervisor account" in page.text
    assert 'name="join_code"' not in page.text
    assert 'name="confirm_password"' in page.text


def test_supervisor_can_register_from_empty_database_and_create_semester(app, password):
    client = app.test_client()
    response = post(client, "/register/supervisor", supervisor_values(password))
    assert response.status_code == 302 and response.location.endswith("/dashboard")
    assert "SUPERVISOR WORKSPACE" in client.get("/dashboard").text
    with app.app_context():
        user = one("SELECT * FROM users WHERE username = 'new_supervisor'")
        assert user["role"] == "supervisor"
        assert check_password_hash(user["password_hash"], password)
        assert not many("SELECT * FROM memberships")
    response = post(client, "/groups/new", group_values())
    assert response.status_code == 302 and "/groups/" in response.location
    assert client.get(response.location).status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": ""},
        {"username": "bad user name"},
        {"password": "short"},
        {"confirm_password": "does-not-match"},
        {"confirm_password": ""},
    ],
)
def test_supervisor_signup_invalid_fields_create_no_account(app, password, overrides):
    response = post(
        app.test_client(),
        "/register/supervisor",
        supervisor_values(password, **overrides),
    )
    assert response.status_code == 400
    assert 'role="alert"' in response.text
    with app.app_context():
        assert not many("SELECT * FROM users")


@pytest.mark.parametrize("route", ["/register", "/register/supervisor"])
def test_web_signup_cannot_skip_password_confirmation(app, password, route):
    values = supervisor_values(password)
    del values["confirm_password"]
    response = post(app.test_client(), route, values)
    assert response.status_code == 400 and "passwords do not match" in response.text
    with app.app_context():
        assert not many("SELECT * FROM users")


def test_supervisor_signup_duplicate_username_is_friendly(app, team):
    response = post(
        app.test_client(),
        "/register/supervisor",
        supervisor_values(team["password"], username="SUPERVISOR"),
    )
    assert response.status_code == 400 and "already in use" in response.text
    with app.app_context():
        assert one("SELECT COUNT(*) AS n FROM users")["n"] == 3


def test_publicly_registered_supervisor_cannot_access_another_workspace(app, team):
    client = app.test_client()
    assert (
        post(
            client, "/register/supervisor", supervisor_values(team["password"])
        ).status_code
        == 302
    )
    gid, sid = team["group_id"], draft(team)
    assert f'href="/groups/{gid}"' not in client.get("/dashboard").text
    for route in (
        f"/groups/{gid}",
        f"/groups/{gid}/settings",
        f"/groups/{gid}/availability.csv",
        f"/schedules/{sid}",
    ):
        assert client.get(route).status_code == 404
    assert post(client, f"/groups/{gid}/generate").status_code == 404
    assert post(client, f"/schedules/{sid}/publish").status_code == 404


def test_profile_change_keeps_ownership_records_and_current_session(app, team):
    sid, gid, uid = draft(team), team["group_id"], team["supervisor_id"]
    other_session = app.test_client()
    login(other_session, "supervisor", team["password"])
    response = post(
        team["supervisor"],
        "/account",
        {
            "action": "profile",
            "name": "Updated Supervisor",
            "username": "desk_owner",
            "current_password": team["password"],
            "user_id": str(team["users"][0]["id"]),
            "role": "employee",
        },
    )
    assert response.status_code == 302
    assert "Updated Supervisor" in team["supervisor"].get("/account").text
    assert team["supervisor"].get(f"/groups/{gid}").status_code == 200
    assert team["supervisor"].get(f"/schedules/{sid}").status_code == 200
    assert other_session.get("/dashboard").status_code == 302
    with app.app_context():
        user = one("SELECT * FROM users WHERE id = ?", (uid,))
        assert user["username"] == "desk_owner" and user["role"] == "supervisor"
        assert (
            one("SELECT supervisor_id FROM groups WHERE id = ?", (gid,))[
                "supervisor_id"
            ]
            == uid
        )
        assert len(services.employees(gid)) == 2
    post(team["supervisor"], "/logout")
    assert (
        post(
            team["supervisor"],
            "/login",
            {"username": "supervisor", "password": team["password"]},
        ).status_code
        == 400
    )
    login(team["supervisor"], "desk_owner", team["password"])


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"current_password": "wrong"}, "current password is incorrect"),
        ({"name": ""}, "Full name"),
        ({"username": "bad username"}, "Username must"),
        ({"username": "employee0"}, "already in use"),
        ({"action": "promote"}, "valid account setting"),
    ],
)
def test_failed_profile_change_is_atomic(app, team, changes, message):
    values = {
        "action": "profile",
        "name": "Changed Name",
        "username": "changed_name",
        "current_password": team["password"],
        **changes,
    }
    response = post(team["supervisor"], "/account", values)
    assert response.status_code == 400 and message in response.text
    with app.app_context():
        user = one("SELECT * FROM users WHERE id = ?", (team["supervisor_id"],))
        assert user["name"] == "Desk Supervisor" and user["username"] == "supervisor"
        assert user["session_version"] == 1


def test_employee_profile_edit_cannot_change_role_or_another_account(app, team):
    uid = team["users"][0]["id"]
    response = post(
        team["employees"][0],
        "/account",
        {
            "action": "profile",
            "name": "Employee Renamed",
            "username": "renamed_employee",
            "current_password": team["password"],
            "role": "supervisor",
            "user_id": team["supervisor_id"],
        },
    )
    assert response.status_code == 302
    with app.app_context():
        employee = one("SELECT * FROM users WHERE id = ?", (uid,))
        assert (
            employee["role"] == "employee"
            and employee["username"] == "renamed_employee"
        )
        assert (
            one("SELECT username FROM users WHERE id = ?", (team["supervisor_id"],))[
                "username"
            ]
            == "supervisor"
        )
    assert team["employees"][0].get("/groups/new").status_code == 403


def test_supervisor_changes_password_through_account_page(app, team):
    password = "Updated!" + secrets.token_urlsafe(14)
    assert (
        post(
            team["supervisor"],
            "/account",
            {
                "action": "password",
                "current_password": team["password"],
                "password": password,
                "confirm_password": password,
            },
        ).status_code
        == 302
    )
    post(team["supervisor"], "/logout")
    assert (
        post(
            team["supervisor"],
            "/login",
            {"username": "supervisor", "password": team["password"]},
        ).status_code
        == 400
    )
    login(team["supervisor"], "supervisor", password)


def test_new_signup_and_account_updates_require_csrf(app, team, password):
    assert (
        app.test_client()
        .post("/register/supervisor", data=supervisor_values(password))
        .status_code
        == 400
    )
    response = team["supervisor"].post(
        "/account",
        data={
            "action": "profile",
            "name": "Bad",
            "username": "bad_change",
            "current_password": password,
        },
    )
    assert response.status_code == 400 and "form expired" in response.text


def test_setup_prepares_app_without_prompting_for_supervisor(app, tmp_path, password):
    source = Path(__file__).resolve().parents[1]
    copy = tmp_path / "fresh-project"
    copy.mkdir()
    for name in (
        "setup_local.py",
        "app.py",
        "services.py",
        "domain.py",
        "scheduler.py",
        "data.py",
        "schema.sql",
    ):
        shutil.copy2(source / name, copy / name)
    environment = {
        **os.environ,
        "SECRET_KEY": secrets.token_hex(32),
        "DATABASE_PATH": app.config["DATABASE"],
    }
    result = subprocess.run(
        [sys.executable, "setup_local.py"],
        cwd=copy,
        env=environment,
        input="",
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Create supervisor account on the website" in result.stdout
    with sqlite3.connect(app.config["DATABASE"]) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    with app.app_context():
        services.create_user(supervisor_values(password), role="supervisor")
    original_config = (copy / ".env").read_bytes()
    result = subprocess.run(
        [sys.executable, "setup_local.py"],
        cwd=copy,
        env=environment,
        input="",
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0 and (copy / ".env").read_bytes() == original_config
    with sqlite3.connect(app.config["DATABASE"]) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
