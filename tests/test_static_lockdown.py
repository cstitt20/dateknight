def test_backend_files_are_not_public(client):
    for path in (
        "/server.py",
        "/init_db.py",
        "/ai_intake.py",
        "/db_compat.py",
        "/seed_data.json",
        "/requirements.txt",
        "/.secret_key",
        "/dateknight.db",
        "/tests/conftest.py",
    ):
        res = client.get(path)
        assert res.status_code == 404, path


def test_public_assets_still_load(client):
    assert client.get("/").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/admin").status_code == 200
    assert client.get("/admin/admin.js").status_code == 200
    assert client.get("/admin/ai-intake.js").status_code == 200


def test_photo_fetch_rejects_local_website(staff_client):
    res = staff_client.post("/api/ai/photos", json={
        "name": "Local",
        "website": "http://127.0.0.1:5175/admin",
    })
    assert res.status_code == 200
    assert res.get_json()["photos"] == []
