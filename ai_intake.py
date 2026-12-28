"""Date Knight — AI Intake companion.

Screenshot / flyer / pasted-text → structured draft date package.

This module is additive: it writes into the existing `locations` and
`packages` tables and is meant to grow into a Phase 2 AI Mode copilot.
Existing Designer routes and the customer site are unchanged.
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime
from difflib import SequenceMatcher
from io import BytesIO

from flask import jsonify, request

# ── Constants ────────────────────────────────────────────────────────────────

ALLOWED_IMAGE_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/webp": "webp",
}
ALLOWED_EXTENSIONS = {".png": "image/png", ".jpg": "image/jpeg",
                      ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGES = 6
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_NOTES_CHARS = 8000

PACKAGE_CATEGORIES = (
    "romantic", "fancy", "adventure", "day-trip", "kid-friendly", "free",
)
VENUE_TYPES = (
    "restaurant", "bar", "park", "venue", "museum", "garden",
    "shop", "landmark", "activity", "other",
)
PRICE_RANGES = ("Free", "$", "$$", "$$$", "$$$$")
SETTINGS = ("indoor", "outdoor", "mixed")
SEASONS = ("spring", "summer", "fall", "winter")
VENUE_ACTIONS = ("link", "create", "skip")

MATCH_THRESHOLD = 0.78
DEFAULT_REGION = "Denver / Castle Rock, CO"

MISSING_KEY_ERROR = (
    "AI intake is unavailable — add ANTHROPIC_API_KEY to enable "
    "screenshot and flyer extraction."
)

# Filled by register_ai_intake() so this module stays independently testable.
_CTX = {}


# ── Name matching ────────────────────────────────────────────────────────────

_PUNCT_RE = re.compile(r"[^a-z0-9\s]+")
_SPACE_RE = re.compile(r"\s+")
_STOPWORDS = {
    "the", "a", "an", "and", "of", "at", "in", "on", "for",
    "restaurant", "cafe", "bar", "grill",
}


def normalize_venue_name(name):
    """Lowercase, strip punctuation, and collapse whitespace."""
    text = (name or "").lower().replace("&", " and ")
    text = _PUNCT_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", text).strip()


def _tokens(name):
    return [t for t in normalize_venue_name(name).split() if t and t not in _STOPWORDS]


def venue_similarity(a, b):
    """0–1 similarity using sequence ratio plus token overlap."""
    na, nb = normalize_venue_name(a), normalize_venue_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(_tokens(a)), set(_tokens(b))
    if ta and tb:
        overlap = len(ta & tb) / max(len(ta), len(tb))
        containment = 1.0 if (ta <= tb or tb <= ta) and min(len(ta), len(tb)) >= 2 else 0.0
    else:
        overlap = 0.0
        containment = 0.0
    return max(seq, overlap, containment * 0.92)


def match_venue(extracted_name, existing_locations, threshold=MATCH_THRESHOLD):
    """Find the best existing venue for an extracted name.

    Returns a dict with status 'existing' or 'new', plus candidates.
    """
    scored = []
    for loc in existing_locations or []:
        score = venue_similarity(extracted_name, loc.get("name") or "")
        if score <= 0:
            continue
        scored.append({
            "id": loc.get("id"),
            "name": loc.get("name"),
            "address": loc.get("address") or "",
            "type": loc.get("type") or "other",
            "score": round(float(score), 3),
        })
    scored.sort(key=lambda c: c["score"], reverse=True)
    best = scored[0] if scored else None
    if best and best["score"] >= threshold:
        return {
            "status": "existing",
            "location_id": best["id"],
            "location_name": best["name"],
            "score": best["score"],
            "candidates": scored[:5],
        }
    return {
        "status": "new",
        "location_id": None,
        "location_name": None,
        "score": best["score"] if best else 0.0,
        "candidates": scored[:5],
    }


def attach_venue_matches(venues, existing_locations):
    """Annotate each extracted venue with match info and a default action."""
    annotated = []
    for venue in venues or []:
        match = match_venue(venue.get("name") or "", existing_locations)
        item = dict(venue)
        item["match"] = match
        item["action"] = "link" if match["status"] == "existing" else "create"
        if match["status"] == "existing":
            item["location_id"] = match["location_id"]
        annotated.append(item)
    return annotated


# ── Payload validation ───────────────────────────────────────────────────────

class IntakeError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def _guess_media_type(filename, declared):
    declared = (declared or "").split(";")[0].strip().lower()
    if declared in ALLOWED_IMAGE_TYPES:
        return "image/jpeg" if declared == "image/jpg" else declared
    ext = os.path.splitext(filename or "")[1].lower()
    return ALLOWED_EXTENSIONS.get(ext)


def _decode_image_bytes(raw, media_type, filename=""):
    if not raw:
        raise IntakeError("One of the uploaded images was empty")
    if len(raw) > MAX_IMAGE_BYTES:
        raise IntakeError("Each image must be 5 MB or smaller")
    media = _guess_media_type(filename, media_type)
    if not media:
        raise IntakeError("Images must be PNG, JPG, or WebP")
    return {
        "media_type": media,
        "data": base64.b64encode(raw).decode("ascii"),
        "filename": filename or "image",
        "size": len(raw),
    }


def parse_extract_payload(req):
    """Validate an extract request from multipart form or JSON.

    Returns {"images": [...], "notes": str, "region": str, "vibe": str}.
    """
    images = []
    notes = ""
    region = ""
    vibe = ""

    if req.content_type and "multipart/form-data" in req.content_type:
        notes = (req.form.get("notes") or "").strip()
        region = (req.form.get("region") or "").strip()
        vibe = (req.form.get("vibe") or "").strip()
        files = req.files.getlist("images") or req.files.getlist("image") or []
        if not files:
            single = req.files.get("file")
            if single:
                files = [single]
        for f in files:
            if not f or not f.filename:
                continue
            raw = f.read()
            images.append(_decode_image_bytes(raw, f.mimetype, f.filename))
    else:
        data = req.get_json(silent=True) or {}
        notes = (data.get("notes") or data.get("text") or "").strip()
        region = (data.get("region") or "").strip()
        vibe = (data.get("vibe") or "").strip()
        for item in data.get("images") or []:
            if isinstance(item, str):
                raw_b64, media, filename = item, "", "image"
            elif isinstance(item, dict):
                raw_b64 = item.get("data") or item.get("base64") or ""
                media = item.get("media_type") or item.get("type") or ""
                filename = item.get("filename") or "image"
            else:
                raise IntakeError("Each image must be a base64 string or object")
            raw_b64 = re.sub(r"^data:[^;]+;base64,", "", raw_b64.strip())
            try:
                raw = base64.b64decode(raw_b64, validate=False)
            except Exception:
                raise IntakeError("Could not decode one of the uploaded images")
            images.append(_decode_image_bytes(raw, media, filename))

    if len(notes) > MAX_NOTES_CHARS:
        raise IntakeError("Pasted notes are too long")
    if len(images) > MAX_IMAGES:
        raise IntakeError(f"Please upload at most {MAX_IMAGES} images")
    if not images and not notes:
        raise IntakeError("Add a screenshot, flyer photo, or pasted event text")
    return {"images": images, "notes": notes, "region": region, "vibe": vibe}


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [s.strip() for s in re.split(r"[\n,]", value) if s.strip()]
    return []


def _clip(value, default=""):
    if value is None:
        return default
    return str(value).strip()


def normalize_venue(raw, fallback_region=""):
    raw = raw or {}
    vtype = _clip(raw.get("type"), "other").lower()
    if vtype not in VENUE_TYPES:
        vtype = "other"
    price = _clip(raw.get("price_range"))
    if price not in PRICE_RANGES:
        price = ""
    setting = _clip(raw.get("setting"), "mixed").lower()
    if setting not in SETTINGS:
        setting = "mixed"
    tags = [str(t).strip() for t in _as_list(raw.get("tags")) if str(t).strip()]
    return {
        "name": _clip(raw.get("name")),
        "type": vtype,
        "address": _clip(raw.get("address")),
        "description": _clip(raw.get("description")),
        "price_range": price,
        "hours": _clip(raw.get("hours")),
        "website": _clip(raw.get("website")),
        "tags": tags[:8],
        "region": _clip(raw.get("region"), fallback_region or DEFAULT_REGION),
        "setting": setting,
        "phone": _clip(raw.get("phone")),
    }


def normalize_package(raw, venues):
    raw = raw or {}
    category = _clip(raw.get("category"), "romantic").lower()
    if category not in PACKAGE_CATEGORIES:
        category = "romantic"
    setting = _clip(raw.get("setting"), "mixed").lower()
    if setting not in SETTINGS:
        setting = "mixed"
    seasons = [s.lower() for s in _as_list(raw.get("seasons")) if str(s).lower() in SEASONS]
    prep = [str(p).strip() for p in _as_list(raw.get("prep")) if str(p).strip()]
    duration_hours = raw.get("duration_hours")
    try:
        duration_hours = float(duration_hours) if duration_hours not in (None, "") else None
    except (TypeError, ValueError):
        duration_hours = None

    venue_names = [v.get("name") or "" for v in venues]
    timeline = []
    for i, step in enumerate(raw.get("timeline") or []):
        if not isinstance(step, dict):
            continue
        venue_index = step.get("venue_index")
        try:
            venue_index = int(venue_index) if venue_index is not None else None
        except (TypeError, ValueError):
            venue_index = None
        venue_name = _clip(step.get("venue_name") or step.get("venue") or step.get("location_name"))
        if venue_index is None and venue_name:
            for idx, name in enumerate(venue_names):
                if venue_similarity(venue_name, name) >= MATCH_THRESHOLD:
                    venue_index = idx
                    break
        if venue_index is None and i < len(venues):
            venue_index = i
        if venue_index is not None and not (0 <= venue_index < len(venues)):
            venue_index = None
        notes = _clip(step.get("description") or step.get("notes"))
        duration = _clip(step.get("duration"))
        if duration and duration.lower() not in notes.lower():
            notes = f"{notes} ({duration})".strip() if notes else duration
        timeline.append({
            "venue_index": venue_index,
            "venue_name": venue_name or (venues[venue_index]["name"] if venue_index is not None else ""),
            "time": _clip(step.get("time")),
            "duration": duration,
            "notes": notes,
            "booking_url": _clip(step.get("booking_url") or step.get("website")),
        })

    title = _clip(raw.get("title")) or "Untitled draft date"
    return {
        "title": title,
        "category": category,
        "tagline": _clip(raw.get("tagline")),
        "description": _clip(raw.get("description")),
        "cost_estimate": _clip(raw.get("cost_estimate")),
        "duration": _clip(raw.get("duration")),
        "duration_hours": duration_hours,
        "region": _clip(raw.get("region"), DEFAULT_REGION),
        "setting": setting,
        "seasons": seasons,
        "prep": prep,
        "timeline": timeline,
    }


def normalize_extraction(raw, fallback_region=""):
    raw = raw or {}
    package_raw = raw.get("package") if isinstance(raw.get("package"), dict) else raw
    venues_raw = raw.get("venues") or raw.get("locations") or package_raw.get("venues") or []
    venues = [normalize_venue(v, fallback_region) for v in venues_raw if isinstance(v, dict)]
    venues = [v for v in venues if v["name"]]
    package = normalize_package(package_raw, venues)
    if fallback_region and package["region"] == DEFAULT_REGION:
        package["region"] = fallback_region
    return {"package": package, "venues": venues}


# ── Claude extraction ────────────────────────────────────────────────────────

EXTRACT_PROMPT = """You are the intake assistant for Date Knight, a curated date-package app.
A designer uploaded screenshot(s), flyer photo(s), and/or pasted event text.
Extract ONE draft date package a couple could follow, plus every venue mentioned.

