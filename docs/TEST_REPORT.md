# Verification report — delivered project

## Results

| Verification | Result |
|---|---|
| Python request, persistence, security, and scheduling suite | **66 passed** |
| JavaScript checks against eight real rendered Jinja pages | **11 passed** |
| Python source lint | Passed |
| JavaScript syntax checks | Passed for application script and optional test script |
| First-time configuration and supervisor web signup | Passed; no account prompt in setup |
| Repeat setup with an existing supervisor | Passed; existing account retained |
| `python app.py` and live HTTP `/healthcheck` | Passed |
| Shared base-template and configuration-file checks | Passed |
| Full browser/phone visual interaction | **Not verified in this environment**; see limits below |

Verified runtime: Python 3.12.16, Flask 3.1.3, Werkzeug 3.1.9, SciPy 1.17.0, NumPy 2.3.5, python-dotenv 1.2.2, and Waitress 3.0.2. JavaScript DOM tests used Node.js 24 and jsdom. The application itself requires Python, not Node.js.

## What the 66 Python checks cover

- Public pages and friendly missing-page behavior.
- Shared Jinja/CSS/JavaScript resources and role-specific dashboards.
- Hashed passwords and prevention of supervisor privilege through employee signup.
- Invalid numeric values, nonfinite hours, out-of-range and duplicate coordinates, insufficient availability, and short available blocks. Failed saves preserve the previous data.
- A deadline expiring after an employee has opened a form. The save is rejected by the server.
- Extending a deadline and reopening submissions without losing employee records.
- Rejecting an older browser tab attempting to overwrite a newer availability submission.
- Zero-hour opt-out and friendly handling when nobody requests shifts.
- A known feasible 16-person-hour staffing scenario, with full coverage and no conflicts.
- Infeasible 24-person-hour coverage with only 16 employee-hours: the draft retains visible gaps and does not overbook.
- Private drafts hidden from employees, including direct CSV requests.
- Publication requiring closed availability, followed by employee access and individual CSV downloads.
- Rejecting publication when inputs changed after generation, including a change made during generation.
- Manual edits saved as new draft versions, with previous published history retained.
- Rejection of double bookings and assignments exceeding requested hours.
- Cross-supervisor group, schedule, generation, deletion, publication, and export access controls.
- Membership removal/restoration and semester archiving/restoration without losing records.
- Spreadsheet formula sanitization in CSV exports; CSV contains no account hashes.
- Recreating the Flask application with the same SQLite file preserves accounts, availability, and schedule versions.
- Permanent deletion requiring the exact group name, cascading only the group's records while retaining user accounts.
- Login-attempt limiting, password changes revoking other sessions, password reset, and a consistent database backup that refuses to overwrite an existing file.
- Missing and malformed/non-ASCII CSRF tokens produce friendly errors.
- Daylight-saving deadline ambiguity/nonexistence checks.
- One existing employee account joining another semester.
- Exact 1.5-hour opening calculation, full 5-hour evening shifts, daily limits, short/split-shift rejection, and distinct employee IDs even when names match.
- A 20-employee synthetic case: every employee receives all 15 requested hours, totaling **300 assigned person-hours**. The baseline returned this case in about **0.18 seconds** on the verification machine; performance depends on the inputs and computer.
- A valid baseline remains available when the optimizer times out without an incumbent or returns a worse incumbent.
- Supervisor self-registration from an empty database without a join code, automatic sign-in, and creation of a semester from the new account.
- Home/login links to supervisor signup; invalid, duplicate, or unconfirmed signup fields fail without creating accounts.
- Publicly registered supervisors cannot read or modify another supervisor's groups, schedules, or exports.
- Profile name/username changes preserve the account ID, semester ownership, employee memberships, and saved schedules. Login uses the new username, while previous sessions are revoked.
- Wrong current passwords, malformed profile fields, unknown actions, and duplicate usernames leave account details unchanged.
- An employee cannot change their role or edit another account by submitting forged account fields.
- Supervisor password changes work through the account page; both signup and account editing require CSRF tokens.
- Default first-time setup completes without asking for supervisor credentials, and repeat setup preserves existing configuration and accounts.

## What the 11 JavaScript DOM checks cover

The tests render actual Flask/Jinja forms, load the actual `static/app.js`, and dispatch form/selection events in jsdom. They check:

1. Loaded availability totals and rejection of requests exceeding selected hours.
2. Rejection of short daytime blocks before a form is submitted.
3. Select/Clear day behavior with the opening half-hour and full evening period included in totals.
4. Password-confirmation matching.
5. Semester date ordering.
6. Required coverage totals and per-day/all selection controls.
7. Valid submission and prevention of duplicate submits.
8. Supervisor availability remains read-only while displaying the saved total.
9. Supervisor signup omits the join-code field and checks password confirmation.
10. Profile updates validate and submit independently of the password-change form.
11. Password confirmation on Account settings reads fields from the correct form.

## Reproduce the checks

Install `requirements-dev.txt`, then run:

```bash
python -m pytest -q
```

An unrelated, preinstalled pytest plugin in the verification host emitted a deprecation warning during the original verification. The updated isolated run with plugin autoload disabled passed all 66 tests. The project does not depend on that plugin.

For the optional JavaScript checks, install Node.js and jsdom, then follow the commands in the README. `tests/render_client_fixtures.py` creates disposable data in a temporary SQLite file and writes HTML into ignored `test-results/client-html`. `tests/client_checks.cjs` checks that HTML against the real application script.

## Practical limits and final demonstration

The browser preview could not reach this workspace's local server, and a usable local browser executable was unavailable. **Rendered pages, HTTP workflows, and JavaScript behavior were tested; a full visual desktop/phone interaction was not completed.** Responsive styling and independently scrolling grids are implemented. The Windows/VS Code commands are supplied, while execution was verified on Linux with Python 3.12.

Before presenting, run the app on your computer and walk through this short demonstration:

1. Supervisor clicks Create supervisor account, registers, creates a semester, and adjusts required coverage. Open Account settings to demonstrate profile/password management.
2. Two employees join in separate browser sessions, select availability, save, and revise a submission.
3. Supervisor views those saved submissions, closes availability, generates a draft, reviews gaps/hours, edits if needed, and publishes.
4. Employee opens the published schedule and downloads My shifts CSV.
5. Resize the browser to phone width or connect a phone to the shared server; check the availability and schedule grids.
6. Stop and restart the app, then show the same saved availability and schedule history.

The schedule is a repeating weekly template. Real OIT use still requires the supervisor to configure actual coverage needs and review date-specific exceptions and organizational work policies described in the README. These checks establish the listed behavior; they do not guarantee the absence of every possible defect or a particular course grade.
