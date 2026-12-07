"""JOHNNY ON THE SPOT — Flask entry point (APPLICATION TIER).

Read order for class review:
  1. app.py: configuration, authentication, routes, and friendly errors.
  2. services.py / domain.py / scheduler.py: actual business logic.
  3. data.py / schema.sql: permanent SQLite data tier.
  4. templates/ and static/: HTML/Jinja, custom CSS, meaningful JavaScript.

Run: python setup_local.py (once), then python app.py.
"""

import csv
import hashlib
import io
import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

import click
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import data
import domain as rules
import services

BASE = Path(__file__).resolve().parent


def create_app(test_config=None):
    # CONFIGURATION & SECURITY: secrets come only from the process or local .env.
    load_dotenv(BASE / ".env")
    app = Flask(__name__)
    database = Path(os.getenv("DATABASE_PATH", "instance/johnny_on_the_spot.sqlite3"))
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        DATABASE=str(database if database.is_absolute() else BASE / database),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=1024 * 1024,
        SOLVER_TIME_LIMIT=20,
    )
    if test_config:
        app.config.update(test_config)
    key = app.config.get("SECRET_KEY")
    if (
        not key
        or len(key) < 32
        or key.lower().startswith(("replace", "your-", "change"))
    ):
        raise RuntimeError(
            "Set a random SECRET_KEY of at least 32 characters in .env. Run python setup_local.py first."
        )
    app.teardown_appcontext(data.close_db)
    with app.app_context():
        data.init_db()

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        uid = session.get("user_id")
        if uid:
            user = data.one("SELECT * FROM users WHERE id = ?", (uid,))
            if user and user["session_version"] == session.get("session_version"):
                g.user = user
            else:
                session.clear()
        if request.method == "POST":
            sent, expected = (
                request.form.get("csrf_token", ""),
                session.get("csrf_token", ""),
            )
            if (
                not sent
                or not expected
                or not secrets.compare_digest(
                    sent.encode("utf-8"), expected.encode("utf-8")
                )
            ):
                return render_template(
                    "error.html",
                    code=400,
                    message="This form expired. Reload the page and submit it again.",
                ), 400

    def login_required(role=None):
        def decorate(fn):
            @wraps(fn)
            def wrapped(*args, **kwargs):
                if not g.user:
                    flash("Log in to continue.", "info")
                    return redirect(url_for("login"))
                if role and g.user["role"] != role:
                    abort(403)
                return fn(*args, **kwargs)

            return wrapped

        return decorate

    def sign_in(user):
        session.clear()
        session["user_id"], session["session_version"] = (
            user["id"],
            user["session_version"],
        )
        session.permanent = True

    @app.context_processor
    def shared_template_context():
        return {
            "user": g.get("user"),
            "csrf_token": csrf_token,
            "DAYS": rules.DAYS,
            "SLOTS": rules.SLOTS,
            "POSITIONS": rules.POSITIONS,
            "TIMEZONES": rules.TIMEZONES,
            "is_open": rules.is_open,
        }

    @app.template_filter("localtime")
    def localtime(value, zone="America/Chicago"):
        if not value:
            return "Not submitted"
        return (
            datetime.fromisoformat(value)
            .astimezone(ZoneInfo(zone))
            .strftime("%b %d, %Y · %I:%M %p %Z")
        )

    @app.template_filter("datetime_input")
    def datetime_input(value, zone="America/Chicago"):
        return (
            datetime.fromisoformat(value)
            .astimezone(ZoneInfo(zone))
            .strftime("%Y-%m-%dT%H:%M")
        )

    @app.template_filter("hours")
    def format_hours(value):
        return f"{value:g}"

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    # ROUTES: public pages and authenticated account workflows.
    @app.get("/")
    def index():
        if g.user:
            return redirect(url_for("dashboard"))
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        error, status = None, 200
        if request.method == "POST":
            username = (request.form.get("username") or "").strip().lower()[:100]
            identity = hashlib.sha256(
                f"{username}|{request.remote_addr}".encode()
            ).hexdigest()
            attempt = data.one(
                "SELECT * FROM login_attempts WHERE identity = ?", (identity,)
            )
            if (
                attempt
                and time.time() - attempt["started_at"] < 900
                and attempt["count"] >= 10
            ):
                error, status = (
                    "Too many attempts. Wait 15 minutes before trying again.",
                    429,
                )
            else:
                candidate = data.one(
                    "SELECT * FROM users WHERE username = ?", (username,)
                )
                submitted_password = request.form.get("password", "")
                if (
                    candidate
                    and len(submitted_password) <= 128
                    and check_password_hash(
                        candidate["password_hash"], submitted_password
                    )
                ):
                    with services.transaction() as db:
                        db.execute(
                            "DELETE FROM login_attempts WHERE identity = ?", (identity,)
                        )
                    sign_in(candidate)
                    return redirect(url_for("dashboard"))
                with services.transaction() as db:
                    if not attempt or time.time() - attempt["started_at"] >= 900:
                        db.execute(
                            "INSERT OR REPLACE INTO login_attempts (identity, count, started_at) VALUES (?, 1, ?)",
                            (identity, time.time()),
                        )
                    else:
                        db.execute(
                            "UPDATE login_attempts SET count = count + 1 WHERE identity = ?",
                            (identity,),
                        )
                    db.execute(
                        "DELETE FROM login_attempts WHERE started_at < ?",
                        (time.time() - 86400,),
                    )
                error, status = "The username or password is incorrect.", 400
        return render_template("login.html", error=error), status

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("dashboard"))
        error = None
        if request.method == "POST":
            try:
                uid = services.create_user(
                    request.form, require_confirmation=True
                )  # Always EMPLOYEE; no role accepted from browser.
                sign_in(data.one("SELECT * FROM users WHERE id = ?", (uid,)))
                flash(
                    "Account created. Submit your availability to finish joining your semester.",
                    "success",
                )
                return redirect(url_for("dashboard"))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "register.html", account_role="employee", error=error
        ), 400 if error else 200

    @app.route("/register/supervisor", methods=["GET", "POST"])
    def supervisor_register():
        """Supervisors create their own account and a separate workspace."""
        if g.user:
            return redirect(url_for("dashboard"))
        error = None
        if request.method == "POST":
            try:
                uid = services.create_user(
                    request.form, role="supervisor", require_confirmation=True
                )
                sign_in(data.one("SELECT * FROM users WHERE id = ?", (uid,)))
                flash(
                    "Your supervisor account is ready. Create a semester to invite your team.",
                    "success",
                )
                return redirect(url_for("dashboard"))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "register.html", account_role="supervisor", error=error
        ), 400 if error else 200

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/account", methods=["GET", "POST"])
    @login_required()
    def account():
        error = None
        action = request.form.get("action", "password")
        if request.method == "POST":
            try:
                sign_in(services.update_account(g.user["id"], request.form))
                flash(
                    (
                        "Account details updated."
                        if action == "profile"
                        else "Password updated."
                    )
                    + " Other signed-in sessions have been ended.",
                    "success",
                )
                return redirect(url_for("account"))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "account.html", error=error, account_action=action
        ), 400 if error else 200

    @app.get("/dashboard")
    @login_required()
    def dashboard():
        if g.user["role"] == "supervisor":
            groups = data.many(
                "SELECT * FROM groups WHERE supervisor_id = ? ORDER BY archived, created_at DESC",
                (g.user["id"],),
            )
        else:
            groups = data.many(
                """SELECT g.* FROM groups g JOIN memberships m ON m.group_id = g.id
                                  WHERE m.user_id = ? AND m.active = 1 ORDER BY g.archived, g.created_at DESC""",
                (g.user["id"],),
            )
        for group in groups:
            roster = services.employees(group["id"])
            group["employees_count"] = len(roster)
            group["submitted_count"] = sum(bool(e["submitted_at"]) for e in roster)
            group["published"] = data.one(
                "SELECT id, version FROM schedules WHERE group_id = ? AND state = 'published'",
                (group["id"],),
            )
        return render_template("dashboard.html", groups=groups)

    @app.post("/groups/join")
    @login_required("employee")
    def join_group():
        try:
            gid = services.join_group(request.form.get("join_code"), g.user["id"])
            flash(
                "You have joined this semester. Add your availability below.", "success"
            )
            return redirect(url_for("group_detail", group_id=gid))
        except rules.ValidationError as e:
            flash(str(e), "error")
            return redirect(url_for("dashboard"))

    # SUPERVISOR: semester ownership is checked on every route, including CSV.
    @app.route("/groups/new", methods=["GET", "POST"])
    @login_required("supervisor")
    def new_group():
        error = None
        if request.method == "POST":
            try:
                gid = services.create_group(request.form, g.user["id"])
                flash(
                    "Semester created. Share its join code with your employees, then review coverage needs.",
                    "success",
                )
                return redirect(url_for("group_detail", group_id=gid))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "group_form.html", group=None, values=request.form, error=error
        ), 400 if error else 200

    @app.get("/groups/<int:group_id>")
    @login_required()
    def group_detail(group_id):
        group = services.group_for_user(group_id, g.user)
        people = services.employees(group_id, active_only=False)
        active = [e for e in people if e["active"]]
        history = data.many(
            "SELECT id, version, state, created_at, source_revision FROM schedules WHERE group_id = ? ORDER BY version DESC",
            (group_id,),
        )
        if g.user["role"] == "employee":
            history = [r for r in history if r["state"] != "draft"]
        member = next((e for e in active if e["id"] == g.user["id"]), None)
        needed = services.coverage(group_id)
        return render_template(
            "group_detail.html",
            group=group,
            people=people,
            active=active,
            member=member,
            history=history,
            submitted_count=sum(bool(e["submitted_at"]) for e in active),
            requested_hours=sum(
                e["requested_hours"] for e in active if e["submitted_at"]
            ),
            required_hours=sum(rules.SLOTS[s]["units"] / 2 for d, s, p in needed),
        )

    @app.route("/groups/<int:group_id>/settings", methods=["GET", "POST"])
    @login_required("supervisor")
    def group_settings(group_id):
        group = services.group_for_user(group_id, g.user)
        error = None
        if request.method == "POST":
            try:
                services.update_settings(group_id, request.form)
                flash(
                    "Settings saved. A changed deadline reopens submissions until that time.",
                    "success",
                )
                return redirect(url_for("group_detail", group_id=group_id))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "group_form.html",
            group=group,
            values=request.form if request.method == "POST" else group,
            error=error,
        ), 400 if error else 200

    @app.post("/groups/<int:group_id>/state")
    @login_required("supervisor")
    def group_state(group_id):
        services.group_for_user(group_id, g.user)
        try:
            services.toggle_group(group_id, request.form.get("action"))
            flash("Group status updated. Saved records have been kept.", "success")
        except rules.ValidationError as e:
            flash(str(e), "error")
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/<int:group_id>/coverage", methods=["GET", "POST"])
    @login_required("supervisor")
    def group_coverage(group_id):
        group = services.group_for_user(group_id, g.user)
        error = None
        needed = services.coverage(group_id)
        if request.method == "POST":
            try:
                services.update_coverage(group_id, request.form)
                flash(
                    "Coverage requirements saved. Generate a new draft to use changes.",
                    "success",
                )
                return redirect(url_for("group_detail", group_id=group_id))
            except rules.ValidationError as e:
                error = str(e)
                try:
                    needed = rules.parse_cells(
                        request.form.getlist("needed"), (5, 11, 6)
                    )
                except rules.ValidationError:
                    pass
        return render_template(
            "coverage.html", group=group, needed=needed, error=error
        ), 400 if error else 200

    # EMPLOYEE: saved availability is editable only before the server deadline.
    @app.route("/groups/<int:group_id>/availability", methods=["GET", "POST"])
    @login_required("employee")
    def availability(group_id):
        group = services.group_for_user(group_id, g.user)
        employee = next(
            e for e in services.employees(group_id) if e["id"] == g.user["id"]
        )
        error = None
        cells, requested = employee["availability"], employee["requested_hours"]
        if request.method == "POST":
            try:
                services.save_availability(group_id, g.user["id"], request.form)
                flash(
                    "Availability saved. You may return and edit it before the deadline.",
                    "success",
                )
                return redirect(url_for("availability", group_id=group_id))
            except rules.ValidationError as e:
                error = str(e)
                try:
                    cells = rules.parse_cells(
                        request.form.getlist("available"), (5, 11)
                    )
                except rules.ValidationError:
                    pass
                requested = request.form.get("requested_hours", requested)
        return render_template(
            "availability.html",
            group=group,
            employee=employee,
            cells=cells,
            requested=requested,
            readonly=not rules.is_open(group),
            error=error,
        ), 400 if error else 200

    @app.get("/groups/<int:group_id>/employees/<int:user_id>")
    @login_required("supervisor")
    def employee_availability(group_id, user_id):
        group = services.group_for_user(group_id, g.user)
        employee = next(
            (e for e in services.employees(group_id, False) if e["id"] == user_id), None
        )
        if not employee:
            abort(404)
        return render_template(
            "availability.html",
            group=group,
            employee=employee,
            cells=employee["availability"],
            requested=employee["requested_hours"],
            readonly=True,
            error=None,
        )

    @app.post("/groups/<int:group_id>/members/<int:user_id>")
    @login_required("supervisor")
    def member_state(group_id, user_id):
        services.group_for_user(group_id, g.user)
        try:
            action = request.form.get("action")
            if action not in ("remove", "restore"):
                raise rules.ValidationError("Choose a valid employee action.")
            services.set_member_active(group_id, user_id, action == "restore")
            flash(
                "Employee membership updated. Availability and previous schedule records have been kept.",
                "success",
            )
        except rules.ValidationError as e:
            flash(str(e), "error")
        return redirect(url_for("group_detail", group_id=group_id))

    # GENERATE / EDIT / PUBLISH: drafts and historical published versions persist.
    @app.post("/groups/<int:group_id>/generate")
    @login_required("supervisor")
    def generate_schedule(group_id):
        services.group_for_user(group_id, g.user)
        try:
            sid = services.generate_schedule(group_id, app.config["SOLVER_TIME_LIMIT"])
            flash(
                "Draft generated. Review coverage and each employee's hours before publishing.",
                "success",
            )
            return redirect(url_for("schedule_detail", schedule_id=sid))
        except rules.ValidationError as e:
            flash(str(e), "error")
            return redirect(url_for("group_detail", group_id=group_id))

    @app.get("/schedules/<int:schedule_id>")
    @login_required()
    def schedule_detail(schedule_id):
        row, group = services.schedule_for_user(schedule_id, g.user)
        return render_template(
            "schedule.html",
            schedule=row,
            group=group,
            summary=services.schedule_summary(row),
            stale=row["source_revision"] != group["revision"],
        )

    @app.route("/schedules/<int:schedule_id>/edit", methods=["GET", "POST"])
    @login_required("supervisor")
    def edit_schedule(schedule_id):
        row, group = services.schedule_for_user(schedule_id, g.user)
        if group["archived"] or row["source_revision"] != group["revision"]:
            flash(
                "This version cannot be edited. Restore the semester if archived and generate a current draft.",
                "error",
            )
            return redirect(url_for("schedule_detail", schedule_id=schedule_id))
        error = None
        if request.method == "POST":
            try:
                sid = services.save_manual_schedule(schedule_id, g.user, request.form)
                flash(
                    "Edits saved as a new draft version. The previous version is still available.",
                    "success",
                )
                return redirect(url_for("schedule_detail", schedule_id=sid))
            except rules.ValidationError as e:
                error = str(e)
        return render_template(
            "edit_schedule.html",
            schedule=row,
            group=group,
            summary=services.schedule_summary(row),
            employees=services.employees(group["id"]),
            error=error,
        ), 400 if error else 200

    @app.post("/schedules/<int:schedule_id>/publish")
    @login_required("supervisor")
    def publish_schedule(schedule_id):
        services.schedule_for_user(schedule_id, g.user)
        try:
            services.publish_schedule(schedule_id, g.user)
            flash(
                "Schedule published. Employees can now view their shifts and download CSV files.",
                "success",
            )
        except rules.ValidationError as e:
            flash(str(e), "error")
        return redirect(url_for("schedule_detail", schedule_id=schedule_id))

    @app.post("/groups/<int:group_id>/delete")
    @login_required("supervisor")
    def delete_group(group_id):
        services.group_for_user(group_id, g.user)
        try:
            services.delete_group(group_id, request.form.get("confirmation", ""))
            flash(
                "The group and its availability and schedule records were permanently deleted.",
                "success",
            )
            return redirect(url_for("dashboard"))
        except rules.ValidationError as e:
            flash(str(e), "error")
            return redirect(url_for("group_detail", group_id=group_id))

    # INTEGRATION: Flask exports standard CSV files for Excel / Google Sheets.
    def csv_download(rows, filename):
        def safe_cell(value):
            value = str(value)
            if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(
                ("\t", "\r", "\n")
            ):
                value = "'" + value
            return value

        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerows([[safe_cell(value) for value in row] for row in rows])
        return Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/groups/<int:group_id>/availability.csv")
    @login_required("supervisor")
    def availability_csv(group_id):
        group = services.group_for_user(group_id, g.user)
        rows = [
            [
                "Group",
                "Semester",
                "Time zone",
                "Employee",
                "Username",
                "Requested hours",
                "Available hours",
                "Submitted at (UTC)",
                "Status",
                "Day",
                "Start",
                "End",
            ]
        ]
        for e in services.employees(group_id, False):
            prefix = [
                group["name"],
                group["semester"],
                group["timezone"],
                e["name"],
                e["username"],
                e["requested_hours"],
                e["available_hours"],
                e["submitted_at"] or "Not submitted",
                "Active" if e["active"] else "Removed",
            ]
            for d, s in sorted(e["availability"]):
                rows.append(
                    prefix
                    + [rules.DAYS[d], rules.SLOTS[s]["start"], rules.SLOTS[s]["end"]]
                )
            if not e["availability"]:
                rows.append(prefix + ["", "", ""])
        return csv_download(rows, f"availability-group-{group_id}.csv")

    @app.get("/schedules/<int:schedule_id>/schedule.csv")
    @login_required()
    def schedule_csv(schedule_id):
        row, group = services.schedule_for_user(schedule_id, g.user)
        summary = services.schedule_summary(row)
        mine = request.args.get("scope") == "mine"
        rows = [
            [
                "Group",
                "Semester",
                "Start date",
                "End date",
                "Time zone",
                "Version",
                "Status",
                "Day",
                "Start",
                "End",
                "Workstation",
                "Employee",
                "Hours",
            ]
        ]
        for d, s, p in sorted(summary["needed"]):
            uid = summary["lookup"].get((d, s, p))
            if mine and uid != g.user["id"]:
                continue
            name = summary["people"][uid]["name"] if uid else "UNFILLED"
            rows.append(
                [
                    group["name"],
                    group["semester"],
                    group["start_date"],
                    group["end_date"],
                    group["timezone"],
                    row["version"],
                    row["state"],
                    rules.DAYS[d],
                    rules.SLOTS[s]["start"],
                    rules.SLOTS[s]["end"],
                    rules.POSITIONS[p],
                    name,
                    rules.SLOTS[s]["units"] / 2,
                ]
            )
        return csv_download(
            rows, f"schedule-{schedule_id}{'-my-shifts' if mine else ''}.csv"
        )

    @app.get("/guide")
    def guide():
        return render_template("guide.html")

    @app.get("/healthcheck")
    def healthcheck():
        data.one("SELECT 1")
        return jsonify(status="ok", app="Johnny On The Spot")

    # FRIENDLY ERRORS: templates render errors without displaying tracebacks.
    messages = {
        403: "Your account cannot access this action.",
        404: "That page or record is unavailable to your account.",
        405: "That action needs a form submission. Return to the page and use its button.",
        413: "That form is too large. Reload the page and try again.",
        500: "Something went wrong. Your saved information is still stored. Please try again.",
    }
    for code in messages:

        def error_page(error, error_code=code):
            return render_template(
                "error.html", code=error_code, message=messages[error_code]
            ), error_code

        app.register_error_handler(code, error_page)

    @app.errorhandler(sqlite3.Error)
    def storage_error(error):
        app.logger.exception("Database operation failed")
        return render_template(
            "error.html",
            code=503,
            message="The saved data is temporarily unavailable. Wait a moment and try again.",
        ), 503

    # OPTIONAL HOST ADMINISTRATION: web signup is available; resets require host access.
    @app.cli.command("create-supervisor")
    @click.option("--username", prompt=True)
    @click.option("--name", prompt="Full name")
    @click.password_option(confirmation_prompt=True)
    def create_supervisor(username, name, password):
        try:
            services.create_user(
                {
                    "username": username,
                    "name": name,
                    "password": password,
                    "confirm_password": password,
                },
                role="supervisor",
            )
            click.echo("Supervisor created. You can now log in through the website.")
        except rules.ValidationError as e:
            raise click.ClickException(str(e)) from None

    @app.cli.command("reset-password")
    @click.argument("username")
    @click.password_option(confirmation_prompt=True)
    def reset_password(username, password):
        user = data.one("SELECT * FROM users WHERE username = ?", (username,))
        if not user:
            raise click.ClickException("That account does not exist.")
        try:
            rules.password(password)
        except rules.ValidationError as e:
            raise click.ClickException(str(e)) from None
        with services.transaction() as db:
            db.execute(
                "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                (generate_password_hash(password), user["id"]),
            )
        click.echo("Password reset. Existing sessions were revoked.")

    @app.cli.command("backup-db")
    @click.argument("destination", type=click.Path(path_type=Path))
    def backup_db(destination):
        if destination.exists():
            raise click.ClickException(
                "Choose a new filename; existing files are never overwritten."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(destination) as target:
            data.get_db().backup(target)
        click.echo(
            f"Database backed up to {destination.resolve()}. Store this privately; it contains account records."
        )

    return app


if __name__ == "__main__":
    application = create_app()
    # Local demonstration server. Use Waitress (documented in README) to share.
    application.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=False,
    )
