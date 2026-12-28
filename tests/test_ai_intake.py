import base64
import io
import json

import pytest

from ai_intake import (
    IntakeError,
    attach_venue_matches,
    extract_page_metadata,
    match_venue,
    normalize_extraction,
    parse_extract_payload,
    validate_public_http_url,
    venue_similarity,
)

# 1x1 PNG
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class DummyRequest:
    def __init__(self, json_data=None, content_type="application/json"):
        self.content_type = content_type
        self._json = json_data or {}
        self.form = {}
        self.files = DummyFiles()

    def get_json(self, silent=True):
        return self._json


class DummyFiles(dict):
    def getlist(self, key):
        value = self.get(key)
        if not value:
            return []
        return value if isinstance(value, list) else [value]


EXISTING = [
    {"id": 11, "name": "Glenwood Hot Springs Resort", "address": "401 N River St", "type": "activity"},
    {"id": 12, "name": "Elway's Downtown", "address": "1881 Curtis St", "type": "restaurant"},
    {"id": 13, "name": "Glenwood Caverns Adventure Park", "address": "51000 Two Rivers Plaza", "type": "activity"},
]


def test_exact_and_fuzzy_venue_matching():
    exact = match_venue("glenwood hot springs resort", EXISTING)
    assert exact["status"] == "existing"
    assert exact["location_id"] == 11

    fuzzy = match_venue("Glenwood Hot Springs", EXISTING)
    assert fuzzy["status"] == "existing"
    assert fuzzy["location_id"] == 11
    assert fuzzy["score"] >= 0.78

    fresh = match_venue("Glenwood Springs Community Center", EXISTING)
    assert fresh["status"] == "new"
    assert fresh["location_id"] is None

    annotated = attach_venue_matches(
        [{"name": "Elway's Downtown"}, {"name": "Vaudeville Revue"}],
        EXISTING,
    )
    assert annotated[0]["action"] == "link"
    assert annotated[0]["location_id"] == 12
    assert annotated[1]["action"] == "create"
    assert annotated[1]["match"]["status"] == "new"


def test_venue_similarity_is_case_insensitive():
    assert venue_similarity("ELWAY'S DOWNTOWN", "Elway's Downtown") == 1.0


def test_extract_payload_requires_image_or_text():
    with pytest.raises(IntakeError, match="screenshot"):
        parse_extract_payload(DummyRequest({}))


def test_extract_payload_accepts_event_link_alone(monkeypatch):
    monkeypatch.setattr(
        "ai_intake.socket.getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))],
    )
    payload = parse_extract_payload(DummyRequest({
        "url": "https://example.com/glenwood-nye",
    }))
    assert payload["url"] == "https://example.com/glenwood-nye"
    assert payload["images"] == []
    assert payload["notes"] == ""


def test_extract_payload_accepts_pasted_text():
    payload = parse_extract_payload(DummyRequest({
        "notes": "Noon Year's Eve at the community center, noon to 3.",
        "region": "Glenwood Springs, CO",
    }))
    assert payload["images"] == []
    assert "Noon Year" in payload["notes"]
    assert payload["region"] == "Glenwood Springs, CO"


def test_extract_payload_accepts_png_and_rejects_gif():
    ok = parse_extract_payload(DummyRequest({
        "images": [{
            "filename": "flyer.png",
            "media_type": "image/png",
            "data": base64.b64encode(PNG_BYTES).decode("ascii"),
        }]
    }))
    assert len(ok["images"]) == 1
    assert ok["images"][0]["media_type"] == "image/png"

    with pytest.raises(IntakeError, match="PNG, JPG, or WebP"):
        parse_extract_payload(DummyRequest({
            "images": [{
                "filename": "flyer.gif",
                "media_type": "image/gif",
                "data": base64.b64encode(b"GIF89a").decode("ascii"),
            }]
        }))


def test_normalize_extraction_maps_timeline_to_venues():
    extracted = normalize_extraction({
        "package": {
            "title": "Glenwood NYE",
            "category": "kid-friendly",
            "timeline": [
                {"venue_name": "Glenwood Caverns Adventure Park", "time": "5:00 PM",
                 "duration": "3 hrs", "description": "Winter on the Mountain"},
            ],
        },
        "venues": [
            {"name": "Glenwood Caverns Adventure Park", "type": "activity",
             "address": "Glenwood Springs, CO"},
        ],
    }, fallback_region="Glenwood Springs, CO")
    assert extracted["package"]["region"] == "Glenwood Springs, CO"
    assert extracted["package"]["timeline"][0]["venue_index"] == 0
    assert "3 hrs" in extracted["package"]["timeline"][0]["notes"]


