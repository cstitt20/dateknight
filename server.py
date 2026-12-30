"""Date Knight — backend server.

Roles:
  admin    — everything, including user management
  designer — venue database + package designer (influencers, salespeople, ...)
  customer — public site accounts, couples mode, saved-date lists
"""
import os
import json
import re
import secrets
from datetime import datetime
from functools import wraps

from db_compat import USING_POSTGRES, connect as db_connect

from flask import Flask, jsonify, request, send_from_directory, abort, session, redirect
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash

# ── Env ───────────────────────────────────────────────────────────────────────

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("DATEKNIGHT_DB") or os.path.join(BASE, "dateknight.db")


def _load_env():
    for path in (os.path.join(BASE, ".env"),
                 os.path.normpath(os.path.join(BASE, "..", "Sandbox", ".env"))):
        if not os.path.isfile(path):
            continue
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

try:
    import anthropic as _anthropic
    _AI = True
except ImportError:
    _AI = False

try:
    import requests as _req
    from bs4 import BeautifulSoup as _BS
    _SCRAPE = True
except ImportError:
    _SCRAPE = False

# ── App ───────────────────────────────────────────────────────────────────────

app = Flask(__name__, static_folder=None)
# Same-origin pages call /api; do not open credentialed cross-origin access.
CORS(app, supports_credentials=False, origins=[])

def _load_secret_key():
    env_key = (os.environ.get("DATEKNIGHT_SECRET_KEY") or "").strip()
    if env_key:
        return env_key
    if USING_POSTGRES:
        from init_db import init_db as _boot
        _boot()
        conn = db_connect(DB)
        try:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key=?", ("secret_key",)
            ).fetchone()
            if row:
                return row["value"] if not isinstance(row, tuple) else row[0]
            key = secrets.token_hex(32)
            conn.execute(
                "INSERT INTO app_settings (key,value) VALUES (?,?)",
                ("secret_key", key),
            )
            conn.commit()
            return key
        finally:
            conn.close()
    secret_path = os.path.join(BASE, ".secret_key")
    if os.path.isfile(secret_path):
        return open(secret_path).read().strip()
    key = secrets.token_hex(32)
    with open(secret_path, "w") as f:
        f.write(key)
    return key


app.secret_key = _load_secret_key()

_REWRITE_PREFIXES = ("/api/index.py", "/api/index")


