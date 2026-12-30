"""AI Mode: chat assistant with read tools and approve-before-write proposals."""
from __future__ import annotations

import json
from datetime import datetime

from flask import jsonify, request

from platform_admin import ai_mode_allowed, save_site_content, site_content

MISSING_KEY_ERROR = (
    "AI Mode is unavailable — add ANTHROPIC_API_KEY to enable the assistant."
)

READ_TOOLS = {
    "search_venues", "get_venue", "search_packages", "get_package",
    "get_stats", "get_site_content", "list_invites", "list_accounts",
    "extract_intake",
}
WRITE_TOOLS = {
    "create_venue", "update_venue", "delete_venue",
    "create_package", "update_package", "publish_package", "delete_package",
    "create_invite", "revoke_invite", "update_account", "update_site_content",
}
ADMIN_TOOLS = {
    "list_invites", "list_accounts", "create_invite", "revoke_invite",
    "update_account", "update_site_content",
}
DELETE_TOOLS = {"delete_venue", "delete_package", "revoke_invite"}

_CTX = {}


def _now():
    return datetime.utcnow().isoformat()


def _tools_for(user):
    tools = [
        _tool("search_venues", "Search venues by name or text.", {"query": "string"}),
        _tool("get_venue", "Read one venue by id.", {"id": "integer"}),
        _tool("search_packages", "Search date packages.", {"query": "string"}),
        _tool("get_package", "Read one package by id.", {"id": "integer"}),
        _tool("get_stats", "Read portal stats.", {}),
        _tool("get_site_content", "Read homepage site content.", {}),
        _tool("extract_intake", "Parse pasted event text or an event URL into a staged draft. Does not save.", {
            "notes": "string", "url": "string",
        }),
        _tool("create_venue", "Propose creating a venue. Not saved until approved.", {
            "name": "string", "type": "string", "address": "string", "description": "string",
        }),
        _tool("update_venue", "Propose editing a venue.", {"id": "integer", "name": "string", "description": "string"}),
        _tool("delete_venue", "Propose deleting a venue. Needs extra confirmation.", {"id": "integer"}),
        _tool("create_package", "Propose an unpublished draft package.", {
            "title": "string", "category": "string", "description": "string", "timeline": "array",
        }),
        _tool("update_package", "Propose editing a package. Cannot publish.", {"id": "integer", "title": "string"}),
        _tool("publish_package", "Propose publishing a package. Needs explicit approval.", {"id": "integer"}),
        _tool("delete_package", "Propose deleting a package. Needs extra confirmation.", {"id": "integer"}),
    ]
    if user["role"] == "admin":
        tools.extend([
            _tool("list_invites", "List creator invites.", {}),
            _tool("list_accounts", "List accounts.", {"query": "string"}),
            _tool("create_invite", "Propose a creator invite link.", {"name": "string", "email": "string"}),
            _tool("revoke_invite", "Propose revoking an invite.", {"id": "integer"}),
            _tool("update_account", "Propose changing an account role or active flag.", {
                "id": "integer", "role": "string", "active": "boolean",
            }),
            _tool("update_site_content", "Propose homepage content edits.", {
                "hero_headline": "string", "hero_subheadline": "string", "announcement": "string",
            }),
        ])
    return tools


def _tool(name, description, props):
    schema_props = {}
    for key, kind in props.items():
        schema_props[key] = {"type": kind if kind != "array" else "array"}
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": schema_props},
    }


def _require_tool_role(user, name):
    if name in ADMIN_TOOLS and user["role"] != "admin":
        raise PermissionError("Only the super admin can use that tool")


