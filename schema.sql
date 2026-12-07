-- DATA TIER. IF NOT EXISTS makes app restarts safe for saved information.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('supervisor', 'employee')),
    session_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY,
    supervisor_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    semester TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    timezone TEXT NOT NULL,
    deadline TEXT NOT NULL,
    join_code TEXT NOT NULL UNIQUE,
    manual_closed INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    max_daily_hours REAL NOT NULL DEFAULT 8,
    announcement TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memberships (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    requested_hours REAL NOT NULL DEFAULT 10 CHECK(requested_hours BETWEEN 0 AND 20),
    submitted_at TEXT,
    availability_version INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(group_id, user_id)
);
CREATE TABLE IF NOT EXISTS availability (
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    day INTEGER NOT NULL CHECK(day BETWEEN 0 AND 4),
    slot INTEGER NOT NULL CHECK(slot BETWEEN 0 AND 10),
    PRIMARY KEY(group_id, user_id, day, slot),
    FOREIGN KEY(group_id, user_id) REFERENCES memberships(group_id, user_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS coverage (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    day INTEGER NOT NULL CHECK(day BETWEEN 0 AND 4),
    slot INTEGER NOT NULL CHECK(slot BETWEEN 0 AND 10),
    position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 5),
    PRIMARY KEY(group_id, day, slot, position)
);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    source_revision INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('draft', 'published', 'superseded')),
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    published_at TEXT,
    UNIQUE(group_id, version)
);
-- Exactly one currently published schedule per semester group.
CREATE UNIQUE INDEX IF NOT EXISTS one_published_schedule
    ON schedules(group_id) WHERE state = 'published';
CREATE TABLE IF NOT EXISTS login_attempts (
    identity TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    started_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS schedules_group ON schedules(group_id, version DESC);