class RestoreRewrittenPath:
    """Some hosts rewrite every URL to the function path before Flask sees it."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or ""
        for prefix in _REWRITE_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                path = path[len(prefix):] or "/"
                break
        if path in ("", "/"):
            for key in (
                "HTTP_X_FORWARDED_URI",
                "HTTP_X_INVOKE_PATH",
                "HTTP_X_VERCEL_ORIGINAL_PATH",
                "RAW_URI",
                "REQUEST_URI",
            ):
                raw = (environ.get(key) or "").split("?", 1)[0]
                if raw.startswith("/") and not raw.startswith("/api/index"):
                    path = raw
                    break
        environ["PATH_INFO"] = path or "/"
        return self.wsgi_app(environ, start_response)


app.wsgi_app = RestoreRewrittenPath(app.wsgi_app)

# ── DB helpers ────────────────────────────────────────────────────────────────

JSON_LOC_FIELDS = ("tags",)
JSON_PKG_FIELDS = ("timeline", "prep", "seasons")
INTERNAL_LOC_FIELDS = ("contact_name", "contact_email", "contact_phone",
                       "deal_terms", "internal_notes")


def db():
    return db_connect(DB)


def _parse_json_fields(d, fields):
    for k in fields:
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                d[k] = []
    return d


def loc_to_dict(row, staff=False):
    d = _parse_json_fields(dict(row), JSON_LOC_FIELDS)
    if not staff:
        for k in INTERNAL_LOC_FIELDS:
            d.pop(k, None)
    return d


def pkg_to_dict(row):
    return _parse_json_fields(dict(row), JSON_PKG_FIELDS)


def user_to_dict(row):
    d = dict(row)
    d.pop("password_hash", None)
    return d


# ── Auth helpers ──────────────────────────────────────────────────────────────

def current_user(conn=None):
    uid = session.get("uid")
    if not uid:
        return None
    close = False
    if conn is None:
        conn, close = db(), True
    row = conn.execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone()
    if close:
        conn.close()
    return row


def is_staff(user):
    return user is not None and user["role"] in ("admin", "designer")


def require_role(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return jsonify({"error": "Not signed in"}), 401
            if roles and user["role"] not in roles:
                return jsonify({"error": "Not authorized"}), 403
            request.user = user
            return fn(*args, **kwargs)
        return wrapper
    return deco


require_staff = require_role("admin", "designer")
require_admin = require_role("admin")
require_login = require_role()

# ── Static serving ────────────────────────────────────────────────────────────

def _public_index():
    from seo import DEFAULT_PUBLIC_BASE_URL, public_base_url
    html = open(os.path.join(BASE, "index.html"), encoding="utf8").read()
    html = html.replace(DEFAULT_PUBLIC_BASE_URL, public_base_url())
    return html


@app.route("/")
def frontend():
    return _public_index()


def _customer_blocked_from_admin():
    user = current_user()
    return user is not None and user["role"] == "customer"


@app.route("/join")
@app.route("/portal")
def customer_pages():
    return _public_index()


@app.route("/admin")
@app.route("/admin/")
def admin_root():
    if _customer_blocked_from_admin():
        return redirect("/portal")
    return send_from_directory(os.path.join(BASE, "admin"), "index.html")


ADMIN_STATIC = {"admin.css", "admin.js", "ai-intake.js", "ai-mode.js", "super.js", "index.html"}
ROOT_STATIC = {"styles.css", "app.js", "index.html", "invite.html"}
UPLOAD_NAME_RE = re.compile(r"^reel_[A-Za-z0-9]+\.(mp4|webm|mov|m4v)$")


@app.route("/admin/<path:p>")
def admin_static(p):
    if _customer_blocked_from_admin():
        return redirect("/portal")
    if p not in ADMIN_STATIC:
        abort(404)
    return send_from_directory(os.path.join(BASE, "admin"), p)


@app.route("/uploads/<name>")
def uploaded_file(name):
    if not UPLOAD_NAME_RE.match(name or ""):
        abort(404)
    return send_from_directory(UPLOAD_DIR, name)


@app.route("/<path:p>")
def root_static(p):
    if p not in ROOT_STATIC:
        abort(404)
    return send_from_directory(BASE, p)


# ── Auth API ──────────────────────────────────────────────────────────────────

@app.route("/api/auth/signup", methods=["POST"])
def signup():
    d = request.json or {}
    name = (d.get("name") or "").strip()
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    if not name or not email or len(password) < 6:
        return jsonify({"error": "Name, email and a 6+ character password are required"}), 400
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return jsonify({"error": "An account with that email already exists"}), 409
        cur = conn.execute(
            "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(password), "customer",
             datetime.utcnow().isoformat()),
        )
        session["uid"] = cur.lastrowid
        row = conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        conn.execute(
            "INSERT INTO funnel_events (step,user_id,created_at) VALUES (?,?,?)",
            ("account_created", row["id"], datetime.utcnow().isoformat()),
        )
    return jsonify(user_to_dict(row)), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    d = request.json or {}
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"error": "Invalid email or password"}), 401
    if not row["active"]:
        return jsonify({"error": "This account has been deactivated"}), 403
    session["uid"] = row["id"]
    return jsonify(user_to_dict(row))


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.pop("uid", None)
    return jsonify({"ok": True})


@app.route("/api/auth/me", methods=["GET"])
def me():
    with db() as conn:
        user = current_user(conn)
        if user is None:
            return jsonify({"user": None})
        d = user_to_dict(user)
        d["partner"] = None
        if user["couple_id"]:
            p = conn.execute(
                "SELECT name FROM users WHERE couple_id=? AND id!=?",
                (user["couple_id"], user["id"]),
            ).fetchone()
            if p:
                d["partner"] = p["name"]
        if user["role"] == "customer":
            from customer_portal import effective_access
            d.update(effective_access(conn, user))
    return jsonify({"user": d})


# ── Users API (admin) ────────────────────────────────────────────────────────

@app.route("/api/users", methods=["GET"])
@require_admin
def list_users():
    with db() as conn:
        q = (request.args.get("q") or "").strip()
        sql = ("SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 "
               "WHEN 'designer' THEN 1 ELSE 2 END, name")
        params = []
        if q:
            sql = ("SELECT * FROM users WHERE name LIKE ? OR email LIKE ? "
                   "ORDER BY CASE role WHEN 'admin' THEN 0 "
                   "WHEN 'designer' THEN 1 ELSE 2 END, name")
            params = [f"%{q}%", f"%{q}%"]
        rows = conn.execute(sql, params).fetchall()
    return jsonify([user_to_dict(r) for r in rows])


@app.route("/api/users", methods=["POST"])
@require_admin
def create_user():
    d = request.json or {}
    name = (d.get("name") or "").strip()
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    role = d.get("role") or "designer"
    if role not in ("admin", "designer", "customer"):
        return jsonify({"error": "Invalid role"}), 400
    if not name or not email or len(password) < 6:
        return jsonify({"error": "Name, email and a 6+ character password are required"}), 400
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return jsonify({"error": "An account with that email already exists"}), 409
        cur = conn.execute(
            "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(password), role,
             datetime.utcnow().isoformat()),
        )
        row = conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(user_to_dict(row)), 201


@app.route("/api/users/<int:user_id>", methods=["PUT"])
@require_admin
def update_user(user_id):
    d = request.json or {}
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            abort(404)
        name = (d.get("name") or row["name"]).strip()
        role = d.get("role") or row["role"]
        active = 1 if d.get("active", row["active"]) else 0
        if user_id == request.user["id"] and (role != "admin" or not active):
            return jsonify({"error": "You can't demote or deactivate yourself"}), 400
        from platform_admin import would_remove_last_admin
        if would_remove_last_admin(conn, user_id, role, active):
            return jsonify({"error": "The last super admin cannot be demoted or deactivated"}), 400
        conn.execute("UPDATE users SET name=?, role=?, active=? WHERE id=?",
                     (name, role, active, user_id))
        if "plan" in d:
            plan = (d.get("plan") or "free").strip().lower()
            if plan not in ("free", "plus", "datebox"):
                return jsonify({"error": "Plan must be free, plus, or datebox"}), 400
            conn.execute("UPDATE users SET plan=? WHERE id=?", (plan, user_id))
        if d.get("password"):
            if len(d["password"]) < 6:
                return jsonify({"error": "Password must be 6+ characters"}), 400
            conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                         (generate_password_hash(d["password"]), user_id))
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return jsonify(user_to_dict(row))


# ── Couples API ───────────────────────────────────────────────────────────────

@app.route("/api/couple/invite", methods=["POST"])
@require_login
def couple_invite():
    user = request.user
    with db() as conn:
        couple_id = user["couple_id"]
        if couple_id:
            members = conn.execute(
                "SELECT COUNT(*) FROM users WHERE couple_id=?", (couple_id,)
            ).fetchone()[0]
            if members >= 2:
                return jsonify({"error": "You can link only one partner at a time. Unlink first."}), 409
            code = conn.execute("SELECT invite_code FROM couples WHERE id=?",
                                (couple_id,)).fetchone()["invite_code"]
        else:
            code = secrets.token_hex(8).upper()
            cur = conn.execute(
                "INSERT INTO couples (invite_code,created_at) VALUES (?,?)",
                (code, datetime.utcnow().isoformat()),
            )
            conn.execute("UPDATE users SET couple_id=? WHERE id=?",
                         (cur.lastrowid, user["id"]))
            conn.execute("UPDATE saves SET couple_id=? WHERE user_id=?",
                         (cur.lastrowid, user["id"]))
    return jsonify({"invite_code": code})


@app.route("/api/couple/join", methods=["POST"])
@require_login
def couple_join():
    code = ((request.json or {}).get("code") or "").strip().upper()
    with db() as conn:
        couple = conn.execute("SELECT * FROM couples WHERE invite_code=?",
                              (code,)).fetchone()
        if not couple:
            return jsonify({"error": "Invalid invite code"}), 404
        if request.user["couple_id"]:
            mine = conn.execute(
                "SELECT COUNT(*) FROM users WHERE couple_id=?",
                (request.user["couple_id"],),
            ).fetchone()[0]
            if mine >= 2:
                return jsonify({"error": "You can link only one partner at a time. Unlink first."}), 409
        members = conn.execute("SELECT COUNT(*) FROM users WHERE couple_id=?",
                               (couple["id"],)).fetchone()[0]
        if members >= 2:
            return jsonify({"error": "You can link only one partner at a time. That invite is already linked."}), 409
        if request.user["couple_id"] == couple["id"]:
            return jsonify({"error": "You are already using this invite."}), 409
        conn.execute("UPDATE users SET couple_id=? WHERE id=?",
                     (couple["id"], request.user["id"]))
        conn.execute("UPDATE saves SET couple_id=? WHERE user_id=?",
                     (couple["id"], request.user["id"]))
        partner = conn.execute(
            "SELECT name FROM users WHERE couple_id=? AND id!=?",
            (couple["id"], request.user["id"]),
        ).fetchone()
    return jsonify({"ok": True, "partner": partner["name"] if partner else None})


@app.route("/api/couple/leave", methods=["POST"])
@require_login
def couple_leave():
    user = request.user
    with db() as conn:
        couple_id = user["couple_id"]
        if couple_id:
            members = conn.execute(
                "SELECT id FROM users WHERE couple_id=?", (couple_id,)
            ).fetchall()
            for member in members:
                conn.execute("UPDATE users SET couple_id=NULL WHERE id=?", (member["id"],))
                conn.execute("UPDATE saves SET couple_id=NULL WHERE user_id=?", (member["id"],))
    return jsonify({"ok": True})


# ── Saves (couple date list) ─────────────────────────────────────────────────

@app.route("/api/saves", methods=["GET"])
@require_login
def list_saves():
    user = request.user
    with db() as conn:
        if user["couple_id"]:
            rows = conn.execute(
                """SELECT s.*, u.name AS saved_by FROM saves s
                   JOIN users u ON u.id = s.user_id
                   WHERE s.couple_id=? ORDER BY s.created_at DESC""",
                (user["couple_id"],),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT s.*, u.name AS saved_by FROM saves s
                   JOIN users u ON u.id = s.user_id
                   WHERE s.user_id=? ORDER BY s.created_at DESC""",
                (user["id"],),
            ).fetchall()
        out = []
        for r in rows:
            pkg = conn.execute("SELECT * FROM packages WHERE id=? AND published=1",
                               (r["package_id"],)).fetchone()
            if pkg:
                p = enrich_package(pkg_to_dict(pkg), conn, staff=False)
                p["saved_by"] = r["saved_by"]
                p["saved_by_me"] = r["user_id"] == user["id"]
                out.append(p)
    return jsonify(out)


