"""Crawlable public pages, sitemap, robots, and llms.txt for Date Knight."""
from __future__ import annotations

import html
import json
import re

from flask import Response, abort, request

CATEGORIES = {
    "romantic": "Romantic",
    "fancy": "Fancy",
    "adventure": "Adventure",
    "day-trip": "Day Trip",
    "kid-friendly": "Kid Friendly",
    "free": "Free",
}

_CTX = {}


def _esc(value):
    return html.escape(str(value or ""), quote=True)


def _origin():
    return request.url_root.rstrip("/")


def _slug(title):
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    return slug or "date"


def package_path(pkg):
    return f"/date/{pkg['id']}-{_slug(pkg.get('title'))}"


def _published_packages(conn):
    rows = conn.execute(
        "SELECT * FROM packages WHERE published=1 ORDER BY created_at DESC"
    ).fetchall()
    return [_CTX["enrich"](_CTX["pkg_to_dict"](r), conn) for r in rows]


def _summary(pkg):
    stops = pkg.get("timeline") or []
    where = []
    for step in stops:
        loc = step.get("location") or {}
        if loc.get("name"):
            where.append(loc["name"])
    seasons = ", ".join(pkg.get("seasons") or []) or "year-round"
    setting = pkg.get("setting") or "mixed"
    return (
        f"{pkg.get('title')} is a {pkg.get('duration') or 'planned'} date in "
        f"{pkg.get('region') or 'Denver, Castle Rock, and the Colorado Front Range'}. "
        f"Cost {pkg.get('cost_estimate') or 'varies'}, {setting} setting, best in {seasons}. "
        f"Stops: {', '.join(where) or 'see the plan'}."
    )


def _page(title, description, canonical, body, image="", jsonld=None):
    image = image or f"{_origin()}/og-default.jpg"
    ld = ""
    if jsonld:
        ld = '<script type="application/ld+json">' + json.dumps(jsonld) + "</script>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
  <link rel="canonical" href="{_esc(canonical)}" />
  <meta property="og:title" content="{_esc(title)}" />
  <meta property="og:description" content="{_esc(description)}" />
  <meta property="og:url" content="{_esc(canonical)}" />
  <meta property="og:type" content="website" />
  <meta property="og:image" content="{_esc(image)}" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="{_esc(title)}" />
  <meta name="twitter:description" content="{_esc(description)}" />
  <meta name="twitter:image" content="{_esc(image)}" />
  <link rel="stylesheet" href="/styles.css" />
  <style>.nav-logo{{text-decoration:none}}.nav-btn{{text-decoration:none}}</style>
  {ld}
</head>
<body>
  <header class="nav">
    <a class="nav-logo" href="/"><span>Date Knight</span></a>
    <nav class="nav-links">
      <a class="nav-btn" href="/">Browse Dates</a>
      <a class="nav-btn" href="/about">How It Works</a>
    </nav>
  </header>
  <main class="container seo-page">{body}</main>
  <footer class="footer"><div class="container"><span class="footer-logo">Date Knight</span><span class="footer-tagline">Denver, Castle Rock, and the Colorado Front Range</span></div></footer>
