# ISMN 5650 — Project submission checklist

**Project:** Johnny On The Spot — OIT Service Desk Scheduler

Checkmarks describe the implemented source. Install dependencies and run `setup_local.py` on the receiving computer to generate its private `.env` and database. Supervisors create their own accounts through **Create supervisor account** on the website and manage their profile, username, and password in Account settings.

## Presentation Tier (Client Side)

- [x] **HTML pages built with Flask/Jinja templates, using a shared base layout.** Every page extends `templates/base.html`; reusable macros and semester navigation are shared.
- [x] **Custom CSS with consistent colors and typography.** `static/style.css` defines a custom navy/orange theme, typography, cards, forms, tables, status messages, and print layouts.
- [x] **Meaningful JavaScript, with server-side validation too.** `static/app.js` checks requested hours, availability blocks, password confirmation, and semester dates before submitting. It also totals availability/coverage and supports day selections. `domain.py` and `services.py` repeat the required checks on the server.
- [x] **Usable on computer and phone screens.** Responsive CSS adapts navigation, cards, forms, and actions. Wide schedule grids scroll within their own labeled containers and support keyboard/touch selection.

## Application Tier (Server Side)

- [x] **Flask app with at least three routes, including POST.** Examples: `/dashboard` (GET), `/groups/new` (GET/POST), `/groups/<id>/availability` (GET/POST), `/groups/<id>/generate` (POST), and `/schedules/<id>/publish` (POST). See `app.py`.
- [x] **Python business logic.** `scheduler.py` optimizes staffing; `domain.py` validates hours, availability, and deadlines; `services.py` manages semester workflows and versioned publication.
- [x] **Input validation and friendly errors.** Invalid forms show messages, expired deadlines are enforced by server time, and access/error pages avoid tracebacks. Changes are transactional; failed edits do not partially replace saved records.

## Data Tier

- [x] **Data saved and loaded between sessions.** SQLite stores accounts, semester groups, memberships, availability, coverage, login-attempt counters, and schedule versions. `CREATE TABLE IF NOT EXISTS` preserves records on restart. **SQLite database bonus applies to this implementation.**

## Configuration and Security

- [x] **All secrets loaded from environment variables.** `app.py` loads `.env` using python-dotenv, then reads `SECRET_KEY` from the environment. Setup generates a random secret locally. Passwords are user input stored as hashes; no real credentials are embedded in source.
- [x] **Local `.env` is used, ignored, and excluded from GitHub.** `setup_local.py` creates `.env`; `.gitignore` excludes it. The archive ships no live `.env` or private database. Run setup before starting the receiving copy.
- [x] **`.env.example` with variable names and placeholder values.** Included at project root.
- [x] **External services are not called by JavaScript.** Browser forms submit to Flask. JavaScript makes no external API requests; CSV files are built by Flask.

## Integration

- [x] **Integration with an outside system through CSV export.** Supervisor availability exports and team/individual schedule exports open in Excel, Google Sheets, and other CSV systems. This follows the assignment's explicit file import/export option. AI is not required; the separate third-party API bonus is not claimed.

## GitHub Repository and Documentation

- [x] **README explains app behavior, installation, running, and environment variables.** `README.md` includes Windows/VS Code steps, account setup, workflows, variables, backups, shared use, testing, and GitHub submission commands.

**Additional submission materials:** `docs/CODE_GUIDE.md` identifies each tier and explains the code; `docs/TEST_REPORT.md` records verification. The repository upload itself must be performed against your own class GitHub repository using the README steps.
