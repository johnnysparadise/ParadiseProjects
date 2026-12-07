"""FIRST-RUN SETUP: create local environment configuration and database tables.

Generated secrets are written to .env at runtime, never to application code.
This script does not overwrite an existing .env or reset any saved database.
"""

import argparse
import os
import secrets
from pathlib import Path

from dotenv import dotenv_values

BASE = Path(__file__).resolve().parent


def configure():
    destination = BASE / ".env"
    if not destination.exists():
        contents = (
            "# Private local configuration. Git ignores this file.\n"
            f"SECRET_KEY={secrets.token_hex(32)}\n"
            "DATABASE_PATH=instance/johnny_on_the_spot.sqlite3\n"
            "HOST=127.0.0.1\nPORT=5000\nCOOKIE_SECURE=0\n"
        )
        with destination.open("x", encoding="utf-8") as handle:
            handle.write(contents)
        try:
            destination.chmod(0o600)
        except OSError:
            pass
        print("Created your private .env configuration. Keep it out of GitHub.")
    else:
        print("Using your existing .env. Your saved records will be kept.")
    key = os.getenv("SECRET_KEY") or dotenv_values(destination).get("SECRET_KEY", "")
    if (
        not key
        or len(key) < 32
        or key.lower().startswith(("replace", "your-", "change"))
    ):
        print("Set a random SECRET_KEY in .env, then run this setup again.")
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config-only",
        action="store_true",
        help="Prepare configuration and database. Accounts are created on the website.",
    )
    parser.parse_args()
    if not configure():
        return 1
    from app import create_app

    create_app()  # Creates missing tables, preserving existing records.
    print(
        "Configuration and database are ready. Existing accounts and records are kept."
    )
    print("Supervisors: click Create supervisor account on the website to sign up.")
    print("Start the app with: python app.py")
    print("Then open http://127.0.0.1:5000 (or your configured PORT).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
