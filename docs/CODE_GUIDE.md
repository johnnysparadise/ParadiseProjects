# Code review guide — which part is which

Use this alongside the comments in the actual source. Your main entry point remains **app.py**.

## 1. Presentation tier: what a user sees

**`templates/base.html`** defines the shared HTML document, navigation, stylesheet/script links, flash messages, main area, and footer. Each page uses `{% extends "base.html" %}` and supplies its own `content` block. This is the rubric's shared Flask/Jinja layout.

**`templates/_macros.html`** contains repeated markup such as a CSRF hidden field, group heading, and status badge. Imports use `with context` so the macros can access shared Flask template values. **`_group_nav.html`** provides the consistent semester tabs.

| Template | Screen |
|---|---|
| `index.html` | Welcome page and employee/supervisor entry points |
| `login.html`, `register.html`, `account.html` | Sign in, separate supervisor/employee signup, and profile/password management |
| `dashboard.html` | The current user's semester groups |
| `group_form.html` | Supervisor creates a semester or updates deadline/settings |
| `group_detail.html` | Join code, deadline, employee submissions, controls, and version history |
| `availability.html` | Employee editable grid or supervisor read-only view |
| `coverage.html` | Supervisor's required workstations by day and period |
| `schedule.html` | Saved schedule, gaps, employee hours, publication and downloads |
| `edit_schedule.html` | Supervisor assignment editor that saves a new draft |
| `guide.html`, `error.html` | User instructions and friendly errors |

**`static/style.css`** has six numbered sections: common typography/layout; reusable cards/forms/messages; welcome/auth screens; dashboard/roster/history; scheduling grids; and responsive/print rules. The phone layout stacks cards and lets wide grids scroll inside their containers. Real labeled checkboxes remain keyboard accessible.

**`static/app.js`** has four labeled parts. It calculates available hours, calculates needed person-hours, validates form submissions, and handles copy/print actions. `availabilityError()` checks consecutive daytime selections and requested hours before a network submission. The code uses no `localStorage` and no external API requests. Client validation improves usability; the Python server controls what is actually allowed.

## 2. Application tier: Flask routing and security

**`app.py → create_app()`** loads environment variables, configures Flask/session cookies, connects the data tier, registers routes, and creates missing tables. A missing/placeholder `SECRET_KEY` produces a clear setup message instead of silently using an embedded key.

- `load_user_and_check_csrf()` loads the signed-in account on each request, checks session versions, and requires the form token on every POST.
- `login_required()` prevents unsigned users or the wrong account role from reaching an action.
- `sign_in()` clears old session contents before establishing a new login.
- `shared_template_context()` and the template filters provide day/time labels, CSRF tokens, formatting, and local time displays to Jinja.
- The route sections are labeled **public/account**, **supervisor**, **employee**, **generate/edit/publish**, **integration**, **friendly errors**, and **local administration**.
- Routes use `group_for_user()` / `schedule_for_user()` before reading or changing a record. Guessing an ID does not grant access to someone else's group or a private draft.
- `/register` always creates an employee and requires an open semester's join code. `/register/supervisor` creates a supervisor's own private workspace without a join code. The route chooses the role; submitted role fields are ignored. Neither signup grants access to another supervisor's groups.
- Passwords are hashed using Werkzeug. Password changes increment `session_version`, which revokes earlier sessions. Login failures are counted in SQLite per username/IP pair.
- `csv_download()` creates CSV server-side and escapes spreadsheet formula prefixes in text cells. It never exports password hashes or configuration secrets.

## 3. Application tier: business decisions and validation

**`domain.py`** is the shared rulebook. It contains the actual OIT days, six workstations, and eleven time blocks.

- `text()`, `username()`, `password()`, `hours()`, and `integer()` reject malformed values with user-friendly `ValidationError` messages.
- `parse_deadline()` converts a selected local deadline to UTC. It rejects past deadlines, invalid zones, and ambiguous/nonexistent daylight-saving times.
- `is_open()` / `require_open()` combine the deadline, manual closure, and archived state. The server checks the real time at save.
- `parse_cells()` validates every posted checkbox coordinate; browser-supplied numbers are never trusted.
- `validate_availability()` checks the requested total and minimum available blocks.
- `validate_assignments()` independently checks every generated, edited, or published assignment: required coverage, membership, submitted availability, double bookings, weekly requests, daily limits, continuous daytime work, and minimum shift lengths. Hours are calculated in integer half-hour units.

**`services.py`** handles the work that spans multiple records.