@app.route("/api/saves", methods=["POST"])
@require_login
def add_save():
    pkg_id = (request.json or {}).get("package_id")
    user = request.user
    with db() as conn:
        if not conn.execute("SELECT 1 FROM packages WHERE id=?", (pkg_id,)).fetchone():
            abort(404)
        scope = ("couple_id=?", user["couple_id"]) if user["couple_id"] else ("user_id=?", user["id"])
        exists = conn.execute(
            f"SELECT 1 FROM saves WHERE package_id=? AND {scope[0]}", (pkg_id, scope[1])
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO saves (user_id,couple_id,package_id,created_at) VALUES (?,?,?,?)",
                (user["id"], user["couple_id"], pkg_id, datetime.utcnow().isoformat()),
            )
    return jsonify({"ok": True})


@app.route("/api/saves/<int:pkg_id>", methods=["DELETE"])
@require_login
def remove_save(pkg_id):
    user = request.user
    with db() as conn:
        if user["couple_id"]:
            conn.execute("DELETE FROM saves WHERE package_id=? AND couple_id=?",
                         (pkg_id, user["couple_id"]))
        else:
            conn.execute("DELETE FROM saves WHERE package_id=? AND user_id=?",
                         (pkg_id, user["id"]))
    return jsonify({"ok": True})


# ── Locations API ─────────────────────────────────────────────────────────────

