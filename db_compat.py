"""SQLite locally, Postgres when DATABASE_URL is set (published hosting).

The rest of the app keeps using sqlite-style `?` placeholders, `lastrowid`,
and row["column"] / row[0] access.
"""
from __future__ import annotations

import os
import re
import sqlite3

DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()
USING_POSTGRES = bool(DATABASE_URL)

_INSERT_RE = re.compile(r"^\s*INSERT\s+", re.IGNORECASE)
_INSERT_TABLE_RE = re.compile(r"INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
_OR_IGNORE_RE = re.compile(r"INSERT\s+OR\s+IGNORE\s+", re.IGNORECASE)
# app_settings is keyed by `key` and has no `id` column.
_TABLES_WITHOUT_ID = {"app_settings"}


class Row(dict):
    """Dict row that also supports sqlite-style numeric indexes."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class Cursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self):
        row = self._cursor.fetchone()
        return _wrap_row(row)

    def fetchall(self):
        return [_wrap_row(row) for row in self._cursor.fetchall()]

    def __iter__(self):
        for row in self._cursor:
            yield _wrap_row(row)


def _wrap_row(row):
    if row is None:
        return None
    if isinstance(row, Row):
        return row
    if isinstance(row, sqlite3.Row):
        return row
    if isinstance(row, dict):
        return Row(row)
    try:
        return Row(dict(row))
    except Exception:
        return row


def _qmark_to_percent(sql):
    out = []
    in_str = False
    quote = ""
    i = 0
    while i < len(sql):
        ch = sql[i]
        if in_str:
            out.append(ch)
            if ch == quote:
                in_str = False
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = True
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        if ch == "%":
            out.append("%%")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class PostgresConnection:
    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=()):
        sql = sql.strip()
        if sql.upper().startswith("PRAGMA"):
            return _pragma(self, sql)
        sql = _OR_IGNORE_RE.sub("INSERT ", sql)
        converted = _qmark_to_percent(sql)
        lastrowid = None
        table_match = _INSERT_TABLE_RE.search(sql)
        table = table_match.group(1).lower() if table_match else ""
        if (
            _INSERT_RE.match(sql)
            and "RETURNING" not in sql.upper()
            and table not in _TABLES_WITHOUT_ID
        ):
            converted = converted.rstrip().rstrip(";") + " RETURNING id"
            cur = self._raw.execute(converted, params or None)
            row = cur.fetchone()
            if row is not None:
                lastrowid = row["id"] if isinstance(row, dict) else row[0]
            return Cursor(cur, lastrowid=lastrowid)
        cur = self._raw.execute(converted, params or None)
        return Cursor(cur, lastrowid=lastrowid)

    def executescript(self, script):
        for stmt in _split_sql(script):
            self._raw.execute(stmt)
        return self

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()
        return False


def _split_sql(script):
    parts = []
    buf = []
    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            parts.append("\n".join(buf))
            buf = []
    if buf:
        parts.append("\n".join(buf))
    return parts


def _pragma(conn, sql):
    upper = sql.upper()
    if "TABLE_INFO(PACKAGES)" in upper.replace(" ", ""):
        rows = conn._raw.execute(
            """SELECT column_name AS name FROM information_schema.columns
               WHERE table_name='packages' ORDER BY ordinal_position"""
        ).fetchall()
        # sqlite PRAGMA table_info columns: cid, name, type, notnull, dflt, pk
        fake = []
        for i, row in enumerate(rows):
            name = row["name"] if isinstance(row, dict) else row[0]
            fake.append(Row({0: i, 1: name, "cid": i, "name": name}))
        return _ListCursor(fake)
    return _ListCursor([])


class _ListCursor:
    def __init__(self, rows):
        self._rows = rows
        self.lastrowid = None

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


def connect_sqlite(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def connect_postgres():
    import psycopg
    from psycopg.rows import dict_row

    raw = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    return PostgresConnection(raw)


def connect(sqlite_path):
    if USING_POSTGRES:
        return connect_postgres()
    return connect_sqlite(sqlite_path)


PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'customer',
    active        INTEGER NOT NULL DEFAULT 1,
    couple_id     INTEGER,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS couples (
    id          SERIAL PRIMARY KEY,
    invite_code TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS locations (
    id             SERIAL PRIMARY KEY,
    name           TEXT NOT NULL,
    type           TEXT NOT NULL DEFAULT 'other',
    address        TEXT NOT NULL DEFAULT '',
    lat            DOUBLE PRECISION,
    lng            DOUBLE PRECISION,
    description    TEXT DEFAULT '',
    price_range    TEXT DEFAULT '',
    tags           TEXT DEFAULT '[]',
    photo_url      TEXT DEFAULT '',
    hours          TEXT DEFAULT '',
    phone          TEXT DEFAULT '',
    website        TEXT DEFAULT '',
    region         TEXT DEFAULT 'Denver / Castle Rock, CO',
    setting        TEXT DEFAULT 'indoor',
    contact_name   TEXT DEFAULT '',
    contact_email  TEXT DEFAULT '',
    contact_phone  TEXT DEFAULT '',
    deal_terms     TEXT DEFAULT '',
    internal_notes TEXT DEFAULT '',
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS packages (
    id             SERIAL PRIMARY KEY,
    title          TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'romantic',
    tagline        TEXT DEFAULT '',
    description    TEXT DEFAULT '',
    cost_estimate  TEXT DEFAULT '',
    duration       TEXT DEFAULT '',
    duration_hours DOUBLE PRECISION,
    image_url      TEXT DEFAULT '',
    video_url      TEXT DEFAULT '',
    timeline       TEXT DEFAULT '[]',
    prep           TEXT DEFAULT '[]',
    seasons        TEXT DEFAULT '[]',
    setting        TEXT DEFAULT 'mixed',
    region         TEXT DEFAULT 'Denver / Castle Rock, CO',
    author_id      INTEGER,
    published      INTEGER DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS saves (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    couple_id  INTEGER,
    package_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS creator_invites (
    id          SERIAL PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    name        TEXT DEFAULT '',
    email       TEXT DEFAULT '',
    expires_at  TEXT,
    used_at     TEXT,
    used_by     INTEGER,
    revoked_at  TEXT,
    created_by  INTEGER,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_threads (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    title       TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_messages (
    id          SERIAL PRIMARY KEY,
    thread_id   INTEGER NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_proposals (
    id          SERIAL PRIMARY KEY,
    thread_id   INTEGER,
    user_id     INTEGER NOT NULL,
    tool_name   TEXT NOT NULL,
    payload     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL,
    decided_at  TEXT
);
CREATE TABLE IF NOT EXISTS ai_audit (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    proposal_id INTEGER,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS funnel_events (
    id         SERIAL PRIMARY KEY,
    step       TEXT NOT NULL,
    user_id    INTEGER,
    created_at TEXT NOT NULL
);
"""
