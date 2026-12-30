const Admin = (() => {

  const API = "/api";

  // ── State ─────────────────────────────────────────────────────────────────

  let me            = null;   // current staff user
  let allLocations  = [];
  let locationTypes = [];
  let leafletMap    = null;
  let mapMarker     = null;
  let timeline      = [];     // [{location, time, notes}]
  let dragSource    = null;
  let tlDragIdx     = null;

  const PRICE_PER_PERSON = { "Free": 0, "$": 12, "$$": 25, "$$$": 55, "$$$$": 90 };

  // ── API helper ────────────────────────────────────────────────────────────

  async function api(path, opts = {}) {
    const res = await fetch(API + path, {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    if (res.status === 401) { showLogin(); throw new Error("Please sign in"); }
    if (!res.ok) {
      const text = await res.text();
      try { const j = JSON.parse(text); throw new Error(j.error || text); }
      catch (e) { if (e.message !== text) throw e; throw new Error(text); }
    }
    return res.json();
  }

  // ── Auth ──────────────────────────────────────────────────────────────────

  function showLogin() {
    document.getElementById("login-overlay").classList.add("open");
  }
  function hideLogin() {
    document.getElementById("login-overlay").classList.remove("open");
  }

  async function doLogin(e) {
    e.preventDefault();
    const errEl = document.getElementById("login-error");
    errEl.textContent = "";
    try {
      const user = await api("/auth/login", { method: "POST", body: {
        email: document.getElementById("login-email").value.trim(),
        password: document.getElementById("login-password").value,
      }});
      if (user.role !== "admin" && user.role !== "designer") {
        errEl.textContent = "This account doesn't have designer access.";
        await api("/auth/logout", { method: "POST" });
        return;
      }
      me = user;
      hideLogin();
      afterAuth();
    } catch (err) {
      errEl.textContent = err.message;
    }
  }

  async function doLogout() {
    await api("/auth/logout", { method: "POST" });
    me = null;
    location.reload();
  }

  function afterAuth() {
    const badge = document.getElementById("sidebar-user");
    badge.innerHTML = `<span class="user-dot"></span> ${esc(me.name)} <span class="user-role">${esc(me.role)}</span>`;
    document.getElementById("nav-users").style.display = me.role === "admin" ? "" : "none";
    document.getElementById("nav-invites").style.display = me.role === "admin" ? "" : "none";
    document.getElementById("nav-site").style.display = me.role === "admin" ? "" : "none";
    if (window.SuperAdmin) SuperAdmin.afterAuth();
    loadDashboard();
    loadTypes().then(loadLocations);
  }

  // ── Tabs ──────────────────────────────────────────────────────────────────

  function switchTab(name) {
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    document.querySelectorAll(".nav-item").forEach(b => b.classList.remove("active"));
    document.getElementById("tab-" + name).classList.add("active");
    document.querySelector(`[data-tab="${name}"]`).classList.add("active");
    if (name === "dashboard") loadDashboard();
    if (name === "builder")  renderLibrary();
    if (name === "packages") loadPackagesTab();
    if (name === "users")    loadUsersTab();
    if (name === "intake" && typeof AiIntake !== "undefined") AiIntake.onShow();
    if (name === "invites" && window.SuperAdmin) SuperAdmin.loadInvites();
    if (name === "site" && window.SuperAdmin) SuperAdmin.loadSite();
    if (name === "aimode" && window.AiMode) AiMode.onShow();
  }

  // ── Dashboard ─────────────────────────────────────────────────────────────

  async function loadDashboard() {
    const s = await api("/stats");
    document.getElementById("dash-greeting").textContent =
      `Welcome back, ${me.name.split(" ")[0]} — here's where Date Knight stands.`;

    document.getElementById("dash-stats").innerHTML = [
      { n: s.published,   label: "Live Packages",  icon: "📦" },
      { n: s.drafts,      label: "Drafts",         icon: "📝" },
      { n: s.venues,      label: "Venues",         icon: "📍" },
      { n: s.venues_with_partner, label: "Partner Venues", icon: "🤝" },
      { n: s.customers,   label: "Customers",      icon: "👤" },
      { n: s.couples,     label: "Couples",        icon: "💑" },
      { n: s.saves_total, label: "Dates Saved",    icon: "♥" },
      { n: s.team,        label: "Team",           icon: "🛡" },
    ].concat(s.funnel ? [
      { n: s.funnel.join_clicked, label: "Join clicked", icon: "➡️" },
      { n: s.funnel.account_created, label: "Accounts created", icon: "👤" },
      { n: s.funnel.onboarding_completed, label: "Onboarding done", icon: "✅" },
    ] : []).map(c => `
      <div class="stat-card">
        <span class="stat-icon">${c.icon}</span>
        <span class="stat-n">${c.n}</span>
        <span class="stat-label">${c.label}</span>
      </div>`).join("");

    const attention = [];
    s.missing_video.forEach(p => attention.push(
      `<button class="dash-row" onclick="Admin.editPackage(${p.id})">
         <span class="dash-flag">🎬</span><span class="dash-row-main">${esc(p.title)}</span>
         <span class="dash-row-sub">published, no reel clip</span></button>`));
    s.drafts_list.forEach(p => attention.push(
      `<button class="dash-row" onclick="Admin.editPackage(${p.id})">
         <span class="dash-flag">📝</span><span class="dash-row-main">${esc(p.title)}</span>
         <span class="dash-row-sub">draft · ${esc(p.author)}</span></button>`));
    document.getElementById("dash-attention").innerHTML =
      attention.length ? attention.join("") : `<p class="dash-empty">All clear — every live package has a reel and nothing's stuck in drafts. 🏆</p>`;

    document.getElementById("dash-top-saved").innerHTML = s.top_saved.length
      ? s.top_saved.map((p, i) => `
        <button class="dash-row" onclick="Admin.editPackage(${p.id})">
          <span class="dash-rank">#${i + 1}</span><span class="dash-row-main">${esc(p.title)}</span>
          <span class="dash-row-sub">♥ ${p.saves}</span></button>`).join("")
      : `<p class="dash-empty">No saves yet — they'll show up as couples start hearting dates.</p>`;

    document.getElementById("dash-recent").innerHTML = s.recent.map(p => `
      <button class="dash-row" onclick="Admin.editPackage(${p.id})">
        <span class="dash-flag">${p.published ? "🟢" : "⚪"}</span>
        <span class="dash-row-main">${esc(p.title)}</span>
        <span class="dash-row-sub">${esc(p.author)} · ${(p.updated_at || "").slice(0, 10)}</span></button>`).join("");
  }

  // ── Location types ────────────────────────────────────────────────────────

  async function loadTypes() {
    locationTypes = await api("/location-types");
    ["loc-type-filter", "lib-type-filter"].forEach(id => {
      const sel = document.getElementById(id);
      if (!sel) return;
      locationTypes.forEach(t => {
        const opt = document.createElement("option");
        opt.value = t.id; opt.textContent = `${t.icon} ${t.label}`;
        sel.appendChild(opt);
      });
    });
  }

  const typeIcon  = id => (locationTypes.find(t => t.id === id) || {}).icon  || "📍";
  const typeLabel = id => (locationTypes.find(t => t.id === id) || {}).label || id;

  // ── Venues tab ────────────────────────────────────────────────────────────

  async function loadLocations() {
    allLocations = await api("/locations");
    renderLocationGrid(allLocations);
  }

  function filterLocations() {
    const q    = document.getElementById("loc-search").value.toLowerCase();
    const type = document.getElementById("loc-type-filter").value;
    renderLocationGrid(allLocations.filter(l =>
      (!q || l.name.toLowerCase().includes(q) || (l.address||"").toLowerCase().includes(q)) &&
      (!type || l.type === type)
    ));
  }

  function renderLocationGrid(locs) {
    const count = document.getElementById("loc-count");
    if (count) count.textContent = `${locs.length} result${locs.length !== 1 ? "s" : ""}`;
    const navCount = document.getElementById("nav-loc-count");
    if (navCount) navCount.textContent = allLocations.length;

    const grid = document.getElementById("location-grid");
    if (!locs.length) {
      grid.innerHTML = `<p class="empty-state" style="grid-column:1/-1">No venues found.</p>`;
      return;
    }
    grid.innerHTML = locs.map(l => `
      <div class="loc-card">
        <div class="loc-card-top">
          <div class="loc-card-id">
            <span class="loc-icon-lg">${typeIcon(l.type)}</span>
            <div>
              <div class="loc-name">${esc(l.name)}</div>
              <span class="loc-type-pill">${esc(typeLabel(l.type))}</span>
            </div>
          </div>
          <div class="loc-card-actions">
            <button class="btn-icon" onclick="Admin.openLocationModal(${l.id})" title="Edit">✏</button>
            <button class="btn-icon danger" onclick="Admin.deleteLocation(${l.id})" title="Delete">🗑</button>
          </div>
        </div>
        ${l.address ? `<div class="loc-address"><span class="loc-address-pin">📍</span>${esc(l.address)}</div>` : ""}
        ${l.description ? `<div class="loc-desc">${esc(l.description)}</div>` : ""}
        <div class="loc-card-footer">
          ${l.price_range ? `<span class="loc-price-badge">${esc(l.price_range)}</span>` : ""}
          ${(l.tags||[]).slice(0,3).map(t => `<span class="loc-tag">${esc(t)}</span>`).join("")}
          ${l.contact_name ? `<span class="loc-crm-badge" title="Partner contact on file">🤝 ${esc(l.contact_name)}</span>` : ""}
        </div>
      </div>
    `).join("");
  }

  // ── Venue modal ───────────────────────────────────────────────────────────

  function openLocationModal(id = null) {
    clearLocationForm();
    document.getElementById("modal-title").textContent = id ? "Edit Venue" : "Add Venue";
    document.getElementById("location-modal").classList.add("open");
    setTimeout(() => initMap(), 100);

    if (id) {
      api(`/locations/${id}`).then(loc => {
        const set = (fid, v) => { document.getElementById(fid).value = v ?? ""; };
        set("loc-editing-id", id);
        set("loc-name", loc.name);           set("loc-type", loc.type || "restaurant");
        set("loc-price", loc.price_range || "$$");
        set("loc-address", loc.address);     set("loc-lat", loc.lat); set("loc-lng", loc.lng);
        set("loc-setting", loc.setting || "indoor");
        set("loc-region", loc.region || "Denver / Castle Rock, CO");
        set("loc-description", loc.description); set("loc-hours", loc.hours);
        set("loc-phone", loc.phone);         set("loc-website", loc.website);
        set("loc-tags", (loc.tags||[]).join(", ")); set("loc-photo", loc.photo_url);
        set("loc-contact-name", loc.contact_name); set("loc-contact-email", loc.contact_email);
        set("loc-contact-phone", loc.contact_phone);
        set("loc-deal", loc.deal_terms);     set("loc-notes", loc.internal_notes);
        if (loc.lat && loc.lng) placeMapPin(loc.lat, loc.lng);
      });
    }
  }

  function closeLocationModal() {
    document.getElementById("location-modal").classList.remove("open");
    if (leafletMap) { leafletMap.remove(); leafletMap = null; mapMarker = null; }
  }

  function clearLocationForm() {
    ["loc-editing-id","loc-name","loc-address","loc-lat","loc-lng","loc-description",
     "loc-hours","loc-phone","loc-website","loc-tags","loc-photo","loc-contact-name",
     "loc-contact-email","loc-contact-phone","loc-deal","loc-notes"
    ].forEach(id => { const el = document.getElementById(id); if (el) el.value = ""; });
    document.getElementById("loc-type").value    = "restaurant";
    document.getElementById("loc-price").value   = "$$";
    document.getElementById("loc-setting").value = "indoor";
    document.getElementById("loc-region").value  = "Denver / Castle Rock, CO";
    _resetAiPanel();
  }

  // ── Venue name autocomplete ───────────────────────────────────────────────

  let venueSearchTimer = null;
  let venueResults = [];

  function venueSearchInput() {
    clearTimeout(venueSearchTimer);
    const q = document.getElementById("loc-name").value.trim();
    if (q.length < 3) { hideVenueSuggest(); return; }
    venueSearchTimer = setTimeout(async () => {
      try {
        venueResults = await api(`/venue-search?q=${encodeURIComponent(q)}`);
      } catch { venueResults = []; }
      const box = document.getElementById("venue-suggest");
      if (!venueResults.length) { hideVenueSuggest(); return; }
      box.innerHTML = venueResults.map((v, i) => `
        <button class="venue-suggest-item" onclick="Admin.pickVenue(${i})">
          <span class="vs-icon">${typeIcon(v.type || "other")}</span>
          <span class="vs-body">
            <span class="vs-name">${esc(v.name)}</span>
            <span class="vs-sub">${esc(v.address || v.kind || "")}</span>
          </span>
          <span class="vs-tags">${v.phone ? "📞" : ""}${v.website ? "🌐" : ""}${v.hours ? "🕐" : ""}</span>
        </button>`).join("")
        + `<div class="venue-suggest-foot">Data from OpenStreetMap — review before saving</div>`;
      box.style.display = "block";
    }, 450);
  }

  function hideVenueSuggest() {
    const box = document.getElementById("venue-suggest");
    if (box) box.style.display = "none";
  }

  function pickVenue(i) {
    const v = venueResults[i];
    if (!v) return;
    hideVenueSuggest();
    const set = (id, val) => { document.getElementById(id).value = val; };
    const fillIfEmpty = (id, val) => {
      const el = document.getElementById(id);
      if (val && !el.value.trim()) el.value = val;
    };
    set("loc-name", v.name);
    if (v.address) set("loc-address", v.address);
    if (v.lat && v.lng) {
      set("loc-lat", v.lat.toFixed(6));
      set("loc-lng", v.lng.toFixed(6));
      placeMapPin(v.lat, v.lng);
    }
    if (v.type) set("loc-type", v.type);
    fillIfEmpty("loc-phone", v.phone);
    fillIfEmpty("loc-website", v.website);
    fillIfEmpty("loc-hours", v.hours);
    toast("Venue details filled ✓ — add the partner contact, then ✨ AI for the pitch");
  }

  document.addEventListener("click", e => {
    if (!e.target.closest(".autocomplete-wrap")) hideVenueSuggest();
  });

  async function autoGeocode(force = false) {
    const address = document.getElementById("loc-address").value.trim();
    const lat = document.getElementById("loc-lat").value;
    if (!address || (lat && !force)) return;
    try {
      const r = await api(`/geocode?q=${encodeURIComponent(address)}`);
      document.getElementById("loc-lat").value = r.lat.toFixed(6);
      document.getElementById("loc-lng").value = r.lng.toFixed(6);
      placeMapPin(r.lat, r.lng);
      toast("Pin set from address ✓");
    } catch (e) {
      if (force) toast("Couldn't geocode that address", true);
    }
  }

  function initMap() {
    if (leafletMap) return;
    leafletMap = L.map("location-map").setView([39.5501, -105.7821], 9);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "© OpenStreetMap contributors"
    }).addTo(leafletMap);
    leafletMap.on("click", e => {
      const { lat, lng } = e.latlng;
      document.getElementById("loc-lat").value = lat.toFixed(6);
      document.getElementById("loc-lng").value = lng.toFixed(6);
      placeMapPin(lat, lng);
    });
  }

  function placeMapPin(lat, lng) {
    if (!leafletMap) return;
    if (mapMarker) mapMarker.remove();
    mapMarker = L.marker([lat, lng]).addTo(leafletMap);
    leafletMap.setView([lat, lng], 13);
  }

  async function saveLocation() {
    const id   = document.getElementById("loc-editing-id").value;
    const name = document.getElementById("loc-name").value.trim();
    if (!name) { toast("Name is required", true); return; }
    const val = fid => document.getElementById(fid).value.trim();
    const payload = {
      name,
      type:          val("loc-type"),
      price_range:   val("loc-price"),
      address:       val("loc-address"),
      lat:           parseFloat(val("loc-lat")) || null,
      lng:           parseFloat(val("loc-lng")) || null,
      setting:       val("loc-setting"),
      region:        val("loc-region"),
      description:   val("loc-description"),
      hours:         val("loc-hours"),
      phone:         val("loc-phone"),
      website:       val("loc-website"),
      tags:          val("loc-tags").split(",").map(s => s.trim()).filter(Boolean),
      photo_url:     val("loc-photo"),
      contact_name:  val("loc-contact-name"),
      contact_email: val("loc-contact-email"),
      contact_phone: val("loc-contact-phone"),
      deal_terms:    val("loc-deal"),
      internal_notes: val("loc-notes"),
    };
    try {
      if (id) { await api(`/locations/${id}`, { method: "PUT", body: payload }); toast("Venue updated"); }
      else    { await api("/locations", { method: "POST", body: payload }); toast("Venue added"); }
      closeLocationModal();
      await loadLocations();
    } catch (e) { toast("Save failed: " + e.message, true); }
  }

  async function deleteLocation(id) {
    const loc = allLocations.find(l => l.id === id);
    if (!confirm(`Delete "${loc?.name}"? This cannot be undone.`)) return;
    await api(`/locations/${id}`, { method: "DELETE" });
    toast("Venue deleted");
    await loadLocations();
  }

  // ── AI: venue enrichment ──────────────────────────────────────────────────

  function _resetAiPanel() {
    const pitch  = document.getElementById("ai-pitch");
    const photos = document.getElementById("ai-photo-section");
    const dive   = document.getElementById("ai-dive-panel");
    const diveBtn = document.getElementById("ai-dive-btn");
    if (pitch)  { pitch.style.display = "none"; pitch.textContent = ""; }
    if (photos) { photos.style.display = "none"; document.getElementById("ai-photo-grid").innerHTML = ""; }
    if (dive)   { dive.style.display = "none"; dive.innerHTML = ""; }
    if (diveBtn) diveBtn.style.display = "none";
    const btn = document.getElementById("ai-complete-btn");
    if (btn) { btn.disabled = false; btn.textContent = "✨ Complete with AI"; }
  }

  async function aiComplete() {
    const name    = document.getElementById("loc-name").value.trim();
    const address = document.getElementById("loc-address").value.trim();
    if (!name) { toast("Enter a venue name first", true); return; }

    const btn = document.getElementById("ai-complete-btn");
    btn.disabled = true;
    btn.innerHTML = '<span class="ai-spinner"></span> Asking AI…';
    try {
      const data = await api("/ai/complete", { method: "POST", body: { name, address } });
      const fillIfEmpty = (fid, v) => {
        const el = document.getElementById(fid);
        if (v && !el.value.trim()) el.value = v;
      };
      fillIfEmpty("loc-description", data.description);
      fillIfEmpty("loc-hours", data.hours);
      fillIfEmpty("loc-website", data.website);
      fillIfEmpty("loc-phone", data.phone);
      if (data.price_range) document.getElementById("loc-price").value = data.price_range;
      if (data.setting)     document.getElementById("loc-setting").value = data.setting;
      if (Array.isArray(data.tags) && !document.getElementById("loc-tags").value.trim())
        document.getElementById("loc-tags").value = data.tags.join(", ");
      if (data.verbal_pitch) {
        const pitch = document.getElementById("ai-pitch");
        pitch.textContent = data.verbal_pitch;
        pitch.style.display = "block";
      }
      btn.disabled = false;
      btn.innerHTML = "✨ Refresh AI";
      toast("Fields filled by AI ✓");
      autoGeocode();
      _loadPhotos(name, address, document.getElementById("loc-website").value.trim());
      document.getElementById("ai-dive-btn").style.display = "flex";
    } catch (e) {
      btn.disabled = false;
      btn.innerHTML = "✨ Complete with AI";
      toast("AI error: " + e.message, true);
    }
  }

  async function _loadPhotos(name, address, website) {
    const section = document.getElementById("ai-photo-section");
    const grid    = document.getElementById("ai-photo-grid");
    section.style.display = "block";
    grid.innerHTML = '<div class="ai-loading"><span class="ai-spinner"></span> Fetching photos…</div>';
    try {
      const data = await api("/ai/photos", { method: "POST", body: { name, address, website } });
      const photos = data.photos || [];
      if (!photos.length) {
        grid.innerHTML = '<p class="ai-note">No photos found. Paste a URL above.</p>';
        return;
      }
      grid.innerHTML = photos.map(p => `
        <div class="ai-photo-thumb" data-url="${esc(p.url)}" title="${esc(p.label)}">
          <img src="${esc(p.url)}" alt="${esc(p.label)}" loading="lazy" onerror="this.closest('.ai-photo-thumb').style.display='none'" />
          <span class="photo-label">${esc(p.label)}</span>
        </div>
      `).join("");
      grid.querySelectorAll(".ai-photo-thumb").forEach(el => {
        el.addEventListener("click", () => selectPhoto(el.dataset.url || ""));
      });
    } catch {
      grid.innerHTML = '<p class="ai-note">Could not load photos.</p>';
    }
  }

  function selectPhoto(url) {
    if (!/^https?:\/\//i.test(url || "")) return;
    document.getElementById("loc-photo").value = url;
    document.querySelectorAll(".ai-photo-thumb").forEach(el => {
      el.classList.toggle("selected", el.dataset.url === url);
    });
    toast("Cover photo set ✓");
  }

  async function deepDive() {
    const name    = document.getElementById("loc-name").value.trim();
    const address = document.getElementById("loc-address").value.trim();
    if (!name) { toast("Enter a venue name first", true); return; }
    const panel = document.getElementById("ai-dive-panel");
    const diveBtn = document.getElementById("ai-dive-btn");
    panel.style.display = "block";
    panel.innerHTML = '<div class="ai-loading"><span class="ai-spinner"></span> Claude is researching this venue…</div>';
    diveBtn.disabled = true;
    try {
      const data = await api("/ai/deep-dive", { method: "POST", body: { name, address } });
      panel.innerHTML = _renderMarkdown(data.content || "");
    } catch (e) {
      panel.innerHTML = `<p class="ai-error">Error: ${esc(e.message)}</p>`;
    } finally {
      diveBtn.disabled = false;
    }
  }

  function _renderMarkdown(md) {
    return esc(md)
      .replace(/^## (.+)$/gm, "<h2>$1</h2>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/^- (.+)$/gm, "<li>$1</li>")
      .replace(/(<li>.*<\/li>)/gs, "<ul>$1</ul>")
      .replace(/\n\n/g, "</p><p>")
      .replace(/^(?!<)(.+)$/gm, "<p>$1</p>")
      .replace(/<p><\/p>/g, "");
  }

  // ── Library (designer sidebar) ────────────────────────────────────────────

  function renderLibrary() {
    if (allLocations.length) filterLibrary();
  }

  function filterLibrary() {
    const q    = document.getElementById("lib-search").value.toLowerCase();
    const type = document.getElementById("lib-type-filter").value;
    const filtered = allLocations.filter(l =>
      (!q || l.name.toLowerCase().includes(q)) && (!type || l.type === type)
    );
    const list = document.getElementById("library-list");
    if (!filtered.length) {
      list.innerHTML = `<p class="empty-state">No venues found.</p>`;
      return;
    }
    list.innerHTML = filtered.map(l => `
      <div class="lib-card" draggable="true" data-loc-id="${l.id}"
           ondragstart="Admin.onLibDragStart(event, ${l.id})"
           ondragend="Admin.onLibDragEnd(event)">
        <span class="lib-icon">${typeIcon(l.type)}</span>
        <div class="lib-info">
          <div class="lib-name">${esc(l.name)}</div>
          <div class="lib-sub">${typeLabel(l.type)}${l.price_range ? " · " + l.price_range : ""}</div>
        </div>
        <span class="lib-drag-hint">⠿</span>
      </div>
    `).join("");
  }

  // ── Drag & drop ───────────────────────────────────────────────────────────

  function onLibDragStart(e, locId) {
    dragSource = { type: "library", locId };
    e.currentTarget.classList.add("dragging");
    e.dataTransfer.effectAllowed = "copy";
    e.dataTransfer.setData("text/plain", String(locId));
  }

  function onLibDragEnd(e) {
    e.currentTarget.classList.remove("dragging");
    dragSource = null;
    document.querySelector(".timeline-drop-zone")?.classList.remove("drag-over");
  }

  function handleLibraryDrop(e) {
    e.preventDefault();
    e.currentTarget.classList.remove("drag-over");
    if (dragSource?.type === "timeline") return;
    const locId = parseInt(e.dataTransfer.getData("text/plain"));
    const loc   = allLocations.find(l => l.id === locId);
    if (!loc) return;
    timeline.push({ location: loc, time: suggestTime(), notes: "", booking_url: "" });
    renderTimeline();
  }

  function onTlDragStart(e, idx) {
    tlDragIdx = idx;
    dragSource = { type: "timeline" };
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", "tl");
    setTimeout(() => e.currentTarget.classList.add("dragging"), 0);
  }

  function onTlDragEnd(e) {
    e.currentTarget.classList.remove("dragging");
    document.querySelectorAll(".tl-item").forEach(el =>
      el.classList.remove("drag-over-top", "drag-over-bottom"));
    tlDragIdx = null;
    dragSource = null;
  }

  function onTlDragOver(e, idx) {
    if (dragSource?.type !== "timeline") return;
    e.preventDefault();
    document.querySelectorAll(".tl-item").forEach(el =>
      el.classList.remove("drag-over-top", "drag-over-bottom"));
    const items = document.querySelectorAll(".tl-item");
    const rect  = items[idx].getBoundingClientRect();
    items[idx].classList.add(e.clientY < rect.top + rect.height / 2 ? "drag-over-top" : "drag-over-bottom");
  }

  function onTlDrop(e, targetIdx) {
    if (dragSource?.type !== "timeline" || tlDragIdx === null) return;
    e.preventDefault();
    e.stopPropagation();
    const items = document.querySelectorAll(".tl-item");
    const rect  = items[targetIdx]?.getBoundingClientRect();
    const insertAfter = rect && e.clientY >= rect.top + rect.height / 2;
    const [moved] = timeline.splice(tlDragIdx, 1);
    let insertAt = targetIdx;
    if (tlDragIdx < targetIdx) insertAt--;
    if (insertAfter) insertAt++;
    insertAt = Math.max(0, Math.min(insertAt, timeline.length));
    timeline.splice(insertAt, 0, moved);
    renderTimeline();
  }

  // ── Timeline ──────────────────────────────────────────────────────────────

  function parseTime(str) {
    const m = /^(\d{1,2}):(\d{2})\s*(AM|PM)$/i.exec((str || "").trim());
    if (!m) return null;
    let h = parseInt(m[1]) % 12;
    if (m[3].toUpperCase() === "PM") h += 12;
    return h + parseInt(m[2]) / 60;
  }

  function suggestTime() {
    if (!timeline.length) return "7:00 PM";
    const last = parseTime(timeline[timeline.length - 1].time);
    if (last === null) return "";
    let h = Math.min(Math.floor(last) + 1, 23);
    const period = h >= 12 ? "PM" : "AM";
    const disp = (h % 12) || 12;
    return `${disp}:00 ${period}`;
  }

  function syncTimelineState() {
    document.querySelectorAll(".tl-item").forEach((el, i) => {
      if (!timeline[i]) return;
      const t = el.querySelector(".tl-time");
      const n = el.querySelector(".tl-notes");
      const b = el.querySelector(".tl-book");
      if (t) timeline[i].time  = t.value;
      if (n) timeline[i].notes = n.value;
      if (b) timeline[i].booking_url = b.value.trim();
    });
  }

  function updateSuggestions() {
    // Cost: sum of per-person midpoints × 2 people, ±25%
    const costEl = document.getElementById("cost-suggest");
    const durEl  = document.getElementById("duration-suggest");
    if (!timeline.length) { costEl.style.display = "none"; durEl.style.display = "none"; return; }

    const uniq = [...new Map(timeline.map(s => [s.location.id, s.location])).values()];
    let per = uniq.reduce((sum, l) => sum + (PRICE_PER_PERSON[l.price_range] ?? 20), 0);
    const total = per * 2;
    if (total === 0) {
      costEl.innerHTML = `Suggested: <b>Free</b> <button class="apply-btn" onclick="Admin.applySuggestion('cost','Free')">apply</button>`;
    } else {
      const lo = Math.round(total * 0.75 / 5) * 5, hi = Math.round(total * 1.25 / 5) * 5;
      costEl.innerHTML = `Suggested: <b>$${lo}–$${hi}</b> <button class="apply-btn" onclick="Admin.applySuggestion('cost','$${lo}–$${hi}')">apply</button>`;
    }
    costEl.style.display = "block";

    const times = timeline.map(s => parseTime(s.time)).filter(t => t !== null);
    if (times.length >= 1) {
      const span = times.length > 1 ? Math.max(...times) - Math.min(...times) : 0;
      const hours = Math.max(1, Math.round((span + 1.5) * 2) / 2); // +90 min for the last stop
      const label = hours >= 7 ? `Full day (${hours} hrs)` : `${hours} hrs`;
      durEl.innerHTML = `Suggested: <b>${label}</b> <button class="apply-btn" onclick="Admin.applySuggestion('duration','${label}', ${hours})">apply</button>`;
      durEl.style.display = "block";
      durEl.dataset.hours = hours;
    } else {
      durEl.style.display = "none";
    }
  }

  let suggestedHours = null;
  function applySuggestion(kind, value, hours) {
    if (kind === "cost")     document.getElementById("pkg-cost").value = value;
    if (kind === "duration") { document.getElementById("pkg-duration").value = value; suggestedHours = hours; }
  }

  function renderTimeline() {
    const zone = document.getElementById("timeline-drop-zone");
    let wrap = zone.querySelector(".timeline-items");
    const ph = document.getElementById("drop-placeholder");

    if (!timeline.length) {
      if (wrap) wrap.remove();
      if (ph) { ph.classList.remove("hidden"); if (!ph.parentElement) zone.appendChild(ph); }
      updateSuggestions();
      return;
    }
    if (ph) ph.classList.add("hidden");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "timeline-items";
      zone.appendChild(wrap);
    }
    wrap.innerHTML = "";

    timeline.forEach((step, i) => {
      const loc = step.location;
      const item = document.createElement("div");
      item.className = "tl-item";
      item.draggable = true;
      item.dataset.idx = i;
      item.innerHTML = `
        <div class="tl-handle" title="Drag to reorder">⠿</div>
        <div class="tl-spine">
          <div class="tl-dot"></div>
          ${i < timeline.length - 1 ? '<div class="tl-line"></div>' : ""}
        </div>
        <div class="tl-content">
          <div class="tl-loc-row"><span class="tl-loc-icon">${typeIcon(loc.type)}</span><span class="tl-loc-name">${esc(loc.name)}</span></div>
          <div class="tl-fields">
            <input type="text" class="tl-time" placeholder="7:00 PM" value="${esc(step.time)}" />
            <textarea class="tl-notes" placeholder="Notes for this stop…" rows="1">${esc(step.notes)}</textarea>
          </div>
          <input type="text" class="tl-book" placeholder="🎟 Reservation / tickets URL (optional)" value="${esc(step.booking_url || "")}" />
        </div>
        <button class="tl-remove" onclick="Admin.removeTimelineItem(${i})" title="Remove">✕</button>
      `;
      item.addEventListener("dragstart", e => onTlDragStart(e, i));
      item.addEventListener("dragend",   e => onTlDragEnd(e));
      item.addEventListener("dragover",  e => onTlDragOver(e, i));
      item.addEventListener("drop",      e => { syncTimelineState(); onTlDrop(e, i); });
      const timeInput = item.querySelector(".tl-time");
      timeInput.addEventListener("change", () => { syncTimelineState(); updateSuggestions(); });
      const ta = item.querySelector(".tl-notes");
      ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = ta.scrollHeight + "px"; });
      wrap.appendChild(item);
    });
    updateSuggestions();
  }

  function removeTimelineItem(idx) {
    syncTimelineState();
    timeline.splice(idx, 1);
    renderTimeline();
  }

  // ── Package save / edit ───────────────────────────────────────────────────

  function getSeasons() {
    return [...document.querySelectorAll("#pkg-seasons input:checked")].map(c => c.value);
  }
  function setSeasons(seasons) {
    document.querySelectorAll("#pkg-seasons input").forEach(c => {
      c.checked = (seasons || []).includes(c.value);
    });
  }

  async function savePackage(publish) {
    syncTimelineState();
    const title = document.getElementById("pkg-title").value.trim();
    if (!title) { toast("Package title is required", true); return; }
    if (!timeline.length) { toast("Add at least one venue to the timeline", true); return; }

    const editingId = document.getElementById("pkg-editing-id").value;
    const durText = document.getElementById("pkg-duration").value.trim();
    const durMatch = /([\d.]+)/.exec(durText);
    const payload = {
      title,
      category:       document.getElementById("pkg-category").value,
      setting:        document.getElementById("pkg-setting").value,
      tagline:        document.getElementById("pkg-tagline").value.trim(),
      description:    document.getElementById("pkg-description").value.trim(),
      cost_estimate:  document.getElementById("pkg-cost").value.trim(),
      duration:       durText,
      duration_hours: suggestedHours ?? (durMatch ? parseFloat(durMatch[1]) : null),
      image_url:      document.getElementById("pkg-image").value.trim(),
      video_url:      document.getElementById("pkg-video").value.trim(),
      seasons:        getSeasons(),
      prep:           document.getElementById("pkg-prep").value.split("\n").map(s => s.trim()).filter(Boolean),
      published:      publish,
      timeline: timeline.map(step => ({
        location_id: step.location.id,
        time:  step.time,
        notes: step.notes,
        booking_url: step.booking_url || "",
      })),
    };
    try {
      if (editingId) {
        await api(`/packages/${editingId}`, { method: "PUT", body: payload });
        toast(publish ? "Package updated & published ✓" : "Draft saved ✓");
      } else {
        await api("/packages", { method: "POST", body: payload });
        toast(publish ? "Package published ✓" : "Draft saved ✓");
      }
      resetBuilder();
      switchTab("packages");
    } catch (e) {
      toast("Save failed: " + e.message, true);
    }
  }

  function resetBuilder() {
    timeline = [];
    suggestedHours = null;
    renderTimeline();
    document.getElementById("pkg-editing-id").value = "";
    document.getElementById("builder-heading").textContent = "New Package";
    ["pkg-title","pkg-tagline","pkg-description","pkg-cost","pkg-duration","pkg-image","pkg-video","pkg-prep"]
      .forEach(id => { document.getElementById(id).value = ""; });
    document.getElementById("video-check").style.display = "none";
    document.getElementById("pkg-category").value = "romantic";
    document.getElementById("pkg-setting").value = "mixed";
    setSeasons([]);
  }

  function loadPackageIntoBuilder(pkg) {
    switchTab("builder");
    renderLibrary();
    document.getElementById("pkg-editing-id").value = pkg.id || "";
    document.getElementById("builder-heading").textContent = pkg.id ? `Editing: ${pkg.title}` : "New Package (AI draft)";
    document.getElementById("pkg-title").value       = pkg.title || "";
    document.getElementById("pkg-category").value    = pkg.category || "romantic";
    document.getElementById("pkg-setting").value     = pkg.setting || "mixed";
    document.getElementById("pkg-tagline").value     = pkg.tagline || "";
    document.getElementById("pkg-description").value = pkg.description || "";
    document.getElementById("pkg-cost").value        = pkg.cost_estimate || "";
    document.getElementById("pkg-duration").value    = pkg.duration || "";
    document.getElementById("pkg-image").value       = pkg.image_url || "";
    document.getElementById("pkg-video").value       = pkg.video_url || "";
    checkVideoLength();
    document.getElementById("pkg-prep").value        = (pkg.prep || []).join("\n");
    setSeasons(pkg.seasons || []);
    suggestedHours = pkg.duration_hours ?? null;
    timeline = (pkg.timeline || []).map(step => ({
      location: step.location || allLocations.find(l => l.id === step.location_id) ||
                { id: step.location_id, name: "Unknown", type: "other" },
      time:  step.time  || "",
      notes: step.notes || "",
      booking_url: step.booking_url || "",
    }));
    renderTimeline();
  }

  async function editPackage(id) {
    loadPackageIntoBuilder(await api(`/packages/${id}`));
  }

  function checkVideoLength() {
    const url = document.getElementById("pkg-video").value.trim();
    const out = document.getElementById("video-check");
    if (!url) { out.style.display = "none"; return; }
    out.style.display = "block";
    if (/(instagram\.com|tiktok\.com|youtube\.com|youtu\.be|facebook\.com|fb\.watch)/i.test(url)) {
      out.innerHTML = `⚠️ <b style="color:var(--red-bright)">Social media links can't play here.</b> ` +
        `Ask the influencer for the raw clip file (standard in partner deals) or download your ` +
        `own post, then use the <b>⬆ Upload</b> button.`;
      return;
    }
    out.textContent = "Checking clip…";
    const v = document.createElement("video");
    v.preload = "metadata";
    v.onloadedmetadata = () => {
      const secs = Math.round(v.duration);
      if (secs > 31) {
        out.innerHTML = `⚠️ <b style="color:var(--red-bright)">This clip is ${secs}s — reels must be 30 seconds or less.</b> Trim it before publishing.`;
      } else {
        out.innerHTML = `✓ Clip loads — ${secs}s, within the 30s limit.`;
      }
    };
    v.onerror = () => { out.textContent = "⚠️ Couldn't load that URL as a video — double-check it's a direct .mp4 link."; };
    v.src = url;
  }

  async function uploadVideo(input) {
    const file = input.files?.[0];
    if (!file) return;
    input.value = "";
    if (file.size > 80 * 1024 * 1024) { toast("File too large — 80MB max", true); return; }
    const out = document.getElementById("video-check");
    out.style.display = "block";
    out.textContent = `Uploading ${file.name} (${(file.size / 1048576).toFixed(1)}MB)…`;
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(API + "/upload", { method: "POST", body: form, credentials: "same-origin" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Upload failed");
      document.getElementById("pkg-video").value = data.url;
      toast("Clip uploaded ✓");
      checkVideoLength();
    } catch (e) {
      out.textContent = "";
      out.style.display = "none";
      toast("Upload failed: " + e.message, true);
    }
  }

  // ── Customer preview ──────────────────────────────────────────────────────

  function openPreview() {
    syncTimelineState();
    const val = id => document.getElementById(id).value.trim();
    const catMap = { romantic: "🌹 Romantic", fancy: "✨ Fancy", adventure: "🧗 Adventure",
                     "day-trip": "🚗 Day Trip", "kid-friendly": "🎠 Kid Friendly", free: "💚 Free" };
    const video = val("pkg-video");
    const image = val("pkg-image");
    const media = video
      ? `<video class="pv-media" src="${esc(video)}"${image ? ` poster="${esc(image)}"` : ""} autoplay muted loop playsinline></video>`
      : image ? `<img class="pv-media" src="${esc(image)}" onerror="this.remove()" />` : "";
    const prep = val("pkg-prep").split("\n").map(s => s.trim()).filter(Boolean);

    document.getElementById("preview-body").innerHTML = `
      <div class="pv-slide">
        ${media}
        <div class="pv-shade"></div>
        ${video ? `<span class="pv-live">▶ Reel</span>` : ""}
        <div class="pv-content">
          <span class="pv-badge">${catMap[document.getElementById("pkg-category").value] || ""}</span>
          <div class="pv-title">${esc(val("pkg-title") || "Untitled package")}</div>
          <div class="pv-tagline">${esc(val("pkg-tagline"))}</div>
          <div class="pv-meta">⏱ ${esc(val("pkg-duration") || "—")} &nbsp; 💰 ${esc(val("pkg-cost") || "—")} &nbsp; 📍 ${timeline.length} stops</div>
        </div>
      </div>
      ${prep.length ? `<div class="pv-section"><b>Before You Go</b><ul>${prep.map(p => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
      <div class="pv-section"><b>Date Timeline</b>
        ${timeline.length ? timeline.map((s, i) => `
          <div class="pv-step">
            <span class="pv-step-num">${i + 1}</span>
            <div>
              <div class="pv-step-title">${esc(s.time || "")} — ${esc(s.location.name)}</div>
              ${s.notes ? `<div class="pv-step-notes">${esc(s.notes)}</div>` : ""}
              ${s.booking_url ? `<div class="pv-step-book">🎟 Reserve link attached</div>` : ""}
            </div>
          </div>`).join("") : `<p class="dash-empty">No stops yet — drag venues into the timeline.</p>`}
      </div>`;
    document.getElementById("preview-modal").classList.add("open");
  }

  function closePreview() {
    document.getElementById("preview-modal").classList.remove("open");
    document.getElementById("preview-body").querySelector("video")?.pause();
  }

  // ── Research with Claude ──────────────────────────────────────────────────

  async function runResearch() {
    const q = document.getElementById("research-q").value.trim();
    if (!q) return;
    const btn = document.getElementById("research-btn");
    const out = document.getElementById("research-out");
    btn.disabled = true;
    btn.innerHTML = '<span class="ai-spinner"></span>';
    out.style.display = "block";
    out.innerHTML = '<div class="ai-loading"><span class="ai-spinner"></span> Claude is searching the web…</div>';
    try {
      const data = await api("/ai/research", { method: "POST", body: { question: q } });
      out.innerHTML = _renderMarkdown(data.content || "");
    } catch (e) {
      out.innerHTML = `<p class="ai-error">Error: ${esc(e.message)}</p>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "Search";
    }
  }

  // ── AI draft ──────────────────────────────────────────────────────────────

  function openAiDraft()  { document.getElementById("ai-draft-modal").classList.add("open"); }
  function closeAiDraft() { document.getElementById("ai-draft-modal").classList.remove("open"); }

  async function runAiDraft() {
    const btn = document.getElementById("draft-go-btn");
    btn.disabled = true;
    btn.innerHTML = '<span class="ai-spinner"></span> Drafting…';
    try {
      const draft = await api("/ai/suggest-package", { method: "POST", body: {
        category: document.getElementById("draft-category").value,
        budget:   document.getElementById("draft-budget").value.trim(),
        vibe:     document.getElementById("draft-vibe").value.trim(),
      }});
      closeAiDraft();
      loadPackageIntoBuilder(draft);
      toast("Draft loaded — review, tweak, then save ✓");
    } catch (e) {
      toast("AI error: " + e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Draft It";
    }
  }

  // ── Packages tab ──────────────────────────────────────────────────────────

  const SEASON_ICONS = { spring: "🌸", summer: "☀️", fall: "🍂", winter: "❄️" };

  async function loadPackagesTab() {
    const pkgs = await api("/packages");
    const list = document.getElementById("packages-list");
    const navCount = document.getElementById("nav-pkg-count");
    if (navCount) navCount.textContent = pkgs.length;

    if (!pkgs.length) {
      list.innerHTML = `<p class="empty-state">No packages yet. <button onclick="Admin.switchTab('builder')" class="link-btn">Build one →</button></p>`;
      return;
    }
    list.innerHTML = pkgs.map(p => `
      <div class="pkg-row">
        <div class="pkg-row-indicator ${p.published ? "published" : "draft"}"></div>
        <div class="pkg-row-body">
          <div class="pkg-row-title">${esc(p.title)}
            ${(p.seasons||[]).map(s => `<span title="${s}">${SEASON_ICONS[s]||""}</span>`).join("")}
          </div>
          <div class="pkg-row-meta">
            ${catLabel(p.category)} · ${p.duration || "—"} · ${p.cost_estimate || "—"} ·
            ${p.timeline?.length || 0} stops${p.author_name ? " · by " + esc(p.author_name) : ""}
          </div>
        </div>
        <span class="status-pill ${p.published ? "published" : "draft"}">${p.published ? "Published" : "Draft"}</span>
        <div class="pkg-row-actions">
          <button class="btn-outline btn-sm" onclick="Admin.editPackage(${p.id})">Edit</button>
          <button class="btn-ghost btn-sm" onclick="Admin.duplicatePackage(${p.id})">Duplicate</button>
          <button class="btn-ghost btn-sm" onclick="Admin.togglePublish(${p.id}, ${p.published})">
            ${p.published ? "Unpublish" : "Publish"}
          </button>
          <button class="btn-icon danger" onclick="Admin.deletePackage(${p.id})" title="Delete">🗑</button>
        </div>
      </div>
    `).join("");
  }

  async function duplicatePackage(id) {
    const copy = await api(`/packages/${id}/duplicate`, { method: "POST" });
    toast("Package duplicated as draft ✓");
    loadPackageIntoBuilder(copy);
  }

  async function togglePublish(id, currently) {
    const pkg = await api(`/packages/${id}`);
    try {
      await api(`/packages/${id}`, {
        method: "PUT",
        body: { ...pkg,
          timeline: (pkg.timeline||[]).map(s => ({
            location_id: s.location?.id || s.location_id, time: s.time, notes: s.notes })),
          published: !currently },
      });
      toast(currently ? "Package unpublished" : "Package published ✓");
    } catch (e) { toast(e.message, true); }
    loadPackagesTab();
  }

  async function deletePackage(id) {
    if (!confirm("Delete this package? This cannot be undone.")) return;
    try {
      await api(`/packages/${id}`, { method: "DELETE" });
      toast("Package deleted");
    } catch (e) { toast(e.message, true); }
    loadPackagesTab();
  }

  // ── Team tab (admin) ──────────────────────────────────────────────────────

  const ROLE_LABELS = { admin: "Admin", designer: "Designer", customer: "Customer" };

  async function loadUsersTab() {
    const q = (document.getElementById("user-search")?.value || "").trim();
    const users = await api("/users" + (q ? "?q=" + encodeURIComponent(q) : ""));
    const list = document.getElementById("users-list");
    list.innerHTML = users.map(u => `
      <div class="user-row ${u.active ? "" : "inactive"}">
        <div class="user-avatar">${esc((u.name || "?")[0].toUpperCase())}</div>
        <div class="user-body">
          <div class="user-name">${esc(u.name)} ${u.id === me.id ? '<span class="you-badge">you</span>' : ""}</div>
          <div class="user-meta">${esc(u.email)}${u.couple_id ? " · 💑 coupled" : ""}${u.plan ? " · " + esc(u.plan) : ""}</div>
        </div>
        <span class="role-pill role-${u.role}">${ROLE_LABELS[u.role] || u.role}</span>
        <span class="status-pill ${u.active ? "published" : "draft"}">${u.active ? "Active" : "Deactivated"}</span>
        <div class="pkg-row-actions">
          <button class="btn-outline btn-sm" onclick="Admin.openUserModal(${u.id})">Edit</button>
          ${u.id !== me.id ? `<button class="btn-ghost btn-sm" onclick="Admin.toggleUserActive(${u.id}, ${u.active})">${u.active ? "Deactivate" : "Reactivate"}</button>` : ""}
        </div>
      </div>
    `).join("");
    Admin._users = users;
  }

  function openUserModal(id = null) {
    document.getElementById("user-editing-id").value = id || "";
    document.getElementById("user-modal-title").textContent = id ? "Edit Team Member" : "Add Team Member";
    const u = id ? (Admin._users || []).find(x => x.id === id) : null;
    document.getElementById("user-name").value  = u?.name || "";
    document.getElementById("user-email").value = u?.email || "";
    document.getElementById("user-email").disabled = !!id;
    document.getElementById("user-password").value = "";
    document.getElementById("user-password").placeholder = id ? "Leave blank to keep current password" : "Temporary password (6+ chars)";
    document.getElementById("user-role").value = u?.role || "designer";
    document.getElementById("user-plan").value = u?.plan || "free";
    document.getElementById("user-modal").classList.add("open");
  }
  function closeUserModal() { document.getElementById("user-modal").classList.remove("open"); }

  async function saveUser() {
    const id = document.getElementById("user-editing-id").value;
    const body = {
      name:     document.getElementById("user-name").value.trim(),
      email:    document.getElementById("user-email").value.trim(),
      password: document.getElementById("user-password").value,
      role:     document.getElementById("user-role").value,
      plan:     document.getElementById("user-plan").value,
    };
    try {
      if (id) {
        if (!body.password) delete body.password;
        await api(`/users/${id}`, { method: "PUT", body });
        toast("Team member updated ✓");
      } else {
        await api("/users", { method: "POST", body });
        toast("Team member added ✓");
      }
      closeUserModal();
      loadUsersTab();
    } catch (e) { toast(e.message, true); }
  }

  async function toggleUserActive(id, currently) {
    try {
      await api(`/users/${id}`, { method: "PUT", body: { active: !currently } });
      toast(currently ? "Account deactivated" : "Account reactivated");
      loadUsersTab();
    } catch (e) { toast(e.message, true); }
  }

  // ── Helpers ───────────────────────────────────────────────────────────────

  function catLabel(cat) {
    const map = { romantic: "🌹 Romantic", fancy: "✨ Fancy", adventure: "🧗 Adventure",
                  "day-trip": "🚗 Day Trip", "kid-friendly": "🎠 Kid Friendly", free: "💚 Free" };
    return map[cat] || cat;
  }

  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
  }

  let toastTimer;
  function toast(msg, isError = false) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.className = "toast" + (isError ? " error" : "");
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
  }

  // ── Init ──────────────────────────────────────────────────────────────────

  async function init() {
    try {
      const { user } = await fetch(API + "/auth/me", { credentials: "same-origin" }).then(r => r.json());
      if (user && (user.role === "admin" || user.role === "designer")) {
        me = user;
        afterAuth();
      } else {
        showLogin();
      }
    } catch {
      showLogin();
    }
  }

  document.addEventListener("DOMContentLoaded", init);

  return {
    doLogin, doLogout, switchTab,
    openLocationModal, closeLocationModal, saveLocation, deleteLocation,
    filterLocations, filterLibrary, autoGeocode,
    venueSearchInput, hideVenueSuggest, pickVenue,
    onLibDragStart, onLibDragEnd, handleLibraryDrop,
    onTlDragStart, onTlDragEnd, onTlDragOver, onTlDrop,
    removeTimelineItem, savePackage, resetBuilder, applySuggestion, checkVideoLength,
    uploadVideo, openPreview, closePreview,
    editPackage, togglePublish, deletePackage, duplicatePackage,
    loadLocations, toast,
    aiComplete, selectPhoto, deepDive,
    openAiDraft, closeAiDraft, runAiDraft, runResearch,
    openUserModal, closeUserModal, saveUser, toggleUserActive, loadUsersTab,
  };
})();
