# Johnny On The Spot

**ISMN 5650 · OIT Service Desk semester scheduling application**

Johnny On The Spot solves the problem of collecting employee availability and building a workable service desk schedule. A supervisor creates a semester, sets a deadline, and shares a join code. Employees save and revise their availability before the deadline. The supervisor generates a constrained schedule, reviews or edits the draft, and publishes a weekly template for employees to view and export.

The starter's name, Monday–Friday time blocks, requested hours concept, semester groups, and P1–P5 / Print Desk workstations are retained. Flask, shared Jinja templates, SQLite, authenticated roles, server-enforced deadlines, and Python optimization replace browser-only storage and scheduling.

## Start here in VS Code on Windows

Extract the ZIP, then open the **Johnny_On_The_Spot** folder in VS Code. Open a terminal **inside that folder**. Use Python 3.11 or later; Python 3.12 is the verified runtime. Internet is needed for the initial dependency installation.

Run these PowerShell commands, one at a time:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe setup_local.py
.\.venv\Scripts\python.exe app.py
```

Setup generates a random secret in your private `.env` and creates the SQLite tables. It does not ask for supervisor credentials. Supervisors create and manage their own accounts through the website.

Open **http://127.0.0.1:5000** and click **Create supervisor account**. Choose your full name, username, and password of at least 10 characters, then confirm the password. No join code is needed for supervisor signup. You are signed in automatically and can create your first semester. In VS Code, select `.venv` as the Python interpreter if you prefer the Run button. Keep the terminal running while using the website; press **Ctrl+C** to stop the server.

To restart later, run just:

```powershell
.\.venv\Scripts\python.exe app.py
```

Your database and `.env` stay in place. Re-running setup also keeps existing records.

On macOS/Linux, the equivalent is:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python setup_local.py
.venv/bin/python app.py
```

## Use the application

### Updating an existing copy

Stop the server before replacing source files. Keep your existing **`.env` and `instance/` folder**, then copy the updated source and templates into that project folder and restart with `python app.py`. This update uses the same database tables, so existing accounts, semesters, availability, and schedules remain available. If using a new extracted folder instead, move your existing `.env` and `instance/` into it before starting. The ZIP deliberately excludes those private files.

### Supervisor

Create your own account from **Create supervisor account** on the home or login page. Returning supervisors use **Log in**. Each supervisor sees the semester groups they created; registering another account does not provide access to anyone else's groups.

1. Click **Create semester**. Enter a group name, semester, date range, time zone, future availability deadline, and daily hour limit.
2. Share the generated **employee join code**. Each group has a separate code.
3. Open **Coverage settings**. Check each workstation/time needing one employee. All six workstations start selected, so remove times you do not need staffed. Save.
4. Review the employee list. **View** opens that employee's saved availability and requested hours. Download availability as CSV if useful.
5. Click **Generate schedule**. The Python solver creates a private, saved draft. Unfilled positions and employee hour totals are visible.
6. Optionally click **Edit as new draft**, change assignments, and save. Every edit is checked against availability, hours, and shift rules. The previous version remains in history.
7. **Close availability** from the semester overview, or let the deadline pass. Review the draft and **Publish schedule**. Confirm the displayed unfilled coverage if any.
8. Extend the deadline in **Deadline & settings** whenever necessary. A new future deadline reopens submissions. If availability changes, generate a fresh draft before publishing again.
9. **Archive semester** at the end to close changes while retaining records. Restore it when needed. Removing an employee retains their saved availability and historical schedule snapshots; Restore reactivates their membership.

### Employee

1. Click **Join as an employee** and register using the supervisor's join code. Returning employees log in and use **Join semester** on their dashboard.
2. Open **My availability**. Enter requested weekly hours, select available blocks, and click **Save availability**.
3. Return and revise as needed before the deadline. The server rejects changes after closing, including a form opened before the deadline.
4. Check the semester overview for supervisor messages and published versions. Open the published schedule; your assignments are highlighted.
5. Download **My shifts CSV**, download the team CSV, or print.

For a local demonstration, use a regular browser for the supervisor and a private/incognito window for an employee. Separate accounts must use separate sessions or log out between roles.

### Manage your own account