- `transaction()` starts an immediate SQLite transaction, commits on success, and rolls back on any failure.
- `create_user()`, `join_group()`, and `create_group()` save account/group relationships and generate unpredictable join codes.
- `update_account()` verifies the current password and updates only the authenticated account's name/username or password. It preserves the account ID and group ownership. Roles and account IDs are not editable; duplicate usernames roll back the update. Successful changes revoke other sessions and keep the current browser signed in.
- `save_availability()` validates the form, rereads the deadline inside the transaction, checks the employee's availability version, and replaces only that employee's cells.
- `update_settings()`, `update_coverage()`, and `toggle_group()` implement deadlines, coverage, close/reopen, and archive/restore.
- `employees()` assembles persisted employee records and available-hour totals for other tiers.
- `generate_schedule()` reads current inputs, calls the optimizer, then checks that inputs did not change during generation before saving the draft.
- `save_manual_schedule()` validates the complete edit and saves a new version. It does not overwrite old versions.
- `publish_schedule()` requires closed submissions and a current source revision, validates assignments again, and changes the former published version to `superseded` before publishing the chosen version.
- `snapshot()` stores the names, requested hours, coverage, and daily limit alongside assignments, so historical schedule contents remain understandable after current inputs change.
- `delete_group()` requires the exact group name. `set_member_active()` keeps saved availability when removing/restoring a membership.

### Why the version fields matter

| Field | Problem prevented |
|---|---|
| `users.session_version` | Old signed-in sessions remaining active after password changes |
| `memberships.availability_version` | An old browser tab overwriting a newer saved submission |
| `groups.revision` | Publishing a draft built from different staffing/availability/coverage inputs |
| `schedules.version` | Losing earlier schedules when generating or editing another version |
| `schedules.source_revision` | Treating an outdated draft as if it used current inputs |

## 4. Application tier: how the generator works

**`scheduler.py → generate()`** uses SciPy's mixed-integer linear solver. This is actual Python business processing.

1. Enumerate legal contiguous daytime shifts and full evening shifts for each employee/day/workstation. Every included time must be available and require coverage.
2. `_baseline()` builds four quick legal schedules using different shift orderings. `_score()` evaluates the same coverage/fairness objective used for optimization. If every employee's request fits, return immediately, labeled **All requested hours fitted**.
3. Otherwise, create one binary decision per candidate shift: 1 selects it, 0 leaves it out.
4. Add constraints: at most one employee per desk/time, at most one daytime block and one evening block per employee/day, daily hour caps, and requested weekly hour caps.
5. Add a continuous fairness variable representing the lowest assigned/requested fraction among employees with legal candidate shifts.
6. Optimize a weighted objective: covered hours dominate; requested-hour fairness and slightly fewer shifts follow. Unfillable cells can stay empty.
7. Compare the solver's feasible result to the baseline, and keep the better score. A finished optimal result is labeled Optimized. A time-limited or baseline result is labeled explicitly. The baseline remains available if the solver cannot finish a feasible result. No legal candidates produces a friendly message.
8. `_payload()` runs `validate_assignments()` before returning any result for storage.

The optimizer is limited to 50 active employees per group. It creates a recurring weekly template and leaves organizational policy decisions and date-specific exceptions to the supervisor.

## 5. Data tier: permanent records

**`data.py`** opens one SQLite connection per Flask request, enables foreign keys, sets a busy timeout, and closes the connection when the request ends. Queries bind parameters. `init_db()` creates missing tables and enables write-ahead logging; it never drops existing tables.

**`schema.sql`** defines:

| Table | Stored records |
|---|---|
| `users` | Username, full name, role, password hash, session version |
| `groups` | Owner, semester, dates, deadline/time zone, join code, settings, revision |
| `memberships` | Employees in a semester, requested hours, submission status/version |
| `availability` | Employee's selected day/time cells |
| `coverage` | Workstation/time cells needing one employee |
| `schedules` | Saved assignment snapshots, state, version, source revision |
| `login_attempts` | Limited failed-login counters |

Foreign keys connect memberships to groups and availability to memberships. Deleting a confirmed group cascades to its associated records. A unique partial index guarantees at most one currently published schedule per group.

## 6. Follow one complete request

An employee clicks **Save availability**:

1. `availability.html` renders the grid and a hidden CSRF token and availability version.
2. `static/app.js` checks the request and selected periods before submission.
3. Flask's `/groups/<id>/availability` POST route verifies authentication and group membership.
4. `services.save_availability()` calls `domain.py` validation, checks the deadline and version, and starts the transaction.
5. SQLite replaces that employee's availability, updates the requested hours and submission timestamp, and increments both availability and group revisions.
6. Flask redirects to the saved grid and displays a success message. The supervisor's next page load reads the same shared SQLite records.

## 7. Configuration, integration, and review

`setup_local.py` generates `.env` and creates missing database tables without prompting for account credentials. Supervisors sign up through the website and manage their own profiles/passwords from Account settings. Existing account IDs, groups, and schedules are preserved. The optional CLI remains available to the host for account creation and forgotten-password recovery. `.env.example` documents variable names; `.gitignore` excludes the actual secret, databases, and local environment. The CSV routes fulfill the rubric's file integration option without an AI dependency. The app's `/guide` explains the rules in user-facing language; implementation details stay in this guide and the README.

Run `python -m pytest -q` after installing `requirements-dev.txt`. Tests use temporary databases and generated secrets. Use `PROJECT_CHECKLIST.md` for submission and `TEST_REPORT.md` for verification evidence.
