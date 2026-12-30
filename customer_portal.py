"""Join funnel tracking, customer preferences, and recommendations."""
from __future__ import annotations

import json
from datetime import datetime

from flask import jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

AREAS = {"", "denver", "castle-rock"}
KINDS = {"romantic", "fancy", "adventure", "day-trip", "kid-friendly", "free"}
BUDGETS = {"", "free", "low", "mid", "high"}
SETTINGS = {"", "indoor", "outdoor", "either"}
FUNNEL_STEPS = {"join_clicked", "onboarding_completed"}
PLAN_RANK = {"free": 0, "plus": 1, "datebox": 2}
PLAN_LABELS = {"free": "Free", "plus": "Plus", "datebox": "Date Box"}

_CTX = {}


def _now():
    return datetime.utcnow().isoformat()


def _prefs(row):
    kinds = row["date_kinds"] if "date_kinds" in row.keys() else "[]"
    if isinstance(kinds, str):
        try:
            kinds = json.loads(kinds or "[]")
        except json.JSONDecodeError:
            kinds = []
    return {
        "home_area": (row["home_area"] if "home_area" in row.keys() else "") or "",
        "date_kinds": [k for k in kinds if k in KINDS],
        "budget": (row["pref_budget"] if "pref_budget" in row.keys() else "") or "",
        "setting": (row["pref_setting"] if "pref_setting" in row.keys() else "") or "",
        "notify_plus": bool(row["notify_plus"]) if "notify_plus" in row.keys() else False,
        "notify_date_box": bool(row["notify_date_box"]) if "notify_date_box" in row.keys() else False,
        "onboarding_done": bool(row["onboarding_done"]) if "onboarding_done" in row.keys() else False,
        "plan": own_plan(row),
    }


def own_plan(row):
    plan = ""
    if row is not None and "plan" in row.keys():
        plan = (row["plan"] or "free").strip().lower()
    return plan if plan in PLAN_RANK else "free"


def effective_access(conn, user):
    """Server-side plan. The higher of this user's plan and their linked partner's plan."""
    mine = own_plan(user)
    partner = None
    if user and user["couple_id"]:
        partner = conn.execute(
            "SELECT * FROM users WHERE couple_id=? AND id!=?",
            (user["couple_id"], user["id"]),
        ).fetchone()
    partner_plan = own_plan(partner) if partner else "free"
    if partner and PLAN_RANK[partner_plan] > PLAN_RANK[mine]:
        effective = partner_plan
        source = "partner"
    else:
        effective = mine
        source = "own"
    return {
        "own_plan": mine,
        "partner_plan": partner_plan if partner else None,
        "effective_plan": effective,
        "plan_source": source,
        "paid_access": effective in ("plus", "datebox"),
        "partner_name": partner["name"] if partner else None,
    }


def paid_access_allowed(conn, user):
    return bool(user) and effective_access(conn, user)["paid_access"]


def _customer():
    user = _CTX["current_user"]()
    if not user:
        return None, (jsonify({"error": "Please sign in"}), 401)
    if user["role"] != "customer":
        return None, (jsonify({"error": "The customer portal is for customer accounts"}), 403)
    return user, None


def record_funnel():
    body = request.get_json(silent=True) or {}
    step = (body.get("step") or "").strip()
    if step not in FUNNEL_STEPS:
        return jsonify({"error": "Unknown funnel step"}), 400
    user = _CTX["current_user"]()
    if step == "onboarding_completed" and (not user or user["role"] != "customer"):
        return jsonify({"error": "Please sign in"}), 401
    with _CTX["db"]() as conn:
        conn.execute(
            "INSERT INTO funnel_events (step,user_id,created_at) VALUES (?,?,?)",
            (step, user["id"] if user else None, _now()),
        )
    return jsonify({"ok": True})


def get_account():
    user, err = _customer()
    if err:
        return err
    data = _CTX["user_to_dict"](user)
    data.update(_prefs(user))
    with _CTX["db"]() as conn:
        data.update(effective_access(conn, user))
        data["plan"] = data["effective_plan"]
    return jsonify(data)