def test_extract_route_requires_staff(client):
    res = client.post("/api/ai/intake/extract", json={"notes": "hello"})
    assert res.status_code == 401


def test_extract_route_validates_payload(staff_client):
    res = staff_client.post("/api/ai/intake/extract", json={})
    assert res.status_code == 400
    assert "screenshot" in res.get_json()["error"].lower() or "text" in res.get_json()["error"].lower()


def test_extract_route_missing_api_key(staff_client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import server
    monkeypatch.setattr(server, "_ai_client", lambda: None)
    import ai_intake
    ai_intake._CTX["ai_client"] = lambda: None

    res = staff_client.post("/api/ai/intake/extract", json={
        "notes": "Glenwood Springs Community Center Noon Year's Eve, 12-3 p.m."
    })
    assert res.status_code == 503
    err = res.get_json()["error"]
    assert "ANTHROPIC_API_KEY" in err
    assert "unavailable" in err.lower()


def test_extract_route_matches_existing_venues(staff_client, monkeypatch):
    import server
    import ai_intake

    with server.db() as conn:
        conn.execute(
            """INSERT INTO locations (name,type,address,region,setting,created_at)
               VALUES (?,?,?,?,?,?)""",
            ("Glenwood Hot Springs Resort", "activity", "401 N River St, Glenwood Springs, CO",
             "Glenwood Springs, CO", "mixed", "2026-12-28T00:00:00"),
        )

    def fake_extract(client, model, payload):
        return {
            "package": {
                "title": "Glenwood New Year's Eve",
                "category": "kid-friendly",
                "tagline": "Noon balloons to a midnight pool drop",
                "description": "A festive day around Glenwood Springs.",
                "cost_estimate": "$40-$90",
                "duration": "8 hrs",
                "duration_hours": 8,
                "region": "Glenwood Springs, CO",
                "setting": "mixed",
                "seasons": ["winter"],
                "prep": ["Arrive early for parking"],
                "timeline": [
                    {"venue_index": 0, "venue_name": "Glenwood Hot Springs Resort",
                     "time": "7:00 PM", "duration": "4 hrs",
                     "description": "Pool party and midnight ball drop"},
                ],
            },
            "venues": [
                {"name": "Glenwood Hot Springs", "type": "activity",
                 "address": "401 N River St, Glenwood Springs, CO",
                 "description": "Historic hot springs pool", "price_range": "$$",
                 "hours": "", "website": "", "tags": ["nye"],
                 "region": "Glenwood Springs, CO", "setting": "mixed"},
                {"name": "Glenwood Springs Community Center", "type": "venue",
                 "address": "Glenwood Springs, CO", "description": "Noon Year's Eve",
                 "price_range": "Free", "hours": "12-3 p.m.", "website": "",
                 "tags": ["family"], "region": "Glenwood Springs, CO", "setting": "indoor"},
            ],
        }

    monkeypatch.setattr(ai_intake, "extract_with_claude", fake_extract)
    ai_intake._CTX["ai_client"] = lambda: object()

    res = staff_client.post("/api/ai/intake/extract", json={
        "notes": "Highlights for Glenwood Springs NYE",
        "region": "Glenwood Springs, CO",
    })
    assert res.status_code == 200, res.get_json()
    data = res.get_json()
    assert data["package"]["title"] == "Glenwood New Year's Eve"
    names = {v["name"]: v for v in data["venues"]}
    assert names["Glenwood Hot Springs"]["match"]["status"] == "existing"
    assert names["Glenwood Hot Springs"]["action"] == "link"
    assert names["Glenwood Springs Community Center"]["match"]["status"] == "new"
    assert names["Glenwood Springs Community Center"]["action"] == "create"


def test_save_draft_creates_unpublished_package(staff_client, monkeypatch):
    import ai_intake
    import server

    monkeypatch.setattr(ai_intake, "_geocode_address", lambda q: (39.5505, -107.3248))

    with server.db() as conn:
        existing = conn.execute(
            "SELECT id FROM locations WHERE name=?",
            ("Glenwood Hot Springs Resort",),
        ).fetchone()
        if not existing:
            cur = conn.execute(
                """INSERT INTO locations (name,type,address,region,setting,created_at)
                   VALUES (?,?,?,?,?,?)""",
                ("Glenwood Hot Springs Resort", "activity",
                 "401 N River St, Glenwood Springs, CO",
                 "Glenwood Springs, CO", "mixed", "2026-12-28T00:00:00"),
            )
            existing_id = cur.lastrowid
        else:
            existing_id = existing["id"]

    payload = {
        "package": {
            "title": "Glenwood NYE Draft",
            "category": "kid-friendly",
            "tagline": "Festive Front Range side trip",
            "description": "Community noon party, caverns, then the hot springs.",
            "cost_estimate": "$50-$120",
            "duration": "10 hrs",
            "duration_hours": 10,
            "region": "Glenwood Springs, CO",
            "setting": "mixed",
            "seasons": ["winter"],
            "prep": ["Buy caverns tickets ahead"],
            "timeline": [
                {"venue_index": 0, "time": "12:00 PM", "duration": "3 hrs",
                 "notes": "Noon Year's Eve"},
                {"venue_index": 1, "time": "7:00 PM", "duration": "4 hrs",
                 "notes": "Pool party"},
                {"venue_index": 2, "time": "4:30 PM", "notes": "Skip the dinner show"},
            ],
        },
        "venues": [
            {
                "action": "create",
                "venue": {
                    "name": "Glenwood Springs Community Center",
                    "type": "venue",
                    "address": "100 Wulfsohn Rd, Glenwood Springs, CO",
                    "description": "Family celebration",
                    "price_range": "Free",
                    "hours": "12-3 p.m.",
                    "website": "https://www.cogs.us",
                    "tags": ["family", "nye"],
                    "region": "Glenwood Springs, CO",
                    "setting": "indoor",
                },
            },
            {
                "action": "link",
                "location_id": existing_id,
                "venue": {"name": "Glenwood Hot Springs Resort"},
            },
            {
                "action": "skip",
                "venue": {"name": "Glenwood Vaudeville Revue"},
            },
        ],
    }
    res = staff_client.post("/api/ai/intake/save-draft", json=payload)
    assert res.status_code == 201, res.get_json()
    data = res.get_json()
    pkg = data["package"]
    assert pkg["published"] == 0
    assert pkg["title"] == "Glenwood NYE Draft"
    assert len(pkg["timeline"]) == 2
    assert data["created_location_ids"]
    assert existing_id in data["linked_location_ids"]
    assert "Glenwood Vaudeville Revue" in data["skipped"]

    with server.db() as conn:
        row = conn.execute("SELECT published, title FROM packages WHERE id=?",
                           (pkg["id"],)).fetchone()
        assert row["published"] == 0
        created = conn.execute("SELECT lat, lng, name FROM locations WHERE id=?",
                               (data["created_location_ids"][0],)).fetchone()
        assert created["name"] == "Glenwood Springs Community Center"
        assert created["lat"] == 39.5505

    listed = staff_client.get("/api/packages").get_json()
    saved = next(p for p in listed if p["id"] == pkg["id"])
    assert saved["published"] == 0

    public = staff_client.get("/api/packages?published=1").get_json()
    assert all(p["id"] != pkg["id"] for p in public)


def test_save_draft_requires_title_and_stops(staff_client):
    res = staff_client.post("/api/ai/intake/save-draft", json={"package": {}, "venues": []})
    assert res.status_code == 400


def test_existing_admin_and_customer_routes_still_work(client, staff_client):
    home = client.get("/")
    assert home.status_code == 200
    assert b"Date Knight" in home.data

    admin = client.get("/admin")
    assert admin.status_code == 200
    assert b"Package Designer" in admin.data
    assert b"AI Intake" in admin.data
    assert b"Event Link / URL" in admin.data
    assert b"Save locations only" in admin.data
    assert b"Save draft package only" in admin.data
    assert b"staged review" in admin.data.lower() or b"Staged Intake review" in admin.data

    locs = staff_client.get("/api/locations")
    assert locs.status_code == 200
    pkgs = staff_client.get("/api/packages")
    assert pkgs.status_code == 200


SAMPLE_EVENT_HTML = """
<!DOCTYPE html>
<html>
<head>
  <title>Glenwood New Year's Eve</title>
  <meta name="description" content="Family celebration and pool party" />
  <meta property="og:title" content="Glenwood Springs NYE" />
  <meta property="og:description" content="Noon Year's Eve through midnight" />
  <meta property="og:url" content="https://example.com/nye" />
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Event",
        "name": "Noon Year's Eve",
        "startDate": "2026-12-31T12:00:00",
        "description": "Free family celebration",
        "location": {
          "@type": "Place",
          "name": "Glenwood Springs Community Center",
          "address": {
            "@type": "PostalAddress",
            "streetAddress": "100 Wulfsohn Rd",
            "addressLocality": "Glenwood Springs",
            "addressRegion": "CO"
          }
        }
      },
      {
        "@type": "LocalBusiness",
        "name": "Glenwood Hot Springs Resort",
        "address": "401 N River St, Glenwood Springs, CO",
        "url": "https://hotspringspool.com"
      }
    ]
  }
  </script>
</head>
<body>
  <h1>Highlights and Schedule</h1>
  <p>Community Center Noon Year's Eve from 12 to 3 p.m.</p>
</body>
</html>
"""


def test_url_validation_blocks_ssrf_targets():
    blocked = [
        "ftp://example.com/event",
        "file:///etc/passwd",
        "http://localhost/admin",
        "http://127.0.0.1/",
        "http://127.0.0.1:5175/admin",
        "http://10.0.0.8/secret",
        "http://192.168.1.20/event",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "https://user:pass@example.com/event",
    ]
    for url in blocked:
        with pytest.raises(IntakeError):
            validate_public_http_url(url)


def test_url_validation_allows_public_https(monkeypatch):
    monkeypatch.setattr(
        "ai_intake.socket.getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))],
    )
    parsed = validate_public_http_url("https://example.com/events/nye")
    assert parsed.hostname == "example.com"


def test_url_validation_blocks_hostname_that_resolves_privately(monkeypatch):
    monkeypatch.setattr(
        "ai_intake.socket.getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", ("10.1.2.3", 443))],
    )
    with pytest.raises(IntakeError, match="private or local"):
        validate_public_http_url("https://internal.example/event")


