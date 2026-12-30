const App = (() => {

  const API = "/api";
  // Static demo mode (GitHub Pages): packages come from seed_packages.json,
  // account features show a friendly notice instead of calling the backend.
  const DEMO = /\.github\.io$/i.test(location.hostname);

  const CATEGORIES = [
    { id: "romantic",     label: "Romantic",     icon: "🌹" },
    { id: "fancy",        label: "Fancy",        icon: "✨" },
    { id: "adventure",    label: "Adventure",    icon: "🧗" },
    { id: "day-trip",     label: "Day Trip",     icon: "🚗" },
    { id: "kid-friendly", label: "Kid Friendly", icon: "🎠" },
    { id: "free",         label: "Free",         icon: "💚" },
  ];
  const SEASON_ICONS = { spring: "🌸", summer: "☀️", fall: "🍂", winter: "❄️" };

  // ── State ─────────────────────────────────────────────────────────────────

  let user = null;            // {id, name, partner, ...} or null
  let packages = [];
  let siteContent = null;
  const DEFAULT_HEADLINE = "Your perfect date, already planned.";
  const DEFAULT_SUB = "Curated date packages for Denver date night and Castle Rock date night. Pick a vibe, follow the steps, and enjoy the moment.";
  let savedIds = new Set();
  let currentCategory = null;
  let authMode = "login";
  let detailMap = null;

  // ── API ───────────────────────────────────────────────────────────────────

  async function api(path, opts = {}) {
    const res = await fetch(API + path, {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    if (!res.ok) {
      const text = await res.text();
      try { const j = JSON.parse(text); throw new Error(j.error || text); }
      catch (e) { if (e.message !== text) throw e; throw new Error(text); }
    }
    return res.json();
  }

  // ── Routing (hash-based, shareable) ───────────────────────────────────────

  function datePath(id) {
    const pkg = packages.find(p => p.id === id);
    const slug = (pkg?.title || "date").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "date";
    return "/date/" + id + "-" + slug;
  }

  function go(route) {
    if (!route) { location.href = "/"; return; }
    if (route.startsWith("date/")) { location.href = datePath(parseInt(route.slice(5))); return; }
    if (route === "about") { location.href = "/about"; return; }
    if (route === "join") { location.href = "/join"; return; }
    if (route === "portal") { location.href = "/portal"; return; }
    location.hash = "#/" + route;
  }
  function goBack()  { go(""); }

  function route() {
    const hash = location.hash.replace(/^#\/?/, "");
    const pathDate = location.pathname.match(/^\/date\/(\d+)/);
    if (hash.startsWith("date/")) {
      location.replace(datePath(parseInt(hash.slice(5))));
      return;
    }
    if (hash === "about") {
      location.replace("/about");
      return;
    }
    if (detailMap) { detailMap.remove(); detailMap = null; }
    if (pathDate) {
      showDetail(parseInt(pathDate[1]));
    } else if (location.pathname === "/join") {
      showView("join");
      startJoin();
    } else if (location.pathname === "/portal") {
      showView("portal");
      renderPortal();
    } else if (hash === "list") {
      showView("list"); renderList();
    } else {
      showView("home");
    }
  }

  function showView(id) {
    document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
    document.getElementById("view-" + id)?.classList.add("active");
    window.scrollTo({ top: 0 });
    document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
    if (id === "home")  document.getElementById("nav-home")?.classList.add("active");
    if (id === "about") document.getElementById("nav-about")?.classList.add("active");
    if (id === "list")  document.getElementById("nav-list")?.classList.add("active");
  }

  // ── Data ──────────────────────────────────────────────────────────────────

  async function loadPackages() {
    try {
      packages = DEMO
        ? await fetch("seed_packages.json").then(r => r.json())
        : await api("/packages?published=1");
    } catch { packages = []; }
  }

  async function loadSaves() {
    if (!user) { savedIds = new Set(); updateNavListCount(); return; }
    try {
      const saves = await api("/saves");
      savedIds = new Set(saves.map(p => p.id));
    } catch { savedIds = new Set(); }
    updateNavListCount();
  }

  function updateNavListCount() {
    const el = document.getElementById("nav-list-count");
    if (savedIds.size) { el.textContent = savedIds.size; el.style.display = ""; }
    else el.style.display = "none";
  }

  // ── Filters ───────────────────────────────────────────────────────────────

  function costMax(pkg) {
    const s = (pkg.cost_estimate || "").toLowerCase();
    if (!s) return null;
    if (s.includes("free") && !/\d/.test(s)) return 0;
    const nums = [...s.matchAll(/\$?\s*(\d+)/g)].map(m => parseInt(m[1]));
    return nums.length ? Math.max(...nums) : null;
  }

  function hoursOf(pkg) {
    if (pkg.duration_hours) return pkg.duration_hours;
    const m = /([\d.]+)/.exec(pkg.duration || "");
    return m ? parseFloat(m[1]) : null;
  }

  function filteredPackages() {
    const budget  = document.getElementById("f-budget").value;
    const setting = document.getElementById("f-setting").value;
    const length  = document.getElementById("f-length").value;
    const season  = document.getElementById("f-season").value;

    const featured = (siteContent && siteContent.featured_ids) || [];
    const ordered = featured.length
      ? [...packages].sort((a, b) => {
          const ai = featured.indexOf(a.id), bi = featured.indexOf(b.id);
          if (ai === -1 && bi === -1) return 0;
          if (ai === -1) return 1;
          if (bi === -1) return -1;
          return ai - bi;
        })
      : packages;
    return ordered.filter(p => {
      if (currentCategory && p.category !== currentCategory) return false;
      if (budget) {
        const c = costMax(p);
        if (c === null) return false;
        if (budget === "free" && c > 0) return false;
        if (budget === "low"  && (c === 0 || c >= 50)) return false;
        if (budget === "mid"  && (c < 50 || c > 150)) return false;
        if (budget === "high" && c <= 150) return false;
      }
      if (setting && p.setting && p.setting !== "mixed" && p.setting !== setting) return false;
      if (setting && !p.setting) return false;
      if (length) {
        const h = hoursOf(p);
        if (h === null) return false;
        if (length === "short" && h > 3) return false;
        if (length === "half"  && (h <= 3 || h > 6)) return false;
        if (length === "full"  && h <= 6) return false;
      }
      if (season && p.seasons?.length && !p.seasons.includes(season)) return false;
      return true;
    });
  }

  function anyFilterActive() {
    return currentCategory ||
      ["f-budget","f-setting","f-length","f-season"].some(id => document.getElementById(id).value);
  }

  function applyFilters() {
    document.getElementById("clear-filter").style.display = anyFilterActive() ? "" : "none";
    renderPackages();
  }

  function filterByCategory(catId) {
    currentCategory = currentCategory === catId ? null : catId;
    document.querySelectorAll(".cat-card").forEach(c =>
      c.classList.toggle("selected", c.dataset.cat === currentCategory));
    const cat = CATEGORIES.find(c => c.id === currentCategory);
    document.getElementById("packages-title").textContent =
      cat ? `Featured ${cat.icon} ${cat.label} Dates` : "Featured Date Packages";
    applyFilters();
    document.getElementById("packages-section").scrollIntoView({ behavior: "smooth" });
  }

  function clearFilters() {
    currentCategory = null;
    document.querySelectorAll(".cat-card").forEach(c => c.classList.remove("selected"));
    ["f-budget","f-setting","f-length","f-season"].forEach(id => document.getElementById(id).value = "");
    document.getElementById("packages-title").textContent = "Featured Date Packages";
    applyFilters();
  }

  function surpriseMe() {
    const pool = filteredPackages();
    if (!pool.length) { toast("No dates match those filters — clear them and roll again!"); return; }
    const pick = pool[Math.floor(Math.random() * pool.length)];
    go("date/" + pick.id);
  }

  // ── Render: categories & grid ─────────────────────────────────────────────

  function renderCategories() {
    document.getElementById("category-grid").innerHTML = CATEGORIES.map(cat => `
      <button class="cat-card" data-cat="${cat.id}" onclick="App.filterByCategory('${cat.id}')">
        <span class="cat-icon">${cat.icon}</span>
        <span class="cat-label">${cat.label}</span>
      </button>
    `).join("");
  }

  function pkgCard(pkg, extra = "") {
    const cat = CATEGORIES.find(c => c.id === pkg.category);
    const saved = savedIds.has(pkg.id);
    const area = pkg.timeline?.[0]?.location?.address?.split(",").slice(-2)[0]?.trim() || "Denver";
    return `
      <article class="pkg-card" onclick="App.go('date/${pkg.id}')">
        <div class="pkg-img-wrap">
          ${pkg.image_url ? `<img class="pkg-img" src="${esc(pkg.image_url)}" alt="" loading="lazy"
              onerror="this.remove()" />` : ""}
          <button class="save-heart ${saved ? "saved" : ""}" onclick="event.stopPropagation();App.toggleSave(${pkg.id}, this)"
                  title="${saved ? "Remove from Our List" : "Save to Our List"}">${saved ? "♥" : "♡"}</button>
        </div>
        <div class="pkg-body">
          <div class="pkg-badges">
            <span class="pkg-cat-badge">${cat?.icon || ""} ${cat?.label || pkg.category}</span>
            ${(pkg.seasons||[]).map(s => `<span class="pkg-season" title="${s}">${SEASON_ICONS[s]||""}</span>`).join("")}
          </div>
          <h2 class="pkg-title">${esc(pkg.title)}</h2>
          <p class="pkg-tagline">${esc(pkg.tagline || "")}</p>
          <div class="pkg-meta">
            <span>⏱ ${esc(pkg.duration || "—")}</span>
            <span>💰 ${esc(pkg.cost_estimate || "—")}</span>
            <span>📍 ${esc(area)}</span>
          </div>
          ${extra}
        </div>
      </article>`;
  }

  // ── Featured reel (one package at a time, swipeable, ≤30s video clips) ────

  let reelObserver = null;

  function reelSlide(pkg, idx) {
    const cat = CATEGORIES.find(c => c.id === pkg.category);
    const saved = savedIds.has(pkg.id);
    const media = pkg.video_url
      ? `<video class="reel-media" src="${esc(pkg.video_url)}"${pkg.image_url ? ` poster="${esc(pkg.image_url)}"` : ""}
                muted loop playsinline preload="metadata"></video>`
      : (pkg.image_url
          ? `<img class="reel-media" src="${esc(pkg.image_url)}" alt="" loading="lazy" onerror="this.remove()" />`
          : "");
    return `
      <article class="reel-slide" data-idx="${idx}" data-id="${pkg.id}">
        ${media}
        <div class="reel-shade"></div>
        ${pkg.video_url ? `<span class="reel-live">▶ Reel</span>` : ""}
        <button class="save-heart reel-heart ${saved ? "saved" : ""}"
                onclick="event.stopPropagation();App.toggleSave(${pkg.id}, this)"
                title="${saved ? "Remove from Our List" : "Save to Our List"}">${saved ? "♥" : "♡"}</button>
        <div class="reel-content">
          <div class="pkg-badges">
            <span class="reel-cat-badge">${cat?.icon || ""} ${cat?.label || pkg.category}</span>
            ${(pkg.seasons||[]).map(s => `<span class="pkg-season" title="${s}">${SEASON_ICONS[s]||""}</span>`).join("")}
          </div>
          <h3 class="reel-title">${esc(pkg.title)}</h3>
          <p class="reel-tagline">${esc(pkg.tagline || "")}</p>
          <div class="reel-meta">
            <span>⏱ ${esc(pkg.duration || "—")}</span>
            <span>💰 ${esc(pkg.cost_estimate || "—")}</span>
            <span>📍 ${pkg.timeline?.length || 0} stops</span>
          </div>
          <button class="btn-primary reel-cta" onclick="App.go('date/${pkg.id}')">See the full plan →</button>
        </div>
      </article>`;
  }

  function renderPackages() {
    const track = document.getElementById("reel-track");
    const dots  = document.getElementById("reel-dots");
    const filtered = filteredPackages();

    if (reelObserver) { reelObserver.disconnect(); reelObserver = null; }

    if (!filtered.length) {
      track.innerHTML = `<p class="empty-note" style="padding:40px">No packages match those filters.</p>`;
      dots.innerHTML = "";
      return;
    }

    track.innerHTML = filtered.map((p, i) => reelSlide(p, i)).join("");
    track.scrollLeft = 0;
    dots.innerHTML = filtered.map((p, i) =>
      `<button class="reel-dot ${i === 0 ? "active" : ""}" data-idx="${i}"
               aria-label="Go to date ${i + 1}" onclick="App.reelGo(${i})"></button>`).join("");

    // Keep clips ≤30s even if a longer file slips through
    track.querySelectorAll("video").forEach(v => {
      v.addEventListener("timeupdate", () => { if (v.currentTime > 30) v.currentTime = 0; });
    });

    // Play only the slide in view; sync the dots
    reelObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        const vid = entry.target.querySelector("video");
        if (entry.isIntersecting && entry.intersectionRatio >= 0.6) {
          if (vid) vid.play().catch(() => {});
          const idx = +entry.target.dataset.idx;
          dots.querySelectorAll(".reel-dot").forEach((d, i) =>
            d.classList.toggle("active", i === idx));
        } else if (vid) {
          vid.pause();
        }
      });
    }, { root: track, threshold: [0.6] });
    track.querySelectorAll(".reel-slide").forEach(s => reelObserver.observe(s));
  }

  function reelIndex() {
    const track = document.getElementById("reel-track");
    return track.clientWidth ? Math.round(track.scrollLeft / track.clientWidth) : 0;
  }
  function reelCount() {
    return document.querySelectorAll("#reel-track .reel-slide").length;
  }
  function reelGo(i) {
    const track = document.getElementById("reel-track");
    track.scrollTo({ left: i * track.clientWidth, behavior: "smooth" });
  }
  function reelNext() { const n = reelCount(); if (n) reelGo((reelIndex() + 1) % n); }
  function reelPrev() { const n = reelCount(); if (n) reelGo((reelIndex() - 1 + n) % n); }

  // ── Detail view ───────────────────────────────────────────────────────────

  function navLinks(loc) {
    if (!loc) return "";
    const dest = loc.lat && loc.lng ? `${loc.lat},${loc.lng}` : encodeURIComponent(loc.address || loc.name);
    const g = `https://www.google.com/maps/dir/?api=1&destination=${dest}`;
    const a = `https://maps.apple.com/?daddr=${dest}`;
    const w = loc.lat && loc.lng
      ? `https://waze.com/ul?ll=${loc.lat},${loc.lng}&navigate=yes`
      : `https://waze.com/ul?q=${encodeURIComponent(loc.address || loc.name)}&navigate=yes`;
    return `
      <span class="nav-links-row">
        <a href="${g}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Google Maps</a> ·
        <a href="${a}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Apple Maps</a> ·
        <a href="${w}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Waze</a>
      </span>`;
  }

  function fullRouteLink(stops) {
    const pts = stops.filter(s => s.location).map(s =>
      s.location.lat && s.location.lng
        ? `${s.location.lat},${s.location.lng}`
        : encodeURIComponent(s.location.address || s.location.name));
    if (pts.length < 2) return null;
    const dest = pts[pts.length - 1];
    const waypoints = pts.slice(0, -1).join("|");
    return `https://www.google.com/maps/dir/?api=1&destination=${dest}&waypoints=${waypoints}`;
  }

  async function showDetail(id) {
    showView("detail");
    let pkg = packages.find(p => p.id === id);
    if (!pkg && !DEMO) {
      try { pkg = await api(`/packages/${id}`); } catch {}
    }
    if (!pkg) {
      document.getElementById("detail-content").innerHTML =
        `<p class="empty-note">That date package doesn't exist (or isn't published yet).</p>`;
      return;
    }
    const cat = CATEGORIES.find(c => c.id === pkg.category);
    const saved = savedIds.has(pkg.id);
    const stops = pkg.timeline || [];
    const routeUrl = fullRouteLink(stops);

    const timelineHTML = stops.map((step, i) => {
      const loc = step.location;
      return `
      <div class="timeline-row">
        <div class="timeline-time">${esc(step.time || "")}</div>
        <div class="timeline-spine">
          <div class="timeline-dot">${i + 1}</div>
          ${i < stops.length - 1 ? '<div class="timeline-line"></div>' : ""}
        </div>
        <div class="timeline-content">
          <div class="timeline-step-title">${esc(loc?.name || "Stop")}</div>
          ${loc?.address ? `<div class="timeline-step-addr">📍 ${esc(loc.address)} ${navLinks(loc)}</div>` : ""}
          <div class="timeline-step-detail">${esc(step.notes || "")}</div>
          ${step.booking_url ? `<a class="book-link" href="${esc(step.booking_url)}" target="_blank" rel="noopener">🎟 Reserve / get tickets</a>` : ""}
          ${loc?.hours ? `<div class="timeline-step-hours">🕐 ${esc(loc.hours)}</div>` : ""}
        </div>
      </div>`;
    }).join("");

    const prepHTML = (pkg.prep || []).map(item => `<li>${esc(item)}</li>`).join("");

    document.getElementById("detail-content").innerHTML = `
      <div class="detail-hero">
        ${pkg.video_url
          ? `<video class="detail-hero-img" src="${esc(pkg.video_url)}"${pkg.image_url ? ` poster="${esc(pkg.image_url)}"` : ""} autoplay muted loop playsinline></video>`
          : pkg.image_url ? `<img class="detail-hero-img" src="${esc(pkg.image_url)}" alt="" onerror="this.remove()" />` : ""}
        <div class="detail-hero-overlay">
          <div class="detail-hero-text">
            <div class="detail-category">${cat?.icon || ""} ${cat?.label || ""}</div>
            <h1 class="detail-title">${esc(pkg.title)}</h1>
            <p class="detail-tagline">${esc(pkg.tagline || "")}</p>
          </div>
        </div>
      </div>

      <div class="detail-meta-bar">
        <div class="detail-meta-item"><span class="detail-meta-label">Duration</span><span class="detail-meta-value">⏱ ${esc(pkg.duration || "—")}</span></div>
        <div class="detail-meta-item"><span class="detail-meta-label">Estimated Cost</span><span class="detail-meta-value">💰 ${esc(pkg.cost_estimate || "—")}</span></div>
        <div class="detail-meta-item"><span class="detail-meta-label">Setting</span><span class="detail-meta-value">${pkg.setting === "outdoor" ? "🏔 Outdoor" : pkg.setting === "indoor" ? "🏠 Indoor" : "🏠🏔 Mixed"}</span></div>
        <div class="detail-meta-item"><span class="detail-meta-label">Best Seasons</span><span class="detail-meta-value">${(pkg.seasons||[]).length ? pkg.seasons.map(s => SEASON_ICONS[s]).join(" ") : "Year-round"}</span></div>
        <div class="detail-actions">
          <button class="btn-outline" onclick="App.toggleSave(${pkg.id})" id="detail-save-btn">${saved ? "♥ Saved" : "♡ Save to Our List"}</button>
          <button class="btn-outline" onclick="App.sharePackage(${pkg.id})">🔗 Share</button>
        </div>
      </div>

      <div class="detail-body">
        <div class="detail-main">
          <p class="detail-description">${esc(pkg.description || "")}</p>
          ${prepHTML ? `
          <div class="detail-prep">
            <h2 class="detail-section-title">Before You Go</h2>
            <ul class="prep-list">${prepHTML}</ul>
          </div>` : ""}
          <div>
            <h2 class="detail-section-title">Your Date Timeline</h2>
            <div class="timeline">${timelineHTML}</div>
          </div>
        </div>
        <div class="detail-sidebar">
          <div class="detail-map-wrap">
            <div class="detail-map-label">🗺 Route — ${stops.filter(s=>s.location).length} stops</div>
            <div id="detail-map"></div>
            ${routeUrl ? `<a class="route-btn" href="${routeUrl}" target="_blank" rel="noopener">🧭 Open full route in Google Maps</a>` : ""}
          </div>
        </div>
      </div>
    `;
    renderDetailMap(stops);
  }

  function renderDetailMap(stops) {
    const el = document.getElementById("detail-map");
    if (!el) return;
    const pts = stops.filter(s => s.location?.lat && s.location?.lng);
    if (!pts.length) {
      el.outerHTML = '<p class="empty-note" style="padding:14px">No map pins for this date yet.</p>';
      return;
    }
    detailMap = L.map("detail-map", { scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "© OpenStreetMap contributors"
    }).addTo(detailMap);
    const latlngs = [];
    pts.forEach((s, i) => {
      const ll = [s.location.lat, s.location.lng];
      latlngs.push(ll);
      const icon = L.divIcon({
        className: "num-pin",
        html: `<div class="num-pin-inner">${stops.indexOf(s) + 1}</div>`,
        iconSize: [28, 28], iconAnchor: [14, 14],
      });
      L.marker(ll, { icon }).addTo(detailMap).bindPopup(
        `<b>${esc(s.location.name)}</b><br>${esc(s.time || "")}`);
    });
    if (latlngs.length > 1) {
      L.polyline(latlngs, { color: "#e0202e", weight: 3, opacity: .7, dashArray: "6 8" }).addTo(detailMap);
      detailMap.fitBounds(L.latLngBounds(latlngs).pad(0.25));
    } else {
      detailMap.setView(latlngs[0], 13);
    }
  }

  function sharePackage(id) {
    const url = `${location.origin}${datePath(id)}`;
    if (navigator.share) {
      navigator.share({ title: "Date Knight", url }).catch(() => {});
    } else {
      navigator.clipboard.writeText(url).then(() => toast("Link copied — send it to your date ♥"));
    }
  }

  // ── Saves / Our List ──────────────────────────────────────────────────────

  async function toggleSave(id, heartEl) {
    if (DEMO) { toast("This is the demo site — saving & couples mode live in the full app ♥"); return; }
    if (!user) { openAuth("signup"); return; }
    try {
      if (savedIds.has(id)) {
        await api(`/saves/${id}`, { method: "DELETE" });
        savedIds.delete(id);
        toast("Removed from your list");
      } else {
        await api("/saves", { method: "POST", body: { package_id: id } });
        savedIds.add(id);
        toast(user.partner ? `Saved — ${user.partner} can see it too ♥` : "Saved to your list ♥");
      }
    } catch (e) { toast(e.message); return; }
    updateNavListCount();
    // refresh the list view if showing; reel hearts update in place via heartEl
    if (document.getElementById("view-list").classList.contains("active")) renderList();
    const btn = document.getElementById("detail-save-btn");
    if (btn) btn.textContent = savedIds.has(id) ? "♥ Saved" : "♡ Save to Our List";
    if (heartEl) {
      heartEl.classList.toggle("saved", savedIds.has(id));
      heartEl.textContent = savedIds.has(id) ? "♥" : "♡";
    }
  }

  async function renderList() {
    const bar = document.getElementById("couple-bar");
    const content = document.getElementById("list-content");
    if (!user) {
      bar.innerHTML = "";
      content.innerHTML = `
        <div class="list-empty">
          <p>Sign in to start saving dates — and couple up with your partner to share one list.</p>
          <button class="btn-primary" onclick="App.openAuth('signup')">Create Account</button>
        </div>`;
      return;
    }
    bar.innerHTML = user.partner
      ? `<span class="couple-status">💑 Sharing this list with <b>${esc(user.partner)}</b></span>
         <button class="btn-ghost btn-sm" onclick="App.leaveCouple()">Unlink</button>`
      : `<span class="couple-status">This list is just yours right now.</span>
         <button class="btn-outline btn-sm" onclick="App.openCouple()">💑 Couple up with your partner</button>`;

    let saves = [];
    try { saves = await api("/saves"); } catch {}
    savedIds = new Set(saves.map(p => p.id));
    updateNavListCount();
    content.innerHTML = saves.length
      ? saves.map(p => pkgCard(p, `<div class="saved-by">Saved by ${p.saved_by_me ? "you" : esc(p.saved_by)}</div>`)).join("")
      : `<div class="list-empty"><p>Nothing saved yet. Tap the ♡ on any date to add it here.</p></div>`;
  }

  // ── Auth ──────────────────────────────────────────────────────────────────

  function renderNavAuth() {
    const el = document.getElementById("nav-auth");
    const join = document.getElementById("nav-join");
    if (join) join.hidden = !!(user && user.role === "customer");
    el.innerHTML = user
      ? `${user.role === "customer" ? `<a class="nav-user" href="/portal">My portal</a>` : `<button class="nav-user" onclick="App.go('list')" title="Our List">♥ ${esc(user.name.split(" ")[0])}</button>`}
         <button class="nav-btn nav-signout" onclick="App.logout()">Sign Out</button>`
      : `<button class="btn-primary nav-signin" onclick="App.openAuth('login')">Sign In</button>`;
  }

  function openAuth(mode) {
    if (DEMO) { toast("This is the demo site — accounts live in the full app"); return; }
    setAuthMode(mode || "login");
    document.getElementById("auth-modal").classList.add("open");
  }
  function closeAuth() { document.getElementById("auth-modal").classList.remove("open"); }

  function setAuthMode(mode) {
    authMode = mode;
    document.getElementById("auth-tab-login").classList.toggle("active", mode === "login");
    document.getElementById("auth-tab-signup").classList.toggle("active", mode === "signup");
    document.getElementById("auth-name").style.display = mode === "signup" ? "" : "none";
    document.getElementById("auth-submit").textContent = mode === "signup" ? "Create Account" : "Sign In";
    document.getElementById("auth-error").textContent = "";
  }

  async function submitAuth(e) {
    e.preventDefault();
    const errEl = document.getElementById("auth-error");
    errEl.textContent = "";
    try {
      const body = {
        email: document.getElementById("auth-email").value.trim(),
        password: document.getElementById("auth-password").value,
      };
      if (authMode === "signup") body.name = document.getElementById("auth-name").value.trim();
      await api(`/auth/${authMode}`, { method: "POST", body });
      await refreshMe();
      closeAuth();
      toast(`Welcome${user ? ", " + user.name.split(" ")[0] : ""}! ♥`);
      renderPackages();
      if (document.getElementById("view-list").classList.contains("active")) renderList();
    } catch (err) {
      errEl.textContent = err.message;
    }
  }

  async function logout() {
    await api("/auth/logout", { method: "POST" });
    user = null;
    savedIds = new Set();
    renderNavAuth();
    updateNavListCount();
    renderPackages();
    go("");
  }

  async function refreshMe() {
    if (DEMO) { user = null; renderNavAuth(); updateNavListCount(); return; }
    try { user = (await api("/auth/me")).user; }
    catch { user = null; }
    renderNavAuth();
    await loadSaves();
  }

  // ── Couples ───────────────────────────────────────────────────────────────

  function openCouple()  { document.getElementById("couple-modal").classList.add("open"); }
  function closeCouple() { document.getElementById("couple-modal").classList.remove("open"); }

  async function getInviteCode() {
    try {
      const r = await api("/couple/invite", { method: "POST" });
      document.getElementById("invite-code").textContent = r.invite_code;
    } catch (e) { toast(e.message); }
  }

  async function joinCouple() {
    const code = document.getElementById("join-code").value.trim();
    const errEl = document.getElementById("couple-error");
    errEl.textContent = "";
    try {
      const r = await api("/couple/join", { method: "POST", body: { code } });
      closeCouple();
      await refreshMe();
      renderList();
      toast(r.partner ? `You're coupled up with ${r.partner} ♥` : "Joined! Waiting for your partner.");
    } catch (e) { errEl.textContent = e.message; }
  }

  async function leaveCouple() {
    if (!confirm("Unlink this partnership? Either partner can do this. Saved dates stay, and paid access from a partner ends.")) return;
    await api("/couple/leave", { method: "POST" });
    await refreshMe();
    renderList();
    if (location.pathname === "/portal") renderPortal();
  }

  // ── Helpers ───────────────────────────────────────────────────────────────

  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
  }

  let toastTimer;
  function toast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
  }

  // ── Init ──────────────────────────────────────────────────────────────────

  async function loadSiteContent() {
    if (DEMO) return;
    try {
      siteContent = await fetch("/api/site-content").then(r => r.json());
    } catch { siteContent = null; }
    if (!siteContent) return;
    const banner = document.getElementById("site-banner");
    if (banner && siteContent.announcement) {
      banner.hidden = false;
      banner.textContent = siteContent.announcement;
    }
    if (siteContent.hero_headline && siteContent.hero_headline !== DEFAULT_HEADLINE) {
      const title = document.getElementById("hero-title");
      if (title) title.textContent = siteContent.hero_headline;
    }
    if (siteContent.hero_subheadline && siteContent.hero_subheadline !== DEFAULT_SUB
        && !/Front Range/i.test(siteContent.hero_subheadline)) {
      const sub = document.getElementById("hero-sub");
      if (sub) sub.textContent = siteContent.hero_subheadline;
    }
  }

  function showJoinStep(step) {
    ["plan", "account", "onboard"].forEach(name => {
      const el = document.getElementById("join-step-" + name);
      if (el) el.hidden = name !== step;
    });
  }

  async function startJoin() {
    if (user && user.role === "customer") {
      if (user.onboarding_done) { location.href = "/portal"; return; }
      showJoinStep("onboard");
      return;
    }
    showJoinStep("plan");
    try { await api("/funnel", { method: "POST", body: { step: "join_clicked" } }); } catch {}
  }

  function joinContinue() {
    showJoinStep("account");
  }

  async function submitJoinAccount(event) {
    event.preventDefault();
    const err = document.getElementById("join-account-error");
    err.textContent = "";
    try {
      await api("/auth/signup", { method: "POST", body: {
        name: document.getElementById("join-name").value.trim(),
        email: document.getElementById("join-email").value.trim(),
        password: document.getElementById("join-password").value,
      }});
      await refreshMe();
      await api("/account", { method: "PATCH", body: {
        notify_plus: document.getElementById("join-notify-plus").checked,
        notify_date_box: document.getElementById("join-notify-box").checked,
      }});
      showJoinStep("onboard");
    } catch (e) {
      err.textContent = e.message;
    }
  }

  function selectedKinds() {
    return [...document.querySelectorAll("input[name=join-kind]:checked")].map(el => el.value);
  }

  async function submitOnboarding(event) {
    event.preventDefault();
    const err = document.getElementById("join-onboard-error");
    err.textContent = "";
    try {
      await api("/account", { method: "PATCH", body: {
        home_area: document.getElementById("join-area").value,
        date_kinds: selectedKinds(),
        budget: document.getElementById("join-budget").value,
        setting: document.getElementById("join-setting").value,
        complete_onboarding: true,
      }});
      location.href = "/portal";
    } catch (e) {
      err.textContent = e.message;
    }
  }

  function skipOnboarding() {
    location.href = "/portal";
  }

  async function renderPortal() {
    const wrap = document.getElementById("portal-content");
    if (!user) {
      wrap.innerHTML = `<p>Sign in or <a href="/join">join</a> to open your portal.</p>`;
      return;
    }
    if (user.role !== "customer") {
      wrap.innerHTML = `<p>This portal is for customer accounts. Staff tools stay in the Designer portal.</p>`;
      return;
    }
    let account = user;
    let saves = [];
    let recs = [];
    try { account = await api("/account"); } catch {}
    try { saves = await api("/saves"); } catch {}
    let recError = "";
    try { recs = await api("/recommendations"); } catch (e) { recError = e.message; }
    const kinds = account.date_kinds || [];
    wrap.innerHTML = `
      <section class="portal-card">
        <h2>Your plan</h2>
        <p>Your own plan is <strong>${esc(account.own_plan || "free")}</strong>. Effective access is <strong>${esc(account.effective_plan || "free")}</strong>${account.plan_source === "partner" ? ", from your partner " + esc(account.partner_name || "") : ", from your own plan"}.</p>
        <p>Plus ($14.99/mo) and Date Box ($39.99/mo) are coming soon. Payments are not available yet.</p>
        <label><input type="checkbox" id="portal-notify-plus" ${account.notify_plus ? "checked" : ""} /> Notify me about Plus</label>
        <label><input type="checkbox" id="portal-notify-box" ${account.notify_date_box ? "checked" : ""} /> Notify me about Date Box</label>
      </section>
      <section class="portal-card">
        <h2>Saved dates</h2>
        <p>${account.partner_name ? "Shared with " + esc(account.partner_name) : "Your list is private until you link a partner."}</p>
        <div class="package-grid">${saves.length ? saves.map(p => pkgCard(p)).join("") : "<p>Nothing saved yet.</p>"}</div>
      </section>
      <section class="portal-card">
        <h2>Recommended for you</h2>
        <div class="package-grid">${recError ? `<p>${esc(recError)}</p>` : (recs.length ? recs.map(p => pkgCard(p)).join("") : "<p>Save a preference to get recommendations.</p>")}</div>
      </section>
      <section class="portal-card">
        <h2>Partner</h2>
        <p>${account.partner_name ? "Linked with " + esc(account.partner_name) + ". One partner at a time." : "You can link one partner."}</p>
        <button class="btn-outline" type="button" onclick="App.openCouple()">${account.partner_name ? "Manage partner link" : "Invite your partner"}</button>
        ${account.partner_name ? `<button class="btn-ghost" type="button" onclick="App.leaveCouple()">Unlink partner</button>` : ""}
      </section>
      <section class="portal-card">
        <h2>Account settings</h2>
        <form id="portal-settings" class="join-form">
          <input class="field-input" id="portal-name" value="${esc(account.name || "")}" />
          <input class="field-input" id="portal-email" type="email" value="${esc(account.email || "")}" />
          <select class="field-input" id="portal-area">
            <option value="">No home area</option>
            <option value="denver" ${account.home_area === "denver" ? "selected" : ""}>Denver</option>
            <option value="castle-rock" ${account.home_area === "castle-rock" ? "selected" : ""}>Castle Rock</option>
          </select>
          <select class="field-input" id="portal-budget">
            <option value="">Any budget</option>
            <option value="free" ${account.budget === "free" ? "selected" : ""}>Free</option>
            <option value="low" ${account.budget === "low" ? "selected" : ""}>Under $50</option>
            <option value="mid" ${account.budget === "mid" ? "selected" : ""}>$50–$150</option>
            <option value="high" ${account.budget === "high" ? "selected" : ""}>$150+</option>
          </select>
          <select class="field-input" id="portal-setting">
            <option value="either">Either</option>
            <option value="indoor" ${account.setting === "indoor" ? "selected" : ""}>Indoor</option>
            <option value="outdoor" ${account.setting === "outdoor" ? "selected" : ""}>Outdoor</option>
          </select>
          <div class="join-kinds">
            ${["romantic","fancy","adventure","day-trip","kid-friendly","free"].map(k =>
              `<label><input type="checkbox" name="portal-kind" value="${k}" ${kinds.includes(k) ? "checked" : ""} /> ${k}</label>`).join("")}
          </div>
          <input class="field-input" id="portal-current" type="password" placeholder="Current password, if changing it" autocomplete="current-password" />
          <input class="field-input" id="portal-password" type="password" placeholder="New password" autocomplete="new-password" />
          <button class="btn-primary" type="submit">Save settings</button>
          <p id="portal-status" class="auth-error"></p>
        </form>
      </section>`;
    document.getElementById("portal-settings").addEventListener("submit", savePortalSettings);
  }

  async function savePortalSettings(event) {
    event.preventDefault();
    const status = document.getElementById("portal-status");
    status.textContent = "";
    const body = {
      name: document.getElementById("portal-name").value.trim(),
      email: document.getElementById("portal-email").value.trim(),
      home_area: document.getElementById("portal-area").value,
      budget: document.getElementById("portal-budget").value,
      setting: document.getElementById("portal-setting").value,
      date_kinds: [...document.querySelectorAll("input[name=portal-kind]:checked")].map(el => el.value),
      notify_plus: document.getElementById("portal-notify-plus").checked,
      notify_date_box: document.getElementById("portal-notify-box").checked,
    };
    const password = document.getElementById("portal-password").value;
    if (password) {
      body.password = password;
      body.current_password = document.getElementById("portal-current").value;
    }
    try {
      await api("/account", { method: "PATCH", body });
      await refreshMe();
      status.textContent = "Saved.";
      renderPortal();
    } catch (e) {
      status.textContent = e.message;
    }
  }

  async function init() {
    renderCategories();
    await Promise.all([loadPackages(), refreshMe(), loadSiteContent()]);
    renderPackages();
    route();
    window.addEventListener("hashchange", route);
  }

  document.addEventListener("DOMContentLoaded", init);

  return {
    go, goBack, filterByCategory, clearFilters, applyFilters, surpriseMe,
    reelGo, reelNext, reelPrev,
    toggleSave, sharePackage,
    openAuth, closeAuth, setAuthMode, submitAuth, logout,
    openCouple, closeCouple, getInviteCode, joinCouple, leaveCouple,
    joinContinue, submitJoinAccount, submitOnboarding, skipOnboarding,
  };
})();
