"""Optional JavaScript verification: render real Jinja forms using synthetic data.

Run after installing requirements-dev.txt. All records use a temporary database;
the generated HTML goes into ignored test-results/client-html, never live data.
"""

import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import team

from app import create_app


def main():
    project = Path(__file__).resolve().parents[1]
    output = project / "test-results" / "client-html"
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temporary:
        app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": secrets.token_hex(32),
                "DATABASE": str(Path(temporary) / "client.sqlite3"),
            }
        )
        people = team.__wrapped__(app, "Sample!" + secrets.token_urlsafe(14))
        gid = people["group_id"]
        supervisor, employee = people["supervisor"], people["employees"][0]
        guest = app.test_client()
        pages = [
            ("login", "/login", guest),
            ("register", "/register", guest),
            ("supervisor_register", "/register/supervisor", guest),
            ("account", "/account", supervisor),
            ("availability", f"/groups/{gid}/availability", employee),
            (
                "readonly",
                f"/groups/{gid}/employees/{people['users'][0]['id']}",
                supervisor,
            ),
            ("coverage", f"/groups/{gid}/coverage", supervisor),
            ("settings", f"/groups/{gid}/settings", supervisor),
        ]
        for label, route, client in pages:
            response = client.get(route)
            if response.status_code != 200:
                raise RuntimeError(f"Could not render {label}: {response.status_code}")
            (output / f"{label}.html").write_text(response.text, encoding="utf-8")
    print("Rendered eight pages with disposable test data for JavaScript checks.")


if __name__ == "__main__":
    main()
