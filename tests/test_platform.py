from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash


def _login(client, email, password):
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.get_json()
    return client


def _ensure_user(email, password, role, name=None):
    import server
    with server.db() as conn:
        row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                (name or role, email, generate_password_hash(password), role, "2026-12-30T00:00:00"),
            )


def admin_client(client):
    _ensure_user("boss@dateknight.local", "boss-pass", "admin", "Boss")
    return _login(client, "boss@dateknight.local", "boss-pass")


def designer_client(client):
    _ensure_user("creator@dateknight.local", "creator-pass", "designer", "Creator")
    return _login(client, "creator@dateknight.local", "creator-pass")


def test_invite_create_accept_and_reuse(client):
    admin_client(client)
    created = client.post("/api/invites", json={"name": "Alex", "email": "alex@example.com", "expires_hours": 24})
    assert created.status_code == 201, created.get_json()
    token = created.get_json()["token"]
    client.post("/api/auth/logout")

    preview = client.get(f"/api/invites/preview/{token}")
    assert preview.status_code == 200
    accepted = client.post("/api/invites/accept", json={
        "token": token, "name": "Alex Creator", "email": "alex@example.com", "password": "secret1",
    })
    assert accepted.status_code == 201, accepted.get_json()
    assert accepted.get_json()["role"] == "designer"

    again = client.post("/api/invites/accept", json={
        "token": token, "name": "Alex", "email": "alex2@example.com", "password": "secret1",
    })
    assert again.status_code == 410
    assert "already been used" in again.get_json()["error"]


def test_invite_expire_and_revoke(client):
    import server
    admin_client(client)
    created = client.post("/api/invites", json={"expires_hours": 1}).get_json()
    with server.db() as conn:
        conn.execute(
            "UPDATE creator_invites SET expires_at=? WHERE id=?",
            ((datetime.utcnow() - timedelta(hours=1)).isoformat(), created["id"]),
        )
    expired = client.get(f"/api/invites/preview/{created['token']}")
    assert expired.status_code == 410
    assert "expired" in expired.get_json()["error"]

    other = client.post("/api/invites", json={"expires_hours": 2}).get_json()
    revoked = client.post(f"/api/invites/{other['id']}/revoke")
    assert revoked.status_code == 200
    preview = client.get(f"/api/invites/preview/{other['token']}")
    assert preview.status_code == 410
    assert "no longer valid" in preview.get_json()["error"]


def test_designer_cannot_reach_super_admin_routes(client):
    designer_client(client)
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/invites").status_code == 403
    assert client.put("/api/admin/site-content", json={"announcement": "Nope"}).status_code == 403
    assert client.get("/api/ai/mode/audit").status_code == 403
    assert client.get("/api/ai/mode/status").status_code == 403


def test_last_admin_cannot_be_demoted(client):
    import server
    admin_client(client)
    with server.db() as conn:
        admins = conn.execute("SELECT id FROM users WHERE role='admin' AND active=1").fetchall()
        # Leave only the logged-in boss as an active admin.
        boss = conn.execute("SELECT id FROM users WHERE email=?", ("boss@dateknight.local",)).fetchone()
        for row in admins:
            if row["id"] != boss["id"]:
                conn.execute("UPDATE users SET active=0 WHERE id=?", (row["id"],))
        boss_id = boss["id"]
    res = client.put(f"/api/users/{boss_id}", json={"role": "designer"})
    assert res.status_code == 400
    still = client.get("/api/users").get_json()
    me = next(u for u in still if u["id"] == boss_id)
    assert me["role"] == "admin"


def test_admin_can_manage_customer_accounts(client):
    admin_client(client)
    created = client.post("/api/users", json={
        "name": "Pat", "email": "pat@example.com", "password": "secret1", "role": "customer",
    })
    assert created.status_code == 201
    uid = created.get_json()["id"]
    updated = client.put(f"/api/users/{uid}", json={"role": "designer", "password": "secret2"})
    assert updated.status_code == 200
    assert updated.get_json()["role"] == "designer"
    found = client.get("/api/users?q=pat@example.com").get_json()
    assert any(u["id"] == uid for u in found)


def test_site_content_defaults_and_edit(client):
    public = client.get("/api/site-content")
    assert public.status_code == 200
    data = public.get_json()
    assert data["hero_headline"] == "Your perfect date, already planned."
    assert data["announcement"] == ""
    assert "ai_mode_creators" not in data

    admin_client(client)
    saved = client.put("/api/admin/site-content", json={
        "hero_headline": "Tonight, already planned.",
        "announcement": "New winter dates are up.",
        "featured_ids": [2, 1],
        "ai_mode_creators": True,
    })
    assert saved.status_code == 200
    again = client.get("/api/site-content").get_json()
    assert again["hero_headline"] == "Tonight, already planned."
    assert again["announcement"] == "New winter dates are up."
    assert again["featured_ids"] == [2, 1]


def test_ai_mode_write_waits_for_approval(client, monkeypatch):
    import ai_mode
    import server

    admin_client(client)

    class Block:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    calls = {"n": 0}

    def fake_model(client_, model, messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            return [Block(type="tool_use", id="t1", name="create_package",
                          input={"title": "AI Draft Night", "category": "romantic"})]
        return [Block(type="text", text="I proposed an unpublished draft.")]

    monkeypatch.setattr(ai_mode, "default_model_turn", fake_model)
    # The route uses ctx model_fn if set; otherwise default_model_turn via ai_client.
    # Force the route to use our fake by setting model_fn and a dummy client path.
    ai_mode._CTX["model_fn"] = fake_model
    ai_mode._CTX["ai_client"] = lambda: object()

    with server.db() as conn:
        before = conn.execute("SELECT COUNT(*) FROM packages WHERE title=?", ("AI Draft Night",)).fetchone()[0]

    chat = client.post("/api/ai/mode/chat", json={"message": "Draft a romantic night"})
    assert chat.status_code == 200, chat.get_json()
    proposals = chat.get_json()["proposals"]
    assert proposals and proposals[0]["tool_name"] == "create_package"

    with server.db() as conn:
        mid = conn.execute("SELECT COUNT(*) FROM packages WHERE title=?", ("AI Draft Night",)).fetchone()[0]
    assert mid == before

    approved = client.post(f"/api/ai/mode/proposals/{proposals[0]['id']}/approve", json={})
    assert approved.status_code == 200, approved.get_json()
    assert approved.get_json()["result"]["published"] == 0

    with server.db() as conn:
        row = conn.execute("SELECT published FROM packages WHERE title=?", ("AI Draft Night",)).fetchone()
    assert row["published"] == 0

    audit = client.get("/api/ai/mode/audit")
    assert audit.status_code == 200
    assert any(a["action"] == "create_package" for a in audit.get_json())


def test_ai_mode_missing_key(client):
    admin_client(client)
    import ai_mode
    ai_mode._CTX["model_fn"] = None
    ai_mode._CTX["ai_client"] = lambda: None
    res = client.post("/api/ai/mode/chat", json={"message": "Hello"})
    assert res.status_code == 503
    assert "ANTHROPIC_API_KEY" in res.get_json()["error"]


def test_admin_pages_include_new_screens(client):
    admin = client.get("/admin")
    assert admin.status_code == 200
    assert b"AI Mode" in admin.data
    assert b"Creator invites" in admin.data
    assert b"AI Intake" in admin.data
    home = client.get("/")
    assert home.status_code == 200
    assert b"hero-title" in home.data