def test_html_and_jsonld_extraction():
    meta = extract_page_metadata(SAMPLE_EVENT_HTML, source_url="https://example.com/nye")
    assert meta["title"] == "Glenwood Springs NYE"
    assert meta["description"] == "Family celebration and pool party"
    assert meta["opengraph"]["description"] == "Noon Year's Eve through midnight"
    assert meta["opengraph"]["title"] == "Glenwood Springs NYE"
    assert any(e["name"] == "Noon Year's Eve" for e in meta["events"])
    assert any(p["name"] == "Glenwood Hot Springs Resort" for p in meta["places"])
    assert "Community Center" in meta["text"]
    event = next(e for e in meta["events"] if e["name"] == "Noon Year's Eve")
    assert "Wulfsohn" in event["address"]


def test_extract_with_event_link_uses_fetched_page(staff_client, monkeypatch):
    import ai_intake

    monkeypatch.setattr(
        "ai_intake.socket.getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(
        ai_intake,
        "fetch_event_url",
        lambda url: extract_page_metadata(SAMPLE_EVENT_HTML, source_url=url),
    )

    captured = {}

    def fake_extract(client, model, payload):
        captured["page"] = payload.get("page")
        captured["url"] = payload.get("url")
        return {
            "package": {
                "title": "Glenwood NYE from link",
                "category": "kid-friendly",
                "timeline": [{"venue_index": 0, "venue_name": "Glenwood Springs Community Center",
                              "time": "12:00 PM", "description": "Noon Year's Eve"}],
            },
            "venues": [{"name": "Glenwood Springs Community Center", "type": "venue"}],
        }

    monkeypatch.setattr(ai_intake, "extract_with_claude", fake_extract)
    ai_intake._CTX["ai_client"] = lambda: object()

    import server
    with server.db() as conn:
        before_locs = conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
        before_pkgs = conn.execute("SELECT COUNT(*) FROM packages").fetchone()[0]

    res = staff_client.post("/api/ai/intake/extract", json={
        "url": "https://example.com/nye",
    })
    assert res.status_code == 200, res.get_json()
    data = res.get_json()
    assert data["staged"] is True
    assert data["package"]["title"] == "Glenwood NYE from link"
    assert captured["url"] == "https://example.com/nye"
    assert captured["page"]["events"]

    with server.db() as conn:
        after_locs = conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
        after_pkgs = conn.execute("SELECT COUNT(*) FROM packages").fetchone()[0]
    assert after_locs == before_locs
    assert after_pkgs == before_pkgs


