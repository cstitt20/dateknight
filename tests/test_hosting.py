import os

from db_compat import _qmark_to_percent
from werkzeug.security import check_password_hash


def test_qmark_placeholders_convert_for_postgres():
    sql = "SELECT * FROM users WHERE email=? AND active=?"
    assert _qmark_to_percent(sql) == "SELECT * FROM users WHERE email=%s AND active=%s"


def test_seed_admin_password_comes_from_env(tmp_path, monkeypatch):
    db_path = tmp_path / "host.db"
    monkeypatch.setenv("DATEKNIGHT_DB", str(db_path))
    monkeypatch.setenv("DATEKNIGHT_ADMIN_PASSWORD", "hosted-admin-secret")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    import importlib
    import init_db
    importlib.reload(init_db)
    init_db.DB = str(db_path)
    init_db.init_db()

    import sqlite3
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT email, password_hash, role FROM users WHERE email=?",
        ("admin@dateknight.local",),
    ).fetchone()
    conn.close()
    assert row[0] == "admin@dateknight.local"
    assert row[2] == "admin"
    assert check_password_hash(row[1], "hosted-admin-secret")
