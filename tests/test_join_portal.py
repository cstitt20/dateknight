from werkzeug.security import generate_password_hash


def _customer(client, email="joiner@example.com"):
    res = client.post("/api/auth/signup", json={
        "name": "Joiner",
        "email": email,
        "password": "secret1",
    })
    assert res.status_code == 201, res.get_json()
    return res.get_json()


def test_funnel_join_account_and_onboarding(client):
    clicked = client.post("/api/funnel", json={"step": "join_clicked"})
    assert clicked.status_code == 200
    _customer(client)
    saved = client.patch("/api/account", json={
        "home_area": "denver",
        "date_kinds": ["romantic", "free"],
        "budget": "low",
        "setting": "outdoor",
        "notify_plus": True,
        "complete_onboarding": True,
    })
    assert saved.status_code == 200, saved.get_json()
    body = saved.get_json()
    assert body["home_area"] == "denver"
    assert body["date_kinds"] == ["romantic", "free"]
    assert body["budget"] == "low"
    assert body["plan"] == "free"
    assert body["onboarding_done"] is True

    import server
    with server.db() as conn:
        conn.execute(
            "INSERT INTO users (name,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
            ("Boss", "funnel-admin@dateknight.local", generate_password_hash("boss-pass"), "admin", "2026-12-30T00:00:00"),
        )
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"email": "funnel-admin@dateknight.local", "password": "boss-pass"})
    assert login.status_code == 200
    stats = client.get("/api/stats").get_json()
    assert stats["funnel"]["join_clicked"] >= 1
    assert stats["funnel"]["account_created"] >= 1
    assert stats["funnel"]["onboarding_completed"] >= 1


def test_recommendations_use_saved_preferences(client):
    created = _customer(client, "recs@example.com")
    client.patch("/api/account", json={
        "home_area": "castle-rock",
        "date_kinds": ["adventure"],
        "complete_onboarding": True,
    })
    blocked = client.get("/api/recommendations")
    assert blocked.status_code == 403
    import server
    with server.db() as conn:
        conn.execute("UPDATE users SET plan='plus' WHERE id=?", (created["id"],))
    recs = client.get("/api/recommendations")
    assert recs.status_code == 200
    titles = [p["title"] for p in recs.get_json()]
    assert titles
    assert all(p.get("published") for p in recs.get_json())


def test_customer_cannot_reach_admin_or_drafts_or_crm(client):
    _customer(client, "locked@example.com")
    admin_page = client.get("/admin", follow_redirects=False)
    assert admin_page.status_code in (301, 302)
    assert "/portal" in admin_page.headers.get("Location", "")

    import server
    with server.db() as conn:
        draft = conn.execute("SELECT id FROM packages WHERE published=0 LIMIT 1").fetchone()
        if not draft:
            conn.execute(
                """INSERT INTO packages (title,category,published,timeline,prep,seasons,created_at,updated_at)
                   VALUES (?,?,0,'[]','[]','[]',?,?)""",
                ("Secret Draft", "romantic", "2026-12-30T00:00:00", "2026-12-30T00:00:00"),
            )
            draft = conn.execute("SELECT id FROM packages WHERE title=?", ("Secret Draft",)).fetchone()
        loc = conn.execute("SELECT id FROM locations LIMIT 1").fetchone()
        conn.execute("UPDATE locations SET contact_name=?, internal_notes=? WHERE id=?",
                     ("Private Partner", "do not share", loc["id"]))

    assert client.get(f"/api/packages/{draft['id']}").status_code == 404
    listed = client.get("/api/packages").get_json()
    assert all(p["published"] for p in listed)
    venue = client.get(f"/api/locations/{loc['id']}").get_json()
    assert "contact_name" not in venue
    assert "internal_notes" not in venue
    assert client.get("/api/ai/intake/status").status_code == 403
    assert client.get("/api/stats").status_code == 403
    assert client.get("/api/admin/requests").status_code == 404


def test_existing_signup_and_login_still_work(client):
    created = client.post("/api/auth/signup", json={
        "name": "Pat", "email": "pat-portal@example.com", "password": "secret1",
    })
    assert created.status_code == 201
    assert created.get_json()["role"] == "customer"
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"email": "pat-portal@example.com", "password": "secret1"})
    assert login.status_code == 200
    me = client.get("/api/auth/me").get_json()["user"]
    assert me["email"] == "pat-portal@example.com"
