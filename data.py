"""DATA TIER: SQLite connections and permanent, relational storage.

Read this file with schema.sql. Business decisions live in services.py instead.
Every value in a query is passed as a parameter, never joined into SQL text.
"""

import sqlite3
from pathlib import Path

from flask import current_app, g


def get_db():
    """One connection per request; foreign keys protect relationships."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 15000")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create missing tables. This deliberately NEVER drops existing data."""
    Path(current_app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(Path(__file__).with_name("schema.sql").read_text())


def one(sql, parameters=()):
    row = get_db().execute(sql, parameters).fetchone()
    return dict(row) if row else None


def many(sql, parameters=()):
    return [dict(row) for row in get_db().execute(sql, parameters).fetchall()]