Designer notes / region / vibe hints:
{notes}

Return ONLY a JSON object (no markdown fences, no extra text) with this shape:
{{
  "package": {{
    "title": "package title",
    "category": "romantic | fancy | adventure | day-trip | kid-friendly | free",
    "tagline": "one line that sells the vibe",
    "description": "2-4 sentence description",
    "cost_estimate": "e.g. $40-$80 or Free",
    "duration": "e.g. 4 hrs",
    "duration_hours": 4,
    "region": "city / area",
    "setting": "indoor | outdoor | mixed",
    "seasons": ["spring" | "summer" | "fall" | "winter"],
    "prep": ["short before-you-go checklist items"],
    "timeline": [
      {{
        "venue_index": 0,
        "venue_name": "exact venue name",
        "time": "7:00 PM",
        "duration": "90 min",
        "description": "what to do at this stop"
      }}
    ]
  }},
  "venues": [
    {{
      "name": "venue name",
      "type": "restaurant | bar | park | venue | museum | garden | shop | landmark | activity | other",
      "address": "street, city, state if known, else empty",
      "description": "why this stop works for a date",
      "price_range": "Free | $ | $$ | $$$ | $$$$",
      "hours": "hours if known",
      "website": "url or empty",
      "tags": ["up to 6 tags"],
      "region": "city / area",
      "setting": "indoor | outdoor | mixed"
    }}
  ]
}}

