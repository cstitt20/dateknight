"""Date Knight — database setup.

Creates the schema and seeds it. If the old Sandbox database
(../Sandbox/dateplace.db) exists, its venues and packages are migrated in
so nothing built in the MVP is lost.
"""
import os
import sqlite3
import json
import secrets
from datetime import datetime

from werkzeug.security import generate_password_hash

from db_compat import PG_SCHEMA, USING_POSTGRES, connect

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("DATEKNIGHT_DB") or os.path.join(BASE, "dateknight.db")
SANDBOX_DB = os.path.normpath(os.path.join(BASE, "..", "Sandbox", "dateplace.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'customer',  -- admin | designer | customer
    active        INTEGER NOT NULL DEFAULT 1,
    couple_id     INTEGER,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS couples (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    invite_code TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS locations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL,
    type           TEXT NOT NULL DEFAULT 'other',
    address        TEXT NOT NULL DEFAULT '',
    lat            REAL,
    lng            REAL,
    description    TEXT DEFAULT '',
    price_range    TEXT DEFAULT '',
    tags           TEXT DEFAULT '[]',
    photo_url      TEXT DEFAULT '',
    hours          TEXT DEFAULT '',
    phone          TEXT DEFAULT '',
    website        TEXT DEFAULT '',
    region         TEXT DEFAULT 'Denver / Castle Rock, CO',
    setting        TEXT DEFAULT 'indoor',            -- indoor | outdoor | mixed
    -- Partner-CRM fields (internal only, never sent to the public site)
    contact_name   TEXT DEFAULT '',
    contact_email  TEXT DEFAULT '',
    contact_phone  TEXT DEFAULT '',
    deal_terms     TEXT DEFAULT '',
    internal_notes TEXT DEFAULT '',
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS packages (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'romantic',
    tagline        TEXT DEFAULT '',
    description    TEXT DEFAULT '',
    cost_estimate  TEXT DEFAULT '',
    duration       TEXT DEFAULT '',
    duration_hours REAL,
    image_url      TEXT DEFAULT '',
    video_url      TEXT DEFAULT '',                  -- <=30s reel clip (influencer / stock / AI)
    timeline       TEXT DEFAULT '[]',
    prep           TEXT DEFAULT '[]',
    seasons        TEXT DEFAULT '[]',                -- ["spring","summer","fall","winter"]
    setting        TEXT DEFAULT 'mixed',
    region         TEXT DEFAULT 'Denver / Castle Rock, CO',
    author_id      INTEGER,
    published      INTEGER DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saves (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    couple_id  INTEGER,
    package_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""

# Added after the original schema so existing SQLite databases pick up new tables.
EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS creator_invites (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    title       TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   INTEGER NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_proposals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   INTEGER,
    user_id     INTEGER NOT NULL,
    tool_name   TEXT NOT NULL,
    payload     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL,
    decided_at  TEXT
);
CREATE TABLE IF NOT EXISTS ai_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    proposal_id INTEGER,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS funnel_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    step       TEXT NOT NULL,
    user_id    INTEGER,
    created_at TEXT NOT NULL
);
"""

def _seed_users():
    # (name, email, password, role) — passwords are random per install and
    # printed once at first seed; change them in the Team tab after login.
    # Hosted deploys read the admin password from DATEKNIGHT_ADMIN_PASSWORD
    # and never print it.
    admin_pw = (os.environ.get("DATEKNIGHT_ADMIN_PASSWORD") or "").strip()
    if not admin_pw:
        admin_pw = secrets.token_urlsafe(9)
    return [
        ("Admin", "admin@dateknight.local", admin_pw, "admin"),
        ("Demo Designer", "designer@dateknight.local", secrets.token_urlsafe(9), "designer"),
    ]


def _hosted():
    return bool(
        (os.environ.get("CURSOR_APP_ID") or "").strip()
        or (os.environ.get("DATEKNIGHT_ADMIN_PASSWORD") or "").strip()
        or USING_POSTGRES
    )


def migrate_sandbox(conn):
    """Copy venues and packages from the old Sandbox MVP database."""
    if not os.path.isfile(SANDBOX_DB):
        return False
    old = sqlite3.connect(SANDBOX_DB)
    old.row_factory = sqlite3.Row
    now = datetime.utcnow().isoformat()

    id_map = {}
    for r in old.execute("SELECT * FROM locations"):
        cur = conn.execute(
            """INSERT INTO locations
               (name,type,address,lat,lng,description,price_range,tags,photo_url,
                hours,phone,website,setting,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                r["name"], r["type"], r["address"], r["lat"], r["lng"],
                r["description"], r["price_range"], r["tags"], r["photo_url"],
                r["hours"], r["phone"], r["website"],
                "outdoor" if r["type"] in ("park", "garden") else "indoor",
                r["created_at"] or now,
            ),
        )
        id_map[r["id"]] = cur.lastrowid

    for r in old.execute("SELECT * FROM packages"):
        try:
            timeline = json.loads(r["timeline"] or "[]")
        except json.JSONDecodeError:
            timeline = []
        for step in timeline:
            step["location_id"] = id_map.get(step.get("location_id"))
        conn.execute(
            """INSERT INTO packages
               (title,category,tagline,description,cost_estimate,duration,image_url,
                timeline,published,author_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                r["title"], r["category"], r["tagline"], r["description"],
                r["cost_estimate"], r["duration"], r["image_url"],
                json.dumps(timeline), r["published"], 1,
                r["created_at"] or now, r["updated_at"] or now,
            ),
        )
    old.close()
    return True


SEED_JSON = os.path.join(BASE, "seed_data.json")


def load_seed_json(conn):
    """Seed venues + published packages from seed_data.json (used on fresh
    deploys where the Sandbox database doesn't exist)."""
    if not os.path.isfile(SEED_JSON):
        return False
    with open(SEED_JSON, encoding="utf8") as f:
        data = json.load(f)
    now = datetime.utcnow().isoformat()
    id_map = {}
    for loc in data.get("locations", []):
        old_id = loc.pop("id", None)
        cols = ",".join(loc.keys())
        marks = ",".join("?" * (len(loc) + 1))
        cur = conn.execute(
            f"INSERT INTO locations ({cols},created_at) VALUES ({marks})",
            (*loc.values(), now),
        )
        id_map[old_id] = cur.lastrowid
    for pkg in data.get("packages", []):
        try:
            timeline = json.loads(pkg.get("timeline") or "[]")
        except json.JSONDecodeError:
            timeline = []
        for step in timeline:
            step["location_id"] = id_map.get(step.get("location_id"))
        pkg["timeline"] = json.dumps(timeline)
        cols = ",".join(pkg.keys())
        marks = ",".join("?" * (len(pkg) + 2))
        conn.execute(
            f"INSERT INTO packages ({cols},created_at,updated_at) VALUES ({marks})",
            (*pkg.values(), now, now),
        )
    return True


USER_PREF_COLUMNS = (
    ("home_area", "TEXT DEFAULT ''"),
    ("date_kinds", "TEXT DEFAULT '[]'"),
    ("pref_budget", "TEXT DEFAULT ''"),
    ("pref_setting", "TEXT DEFAULT ''"),
    ("notify_plus", "INTEGER DEFAULT 0"),
    ("notify_date_box", "INTEGER DEFAULT 0"),
    ("onboarding_done", "INTEGER DEFAULT 0"),
    ("plan", "TEXT DEFAULT 'free'"),
)


def _ensure_customer_columns(conn):
    if USING_POSTGRES:
        for name, decl in USER_PREF_COLUMNS:
            conn.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {name} {decl}")
        return
    cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    for name, decl in USER_PREF_COLUMNS:
        if name not in cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {decl}")


def init_db():
    now = datetime.utcnow().isoformat()
    conn = connect(DB)
    try:
        if USING_POSTGRES:
            conn.executescript(PG_SCHEMA)
        else:
            conn.executescript(SCHEMA)
            conn.executescript(EXTRA_SCHEMA)
            # Lightweight migrations for databases created before a column existed
            pkg_cols = [r[1] for r in conn.execute("PRAGMA table_info(packages)")]
            if "video_url" not in pkg_cols:
                conn.execute("ALTER TABLE packages ADD COLUMN video_url TEXT DEFAULT ''")
        _ensure_customer_columns(conn)

        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            seed_users = _seed_users()
            for name, email, pw, role in seed_users:
                conn.execute(
                    "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                    (name, email, generate_password_hash(pw), role, now),
                )
            if _hosted():
                print("Seeded users. Admin signs in as admin@dateknight.local.")
            else:
                print("Seeded users (SAVE THESE — shown only once):")
                for name, email, pw, role in seed_users:
                    print(f"  {role:9} {email}  /  {pw}")

        if conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0] == 0:
            if not USING_POSTGRES and migrate_sandbox(conn):
                print("Migrated venues + packages from Sandbox MVP.")
            elif load_seed_json(conn):
                print("Seeded venues + packages from seed_data.json.")
            else:
                print("No seed source found — starting with an empty venue list.")
        conn.commit()
    finally:
        conn.close()

    print("DB ready")


if __name__ == "__main__":
    init_db()