@app.route("/api/locations", methods=["GET"])
def list_locations():
    staff = is_staff(current_user())
    search = request.args.get("search", "").strip()
    loc_type = request.args.get("type", "").strip()
    with db() as conn:
        q, params = "SELECT * FROM locations WHERE 1=1", []
        if search:
            q += " AND (name LIKE ? OR address LIKE ? OR description LIKE ?)"
            s = f"%{search}%"
            params += [s, s, s]
        if loc_type:
            q += " AND type = ?"
            params.append(loc_type)
        q += " ORDER BY name ASC"
        rows = conn.execute(q, params).fetchall()
    return jsonify([loc_to_dict(r, staff=staff) for r in rows])


@app.route("/api/locations/<int:loc_id>", methods=["GET"])
def get_location(loc_id):
    staff = is_staff(current_user())
    with db() as conn:
        row = conn.execute("SELECT * FROM locations WHERE id=?", (loc_id,)).fetchone()
    if not row:
        abort(404)
    return jsonify(loc_to_dict(row, staff=staff))


def _loc_values(d):
    return (
        d.get("name", ""), d.get("type", "other"), d.get("address", ""),
        d.get("lat"), d.get("lng"), d.get("description", ""),
        d.get("price_range", ""), json.dumps(d.get("tags", [])),
        d.get("photo_url", ""), d.get("hours", ""), d.get("phone", ""),
        d.get("website", ""), d.get("region", "Denver / Castle Rock, CO"),
        d.get("setting", "indoor"), d.get("contact_name", ""),
        d.get("contact_email", ""), d.get("contact_phone", ""),
        d.get("deal_terms", ""), d.get("internal_notes", ""),
    )