Click your name or avatar at the top of the page to open **Account settings**. In **Your profile**, edit your full name or login username and confirm with your current password. In **Change your password**, enter the current password and confirm the new one. Changes take effect immediately; the current window stays signed in and other sessions are ended. Your account ID stays the same, preserving semester ownership, memberships, availability, and saved schedules. Historical schedule snapshots retain the names saved with that version. Account roles cannot be edited in the profile form.

## Scheduling rules and what “best fit” means

- The schedule is a **repeating Monday–Friday weekly template** for the entered semester dates. It uses the starter's time blocks: 7:30–8 AM, hourly daytime periods through 5 PM, and one full 5–10 PM evening period.
- Each employee requests **0–20 hours**, in half-hour increments. Zero means no shifts. Their submitted available hours must cover their request.
- Daytime availability and assigned shifts must contain at least **2 consecutive hours**, except **7:30–9 AM** is a valid opening block. The inconsistent opening rules in the starter have been made consistent between client, server, and generator.
- Employees have at most one continuous daytime shift each day. An evening shift may be added if the combined hours fit the supervisor's daily limit (default 8 hours).
- The solver selects only shifts entirely inside submitted availability and required workstation coverage. An employee cannot occupy two positions at once, exceed their request, exceed 20 weekly hours, or exceed the daily limit.
- The objective prioritizes filled person-hours, then equitable fractions of requested hours, with a small preference for fewer shifts. For up to 50 active employees per group, the coverage weight dominates the secondary objectives.
- The generator first builds several quick, legal baseline schedules. When one fits every request, **All requested hours fitted** is returned immediately. Otherwise, the optimizer has a 20-second limit, and its result is compared against the baseline using the same coverage/fairness score. The better validated draft is kept. Time-limited/baseline results are labeled explicitly and are not claimed to be proven global optima. If there are no legal shifts, the app shows a friendly message.
- **Unfilled demand remains visible.** A request is a maximum, not a guaranteed number of assigned hours. Employees who have not submitted availability receive no shifts.
- Drafts cannot be published while submissions are open or when employee/coverage inputs have changed. All assignments are validated again at publication.
- Each group is optimized independently. Supervisors review staff who work in multiple groups, holiday/break exceptions, specific-date absences, workstation qualifications, breaks, and organizational employment policies. These are outside this repeating availability template's current model.
- Notifications are in-app status messages and supervisor announcements. Employees check the dashboard for updates.

## Project tiers and labeled code

Every main source file starts with a label explaining its tier. Read [docs/CODE_GUIDE.md](docs/CODE_GUIDE.md) for a function-by-function review and a worked request flow.

| Part | Files | Purpose |
|---|---|---|
| Presentation tier | `templates/base.html`, other Jinja templates | Shared HTML layout and role-specific pages |
| Presentation tier | `static/style.css` | Custom navy/orange theme, phone layouts, print styling |
| Presentation tier | `static/app.js` | Input checks before submission, live hour totals, selections, progress |
| Application tier | `app.py` | Flask entry point, routes, sessions, role checks, error pages |
| Application tier | `domain.py` | Validation, deadlines, time blocks, shift rules |
| Application tier | `services.py` | Account, semester, persistence workflows, versioning and publication |
| Application tier | `scheduler.py` | Python mixed-integer schedule optimization |
| Data tier | `data.py`, `schema.sql` | SQLite connections, relational tables, persistent history |
| Configuration/security | `setup_local.py`, `.env.example`, `.gitignore` | Local setup and environment-based configuration |
| Integration | CSV routes in `app.py` | Exports for Excel, Google Sheets, and other CSV-compatible systems |
| Verification | `tests/` and `docs/TEST_REPORT.md` | Automated business/security tests and verification results |

## Environment variables

| Variable | Required? | Purpose / local value |
|---|---|---|
| `SECRET_KEY` | Yes | Random secret, at least 32 characters; generated by setup and loaded from `.env` |
| `DATABASE_PATH` | Optional | Default `instance/johnny_on_the_spot.sqlite3`; relative paths resolve against the project folder |
| `HOST` | Optional | `127.0.0.1` for local `python app.py` use |
| `PORT` | Optional | `5000`; change to `5001` if the port is already occupied |
| `COOKIE_SECURE` | Optional | `0` for local HTTP; `1` when served over HTTPS |

