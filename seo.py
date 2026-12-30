"""Crawlable public pages, sitemap, robots, and llms.txt for Date Knight."""
from __future__ import annotations

import html
import json
import os
import re
from urllib.parse import urlparse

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


DEFAULT_PUBLIC_BASE_URL = "https://date-knight.apps.grok.bot"


def public_base_url():
    """Absolute public origin. Never use the internal host the platform forwards."""
    configured = (os.environ.get("PUBLIC_BASE_URL") or DEFAULT_PUBLIC_BASE_URL).strip().rstrip("/")
    if configured and "://" not in configured:
        configured = "https://" + configured
    public_host = (urlparse(configured).hostname or "").lower()
    forwarded = (request.headers.get("X-Forwarded-Host") or "").split(",")[0].strip().lower()
    forwarded = forwarded.split(":")[0]
    if forwarded and forwarded != public_host:
        return configured
    return configured


def _origin():
    return public_base_url()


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


AREAS = {
    "denver": {
        "slug": "denver-date-night",
        "name": "Denver",
        "phrase": "Denver date night",
    },
    "castle-rock": {
        "slug": "castle-rock-date-night",
        "name": "Castle Rock",
        "phrase": "Castle Rock date night",
    },
}


def _package_text(pkg):
    parts = [
        pkg.get("title") or "",
        pkg.get("tagline") or "",
        pkg.get("description") or "",
    ]
    region = (pkg.get("region") or "").lower()
    # The shared default names both cities, so it does not place a date in one market.
    if not ("denver" in region and "castle rock" in region):
        parts.append(pkg.get("region") or "")
    for step in pkg.get("timeline") or []:
        loc = step.get("location") or {}
        parts.extend([
            loc.get("name") or "",
            loc.get("address") or "",
            loc.get("description") or "",
            step.get("notes") or "",
        ])
    return " ".join(parts).lower()


def package_areas(pkg):
    text = _package_text(pkg)
    found = []
    if "denver" in text:
        found.append("denver")
    if "castle rock" in text:
        found.append("castle-rock")
    return found


def _area_label(pkg):
    areas = package_areas(pkg)
    if areas == ["denver"]:
        return "Denver, CO"
    if areas == ["castle-rock"]:
        return "Castle Rock, CO"
    if areas:
        return "Denver and Castle Rock, CO"
    return pkg.get("region") or "Denver and Castle Rock, CO"