@app.route("/api/locations", methods=["POST"])
@require_staff
def create_location():
    d = request.json or {}
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO locations
               (name,type,address,lat,lng,description,price_range,tags,photo_url,
                hours,phone,website,region,setting,contact_name,contact_email,
                contact_phone,deal_terms,internal_notes,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            _loc_values(d) + (datetime.utcnow().isoformat(),),
        )
        row = conn.execute("SELECT * FROM locations WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(loc_to_dict(row, staff=True)), 201


@app.route("/api/locations/<int:loc_id>", methods=["PUT"])
@require_staff
def update_location(loc_id):
    d = request.json or {}
    with db() as conn:
        conn.execute(
            """UPDATE locations SET name=?,type=?,address=?,lat=?,lng=?,description=?,
               price_range=?,tags=?,photo_url=?,hours=?,phone=?,website=?,region=?,
               setting=?,contact_name=?,contact_email=?,contact_phone=?,deal_terms=?,
               internal_notes=? WHERE id=?""",
            _loc_values(d) + (loc_id,),
        )
        row = conn.execute("SELECT * FROM locations WHERE id=?", (loc_id,)).fetchone()
    if not row:
        abort(404)
    return jsonify(loc_to_dict(row, staff=True))


@app.route("/api/locations/<int:loc_id>", methods=["DELETE"])
@require_staff
def delete_location(loc_id):
    with db() as conn:
        conn.execute("DELETE FROM locations WHERE id=?", (loc_id,))
    return jsonify({"ok": True})


# ── Packages API ──────────────────────────────────────────────────────────────

def enrich_package(pkg_dict, conn, staff=False):
    enriched = []
    for step in pkg_dict.get("timeline", []):
        loc = None
        if step.get("location_id"):
            row = conn.execute("SELECT * FROM locations WHERE id=?",
                               (step["location_id"],)).fetchone()
            if row:
                loc = loc_to_dict(row, staff=staff)
        enriched.append({**step, "location": loc})
    pkg_dict["timeline"] = enriched
    if pkg_dict.get("author_id"):
        a = conn.execute("SELECT name FROM users WHERE id=?",
                         (pkg_dict["author_id"],)).fetchone()
        pkg_dict["author_name"] = a["name"] if a else None
    return pkg_dict


@app.route("/api/packages", methods=["GET"])
def list_packages():
    staff = is_staff(current_user())
    with db() as conn:
        q = "SELECT * FROM packages"
        if not staff or request.args.get("published") == "1":
            q += " WHERE published=1"
        q += " ORDER BY created_at DESC"
        rows = conn.execute(q).fetchall()
        pkgs = [enrich_package(pkg_to_dict(r), conn, staff=staff) for r in rows]
    return jsonify(pkgs)


@app.route("/api/packages/<int:pkg_id>", methods=["GET"])
def get_package(pkg_id):
    staff = is_staff(current_user())
    with db() as conn:
        row = conn.execute("SELECT * FROM packages WHERE id=?", (pkg_id,)).fetchone()
        if not row or (not staff and not row["published"]):
            abort(404)
        pkg = enrich_package(pkg_to_dict(row), conn, staff=staff)
    return jsonify(pkg)


def _pkg_values(d):
    return (
        d.get("title", ""), d.get("category", "romantic"), d.get("tagline", ""),
        d.get("description", ""), d.get("cost_estimate", ""), d.get("duration", ""),
        d.get("duration_hours"), d.get("image_url", ""), d.get("video_url", ""),
        json.dumps(d.get("timeline", [])), json.dumps(d.get("prep", [])),
        json.dumps(d.get("seasons", [])), d.get("setting", "mixed"),
        d.get("region", "Denver / Castle Rock, CO"),
        1 if d.get("published") else 0,
    )


def _can_edit_pkg(user, row):
    return user["role"] == "admin" or row["author_id"] in (None, user["id"])


@app.route("/api/packages", methods=["POST"])
@require_staff
def create_package():
    d = request.json or {}
    now = datetime.utcnow().isoformat()
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO packages
               (title,category,tagline,description,cost_estimate,duration,
                duration_hours,image_url,video_url,timeline,prep,seasons,setting,
                region,published,author_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            _pkg_values(d) + (request.user["id"], now, now),
        )
        row = conn.execute("SELECT * FROM packages WHERE id=?", (cur.lastrowid,)).fetchone()
        pkg = enrich_package(pkg_to_dict(row), conn, staff=True)
    return jsonify(pkg), 201


@app.route("/api/packages/<int:pkg_id>", methods=["PUT"])
@require_staff
def update_package(pkg_id):
    d = request.json or {}
    with db() as conn:
        row = conn.execute("SELECT * FROM packages WHERE id=?", (pkg_id,)).fetchone()
        if not row:
            abort(404)
        if not _can_edit_pkg(request.user, row):
            return jsonify({"error": "Only the author or an admin can edit this package"}), 403
        conn.execute(
            """UPDATE packages SET title=?,category=?,tagline=?,description=?,
               cost_estimate=?,duration=?,duration_hours=?,image_url=?,video_url=?,
               timeline=?,prep=?,seasons=?,setting=?,region=?,published=?,updated_at=?
               WHERE id=?""",
            _pkg_values(d) + (datetime.utcnow().isoformat(), pkg_id),
        )
        row = conn.execute("SELECT * FROM packages WHERE id=?", (pkg_id,)).fetchone()
        pkg = enrich_package(pkg_to_dict(row), conn, staff=True)
    return jsonify(pkg)


@app.route("/api/packages/<int:pkg_id>/duplicate", methods=["POST"])
@require_staff
def duplicate_package(pkg_id):
    now = datetime.utcnow().isoformat()
    with db() as conn:
        row = conn.execute("SELECT * FROM packages WHERE id=?", (pkg_id,)).fetchone()
        if not row:
            abort(404)
        cur = conn.execute(
            """INSERT INTO packages
               (title,category,tagline,description,cost_estimate,duration,
                duration_hours,image_url,video_url,timeline,prep,seasons,setting,
                region,published,author_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?)""",
            (
                row["title"] + " (Copy)", row["category"], row["tagline"],
                row["description"], row["cost_estimate"], row["duration"],
                row["duration_hours"], row["image_url"], row["video_url"],
                row["timeline"], row["prep"], row["seasons"], row["setting"],
                row["region"], request.user["id"], now, now,
            ),
        )
        new = conn.execute("SELECT * FROM packages WHERE id=?", (cur.lastrowid,)).fetchone()
        pkg = enrich_package(pkg_to_dict(new), conn, staff=True)
    return jsonify(pkg), 201


@app.route("/api/packages/<int:pkg_id>", methods=["DELETE"])
@require_staff
def delete_package(pkg_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM packages WHERE id=?", (pkg_id,)).fetchone()
        if not row:
            abort(404)
        if not _can_edit_pkg(request.user, row):
            return jsonify({"error": "Only the author or an admin can delete this package"}), 403
        conn.execute("DELETE FROM packages WHERE id=?", (pkg_id,))
        conn.execute("DELETE FROM saves WHERE package_id=?", (pkg_id,))
    return jsonify({"ok": True})


# ── Uploads (reel clips) ─────────────────────────────────────────────────────

UPLOAD_DIR = os.path.join(BASE, "uploads")
try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except OSError:
    # Serverless hosts may mount the app read-only. Keep uploads off the bundle.
    UPLOAD_DIR = os.path.join("/tmp", "dateknight-uploads")
    os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v"}
MAX_UPLOAD_MB = 80


@app.route("/api/upload", methods=["POST"])
@require_staff
def upload_video():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "No file provided"}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_VIDEO_EXT:
        return jsonify({"error": f"Unsupported type {ext} — use .mp4, .webm, .mov"}), 400
    if request.content_length and request.content_length > MAX_UPLOAD_MB * 1024 * 1024:
        return jsonify({"error": f"File too large — {MAX_UPLOAD_MB}MB max"}), 413
    name = f"reel_{secrets.token_hex(8)}{ext}"
    f.save(os.path.join(UPLOAD_DIR, name))
    return jsonify({"url": f"/uploads/{name}"}), 201


# ── Dashboard stats ──────────────────────────────────────────────────────────

@app.route("/api/stats", methods=["GET"])
@require_staff
def stats():
    with db() as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]
        data = {
            "venues":      one("SELECT COUNT(*) FROM locations"),
            "venues_with_partner": one("SELECT COUNT(*) FROM locations WHERE contact_name != ''"),
            "packages":    one("SELECT COUNT(*) FROM packages"),
            "published":   one("SELECT COUNT(*) FROM packages WHERE published=1"),
            "drafts":      one("SELECT COUNT(*) FROM packages WHERE published=0"),
            "team":        one("SELECT COUNT(*) FROM users WHERE role IN ('admin','designer') AND active=1"),
            "customers":   one("SELECT COUNT(*) FROM users WHERE role='customer'"),
            "couples":     one("SELECT COUNT(*) FROM couples"),
            "saves_total": one("SELECT COUNT(*) FROM saves"),
        }
        if request.user["role"] == "admin":
            data["funnel"] = {
                "join_clicked": one("SELECT COUNT(*) FROM funnel_events WHERE step='join_clicked'"),
                "account_created": one("SELECT COUNT(*) FROM funnel_events WHERE step='account_created'"),
                "onboarding_completed": one("SELECT COUNT(*) FROM funnel_events WHERE step='onboarding_completed'"),
            }
        data["top_saved"] = [
            {"title": r["title"], "saves": r["n"], "id": r["id"]}
            for r in conn.execute(
                """SELECT p.id, p.title, COUNT(s.id) AS n FROM packages p
                   JOIN saves s ON s.package_id = p.id
                   GROUP BY p.id ORDER BY n DESC LIMIT 5""")
        ]
        data["missing_video"] = [
            {"id": r["id"], "title": r["title"]}
            for r in conn.execute(
                "SELECT id, title FROM packages WHERE published=1 AND (video_url IS NULL OR video_url='') ORDER BY title")
        ]
        data["drafts_list"] = [
            {"id": r["id"], "title": r["title"], "author": r["author"], "updated_at": r["updated_at"]}
            for r in conn.execute(
                """SELECT p.id, p.title, p.updated_at, COALESCE(u.name,'—') AS author
                   FROM packages p LEFT JOIN users u ON u.id = p.author_id
                   WHERE p.published=0 ORDER BY p.updated_at DESC""")
        ]
        data["recent"] = [
            {"id": r["id"], "title": r["title"], "author": r["author"],
             "published": r["published"], "updated_at": r["updated_at"]}
            for r in conn.execute(
                """SELECT p.id, p.title, p.published, p.updated_at, COALESCE(u.name,'—') AS author
                   FROM packages p LEFT JOIN users u ON u.id = p.author_id
                   ORDER BY p.updated_at DESC LIMIT 6""")
        ]
    return jsonify(data)