Rules:
- Prefer facts visible in the image or pasted text. Do not invent ticket prices you cannot see.
- Keep venue names close to the source so they can match an existing venue database.
- timeline.venue_index must refer to the venues array (0-based).
- If the source is a multi-event listing, pick the strongest single date-night sequence and mention alternatives in the description.
- Use empty strings or empty arrays when a field is unknown.
"""


def extract_json_object(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("Unexpected AI response")
    return json.loads(match.group())


def extract_with_claude(client, model, payload):
    """Call Claude with optional vision and return parsed JSON."""
    notes_bits = []
    if payload.get("region"):
        notes_bits.append(f"Region hint: {payload['region']}")
    if payload.get("vibe"):
        notes_bits.append(f"Vibe hint: {payload['vibe']}")
    if payload.get("notes"):
        notes_bits.append(payload["notes"])
    prompt = EXTRACT_PROMPT.format(notes="\n".join(notes_bits) or "None provided.")

    content = []
    for image in payload.get("images") or []:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": image["media_type"],
                "data": image["data"],
            },
        })
    content.append({"type": "text", "text": prompt})

    msg = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": content}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text").strip()
    return extract_json_object(text)


# ── Persistence helpers ──────────────────────────────────────────────────────

def _geocode_address(query):
    geocode = _CTX.get("geocode")
    if not geocode or not query:
        return None, None
    try:
        result = geocode(query)
    except Exception:
        return None, None
    if not result:
        return None, None
    return result.get("lat"), result.get("lng")


def _load_existing_locations(conn):
    loc_to_dict = _CTX["loc_to_dict"]
    rows = conn.execute("SELECT * FROM locations ORDER BY name").fetchall()
    return [loc_to_dict(r, staff=True) for r in rows]


def save_draft(conn, user, body):
    """Create venues as requested and insert an unpublished package."""
    if not isinstance(body, dict):
        raise IntakeError("Draft payload must be a JSON object")
    package = body.get("package") or {}
    venues = body.get("venues") or []
    if not _clip(package.get("title")):
        raise IntakeError("Package title is required")
    if not isinstance(venues, list):
        raise IntakeError("venues must be a list")

    loc_values = _CTX["loc_values"]
    pkg_values = _CTX["pkg_values"]
    now = datetime.utcnow().isoformat()
    fallback_region = _clip(package.get("region"), DEFAULT_REGION)

    index_to_location_id = {}
    created = []
    linked = []
    skipped = []

    for i, item in enumerate(venues):
        if not isinstance(item, dict):
            raise IntakeError("Each venue decision must be an object")
        action = _clip(item.get("action"), "create").lower()
        if action not in VENUE_ACTIONS:
            raise IntakeError("Venue action must be link, create, or skip")
        venue = normalize_venue(item.get("venue") or item, fallback_region)

        if action == "skip":
            skipped.append(venue.get("name") or f"venue {i + 1}")
            continue

        if action == "link":
            loc_id = item.get("location_id") or (item.get("match") or {}).get("location_id")
            try:
                loc_id = int(loc_id)
            except (TypeError, ValueError):
                raise IntakeError(f"Linking '{venue.get('name') or 'venue'}' requires an existing venue")
            row = conn.execute("SELECT id FROM locations WHERE id=?", (loc_id,)).fetchone()
            if not row:
                raise IntakeError(f"Existing venue #{loc_id} was not found")
            index_to_location_id[i] = loc_id
            linked.append(loc_id)
            continue

        if not venue["name"]:
            raise IntakeError("New venues need a name")
        lat, lng = item.get("lat"), item.get("lng")
        if (lat is None or lng is None) and (venue["address"] or venue["name"]):
            query = venue["address"] or f"{venue['name']} {venue['region']}"
            lat, lng = _geocode_address(query)
        payload = {
            **venue,
            "lat": lat,
            "lng": lng,
            "photo_url": "",
            "phone": venue.get("phone") or "",
            "contact_name": "",
            "contact_email": "",
            "contact_phone": "",
            "deal_terms": "",
            "internal_notes": "Created from AI Intake draft",
        }
        cur = conn.execute(
            """INSERT INTO locations
               (name,type,address,lat,lng,description,price_range,tags,photo_url,
                hours,phone,website,region,setting,contact_name,contact_email,
                contact_phone,deal_terms,internal_notes,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            loc_values(payload) + (now,),
        )
        index_to_location_id[i] = cur.lastrowid
        created.append(cur.lastrowid)

    timeline = []
    for step in package.get("timeline") or []:
        if not isinstance(step, dict):
            continue
        venue_index = step.get("venue_index")
        try:
            venue_index = int(venue_index) if venue_index is not None else None
        except (TypeError, ValueError):
            venue_index = None
        loc_id = None
        if venue_index is not None:
            loc_id = index_to_location_id.get(venue_index)
        if loc_id is None and step.get("location_id"):
            try:
                loc_id = int(step["location_id"])
            except (TypeError, ValueError):
                loc_id = None
        if loc_id is None:
            continue
        notes = _clip(step.get("notes") or step.get("description"))
        duration = _clip(step.get("duration"))
        timeline.append({
            "location_id": loc_id,
            "time": _clip(step.get("time")),
            "notes": notes,
            "booking_url": _clip(step.get("booking_url")),
            "duration": duration,
        })

    if not timeline:
        raise IntakeError("Keep at least one venue stop before saving the draft")

    normalized = normalize_package(package, [normalize_venue(v.get("venue") or v) for v in venues])
    pkg_payload = {
        "title": normalized["title"],
        "category": normalized["category"],
        "tagline": normalized["tagline"],
        "description": normalized["description"],
        "cost_estimate": normalized["cost_estimate"],
        "duration": normalized["duration"],
        "duration_hours": normalized["duration_hours"],
        "image_url": _clip(package.get("image_url")),
        "video_url": "",
        "timeline": timeline,
        "prep": normalized["prep"],
        "seasons": normalized["seasons"],
        "setting": normalized["setting"],
        "region": normalized["region"] or fallback_region,
        "published": 0,
    }
    cur = conn.execute(
        """INSERT INTO packages
           (title,category,tagline,description,cost_estimate,duration,
            duration_hours,image_url,video_url,timeline,prep,seasons,setting,
            region,published,author_id,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        pkg_values(pkg_payload) + (user["id"], now, now),
    )
    row = conn.execute("SELECT * FROM packages WHERE id=?", (cur.lastrowid,)).fetchone()
    pkg = _CTX["enrich_package"](_CTX["pkg_to_dict"](row), conn, staff=True)
    return {
        "package": pkg,
        "created_location_ids": created,
        "linked_location_ids": linked,
        "skipped": skipped,
    }


# ── Flask routes ─────────────────────────────────────────────────────────────

def _staff_guard(fn):
    return _CTX["require_staff"](fn)


def intake_status():
    client = _CTX["ai_client"]()
    return jsonify({
        "ok": True,
        "ai_available": bool(client),
        "missing_key_message": None if client else MISSING_KEY_ERROR,
    })


def intake_extract():
    try:
        payload = parse_extract_payload(request)
    except IntakeError as e:
        return jsonify({"error": e.message}), e.status

    client = _CTX["ai_client"]()
    if not client:
        return jsonify({"error": MISSING_KEY_ERROR}), 503

    try:
        raw = extract_with_claude(client, _CTX["ai_model"], payload)
        extracted = normalize_extraction(raw, payload.get("region") or "")
    except Exception as e:
        return jsonify({"error": f"Could not extract a draft from that source: {e}"}), 500

    with _CTX["db"]() as conn:
        existing = _load_existing_locations(conn)
    extracted["venues"] = attach_venue_matches(extracted["venues"], existing)
    extracted["source"] = {
        "image_count": len(payload["images"]),
        "has_notes": bool(payload["notes"]),
    }
    return jsonify(extracted)


def intake_save_draft():
    body = request.get_json(silent=True) or {}
    try:
        with _CTX["db"]() as conn:
            result = save_draft(conn, request.user, body)
    except IntakeError as e:
        return jsonify({"error": e.message}), e.status
    except Exception as e:
        return jsonify({"error": f"Could not save draft: {e}"}), 500
    return jsonify(result), 201


def register_ai_intake(app, ctx):
    """Attach intake routes. Safe to call once at startup."""
    _CTX.clear()
    _CTX.update(ctx)
    app.add_url_rule("/api/ai/intake/status", "ai_intake_status",
                     _staff_guard(intake_status), methods=["GET"])
    app.add_url_rule("/api/ai/intake/extract", "ai_intake_extract",
                     _staff_guard(intake_extract), methods=["POST"])
    app.add_url_rule("/api/ai/intake/save-draft", "ai_intake_save_draft",
                     _staff_guard(intake_save_draft), methods=["POST"])