def _summary(pkg):
    stops = pkg.get("timeline") or []
    where = []
    for step in stops:
        loc = step.get("location") or {}
        if loc.get("name"):
            where.append(loc["name"])
    seasons = ", ".join(pkg.get("seasons") or []) or "not listed"
    setting = pkg.get("setting") or "mixed"
    return (
        f"{pkg.get('title')} is a {pkg.get('duration') or 'planned'} date for {_area_label(pkg)}. "
        f"Cost {pkg.get('cost_estimate') or 'varies'}, {setting} setting, best season {seasons}. "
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
      <a class="nav-btn" href="/join">Join</a>
    </nav>
  </header>
  <main class="container seo-page">{body}</main>
  <footer class="footer"><div class="container"><span class="footer-logo">Date Knight</span><span class="footer-tagline"><a href="/denver-date-night">Denver date night</a> · <a href="/castle-rock-date-night">Castle Rock date night</a> · <a href="/join">Join</a></span></div></footer>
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
        "areaServed": [_area_label(pkg)],
        "itinerary": {"@type": "ItemList", "itemListElement": items},
    }
    body = f"""
      <p class="section-sub"><a href="/">← All dates</a> · <a href="/dates/{_esc(pkg.get('category'))}">{_esc(CATEGORIES.get(pkg.get('category'), 'Dates'))}</a></p>
      <h1>{_esc(pkg.get('title'))}</h1>
      <p>{_esc(pkg.get('tagline'))}</p>
      <p>{_esc(_summary(pkg))}</p>
      <ul class="seo-facts">
        <li><strong>Where:</strong> {_esc(_area_label(pkg))}</li>
        <li><strong>Cost:</strong> {_esc(pkg.get('cost_estimate') or 'Varies')}</li>
        <li><strong>Length:</strong> {_esc(pkg.get('duration') or 'See timeline')}</li>
        <li><strong>Best season:</strong> {_esc(', '.join(pkg.get('seasons') or []) or 'Not listed')}</li>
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
    body = f"<h1>{_esc(label)} dates</h1><p>Published {label.lower()} date packages for Denver date night and Castle Rock date night.</p>" + "".join(cards)
    jsonld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"{label} date packages",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "url": origin + package_path(pkg), "name": pkg.get("title")}
            for i, pkg in enumerate(packages, start=1)
        ],
    }
    return _page(f"{label} dates — Date Knight", f"{label} date packages for Denver and Castle Rock, Colorado.", canonical, body, "", jsonld)


def render_about():
    origin = _origin()
    faq = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": "What is Date Knight?",
             "acceptedAnswer": {"@type": "Answer", "text": "Date Knight publishes curated date packages for Denver date night and Castle Rock date night in Colorado."}},
            {"@type": "Question", "name": "What does a date package include?",
             "acceptedAnswer": {"@type": "Answer", "text": "Each published package includes a timeline, stops, estimated cost, duration, season, and whether the plan is indoor, outdoor, or mixed."}},
            {"@type": "Question", "name": "Where do the dates take place?",
             "acceptedAnswer": {"@type": "Answer", "text": "Published packages are grouped for Denver date night and Castle Rock date night."}},
        ],
    }
    body = """
      <h1>How Date Knight works</h1>
      <h2>What is Date Knight?</h2>
      <p>Date Knight publishes curated date packages for Denver date night and Castle Rock date night in Colorado.</p>
      <h2>What does a date package include?</h2>
      <p>Each published package includes a timeline, stops, estimated cost, duration, season, and whether the plan is indoor, outdoor, or mixed.</p>
      <h2>Where do the dates take place?</h2>
      <p>Published packages are grouped for Denver date night and Castle Rock date night. See <a href="/denver-date-night">Denver date night</a> and <a href="/castle-rock-date-night">Castle Rock date night</a>.</p>
    """
    return _page("How Date Knight works", "How Date Knight date packages work for Denver and Castle Rock date nights.", origin + "/about", body, "", faq)


def _area_facts(packages):
    kinds = []
    costs = []
    seasons = []
    for pkg in packages:
        label = CATEGORIES.get(pkg.get("category"), pkg.get("category") or "")
        if label and label not in kinds:
            kinds.append(label)
        cost = (pkg.get("cost_estimate") or "").strip()
        if cost and cost not in costs:
            costs.append(cost)
        for season in pkg.get("seasons") or []:
            if season not in seasons:
                seasons.append(season)
    return kinds, costs, seasons


def render_area(area_key, packages):
    area = AREAS[area_key]
    origin = _origin()
    canonical = f"{origin}/{area['slug']}"
    kinds, costs, seasons = _area_facts(packages)
    kind_text = ", ".join(kinds) if kinds else "none listed yet"
    cost_text = ", ".join(costs) if costs else "not listed on the published packages"
    season_text = ", ".join(seasons) if seasons else "not listed on the published packages"
    intro = (
        f"{area['phrase'].capitalize()} on Date Knight lists published dates whose stored title, "
        f"description, or stops mention {area['name']}. "
        f"Kinds currently published: {kind_text}. "
        f"Listed costs: {cost_text}. "
        f"Listed seasons: {season_text}."
    )
    cards = []
    for pkg in packages:
        cards.append(
            f'<article class="seo-card"><h2><a href="{_esc(package_path(pkg))}">{_esc(pkg.get("title"))}</a></h2>'
            f'<p>{_esc(_summary(pkg))}</p></article>'
        )
    if not cards:
        cards.append("<p>No published dates currently mention this area in the stored package details.</p>")
    faq_html = ""
    jsonld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": area["phrase"],
        "itemListElement": [
            {"@type": "ListItem", "position": i, "url": origin + package_path(pkg), "name": pkg.get("title")}
            for i, pkg in enumerate(packages, start=1)
        ],
    }
    if packages:
        faq = [
            (f"What kinds of {area['phrase']} dates are published?", f"Published {area['name']} dates currently include: {kind_text}."),
            (f"What do published {area['name']} dates cost?", f"The published packages list these costs: {cost_text}."),
            (f"What seasons are listed for {area['name']} dates?", f"Published packages list these seasons: {season_text}."),
        ]
        faq_html = "<h2>Questions</h2>" + "".join(f"<h3>{_esc(q)}</h3><p>{_esc(a)}</p>" for q, a in faq)
        jsonld = {
            "@context": "https://schema.org",
            "@graph": [
                jsonld,
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                        for q, a in faq
                    ],
                },
                {"@type": "Place", "name": area["name"], "address": {"@type": "PostalAddress", "addressLocality": area["name"], "addressRegion": "CO", "addressCountry": "US"}},
            ],
        }
    heading = area["phrase"][0].upper() + area["phrase"][1:]
    body = f"<h1>{_esc(heading)}</h1><p>{_esc(intro)}</p>" + "".join(cards) + faq_html
    return _page(
        f"{heading} — Date Knight",
        intro[:300],
        canonical,
        body,
        "",
        jsonld,
    )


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

    @app.route("/denver-date-night")
    def seo_denver():
        with ctx["db"]() as conn:
            packages = [p for p in _published_packages(conn) if "denver" in package_areas(p)]
        return render_area("denver", packages)

    @app.route("/castle-rock-date-night")
    def seo_castle_rock():
        with ctx["db"]() as conn:
            packages = [p for p in _published_packages(conn) if "castle-rock" in package_areas(p)]
        return render_area("castle-rock", packages)

    @app.route("/sitemap.xml")
    def sitemap():
        origin = _origin()
        urls = [origin + "/", origin + "/about", origin + "/denver-date-night", origin + "/castle-rock-date-night"]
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
            "Date Knight publishes curated date packages for Denver date night and Castle Rock date night in Colorado.",
            "Only published packages are listed. Drafts are private.",
            "",
            f"- Homepage: {origin}/",
            f"- How it works: {origin}/about",
            f"- Denver date night: {origin}/denver-date-night",
            f"- Castle Rock date night: {origin}/castle-rock-date-night",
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