# ── Venue autocomplete (OpenStreetMap / Nominatim) ───────────────────────────

OSM_TYPE_MAP = {
    "restaurant": "restaurant", "cafe": "restaurant", "fast_food": "restaurant",
    "bar": "bar", "pub": "bar", "biergarten": "bar", "nightclub": "bar",
    "park": "park", "nature_reserve": "park", "viewpoint": "park",
    "garden": "garden",
    "museum": "museum", "gallery": "museum",
    "theatre": "venue", "cinema": "venue", "events_venue": "venue",
    "attraction": "activity", "theme_park": "activity", "bowling_alley": "activity",
    "amusement_arcade": "activity", "escape_game": "activity", "zoo": "activity",
    "marketplace": "shop", "mall": "shop",
    "monument": "landmark", "memorial": "landmark", "castle": "landmark",
}

# Bias (not restrict) results toward Colorado
CO_VIEWBOX = "-109.06,41.05,-102.04,36.99"


@app.route("/api/venue-search", methods=["GET"])
@require_staff
def venue_search():
    q = request.args.get("q", "").strip()
    if len(q) < 3 or not _SCRAPE:
        return jsonify([])
    try:
        r = _req.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": q, "format": "jsonv2", "addressdetails": 1,
                    "extratags": 1, "namedetails": 1, "limit": 6,
                    "countrycodes": "us", "dedupe": 1,
                    "viewbox": CO_VIEWBOX, "bounded": 0},
            headers={"User-Agent": "DateKnight/1.0 (venue autocomplete)"},
            timeout=8,
        )
        out = []
        for res in r.json():
            name = (res.get("namedetails") or {}).get("name") or res.get("name") or ""
            if not name:
                continue
            a = res.get("address", {})
            street = " ".join(x for x in (a.get("house_number"), a.get("road")) if x)
            city = a.get("city") or a.get("town") or a.get("village") or a.get("suburb") or ""
            tail = " ".join(x for x in (a.get("state"), a.get("postcode")) if x)
            address = ", ".join(x for x in (street, city, tail) if x)
            ex = res.get("extratags") or {}
            out.append({
                "name": name,
                "address": address,
                "lat": float(res["lat"]), "lng": float(res["lon"]),
                "phone": ex.get("phone") or ex.get("contact:phone") or "",
                "website": ex.get("website") or ex.get("contact:website") or "",
                "hours": ex.get("opening_hours") or "",
                "type": OSM_TYPE_MAP.get(res.get("type"), ""),
                "kind": (res.get("type") or "").replace("_", " "),
            })
        return jsonify(out)
    except Exception:
        return jsonify([])


# ── Geocoding ────────────────────────────────────────────────────────────────

def _geocode_query(q):
    """Look up lat/lng for a free-text address. Returns a dict or None."""
    q = (q or "").strip()
    if not q or not _SCRAPE:
        return None
    r = _req.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": q, "format": "json", "limit": 1},
        headers={"User-Agent": "DateKnight/1.0 (venue geocoder)"},
        timeout=8,
    )
    results = r.json()
    if not results:
        return None
    return {"lat": float(results[0]["lat"]), "lng": float(results[0]["lon"]),
            "display_name": results[0].get("display_name", "")}


@app.route("/api/geocode", methods=["GET"])
@require_staff
def geocode():
    q = request.args.get("q", "").strip()
    if not q or not _SCRAPE:
        return jsonify({"error": "No query or requests library unavailable"}), 400
    try:
        result = _geocode_query(q)
        if not result:
            return jsonify({"error": "Address not found"}), 404
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── AI endpoints (staff only) ────────────────────────────────────────────────

AI_MODEL = "claude-sonnet-5"
WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search", "max_uses": 3}


def _ai_client():
    if not _AI:
        return None
    key = os.environ.get("ANTHROPIC_API_KEY")
    return _anthropic.Anthropic(api_key=key) if key else None


def _ai_text(client, prompt, max_tokens=2048, web_search=False, max_searches=3):
    """One Claude call; optionally with web search. Resumes pause_turn turns."""
    kwargs = {}
    if web_search:
        kwargs["tools"] = [{**WEB_SEARCH_TOOL, "max_uses": max_searches}]
    messages = [{"role": "user", "content": prompt}]
    for _ in range(4):
        msg = client.messages.create(model=AI_MODEL, max_tokens=max_tokens,
                                     messages=messages, **kwargs)
        if msg.stop_reason != "pause_turn":
            break
        messages = [{"role": "user", "content": prompt},
                    {"role": "assistant", "content": msg.content}]
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def _ai_json(client, prompt, max_tokens=2048, web_search=False):
    text = _ai_text(client, prompt, max_tokens, web_search=web_search)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError("Unexpected AI response")
    return json.loads(m.group())