def run_read_tool(conn, user, name, payload):
    _require_tool_role(user, name)
    payload = payload or {}
    if name == "search_venues":
        q = f"%{(payload.get('query') or '').strip()}%"
        rows = conn.execute(
            "SELECT id,name,type,address,region FROM locations WHERE name LIKE ? OR address LIKE ? ORDER BY name LIMIT 20",
            (q, q),
        ).fetchall()
        return [dict(r) for r in rows]
    if name == "get_venue":
        row = conn.execute("SELECT * FROM locations WHERE id=?", (payload.get("id"),)).fetchone()
        return _CTX["loc_to_dict"](row, staff=True) if row else {"error": "Venue not found"}
    if name == "search_packages":
        q = f"%{(payload.get('query') or '').strip()}%"
        rows = conn.execute(
            "SELECT id,title,category,published,author_id FROM packages WHERE title LIKE ? ORDER BY updated_at DESC LIMIT 20",
            (q,),
        ).fetchall()
        return [dict(r) for r in rows]
    if name == "get_package":
        row = conn.execute("SELECT * FROM packages WHERE id=?", (payload.get("id"),)).fetchone()
        return _CTX["pkg_to_dict"](row) if row else {"error": "Package not found"}
    if name == "get_stats":
        return {
            "venues": conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0],
            "packages": conn.execute("SELECT COUNT(*) FROM packages").fetchone()[0],
            "published": conn.execute("SELECT COUNT(*) FROM packages WHERE published=1").fetchone()[0],
            "drafts": conn.execute("SELECT COUNT(*) FROM packages WHERE published=0").fetchone()[0],
        }
    if name == "get_site_content":
        return site_content(conn)
    if name == "list_invites":
        rows = conn.execute("SELECT id,name,email,expires_at,used_at,revoked_at FROM creator_invites ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    if name == "list_accounts":
        q = f"%{(payload.get('query') or '').strip()}%"
        rows = conn.execute(
            "SELECT id,name,email,role,active FROM users WHERE name LIKE ? OR email LIKE ? ORDER BY name LIMIT 50",
            (q, q),
        ).fetchall()
        return [dict(r) for r in rows]
    if name == "extract_intake":
        return {
            "staged": True,
            "note": "Extraction stays in review. Nothing is saved until a later approved write.",
            "notes": payload.get("notes") or "",
            "url": payload.get("url") or "",
        }
    raise ValueError("Unknown read tool")


def apply_write_tool(conn, user, name, payload):
    _require_tool_role(user, name)
    payload = payload or {}
    now = _now()
    if name == "create_venue":
        if not (payload.get("name") or "").strip():
            raise ValueError("Venue name is required")
        cur = conn.execute(
            """INSERT INTO locations
               (name,type,address,description,region,setting,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                payload.get("name").strip(), payload.get("type") or "other",
                payload.get("address") or "", payload.get("description") or "",
                payload.get("region") or "Denver / Castle Rock, CO",
                payload.get("setting") or "indoor", now,
            ),
        )
        return {"location_id": cur.lastrowid}
    if name == "update_venue":
        row = conn.execute("SELECT * FROM locations WHERE id=?", (payload.get("id"),)).fetchone()
        if not row:
            raise ValueError("Venue not found")
        conn.execute(
            "UPDATE locations SET name=?, description=? WHERE id=?",
            (payload.get("name") or row["name"], payload.get("description") if "description" in payload else row["description"], row["id"]),
        )
        return {"location_id": row["id"]}
    if name == "delete_venue":
        conn.execute("DELETE FROM locations WHERE id=?", (payload.get("id"),))
        return {"deleted": payload.get("id")}
    if name == "create_package":
        title = (payload.get("title") or "").strip()
        if not title:
            raise ValueError("Package title is required")
        timeline = payload.get("timeline") or []
        cur = conn.execute(
            """INSERT INTO packages
               (title,category,tagline,description,cost_estimate,duration,timeline,prep,seasons,
                setting,region,published,author_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,0,?,?,?)""",
            (
                title, payload.get("category") or "romantic", payload.get("tagline") or "",
                payload.get("description") or "", payload.get("cost_estimate") or "",
                payload.get("duration") or "", json.dumps(timeline), json.dumps(payload.get("prep") or []),
                json.dumps(payload.get("seasons") or []), payload.get("setting") or "mixed",
                payload.get("region") or "Denver / Castle Rock, CO", user["id"], now, now,
            ),
        )
        return {"package_id": cur.lastrowid, "published": 0}
    if name == "update_package":
        row = conn.execute("SELECT * FROM packages WHERE id=?", (payload.get("id"),)).fetchone()
        if not row:
            raise ValueError("Package not found")
        if user["role"] != "admin" and row["author_id"] not in (None, user["id"]):
            raise PermissionError("Creators can edit only their own packages")
        conn.execute(
            "UPDATE packages SET title=?, description=?, published=0, updated_at=? WHERE id=?",
            (payload.get("title") or row["title"], payload.get("description") if "description" in payload else row["description"], now, row["id"]),
        )
        return {"package_id": row["id"], "published": 0}
    if name == "publish_package":
        row = conn.execute("SELECT * FROM packages WHERE id=?", (payload.get("id"),)).fetchone()
        if not row:
            raise ValueError("Package not found")
        if user["role"] != "admin" and row["author_id"] not in (None, user["id"]):
            raise PermissionError("Creators can publish only their own packages")
        conn.execute("UPDATE packages SET published=1, updated_at=? WHERE id=?", (now, row["id"]))
        return {"package_id": row["id"], "published": 1}
    if name == "delete_package":
        conn.execute("DELETE FROM packages WHERE id=?", (payload.get("id"),))
        return {"deleted": payload.get("id")}
    if name == "create_invite":
        import secrets
        from datetime import timedelta
        token = secrets.token_urlsafe(24)
        expires = (datetime.utcnow() + timedelta(days=7)).isoformat()
        cur = conn.execute(
            """INSERT INTO creator_invites (token,name,email,expires_at,created_by,created_at)
               VALUES (?,?,?,?,?,?)""",
            (token, payload.get("name") or "", (payload.get("email") or "").lower(), expires, user["id"], now),
        )
        return {"invite_id": cur.lastrowid, "url": f"/invite/{token}"}
    if name == "revoke_invite":
        conn.execute("UPDATE creator_invites SET revoked_at=? WHERE id=?", (now, payload.get("id")))
        return {"invite_id": payload.get("id"), "revoked": True}
    if name == "update_account":
        from platform_admin import would_remove_last_admin
        row = conn.execute("SELECT * FROM users WHERE id=?", (payload.get("id"),)).fetchone()
        if not row:
            raise ValueError("Account not found")
        role = payload.get("role") or row["role"]
        active = row["active"] if "active" not in payload else (1 if payload.get("active") else 0)
        if would_remove_last_admin(conn, row["id"], role, active):
            raise ValueError("The last super admin cannot be demoted or deactivated")
        conn.execute("UPDATE users SET role=?, active=? WHERE id=?", (role, active, row["id"]))
        return {"user_id": row["id"], "role": role, "active": active}
    if name == "update_site_content":
        return save_site_content(conn, payload)
    raise ValueError("Unknown write tool")


def default_model_turn(client, model, messages, tools):
    resp = client.messages.create(
        model=model, max_tokens=2048, messages=messages, tools=tools,
        system=(
            "You are Date Knight AI Mode. Use tools to help. "
            "Reads are fine. Every write must be proposed; the human approves it. "
            "New packages stay unpublished drafts."
        ),
    )
    return resp


def register_ai_mode(app, ctx):
    _CTX.clear()
    _CTX.update(ctx)
    db = ctx["db"]

    def require_ai_mode(fn):
        from functools import wraps

        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = ctx["current_user"]()
            if user is None:
                return jsonify({"error": "Not signed in"}), 401
            if user["role"] not in ("admin", "designer"):
                return jsonify({"error": "Not authorized"}), 403
            with db() as conn:
                if not ai_mode_allowed(user, conn):
                    return jsonify({"error": "AI Mode is limited to the super admin"}), 403
            request.user = user
            return fn(*args, **kwargs)
        return wrapper

    @app.route("/api/ai/mode/status", methods=["GET"])
    @require_ai_mode
    def ai_mode_status():
        client = ctx["ai_client"]()
        return jsonify({
            "ok": True,
            "ai_available": bool(client),
            "missing_key_message": None if client else MISSING_KEY_ERROR,
        })

    @app.route("/api/ai/mode/history", methods=["GET"])
    @require_ai_mode
    def ai_mode_history():
        with db() as conn:
            thread = conn.execute(
                "SELECT * FROM ai_threads WHERE user_id=? ORDER BY updated_at DESC LIMIT 1",
                (request.user["id"],),
            ).fetchone()
            messages = []
            proposals = []
            if thread:
                messages = [dict(r) for r in conn.execute(
                    "SELECT role, content, created_at FROM ai_messages WHERE thread_id=? ORDER BY id",
                    (thread["id"],),
                ).fetchall()]
                proposals = [_proposal_dict(r) for r in conn.execute(
                    "SELECT * FROM ai_proposals WHERE thread_id=? AND status='pending' ORDER BY id",
                    (thread["id"],),
                ).fetchall()]
        return jsonify({"thread_id": thread["id"] if thread else None, "messages": messages, "proposals": proposals})

    @app.route("/api/ai/mode/chat", methods=["POST"])
    @require_ai_mode
    def ai_mode_chat():
        message = ((request.json or {}).get("message") or "").strip()
        if not message:
            return jsonify({"error": "message is required"}), 400
        client = _CTX["ai_client"]()
        model_fn = _CTX.get("model_fn") or default_model_turn
        if client is None and _CTX.get("model_fn") is None:
            return jsonify({"error": MISSING_KEY_ERROR}), 503

        with db() as conn:
            thread = conn.execute(
                "SELECT * FROM ai_threads WHERE user_id=? ORDER BY updated_at DESC LIMIT 1",
                (request.user["id"],),
            ).fetchone()
            now = _now()
            if not thread:
                cur = conn.execute(
                    "INSERT INTO ai_threads (user_id,title,created_at,updated_at) VALUES (?,?,?,?)",
                    (request.user["id"], message[:80], now, now),
                )
                thread_id = cur.lastrowid
            else:
                thread_id = thread["id"]
            conn.execute(
                "INSERT INTO ai_messages (thread_id,role,content,created_at) VALUES (?,?,?,?)",
                (thread_id, "user", message, now),
            )
            history = conn.execute(
                "SELECT role, content FROM ai_messages WHERE thread_id=? ORDER BY id",
                (thread_id,),
            ).fetchall()

        messages = [{"role": r["role"], "content": r["content"]} for r in history if r["role"] in ("user", "assistant")]
        tools = _tools_for(request.user)
        proposals = []
        reply = ""
        try:
            for _ in range(4):
                resp = model_fn(client, ctx["ai_model"], messages, tools)
                blocks = getattr(resp, "content", resp if isinstance(resp, list) else [])
                tool_uses = [b for b in blocks if getattr(b, "type", None) == "tool_use" or (isinstance(b, dict) and b.get("type") == "tool_use")]
                texts = []
                for b in blocks:
                    if getattr(b, "type", None) == "text":
                        texts.append(b.text)
                    elif isinstance(b, dict) and b.get("type") == "text":
                        texts.append(b.get("text") or "")
                if texts:
                    reply = "\n".join(texts).strip()
                if not tool_uses:
                    break
                tool_results = []
                with db() as conn:
                    for block in tool_uses:
                        name = getattr(block, "name", None) or block.get("name")
                        payload = getattr(block, "input", None) or block.get("input") or {}
                        tool_id = getattr(block, "id", None) or block.get("id") or name
                        try:
                            if name in READ_TOOLS:
                                result = run_read_tool(conn, request.user, name, payload)
                            elif name in WRITE_TOOLS:
                                _require_tool_role(request.user, name)
                                cur = conn.execute(
                                    """INSERT INTO ai_proposals
                                       (thread_id,user_id,tool_name,payload,status,created_at)
                                       VALUES (?,?,?,?,?,?)""",
                                    (thread_id, request.user["id"], name, json.dumps(payload), "pending", _now()),
                                )
                                result = {
                                    "proposed": True,
                                    "proposal_id": cur.lastrowid,
                                    "tool": name,
                                    "needs_confirmation": name in DELETE_TOOLS or name == "publish_package",
                                    "message": "Waiting for human approval. Nothing was written yet.",
                                }
                                proposals.append({
                                    "id": cur.lastrowid,
                                    "tool_name": name,
                                    "payload": payload,
                                    "status": "pending",
                                    "needs_confirmation": result["needs_confirmation"],
                                })
                            else:
                                result = {"error": "Unknown tool"}
                        except PermissionError as e:
                            result = {"error": str(e)}
                        except Exception as e:
                            result = {"error": str(e)}
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tool_id,
                            "content": json.dumps(result),
                        })
                messages.append({"role": "assistant", "content": [
                    {"type": "tool_use", "id": getattr(b, "id", None) or b.get("id"),
                     "name": getattr(b, "name", None) or b.get("name"),
                     "input": getattr(b, "input", None) or b.get("input") or {}}
                    for b in tool_uses
                ]})
                messages.append({"role": "user", "content": tool_results})
        except Exception as e:
            return jsonify({"error": f"AI Mode error: {e}"}), 500

        if not reply:
            reply = "I prepared the next step. Review any proposed changes before they are saved."
        with db() as conn:
            conn.execute(
                "INSERT INTO ai_messages (thread_id,role,content,created_at) VALUES (?,?,?,?)",
                (thread_id, "assistant", reply, _now()),
            )
            conn.execute("UPDATE ai_threads SET updated_at=? WHERE id=?", (_now(), thread_id))
        return jsonify({"reply": reply, "proposals": proposals, "thread_id": thread_id})

    @app.route("/api/ai/mode/proposals/<int:proposal_id>/approve", methods=["POST"])
    @require_ai_mode
    def approve_proposal(proposal_id):
        body = request.json or {}
        with db() as conn:
            row = conn.execute("SELECT * FROM ai_proposals WHERE id=?", (proposal_id,)).fetchone()
            if not row or row["user_id"] != request.user["id"]:
                return jsonify({"error": "Proposal not found"}), 404
            if row["status"] != "pending":
                return jsonify({"error": "Proposal is no longer pending"}), 400
            if row["tool_name"] in DELETE_TOOLS and not body.get("confirm"):
                return jsonify({"error": "Deletes need an extra confirmation"}), 400
            if row["tool_name"] == "publish_package" and not body.get("confirm"):
                return jsonify({"error": "Publishing needs an explicit confirmation"}), 400
            try:
                result = apply_write_tool(conn, request.user, row["tool_name"], json.loads(row["payload"]))
            except PermissionError as e:
                return jsonify({"error": str(e)}), 403
            except Exception as e:
                return jsonify({"error": str(e)}), 400
            conn.execute(
                "UPDATE ai_proposals SET status='approved', decided_at=? WHERE id=?",
                (_now(), proposal_id),
            )
            conn.execute(
                "INSERT INTO ai_audit (user_id,proposal_id,action,detail,created_at) VALUES (?,?,?,?,?)",
                (request.user["id"], proposal_id, row["tool_name"], json.dumps(result), _now()),
            )
        return jsonify({"ok": True, "result": result})

    @app.route("/api/ai/mode/proposals/<int:proposal_id>/reject", methods=["POST"])
    @require_ai_mode
    def reject_proposal(proposal_id):
        with db() as conn:
            row = conn.execute("SELECT * FROM ai_proposals WHERE id=?", (proposal_id,)).fetchone()
            if not row or row["user_id"] != request.user["id"]:
                return jsonify({"error": "Proposal not found"}), 404
            conn.execute(
                "UPDATE ai_proposals SET status='rejected', decided_at=? WHERE id=?",
                (_now(), proposal_id),
            )
        return jsonify({"ok": True})

    @app.route("/api/ai/mode/audit", methods=["GET"])
    def ai_mode_audit():
        user = ctx["current_user"]()
        if user is None:
            return jsonify({"error": "Not signed in"}), 401
        if user["role"] != "admin":
            return jsonify({"error": "Not authorized"}), 403
        with db() as conn:
            rows = conn.execute(
                """SELECT a.*, u.name AS user_name FROM ai_audit a
                   LEFT JOIN users u ON u.id = a.user_id
                   ORDER BY a.id DESC LIMIT 100"""
            ).fetchall()
        return jsonify([dict(r) for r in rows])


def _proposal_dict(row):
    return {
        "id": row["id"],
        "tool_name": row["tool_name"],
        "payload": json.loads(row["payload"] or "{}"),
        "status": row["status"],
        "needs_confirmation": row["tool_name"] in DELETE_TOOLS or row["tool_name"] == "publish_package",
    }