def update_account():
    user, err = _customer()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    name = (body.get("name") if "name" in body else user["name"]) or ""
    email = (body.get("email") if "email" in body else user["email"]) or ""
    name = name.strip()
    email = email.strip().lower()
    if not name or not email:
        return jsonify({"error": "Name and email are required"}), 400

    home_area = body.get("home_area", user["home_area"] if "home_area" in user.keys() else "")
    budget = body.get("budget", user["pref_budget"] if "pref_budget" in user.keys() else "")
    setting = body.get("setting", user["pref_setting"] if "pref_setting" in user.keys() else "")
    if home_area not in AREAS or budget not in BUDGETS or setting not in SETTINGS:
        return jsonify({"error": "Please choose from the listed preferences"}), 400
    kinds = body.get("date_kinds")
    if kinds is None:
        kinds = _prefs(user)["date_kinds"]
    if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
        return jsonify({"error": "Please choose from the listed date kinds"}), 400

    notify_plus = user["notify_plus"] if "notify_plus" in user.keys() else 0
    notify_box = user["notify_date_box"] if "notify_date_box" in user.keys() else 0
    if "notify_plus" in body:
        notify_plus = 1 if body.get("notify_plus") else 0
    if "notify_date_box" in body:
        notify_box = 1 if body.get("notify_date_box") else 0

    with _CTX["db"]() as conn:
        taken = conn.execute(
            "SELECT id FROM users WHERE email=? AND id!=?", (email, user["id"])
        ).fetchone()
        if taken:
            return jsonify({"error": "An account with that email already exists"}), 409
        if body.get("password"):
            if len(body["password"]) < 6:
                return jsonify({"error": "Password must be 6+ characters"}), 400
            current = body.get("current_password") or ""
            if not check_password_hash(user["password_hash"], current):
                return jsonify({"error": "Current password is incorrect"}), 400
            conn.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (generate_password_hash(body["password"]), user["id"]),
            )
        conn.execute(
            """UPDATE users SET name=?, email=?, home_area=?, date_kinds=?, pref_budget=?,
               pref_setting=?, notify_plus=?, notify_date_box=? WHERE id=?""",
            (name, email, home_area or "", json.dumps(kinds), budget or "", setting or "",
             notify_plus, notify_box, user["id"]),
        )
        if body.get("complete_onboarding"):
            already = conn.execute(
                "SELECT onboarding_done FROM users WHERE id=?", (user["id"],)
            ).fetchone()
            if not already or not already["onboarding_done"]:
                conn.execute("UPDATE users SET onboarding_done=1 WHERE id=?", (user["id"],))
                conn.execute(
                    "INSERT INTO funnel_events (step,user_id,created_at) VALUES (?,?,?)",
                    ("onboarding_completed", user["id"], _now()),
                )
        row = conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
    data = _CTX["user_to_dict"](row)
    data.update(_prefs(row))
    return jsonify(data)


def _budget_ok(pkg, budget):
    if not budget:
        return True
    text = (pkg.get("cost_estimate") or "").lower()
    if budget == "free":
        return "free" in text or text.strip() in ("$0", "0")
    return True


def recommendations():
    user, err = _customer()
    if err:
        return err
    with _CTX["db"]() as conn:
        if not paid_access_allowed(conn, user):
            return jsonify({
                "error": "Personalized recommendations need Plus or Date Box.",
                "paid_access": False,
            }), 403
    prefs = _prefs(user)
    from seo import package_areas
    with _CTX["db"]() as conn:
        rows = conn.execute(
            "SELECT * FROM packages WHERE published=1 ORDER BY created_at DESC"
        ).fetchall()
        packages = [_CTX["enrich_package"](_CTX["pkg_to_dict"](r), conn) for r in rows]
    scored = []
    for pkg in packages:
        score = 0
        if prefs["home_area"] and prefs["home_area"] in package_areas(pkg):
            score += 3
        if prefs["date_kinds"] and pkg.get("category") in prefs["date_kinds"]:
            score += 2
        if prefs["setting"] in ("indoor", "outdoor") and pkg.get("setting") in (prefs["setting"], "mixed"):
            score += 1
        if not _budget_ok(pkg, prefs["budget"]):
            continue
        if prefs["budget"] == "free" and _budget_ok(pkg, "free"):
            score += 1
        scored.append((score, pkg))
    scored.sort(key=lambda item: item[0], reverse=True)
    picked = [pkg for score, pkg in scored if score > 0][:6]
    if not picked:
        picked = [pkg for _, pkg in scored[:3]]
    return jsonify(picked)


def register_customer_portal(app, ctx):
    _CTX.clear()
    _CTX.update(ctx)
    app.add_url_rule("/api/funnel", "record_funnel", record_funnel, methods=["POST"])
    app.add_url_rule("/api/account", "get_customer_account", get_account, methods=["GET"])
    app.add_url_rule("/api/account", "update_customer_account", update_account, methods=["PATCH"])
    app.add_url_rule("/api/recommendations", "customer_recommendations", recommendations, methods=["GET"])
    app.add_url_rule("/api/paid-access", "customer_paid_access", paid_access_status, methods=["GET"])


def paid_access_status():
    user, err = _customer()
    if err:
        return err
    with _CTX["db"]() as conn:
        return jsonify(effective_access(conn, user))