@app.route("/api/ai/complete", methods=["POST"])
@require_staff
def ai_complete():
    client = _ai_client()
    if not client:
        return jsonify({"error": "AI unavailable — set ANTHROPIC_API_KEY"}), 503
    d = request.json or {}
    name = (d.get("name") or "").strip()
    address = (d.get("address") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    prompt = f"""You are helping build a date night planning app for Denver, CO / Castle Rock, CO.

Location:
Name: {name}
Address: {address or "unknown"}

Search the web to verify this venue's CURRENT hours, phone number, website, and price
level — accuracy matters more than speed.

Return ONLY a JSON object (no markdown fences, no extra text):
{{
  "description": "2-3 sentences on what makes this place great for a date",
  "hours": "typical hours e.g. Mon-Sat 5-11 PM",
  "price_range": "one of: Free, $, $$, $$$, $$$$",
  "tags": ["up to 6 relevant tags"],
  "website": "official URL or empty string",
  "phone": "phone number or empty string",
  "setting": "one of: indoor, outdoor, mixed",
  "verbal_pitch": "One vivid paragraph (3-5 sentences) selling this venue as a date spot."
}}"""
    try:
        return jsonify(_ai_json(client, prompt, max_tokens=1536, web_search=True))
    except Exception as e:
        return jsonify({"error": f"AI error: {e}"}), 500


@app.route("/api/ai/photos", methods=["POST"])
@require_staff
def ai_photos():
    d = request.json or {}
    website = (d.get("website") or "").strip()
    name = (d.get("name") or "").strip()
    photos = []
    hdrs = {"User-Agent": "Mozilla/5.0 (compatible; DateKnightBot/1.0)"}

    def _add(url, label, source):
        if not url or not (url.startswith("https://") or url.startswith("http://")):
            return
        if any(p["url"] == url for p in photos):
            return
        photos.append({"url": url, "label": label, "source": source})

    if _SCRAPE and website:
        try:
            from ai_intake import validate_public_http_url
            validate_public_http_url(website)
            resp = _req.get(website, timeout=8, headers=hdrs, allow_redirects=False)
            if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
                raise ValueError("redirect blocked")
            soup = _BS(resp.text, "html.parser")
            og = soup.find("meta", property="og:image")
            if og:
                _add(og.get("content"), "Website", "og")
            tw = soup.find("meta", attrs={"name": "twitter:image"})
            if tw:
                _add(tw.get("content"), "Website", "twitter")
            for script in soup.find_all("script", type="application/ld+json"):
                try:
                    ld = json.loads(script.string or "")
                    for item in (ld if isinstance(ld, list) else [ld]):
                        img = item.get("image")
                        if isinstance(img, str):
                            _add(img, "Schema", "schema")
                        elif isinstance(img, list):
                            for u in img:
                                if isinstance(u, str):
                                    _add(u, "Schema", "schema")
                except Exception:
                    pass
        except Exception:
            pass

    if _SCRAPE and name:
        try:
            slug = name.replace(" ", "_")
            r = _req.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
                         timeout=5, headers=hdrs)
            if r.ok:
                thumb = r.json().get("thumbnail", {}).get("source")
                if thumb:
                    _add(thumb, "Wikipedia", "wikipedia")
        except Exception:
            pass

    return jsonify({"photos": photos[:8]})