def test_extract_url_fetch_error_is_graceful(staff_client, monkeypatch):
    import ai_intake

    monkeypatch.setattr(
        "ai_intake.socket.getaddrinfo",
        lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))],
    )

    def boom(url):
        raise IntakeError(ai_intake.URL_FETCH_FALLBACK)

    monkeypatch.setattr(ai_intake, "fetch_event_url", boom)
    ai_intake._CTX["ai_client"] = lambda: object()
    res = staff_client.post("/api/ai/intake/extract", json={"url": "https://example.com/blocked"})
    assert res.status_code == 400
    err = res.get_json()["error"]
    assert "screenshot" in err.lower()
    assert "paste" in err.lower()


def _ensure_hot_springs(server):
    with server.db() as conn:
        row = conn.execute(
            "SELECT id FROM locations WHERE name=?",
            ("Glenwood Hot Springs Resort",),
        ).fetchone()
        if row:
            return row["id"]
        cur = conn.execute(
            """INSERT INTO locations (name,type,address,region,setting,created_at)
               VALUES (?,?,?,?,?,?)""",
            ("Glenwood Hot Springs Resort", "activity",
             "401 N River St, Glenwood Springs, CO",
             "Glenwood Springs, CO", "mixed", "2026-12-28T00:00:00"),
        )
        return cur.lastrowid


