import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Isolate tests from any developer database before server import.
_TMP = tempfile.mkdtemp(prefix="dateknight-intake-")
os.environ["DATEKNIGHT_DB"] = os.path.join(_TMP, "dateknight.db")
os.environ.pop("ANTHROPIC_API_KEY", None)


@pytest.fixture(scope="session")
def flask_app():
    import server
    server.app.config["TESTING"] = True
    return server.app


@pytest.fixture
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture
def staff_client(client, flask_app):
    from werkzeug.security import generate_password_hash
    import server

    email = "intake-tester@dateknight.local"
    password = "intake-pass"
    with server.db() as conn:
        row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                ("Intake Tester", email, generate_password_hash(password), "designer",
                 "2026-12-28T00:00:00"),
            )
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return client
