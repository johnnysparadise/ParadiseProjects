"""Isolated fixtures. Tests use a TEMPORARY database and random test secrets."""

import re
import secrets
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import services
from app import create_app
from data import many, one
from domain import now_utc


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": secrets.token_hex(32),
            "DATABASE": str(tmp_path / "test.sqlite3"),
            "SOLVER_TIME_LIMIT": 5,
        }
    )


@pytest.fixture
def password():
    return "Practice!" + secrets.token_urlsafe(12)


def post(client, path, values=None, **kwargs):
    response = client.get("/login", follow_redirects=True)
    token = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.text)
    assert token, response.text
    return client.post(
        path, data={**(values or {}), "csrf_token": token.group(1)}, **kwargs
    )


def login(client, username, password):
    response = post(client, "/login", {"username": username, "password": password})
    assert response.status_code == 302, response.text


def group_values():
    return {
        "name": "OIT Service Desk",
        "semester": "Spring 2027",
        "start_date": (now_utc().date() + timedelta(days=30)).isoformat(),
        "end_date": (now_utc().date() + timedelta(days=150)).isoformat(),
        "timezone": "UTC",
        "deadline": (now_utc() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
        "max_daily_hours": "8",
    }


def settings_values(group):
    values = {
        k: group[k]
        for k in (
            "name",
            "semester",
            "start_date",
            "end_date",
            "timezone",
            "max_daily_hours",
            "announcement",
        )
    }
    from datetime import datetime
    from zoneinfo import ZoneInfo

    values["deadline"] = (
        datetime.fromisoformat(group["deadline"])
        .astimezone(ZoneInfo(group["timezone"]))
        .strftime("%Y-%m-%dT%H:%M")
    )
    return values


@pytest.fixture
def team(app, password):
    supervisor = app.test_client()
    with app.app_context():
        supervisor_id = services.create_user(
            {
                "username": "supervisor",
                "name": "Desk Supervisor",
                "password": password,
                "confirm_password": password,
            },
            "supervisor",
        )
    login(supervisor, "supervisor", password)
    response = post(supervisor, "/groups/new", group_values())
    assert response.status_code == 302, response.text
    gid = int(response.location.rsplit("/", 1)[1])
    with app.app_context():
        group = one("SELECT * FROM groups WHERE id = ?", (gid,))
    employees = []
    for i, name in enumerate(("Alex Employee", "Jordan Employee")):
        client = app.test_client()
        response = post(
            client,
            "/register",
            {
                "username": f"employee{i}",
                "name": name,
                "password": password,
                "confirm_password": password,
                "join_code": group["join_code"],
            },
        )
        assert response.status_code == 302, response.text
        response = post(
            client,
            f"/groups/{gid}/availability",
            {
                "availability_version": "0",
                "requested_hours": "8",
                "available": [f"{d}:{s}" for d in range(2) for s in range(1, 5)],
            },
        )
        assert response.status_code == 302, response.text
        employees.append(client)
    with app.app_context():
        revision = one("SELECT revision FROM groups WHERE id = ?", (gid,))["revision"]
    needed = [f"{d}:{s}:{p}" for d in range(2) for s in range(1, 5) for p in range(2)]
    response = post(
        supervisor,
        f"/groups/{gid}/coverage",
        {"revision": str(revision), "needed": needed},
    )
    assert response.status_code == 302, response.text
    with app.app_context():
        group = one("SELECT * FROM groups WHERE id = ?", (gid,))
        users = many(
            "SELECT id, username FROM users WHERE role = 'employee' ORDER BY username"
        )
    return {
        "supervisor": supervisor,
        "supervisor_id": supervisor_id,
        "group_id": gid,
        "group": group,
        "employees": employees,
        "users": users,
        "password": password,
    }


def draft(team):
    response = post(team["supervisor"], f"/groups/{team['group_id']}/generate")
    assert response.status_code == 302 and "/schedules/" in response.location, (
        response.text
    )
    return int(response.location.rsplit("/", 1)[1])


def close_and_publish(team, sid):
    post(team["supervisor"], f"/groups/{team['group_id']}/state", {"action": "close"})
    return post(team["supervisor"], f"/schedules/{sid}/publish", follow_redirects=True)