`.env.example` contains variable names and placeholders. The runnable `.env` is created **on your computer**, excluded from Git and the submission ZIP, and never committed. Existing process environment variables take precedence. No AI/API key is needed: the rubric permits CSV file integration, which this app implements. SQLite addresses the database bonus category; this version does not claim the separate third-party API bonus.

## Data retention, backups, and shared use

The persistent SQLite file is `instance/johnny_on_the_spot.sqlite3` by default. The app creates missing tables without dropping existing ones. Logging out, restarting, closing a deadline, removing a membership, or archiving a semester retains records. Only the supervisor's explicitly confirmed semester deletion removes that group's records. Deleted groups do not delete user accounts.

Use the built-in backup command for a consistent copy while the app is running:

```powershell
.\.venv\Scripts\python.exe -m flask --app app:create_app backup-db backups/desk-backup.sqlite3
```

Choose a new filename each time. To restore, stop the app, preserve the current database and any `-wal`/`-shm` sidecar files together as a rollback copy, then place the backup at the configured database path. Restart. Keep backups private because they contain account records and password hashes.

For several employees on one trusted network, everyone must open the **same running server**. A phone opening `127.0.0.1` reaches the phone itself; use the server computer's network address instead. Separate downloaded copies have separate databases. Waitress is included for a shared instance:

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=0.0.0.0:5000 --threads=4 --call app:create_app
```

For example, employees on that network open `http://SERVER-COMPUTER-IP:5000`. Configure the host firewall for the intended network. For internet hosting, configure HTTPS, set `COOKIE_SECURE=1`, and keep SQLite on a persistent local disk attached to the server. Run one persistent deployment; ephemeral disks or separate replica databases do not preserve a shared schedule.

## Optional host account administration

Supervisors normally sign up and manage accounts through the website. The server owner can also create an account from the trusted terminal if needed:

```powershell
.\.venv\Scripts\python.exe -m flask --app app:create_app create-supervisor
```

Reset a forgotten password for an existing username:

```powershell
.\.venv\Scripts\python.exe -m flask --app app:create_app reset-password employee_username
```

Both commands prompt for the password; it is never written into source. Changing/resetting a password invalidates other signed-in sessions. The dedicated supervisor signup creates a new private workspace; employee registration still requires a join code and always creates an employee account. Login attempts are limited per username/IP pair after 10 failures in 15 minutes.

## Run the verification suite

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Tests generate random test secrets and use temporary databases. They do not edit your real records. See `docs/TEST_REPORT.md` for tested workflows and practical limits of verification.

Optional JavaScript DOM checks require Node.js 20.19+ and jsdom **for testing only**. They run the actual script against real rendered Jinja forms. They do not emulate screen layout:

```powershell
npm install --no-save --package-lock=false jsdom
.\.venv\Scripts\python.exe tests/render_client_fixtures.py
node tests/client_checks.cjs
```

## Submit through GitHub

The source folder is ready for a repository. Create or use your class repository, then commit the source, documentation, checklist, and tests. Include dotfiles `.gitignore` and `.env.example`; exclude `.env`, `.venv`, `instance`, backups, and caches.

```powershell
git init
git add .
git status
git commit -m "Complete Johnny On The Spot scheduling project"
git branch -M main
git remote add origin YOUR_GITHUB_REPOSITORY_URL
git push -u origin main
```

If the folder is already in a repository, use its existing remote instead of adding another. Review `git status` before the commit. You can verify that private files are ignored with `git check-ignore .env instance/johnny_on_the_spot.sqlite3`.

Submit **PROJECT_CHECKLIST.md** with the project. GitHub publishing and live hosting are user setup steps; this delivered ZIP contains the finished source and documentation.

## Technical references

- [Flask: application factories](https://flask.palletsprojects.com/en/stable/tutorial/factory/)
- [Flask: SQLite database connections](https://flask.palletsprojects.com/en/stable/tutorial/database/)
- [Flask: web security](https://flask.palletsprojects.com/en/stable/web-security/)
- [SciPy: mixed-integer linear optimization](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html)