</body>
</html>"""


def render_package(pkg):
    origin = _origin()
    path = package_path(pkg)
    canonical = origin + path
    description = (pkg.get("tagline") or pkg.get("description") or _summary(pkg))[:300]
    image = pkg.get("image_url") or ""
    stops = []
    items = []
    points = []
    for i, step in enumerate(pkg.get("timeline") or [], start=1):
        loc = step.get("location") or {}
        place = {
            "@type": "Place",
            "name": loc.get("name") or f"Stop {i}",
            "address": loc.get("address") or "",
        }
        if loc.get("lat") and loc.get("lng"):
            place["geo"] = {"@type": "GeoCoordinates", "latitude": loc["lat"], "longitude": loc["lng"]}
            points.append({"lat": loc["lat"], "lng": loc["lng"], "name": loc.get("name") or f"Stop {i}"})
        items.append({"@type": "ListItem", "position": i, "item": place})
        dest = f"{loc['lat']},{loc['lng']}" if loc.get("lat") and loc.get("lng") else _esc(loc.get("address") or loc.get("name") or "")
        nav = ""
        if dest:
            nav = (
                f'<p class="seo-nav"><a href="https://www.google.com/maps/dir/?api=1&destination={dest}">Google Maps</a> · '
                f'<a href="https://maps.apple.com/?daddr={dest}">Apple Maps</a> · '
                f'<a href="https://waze.com/ul?q={dest}&navigate=yes">Waze</a></p>'
            )
        stops.append(
            f"<li><h3>{_esc(step.get('time'))} · {_esc(loc.get('name') or 'Stop')}</h3>"
            f"<p>{_esc(loc.get('address'))}</p>{nav}<p>{_esc(step.get('notes'))}</p></li>"
        )
    jsonld = {
        "@context": "https://schema.org",
        "@type": "TouristTrip",
        "name": pkg.get("title"),
        "description": description,
        "touristType": "Couples",
        "itinerary": {"@type": "ItemList", "itemListElement": items},
    }
    body = f"""
      <p class="section-sub"><a href="/">← All dates</a> · <a href="/dates/{_esc(pkg.get('category'))}">{_esc(CATEGORIES.get(pkg.get('category'), 'Dates'))}</a></p>
      <h1>{_esc(pkg.get('title'))}</h1>
      <p>{_esc(pkg.get('tagline'))}</p>
      <p>{_esc(_summary(pkg))}</p>
      <ul class="seo-facts">
        <li><strong>Where:</strong> {_esc(pkg.get('region') or 'Denver / Castle Rock, CO')}</li>
        <li><strong>Cost:</strong> {_esc(pkg.get('cost_estimate') or 'Varies')}</li>
        <li><strong>Length:</strong> {_esc(pkg.get('duration') or 'See timeline')}</li>
        <li><strong>Best season:</strong> {_esc(', '.join(pkg.get('seasons') or []) or 'Year-round')}</li>
        <li><strong>Setting:</strong> {_esc(pkg.get('setting') or 'mixed')}</li>
      </ul>
      <h2>The plan</h2>
      <p>{_esc(pkg.get('description'))}</p>
      <h2>Route map</h2>
      <div id="seo-map" class="seo-map" data-points="{_esc(json.dumps(points))}"></div>
      <ol class="seo-stops">{''.join(stops)}</ol>
      <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
      <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
      <script>
        const mapEl = document.getElementById("seo-map");
        const points = JSON.parse(mapEl.dataset.points || "[]");
        if (points.length && window.L) {{
          const map = L.map(mapEl);
          L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{ attribution: "© OpenStreetMap" }}).addTo(map);
          const latlngs = points.map(p => [p.lat, p.lng]);
          latlngs.forEach((ll, i) => L.marker(ll).addTo(map).bindPopup(points[i].name));
          if (latlngs.length > 1) map.fitBounds(latlngs, {{ padding: [24, 24] }});
          else map.setView(latlngs[0], 13);
        }} else {{
          mapEl.textContent = "Map pins appear when stop coordinates are available.";
        }}
      </script>
    """
    return _page(f"{pkg.get('title')} — Date Knight", description, canonical, body, image, jsonld)


def render_category(category, packages):
    label = CATEGORIES[category]
    origin = _origin()
    canonical = f"{origin}/dates/{category}"
    cards = []
    for pkg in packages:
        cards.append(
            f'<article class="seo-card"><h2><a href="{_esc(package_path(pkg))}">{_esc(pkg.get("title"))}</a></h2>'
            f'<p>{_esc(pkg.get("tagline") or _summary(pkg))}</p>'
            f'<p>{_esc(pkg.get("duration") or "")} · {_esc(pkg.get("cost_estimate") or "")} · {_esc(pkg.get("region") or "")}</p></article>'
        )
    body = f"<h1>{_esc(label)} dates</h1><p>Published {label.lower()} date packages around Denver, Castle Rock, and the Front Range.</p>" + "".join(cards)
    jsonld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"{label} date packages",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "url": origin + package_path(pkg), "name": pkg.get("title")}
            for i, pkg in enumerate(packages, start=1)
        ],
    }
    return _page(f"{label} dates — Date Knight", f"{label} date packages in Denver and the Colorado Front Range.", canonical, body, "", jsonld)


def render_about():
    origin = _origin()
    faq = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": "What is Date Knight?",
             "acceptedAnswer": {"@type": "Answer", "text": "Date Knight publishes curated date packages for couples around Denver, Castle Rock, and the Colorado Front Range."}},
            {"@type": "Question", "name": "What does a date package include?",
             "acceptedAnswer": {"@type": "Answer", "text": "Each published package includes a timeline, stops, estimated cost, duration, season, and whether the plan is indoor, outdoor, or mixed."}},
            {"@type": "Question", "name": "Where do the dates take place?",
             "acceptedAnswer": {"@type": "Answer", "text": "Packages are planned for Denver, Castle Rock, and nearby Front Range towns."}},
        ],
    }
    body = """
      <h1>How Date Knight works</h1>
      <h2>What is Date Knight?</h2>
      <p>Date Knight publishes curated date packages for couples around Denver, Castle Rock, and the Colorado Front Range.</p>
      <h2>What does a date package include?</h2>
      <p>Each published package includes a timeline, stops, estimated cost, duration, season, and whether the plan is indoor, outdoor, or mixed.</p>
      <h2>Where do the dates take place?</h2>
      <p>Packages are planned for Denver, Castle Rock, and nearby Front Range towns.</p>
    """
    return _page("How Date Knight works", "How Date Knight date packages work in Denver and the Front Range.", origin + "/about", body, "", faq)


def register_seo(app, ctx):
    _CTX.clear()
    _CTX.update(ctx)

    @app.route("/date/<int:pkg_id>")
    @app.route("/date/<int:pkg_id>-<slug>")
    def seo_package(pkg_id, slug=None):
        with ctx["db"]() as conn:
            row = conn.execute("SELECT * FROM packages WHERE id=? AND published=1", (pkg_id,)).fetchone()
            if not row:
                abort(404)
            pkg = ctx["enrich"](ctx["pkg_to_dict"](row), conn)
        return render_package(pkg)

    @app.route("/dates/<category>")
    def seo_category(category):
        if category not in CATEGORIES:
            abort(404)
        with ctx["db"]() as conn:
            packages = [p for p in _published_packages(conn) if p.get("category") == category]
        return render_category(category, packages)

    @app.route("/about")
    def seo_about():
        return render_about()

    @app.route("/sitemap.xml")
    def sitemap():
        origin = _origin()
        urls = [origin + "/", origin + "/about"]
        urls += [f"{origin}/dates/{c}" for c in CATEGORIES]
        with ctx["db"]() as conn:
            for pkg in _published_packages(conn):
                urls.append(origin + package_path(pkg))
        body = ['<?xml version="1.0" encoding="UTF-8"?>',
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for url in urls:
            body.append(f"<url><loc>{_esc(url)}</loc></url>")
        body.append("</urlset>")
        return Response("\n".join(body), mimetype="application/xml")

    @app.route("/robots.txt")
    def robots():
        origin = _origin()
        text = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /admin\n"
            "Disallow: /api/\n"
            f"Sitemap: {origin}/sitemap.xml\n"
        )
        return Response(text, mimetype="text/plain")

    @app.route("/llms.txt")
    def llms():
        origin = _origin()
        lines = [
            "# Date Knight",
            "",
            "Date Knight publishes curated date packages for couples in Denver, Castle Rock, and the Colorado Front Range.",
            "Only published packages are listed. Drafts are private.",
            "",
            f"- Homepage: {origin}/",
            f"- How it works: {origin}/about",
            f"- Sitemap: {origin}/sitemap.xml",
            "",
            "## Categories",
        ]
        for key, label in CATEGORIES.items():
            lines.append(f"- {label}: {origin}/dates/{key}")
        lines += ["", "## Published dates"]
        with ctx["db"]() as conn:
            for pkg in _published_packages(conn):
                lines.append(f"- {pkg.get('title')}: {origin + package_path(pkg)}")
                lines.append(f"  {_summary(pkg)}")
        return Response("\n".join(lines) + "\n", mimetype="text/plain")
