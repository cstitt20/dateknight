from werkzeug.security import generate_password_hash


def _signup(client, email, name):
    client.post("/api/auth/logout")
    res = client.post("/api/auth/signup", json={"name": name, "email": email, "password": "secret1"})
    assert res.status_code == 201, res.get_json()
    return res.get_json()


def _login(client, email):
    client.post("/api/auth/logout")
    res = client.post("/api/auth/login", json={"email": email, "password": "secret1"})
    assert res.status_code == 200, res.get_json()


def _admin(client):
    import server
    with server.db() as conn:
        row = conn.execute("SELECT id FROM users WHERE email=?", ("plan-admin@dateknight.local",)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                ("Plan Admin", "plan-admin@dateknight.local", generate_password_hash("boss-pass"), "admin", "2026-12-30T00:00:00"),
            )
    client.post("/api/auth/logout")
    res = client.post("/api/auth/login", json={"email": "plan-admin@dateknight.local", "password": "boss-pass"})
    assert res.status_code == 200


def _set_plan(client, user_id, plan):
    _admin(client)
    res = client.put(f"/api/users/{user_id}", json={"plan": plan})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"] == plan


def _link(client, host_email, guest_email):
    _login(client, host_email)
    code = client.post("/api/couple/invite").get_json()["invite_code"]
    _login(client, guest_email)
    joined = client.post("/api/couple/join", json={"code": code})
    assert joined.status_code == 200, joined.get_json()
    return code


def test_second_partner_is_blocked(client):
    _signup(client, "one@example.com", "One")
    _signup(client, "two@example.com", "Two")
    _signup(client, "three@example.com", "Three")
    _link(client, "one@example.com", "two@example.com")

    _login(client, "one@example.com")
    blocked_invite = client.post("/api/couple/invite")
    assert blocked_invite.status_code == 409
    assert "only one partner" in blocked_invite.get_json()["error"]

    _login(client, "three@example.com")
    third_code = client.post("/api/couple/invite").get_json()["invite_code"]
    _login(client, "two@example.com")
    blocked_join = client.post("/api/couple/join", json={"code": third_code})
    assert blocked_join.status_code == 409
    assert "only one partner" in blocked_join.get_json()["error"]


def test_either_partner_can_unlink_and_saves_stay(client):
    _signup(client, "alpha@example.com", "Alpha")
    _signup(client, "beta@example.com", "Beta")
    packages = client.get("/api/packages?published=1").get_json()
    pkg_id = packages[0]["id"]

    _login(client, "alpha@example.com")
    saved = client.post("/api/saves", json={"package_id": pkg_id})
    assert saved.status_code in (200, 201), saved.get_json()
    _link(client, "alpha@example.com", "beta@example.com")

    _login(client, "beta@example.com")
    left = client.post("/api/couple/leave")
    assert left.status_code == 200
    me = client.get("/api/auth/me").get_json()["user"]
    assert not me.get("partner")
    _login(client, "alpha@example.com")
    me = client.get("/api/auth/me").get_json()["user"]
    assert not me.get("partner")
    saves = client.get("/api/saves").get_json()
    assert any(item["id"] == pkg_id for item in saves)

    _link(client, "alpha@example.com", "beta@example.com")
    _login(client, "alpha@example.com")
    assert client.post("/api/couple/leave").status_code == 200
    _login(client, "beta@example.com")
    assert not client.get("/api/auth/me").get_json()["user"].get("partner")


def test_effective_plan_inherits_both_directions_and_drops_on_unlink(client):
    a = _signup(client, "payer@example.com", "Payer")
    b = _signup(client, "guest@example.com", "Guest")
    _set_plan(client, a["id"], "plus")
    _link(client, "payer@example.com", "guest@example.com")

    _login(client, "guest@example.com")
    guest = client.get("/api/paid-access").get_json()
    assert guest["own_plan"] == "free"
    assert guest["effective_plan"] == "plus"
    assert guest["plan_source"] == "partner"
    assert guest["paid_access"] is True
    assert client.get("/api/recommendations").status_code == 200

    _set_plan(client, b["id"], "datebox")
    _login(client, "payer@example.com")
    payer = client.get("/api/account").get_json()
    assert payer["own_plan"] == "plus"
    assert payer["effective_plan"] == "datebox"
    assert payer["plan_source"] == "partner"

    _login(client, "guest@example.com")
    assert client.post("/api/couple/leave").status_code == 200
    _login(client, "payer@example.com")
    after = client.get("/api/paid-access").get_json()
    assert after["effective_plan"] == "plus"
    assert after["plan_source"] == "own"

    _login(client, "guest@example.com")
    guest_after = client.get("/api/paid-access").get_json()
    # Guest's own plan was set to datebox above, so dropping partner access
    # returns them to their own plan, not a partner plan.
    assert guest_after["plan_source"] == "own"
    assert guest_after["effective_plan"] == "datebox"

    c = _signup(client, "free-guest@example.com", "Free Guest")
    _set_plan(client, a["id"], "plus")
    _link(client, "payer@example.com", "free-guest@example.com")
    _login(client, "free-guest@example.com")
    assert client.get("/api/paid-access").get_json()["effective_plan"] == "plus"
    _login(client, "payer@example.com")
    assert client.post("/api/couple/leave").status_code == 200
    _login(client, "free-guest@example.com")
    dropped = client.get("/api/paid-access").get_json()
    assert dropped["own_plan"] == "free"
    assert dropped["effective_plan"] == "free"
    assert dropped["paid_access"] is False
    assert client.get("/api/recommendations").status_code == 403
    saves = client.get("/api/saves")
    assert saves.status_code == 200
