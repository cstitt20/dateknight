def test_published_package_has_crawlable_page(client):
    packages = client.get("/api/packages?published=1").get_json()
    assert packages
    pkg = packages[0]
    res = client.get(f"/date/{pkg['id']}")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert pkg["title"] in html
    assert 'rel="canonical"' in html
    assert "TouristTrip" in html
    assert "application/ld+json" in html


def test_draft_package_is_not_public(client, staff_client):
    import server
    with server.db() as conn:
        row = conn.execute("SELECT id, title FROM packages WHERE published=0 LIMIT 1").fetchone()
        if not row:
            conn.execute(
                """INSERT INTO packages (title,category,published,timeline,prep,seasons,created_at,updated_at)
                   VALUES (?,?,0,'[]','[]','[]',?,?)""",
                ("Hidden Draft Date", "romantic", "2026-12-30T00:00:00", "2026-12-30T00:00:00"),
            )
            row = conn.execute("SELECT id, title FROM packages WHERE title=?", ("Hidden Draft Date",)).fetchone()
    res = client.get(f"/date/{row['id']}")
    assert res.status_code == 404
    sitemap = client.get("/sitemap.xml").get_data(as_text=True)
    assert row["title"] not in sitemap
    assert f"/date/{row['id']}" not in sitemap


def test_sitemap_robots_and_llms(client):
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert b"/dates/romantic" in sitemap.data
    robots = client.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /admin" in robots
    assert "Disallow: /api/" in robots
    assert "Sitemap:" in robots
    llms = client.get("/llms.txt").get_data(as_text=True)
    assert "Date Knight" in llms
    assert "Denver" in llms
    about = client.get("/about")
    assert about.status_code == 200
    assert b"FAQPage" in about.data
    category = client.get("/dates/romantic")
    assert category.status_code == 200
    home = client.get("/")
    assert b'name="description"' in home.data
    assert b"Organization" in home.data
    assert b"Front Range" not in home.data
    denver = client.get("/denver-date-night")
    castle = client.get("/castle-rock-date-night")
    assert denver.status_code == 200
    assert castle.status_code == 200
    assert b"Denver date night" in denver.data
    assert b"Castle Rock date night" in castle.data
    assert b"/denver-date-night" in sitemap.data
    assert b"/castle-rock-date-night" in sitemap.data
    assert "Front Range" not in llms
    assert "denver-date-night" in llms
