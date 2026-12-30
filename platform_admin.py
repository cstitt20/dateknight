"""Creator invites, site content, and super-admin helpers."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from flask import jsonify, request, send_from_directory
from werkzeug.security import generate_password_hash

DEFAULT_SITE = {
    "hero_headline": "Your perfect date, already planned.",
    "hero_subheadline": (
        "Curated date packages for Denver date night and Castle Rock date night. "
        "Pick a vibe, follow the steps, and enjoy the moment."
    ),
    "announcement": "",
    "featured_ids": [],
    "ai_mode_creators": False,
}

OLD_SUBHEADLINE = (
    "Curated date packages designed for couples across the Denver metro "
    "and Front Range. Pick a vibe, follow the steps, and enjoy the moment."
)

INVITE_MESSAGES = {
    "expired": "This invite has expired. Ask the Date Knight admin for a new link.",
    "used": "This invite has already been used.",
    "revoked": "This invite is no longer valid.",
    "missing": "This invite link is not valid.",
}

_CTX = {}


def _now():
    return datetime.utcnow()


def _iso(dt=None):
    return (dt or _now()).isoformat()


def get_setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    return row["value"] if not isinstance(row, tuple) else row[0]


def set_setting(conn, key, value):
    existing = conn.execute("SELECT key FROM app_settings WHERE key=?", (key,)).fetchone()
    if existing:
        conn.execute("UPDATE app_settings SET value=? WHERE key=?", (value, key))
    else:
        conn.execute("INSERT INTO app_settings (key,value) VALUES (?,?)", (key, value))


def site_content(conn):
    raw = get_setting(conn, "site_content", "")
    data = dict(DEFAULT_SITE)
    if raw:
        try:
            stored = json.loads(raw)
            if isinstance(stored, dict):
                data.update(stored)
        except json.JSONDecodeError:
            pass
    data["featured_ids"] = [int(x) for x in (data.get("featured_ids") or []) if str(x).isdigit() or isinstance(x, int)]
    data["ai_mode_creators"] = bool(data.get("ai_mode_creators"))
    data["hero_headline"] = (data.get("hero_headline") or DEFAULT_SITE["hero_headline"]).strip()
    data["hero_subheadline"] = (data.get("hero_subheadline") or DEFAULT_SITE["hero_subheadline"]).strip()
    if data["hero_subheadline"] == OLD_SUBHEADLINE:
        data["hero_subheadline"] = DEFAULT_SITE["hero_subheadline"]
    data["announcement"] = (data.get("announcement") or "").strip()
    return data


def save_site_content(conn, payload):
    current = site_content(conn)
    if "hero_headline" in payload:
        current["hero_headline"] = (payload.get("hero_headline") or "").strip() or DEFAULT_SITE["hero_headline"]
    if "hero_subheadline" in payload:
        current["hero_subheadline"] = (payload.get("hero_subheadline") or "").strip() or DEFAULT_SITE["hero_subheadline"]
    if "announcement" in payload:
        current["announcement"] = (payload.get("announcement") or "").strip()
    if "featured_ids" in payload:
        ids = payload.get("featured_ids") or []
        if isinstance(ids, str):
            ids = [p.strip() for p in ids.split(",") if p.strip()]
        current["featured_ids"] = [int(x) for x in ids]
    if "ai_mode_creators" in payload:
        current["ai_mode_creators"] = bool(payload.get("ai_mode_creators"))
    set_setting(conn, "site_content", json.dumps(current))
    return current


def ai_mode_allowed(user, conn):
    if user is None:
        return False
    if user["role"] == "admin":
        return True
    if user["role"] == "designer" and site_content(conn)["ai_mode_creators"]:
        return True
    return False


def invite_status(row, now=None):
    now = now or _now()
    if row["revoked_at"]:
        return "revoked"
    if row["used_at"]:
        return "used"
    expires = row["expires_at"]
    if expires:
        try:
            if datetime.fromisoformat(expires) <= now:
                return "expired"
        except ValueError:
            pass
    return "pending"


def invite_to_dict(row, base_url=""):
    status = invite_status(row)
    token = row["token"]
    return {
        "id": row["id"],
        "token": token,
        "name": row["name"] or "",
        "email": row["email"] or "",
        "expires_at": row["expires_at"],
        "used_at": row["used_at"],
        "revoked_at": row["revoked_at"],
        "created_at": row["created_at"],
        "status": status,
        "url": f"{base_url}/invite/{token}" if base_url else f"/invite/{token}",
    }


def active_admin_count(conn, exclude_id=None):
    if exclude_id is None:
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND active=1"
        ).fetchone()[0]
    return conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id!=?",
        (exclude_id,),
    ).fetchone()[0]


def would_remove_last_admin(conn, user_id, new_role, new_active):
    row = conn.execute("SELECT role, active FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or row["role"] != "admin" or not row["active"]:
        return False
    stays_admin = new_role == "admin" and bool(new_active)
    if stays_admin:
        return False
    return active_admin_count(conn, exclude_id=user_id) == 0


def register_platform(app, ctx):
    _CTX.clear()
    _CTX.update(ctx)

    require_admin = ctx["require_admin"]
    db = ctx["db"]

    @app.route("/invite/<token>")
    def invite_page(token):
        return send_from_directory(ctx["base"], "invite.html")

    @app.route("/api/site-content", methods=["GET"])
    def public_site_content():
        with db() as conn:
            data = site_content(conn)
        data.pop("ai_mode_creators", None)
        return jsonify(data)

    @app.route("/api/admin/site-content", methods=["GET"])
    @require_admin
    def admin_get_site_content():
        with db() as conn:
            return jsonify(site_content(conn))

    @app.route("/api/admin/site-content", methods=["PUT"])
    @require_admin
    def admin_put_site_content():
        with db() as conn:
            data = save_site_content(conn, request.json or {})
        return jsonify(data)

    @app.route("/api/invites", methods=["GET"])
    @require_admin
    def list_invites():
        base = request.url_root.rstrip("/")
        with db() as conn:
            rows = conn.execute(
                "SELECT * FROM creator_invites ORDER BY created_at DESC"
            ).fetchall()
        return jsonify([invite_to_dict(r, base) for r in rows])

    @app.route("/api/invites", methods=["POST"])
    @require_admin
    def create_invite():
        d = request.json or {}
        name = (d.get("name") or "").strip()
        email = (d.get("email") or "").strip().lower()
        hours = d.get("expires_hours")
        try:
            hours = int(hours) if hours not in (None, "") else 168
        except (TypeError, ValueError):
            return jsonify({"error": "Expiry must be a number of hours"}), 400
        if hours < 1 or hours > 24 * 90:
            return jsonify({"error": "Expiry must be between 1 hour and 90 days"}), 400
        token = secrets.token_urlsafe(24)
        expires = _iso(_now() + timedelta(hours=hours))
        with db() as conn:
            cur = conn.execute(
                """INSERT INTO creator_invites
                   (token,name,email,expires_at,created_by,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (token, name, email, expires, request.user["id"], _iso()),
            )
            row = conn.execute(
                "SELECT * FROM creator_invites WHERE id=?", (cur.lastrowid,)
            ).fetchone()
        return jsonify(invite_to_dict(row, request.url_root.rstrip("/"))), 201

    @app.route("/api/invites/<int:invite_id>/revoke", methods=["POST"])
    @require_admin
    def revoke_invite(invite_id):
        with db() as conn:
            row = conn.execute(
                "SELECT * FROM creator_invites WHERE id=?", (invite_id,)
            ).fetchone()
            if not row:
                return jsonify({"error": "Invite not found"}), 404
            if invite_status(row) != "pending":
                return jsonify({"error": "Only a pending invite can be revoked"}), 400
            conn.execute(
                "UPDATE creator_invites SET revoked_at=? WHERE id=?",
                (_iso(), invite_id),
            )
            row = conn.execute(
                "SELECT * FROM creator_invites WHERE id=?", (invite_id,)
            ).fetchone()
        return jsonify(invite_to_dict(row, request.url_root.rstrip("/")))

    @app.route("/api/invites/preview/<token>", methods=["GET"])
    def preview_invite(token):
        with db() as conn:
            row = conn.execute(
                "SELECT * FROM creator_invites WHERE token=?", (token,)
            ).fetchone()
        if not row:
            return jsonify({"ok": False, "status": "missing", "error": INVITE_MESSAGES["missing"]}), 404
        status = invite_status(row)
        if status != "pending":
            return jsonify({"ok": False, "status": status, "error": INVITE_MESSAGES[status]}), 410
        return jsonify({
            "ok": True,
            "status": "pending",
            "name": row["name"] or "",
            "email": row["email"] or "",
        })

    @app.route("/api/invites/accept", methods=["POST"])
    def accept_invite():
        d = request.json or {}
        token = (d.get("token") or "").strip()
        name = (d.get("name") or "").strip()
        email = (d.get("email") or "").strip().lower()
        password = d.get("password") or ""
        if not token or not name or not email or len(password) < 6:
            return jsonify({"error": "Name, email, and a 6+ character password are required"}), 400
        with db() as conn:
            row = conn.execute(
                "SELECT * FROM creator_invites WHERE token=?", (token,)
            ).fetchone()
            if not row:
                return jsonify({"error": INVITE_MESSAGES["missing"]}), 404
            status = invite_status(row)
            if status != "pending":
                return jsonify({"error": INVITE_MESSAGES[status], "status": status}), 410
            if row["email"] and row["email"] != email:
                return jsonify({"error": "This invite was created for a different email"}), 400
            if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                return jsonify({"error": "An account with that email already exists"}), 409
            cur = conn.execute(
                "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                (name, email, generate_password_hash(password), "designer", _iso()),
            )
            conn.execute(
                "UPDATE creator_invites SET used_at=?, used_by=? WHERE id=?",
                (_iso(), cur.lastrowid, row["id"]),
            )
            user = conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        from flask import session
        session["uid"] = user["id"]
        return jsonify(ctx["user_to_dict"](user)), 201