@app.route("/api/ai/deep-dive", methods=["POST"])
@require_staff
def ai_deep_dive():
    client = _ai_client()
    if not client:
        return jsonify({"error": "AI unavailable — set ANTHROPIC_API_KEY"}), 503
    d = request.json or {}
    name = (d.get("name") or "").strip()
    address = (d.get("address") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    prompt = f"""You are an expert date night planner for Denver, CO / Castle Rock, CO.

Do a deep-dive on this venue as a date spot:
Name: {name}
Address: {address or "unknown"}

Search the web for current reviews, menus, and details so the guide reflects the venue
as it is today. Write a structured guide using markdown with ## headers. Be specific and vivid.

## Vibe & Atmosphere
## Best Date Scenarios
## What to Order / Do
## Insider Tips
## Pair It With
## Watch Out For
## Proposal Potential: X/10"""
    try:
        return jsonify({"content": _ai_text(client, prompt, max_tokens=2048, web_search=True)})
    except Exception as e:
        return jsonify({"error": f"AI error: {e}"}), 500


@app.route("/api/ai/suggest-package", methods=["POST"])
@require_staff
def ai_suggest_package():
    """Draft a full date package from the venue database.

    Intended mainly for the 'free' category — paid packages are curated B2B
    inventory and should be hand-built, though the draft is a starting point
    either way.
    """
    client = _ai_client()
    if not client:
        return jsonify({"error": "AI unavailable — set ANTHROPIC_API_KEY"}), 503
    d = request.json or {}
    category = d.get("category") or "free"
    vibe = (d.get("vibe") or "").strip()
    budget = (d.get("budget") or "").strip()

    with db() as conn:
        rows = conn.execute("SELECT * FROM locations ORDER BY name").fetchall()
    venues = [
        {k: v for k, v in loc_to_dict(r).items()
         if k in ("id", "name", "type", "address", "description", "price_range",
                  "tags", "hours", "setting")}
        for r in rows
    ]
    if not venues:
        return jsonify({"error": "No venues in the database yet"}), 400

    prompt = f"""You are the head date planner for Date Knight, a curated date-package app for Denver / Castle Rock, CO.

Here is our venue database (JSON):
{json.dumps(venues)}

Draft ONE complete date package.
Category: {category}
Vibe / notes from the planner: {vibe or "planner's choice"}
Budget target: {budget or "flexible"}

Rules:
- Use ONLY venues from the database, referenced by their numeric "id".
- 2-4 stops that flow well geographically and in time.
- Times in "H:MM AM/PM" format.
- You may search the web for seasonal events or current happenings that make the plan timely.

Return ONLY a JSON object (no markdown fences):
{{
  "title": "package title",
  "tagline": "one line that sells the vibe",
  "description": "2-3 sentence description for the detail page",
  "cost_estimate": "e.g. $60-$100",
  "duration": "e.g. 4 hrs",
  "duration_hours": 4,
  "setting": "indoor | outdoor | mixed",
  "seasons": ["applicable seasons from: spring, summer, fall, winter"],
  "prep": ["2-4 short 'before you go' checklist items"],
  "timeline": [
    {{"location_id": 1, "time": "6:00 PM", "notes": "what to do at this stop and why"}}
  ]
}}"""
    try:
        draft = _ai_json(client, prompt, max_tokens=2048, web_search=True)
        valid_ids = {v["id"] for v in venues}
        draft["timeline"] = [s for s in draft.get("timeline", [])
                             if s.get("location_id") in valid_ids]
        draft["category"] = category
        return jsonify(draft)
    except Exception as e:
        return jsonify({"error": f"AI error: {e}"}), 500


@app.route("/api/ai/research", methods=["POST"])
@require_staff
def ai_research():
    """Free-form web research for package designers."""
    client = _ai_client()
    if not client:
        return jsonify({"error": "AI unavailable — set ANTHROPIC_API_KEY"}), 503
    question = ((request.json or {}).get("question") or "").strip()
    if not question:
        return jsonify({"error": "question is required"}), 400
    prompt = f"""You are the research assistant for Date Knight, a curated date-package
service in Denver / Castle Rock, CO. A package designer asks:

{question}

Search the web and answer concisely in markdown (## headers, short bullets).
Focus on what's useful for designing date packages: venues, events, dates,
prices, and practical tips. Note anything time-sensitive with its dates."""
    try:
        return jsonify({"content": _ai_text(client, prompt, max_tokens=1536,
                                            web_search=True, max_searches=5)})
    except Exception as e:
        return jsonify({"error": f"AI error: {e}"}), 500


# ── AI Intake companion (additive; existing AI routes stay as they are) ───────

from platform_admin import register_platform as _register_platform
_register_platform(app, {
    "db": db,
    "require_admin": require_admin,
    "user_to_dict": user_to_dict,
    "base": BASE,
})

from ai_mode import register_ai_mode as _register_ai_mode
_register_ai_mode(app, {
    "db": db,
    "current_user": current_user,
    "ai_client": _ai_client,
    "ai_model": AI_MODEL,
    "loc_to_dict": loc_to_dict,
    "pkg_to_dict": pkg_to_dict,
})

from seo import register_seo as _register_seo
_register_seo(app, {
    "db": db,
    "pkg_to_dict": pkg_to_dict,
    "enrich": enrich_package,
})

from customer_portal import register_customer_portal as _register_portal
_register_portal(app, {
    "db": db,
    "current_user": current_user,
    "user_to_dict": user_to_dict,
    "pkg_to_dict": pkg_to_dict,
    "enrich_package": enrich_package,
})

from ai_intake import register_ai_intake as _register_ai_intake
_register_ai_intake(app, {
    "db": db,
    "require_staff": require_staff,
    "ai_client": _ai_client,
    "ai_model": AI_MODEL,
    "loc_to_dict": loc_to_dict,
    "pkg_to_dict": pkg_to_dict,
    "enrich_package": enrich_package,
    "loc_values": _loc_values,
    "pkg_values": _pkg_values,
    "geocode": _geocode_query,
})


# ── Location types ────────────────────────────────────────────────────────────

@app.route("/api/location-types", methods=["GET"])
def location_types():
    return jsonify([
        {"id": "restaurant", "label": "Restaurant",       "icon": "🍽"},
        {"id": "bar",        "label": "Bar / Lounge",     "icon": "🍸"},
        {"id": "park",       "label": "Park / Trail",     "icon": "🏔"},
        {"id": "venue",      "label": "Venue",            "icon": "🎭"},
        {"id": "museum",     "label": "Museum / Gallery", "icon": "🖼"},
        {"id": "garden",     "label": "Garden / Nature",  "icon": "🌿"},
        {"id": "shop",       "label": "Shop / Market",    "icon": "🛍"},
        {"id": "landmark",   "label": "Landmark",         "icon": "🏛"},
        {"id": "activity",   "label": "Activity",         "icon": "🎳"},
        {"id": "other",      "label": "Other",            "icon": "📍"},
    ])


# ── Run ───────────────────────────────────────────────────────────────────────

# Ensure schema + seed exist — runs under production servers (waitress) too
from init_db import init_db as _init_db
_init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5175))
    print("\n  Date Knight running:")
    print(f"  Customer site   ->  http://localhost:{port}")
    print(f"  Designer portal ->  http://localhost:{port}/admin\n")
    if os.environ.get("PORT") or os.environ.get("DATEKNIGHT_PRODUCTION"):
        from waitress import serve
        serve(app, host="0.0.0.0", port=port)
    else:
        app.run(host="127.0.0.1", port=port, debug=True, use_reloader=False)