def test_commit_locations_only(staff_client, monkeypatch):
    import ai_intake
    import server

    monkeypatch.setattr(ai_intake, "_geocode_address", lambda q: (39.55, -107.32))
    with server.db() as conn:
        before_pkgs = conn.execute("SELECT COUNT(*) FROM packages").fetchone()[0]

    res = staff_client.post("/api/ai/intake/save-draft", json={
        "commit_mode": "locations_only",
        "venues": [{
            "action": "create",
            "venue": {
                "name": "Intake Only Community Center",
                "type": "venue",
                "address": "Glenwood Springs, CO",
                "region": "Glenwood Springs, CO",
            },
        }],
    })
    assert res.status_code == 201, res.get_json()
    data = res.get_json()
    assert data["commit_mode"] == "locations_only"
    assert data["package"] is None
    assert data["created_location_ids"]
    with server.db() as conn:
        after_pkgs = conn.execute("SELECT COUNT(*) FROM packages").fetchone()[0]
        row = conn.execute("SELECT name FROM locations WHERE id=?",
                           (data["created_location_ids"][0],)).fetchone()
    assert after_pkgs == before_pkgs
    assert row["name"] == "Intake Only Community Center"


def test_commit_package_only_uses_linked_venues(staff_client):
    import server

    existing_id = _ensure_hot_springs(server)
    with server.db() as conn:
        before_locs = conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0]

    res = staff_client.post("/api/ai/intake/save-draft", json={
        "commit_mode": "package_only",
        "package": {
            "title": "Linked Venues NYE Draft",
            "category": "kid-friendly",
            "timeline": [{"venue_index": 0, "time": "7:00 PM", "notes": "Pool party"}],
        },
        "venues": [{
            "action": "link",
            "location_id": existing_id,
            "venue": {"name": "Glenwood Hot Springs Resort"},
        }],
    })
    assert res.status_code == 201, res.get_json()
    data = res.get_json()
    assert data["package"]["published"] == 0
    assert data["created_location_ids"] == []
    assert existing_id in data["linked_location_ids"]
    with server.db() as conn:
        after_locs = conn.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
        row = conn.execute("SELECT published FROM packages WHERE id=?",
                           (data["package"]["id"],)).fetchone()
    assert after_locs == before_locs
    assert row["published"] == 0


def test_commit_package_only_rejects_new_venues(staff_client):
    res = staff_client.post("/api/ai/intake/save-draft", json={
        "commit_mode": "package_only",
        "package": {
            "title": "Should not create venues",
            "timeline": [{"venue_index": 0, "time": "7:00 PM", "notes": "Nope"}],
        },
        "venues": [{
            "action": "create",
            "venue": {"name": "Brand New Intake Venue", "type": "venue"},
        }],
    })
    assert res.status_code == 400
    assert "linked" in res.get_json()["error"].lower()


def test_commit_both_creates_locations_and_unpublished_package(staff_client, monkeypatch):
    import ai_intake
    import server

    monkeypatch.setattr(ai_intake, "_geocode_address", lambda q: (39.55, -107.32))
    existing_id = _ensure_hot_springs(server)
    res = staff_client.post("/api/ai/intake/save-draft", json={
        "commit_mode": "both",
        "package": {
            "title": "Both Mode NYE Draft",
            "category": "kid-friendly",
            "timeline": [
                {"venue_index": 0, "time": "12:00 PM", "notes": "Noon party"},
                {"venue_index": 1, "time": "7:00 PM", "notes": "Pool party"},
            ],
        },
        "venues": [
            {"action": "create", "venue": {
                "name": "Both Mode Community Center",
                "type": "venue",
                "address": "Glenwood Springs, CO",
            }},
            {"action": "link", "location_id": existing_id,
             "venue": {"name": "Glenwood Hot Springs Resort"}},
        ],
    })
    assert res.status_code == 201, res.get_json()
    data = res.get_json()
    assert data["commit_mode"] == "both"
    assert data["package"]["published"] == 0
    assert data["created_location_ids"]
    assert existing_id in data["linked_location_ids"]
    assert len(data["package"]["timeline"]) == 2

