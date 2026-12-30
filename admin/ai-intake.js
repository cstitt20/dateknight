/* Date Knight — AI Intake companion UI.
   Additive to the manual Designer portal; does not replace existing tabs. */
const AiIntake = (() => {
  const API = "/api";
  const ALLOWED = ["image/png", "image/jpeg", "image/webp"];

  let files = [];          // [{file, url}]
  let draft = null;        // last extraction
  let bound = false;
  let extracting = false;

  function $(id) { return document.getElementById(id); }

  function toast(msg, isError) {
    if (window.Admin && Admin.toast) Admin.toast(msg, isError);
  }

  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function api(path, opts = {}) {
    const isForm = opts.body instanceof FormData;
    const res = await fetch(API + path, {
      credentials: "same-origin",
      ...opts,
      headers: isForm ? (opts.headers || {}) : { "Content-Type": "application/json", ...(opts.headers || {}) },
      body: isForm ? opts.body : (opts.body ? JSON.stringify(opts.body) : undefined),
    });
    if (res.status === 401) throw new Error("Please sign in");
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text }; }
    if (!res.ok) throw new Error(data.error || text || "Request failed");
    return data;
  }

  function setStatus(msg) {
    const el = $("intake-status");
    if (!msg) { el.style.display = "none"; el.textContent = ""; return; }
    el.style.display = "block";
    el.innerHTML = msg;
  }

  function setError(msg) {
    const el = $("intake-error");
    if (!msg) { el.style.display = "none"; el.textContent = ""; return; }
    el.style.display = "block";
    el.textContent = msg;
  }

  function renderPreviews() {
    const wrap = $("intake-previews");
    wrap.innerHTML = files.map((item, i) => `
      <div class="intake-thumb">
        <img src="${item.url}" alt="${esc(item.file.name)}" />
        <button type="button" title="Remove" onclick="AiIntake.removeFile(${i})">✕</button>
      </div>`).join("");
  }

  function addFiles(fileList) {
    const incoming = [...(fileList || [])];
    for (const file of incoming) {
      if (!ALLOWED.includes(file.type) && !/\.(png|jpe?g|webp)$/i.test(file.name)) {
        setError("Images must be PNG, JPG, or WebP");
        continue;
      }
      if (file.size > 5 * 1024 * 1024) {
        setError(`${file.name} is larger than 5 MB`);
        continue;
      }
      if (files.length >= 6) {
        setError("Please upload at most 6 images");
        break;
      }
      files.push({ file, url: URL.createObjectURL(file) });
    }
    renderPreviews();
  }

  function removeFile(idx) {
    const item = files[idx];
    if (item) URL.revokeObjectURL(item.url);
    files.splice(idx, 1);
    renderPreviews();
  }

  function bind() {
    if (bound) return;
    bound = true;
    const zone = $("intake-dropzone");
    const input = $("intake-file");
    zone.addEventListener("click", e => {
      if (e.target.closest("#intake-camera-btn")) return;
      input.click();
    });
    const cameraBtn = $("intake-camera-btn");
    const camera = $("intake-camera");
    if (cameraBtn && camera) {
      cameraBtn.addEventListener("click", e => { e.stopPropagation(); camera.click(); });
      camera.addEventListener("change", () => { addFiles(camera.files); camera.value = ""; });
    }
    zone.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); }
    });
    input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
    ["dragenter", "dragover"].forEach(ev => zone.addEventListener(ev, e => {
      e.preventDefault(); zone.classList.add("drag-over");
    }));
    ["dragleave", "drop"].forEach(ev => zone.addEventListener(ev, e => {
      e.preventDefault(); zone.classList.remove("drag-over");
    }));
    zone.addEventListener("drop", e => addFiles(e.dataTransfer.files));

    document.addEventListener("paste", e => {
      const panel = $("tab-intake");
      if (!panel || !panel.classList.contains("active")) return;
      const items = [...(e.clipboardData?.items || [])];
      const imageItems = items.filter(it => it.type.startsWith("image/"));
      if (imageItems.length) {
        e.preventDefault();
        addFiles(imageItems.map(it => it.getAsFile()).filter(Boolean));
        return;
      }
      const text = e.clipboardData?.getData("text") || "";
      const notes = $("intake-notes");
      if (text && document.activeElement !== notes && !notes.value.trim()) {
        notes.value = text;
      }
    });
  }

  async function onShow() {
    bind();
    try {
      const status = await api("/ai/intake/status");
      const banner = $("intake-key-banner");
      if (!status.ai_available) {
        banner.style.display = "block";
        banner.textContent = status.missing_key_message || "AI intake is unavailable — add ANTHROPIC_API_KEY.";
      } else {
        banner.style.display = "none";
      }
    } catch {
      /* status is optional; extract will still surface errors */
    }
  }

  function reset() {
    files.forEach(item => URL.revokeObjectURL(item.url));
    files = [];
    draft = null;
    renderPreviews();
    $("intake-notes").value = "";
    $("intake-url").value = "";
    $("intake-region").value = "";
    $("intake-vibe").value = "";
    $("intake-review").style.display = "none";
    setStatus("");
    setError("");
  }

  function fillReview(data) {
    draft = data;
    const pkg = data.package || {};
    $("intake-title").value = pkg.title || "";
    $("intake-category").value = pkg.category || "romantic";
    $("intake-setting").value = pkg.setting || "mixed";
    $("intake-tagline").value = pkg.tagline || "";
    $("intake-description").value = pkg.description || "";
    $("intake-cost").value = pkg.cost_estimate || "";
    $("intake-duration").value = pkg.duration || "";
    $("intake-duration-hours").value = pkg.duration_hours ?? "";
    $("intake-pkg-region").value = pkg.region || "";
    $("intake-prep").value = (pkg.prep || []).join("\n");
    document.querySelectorAll("#intake-seasons input").forEach(c => {
      c.checked = (pkg.seasons || []).includes(c.value);
    });
    renderVenues(data.venues || []);
    renderTimeline(pkg.timeline || [], data.venues || []);
    $("intake-review").style.display = "block";
  }

  function renderVenues(venues) {
    const wrap = $("intake-venues");
    if (!venues.length) {
      wrap.innerHTML = `<p class="empty-state">No venues extracted. Add notes and try again.</p>`;
      return;
    }
    wrap.innerHTML = venues.map((v, i) => {
      const match = v.match || {};
      const existing = match.status === "existing";
      const action = v.action || (existing ? "link" : "create");
      const candidates = (match.candidates || []).map(c =>
        `<option value="${c.id}" ${c.id === (v.location_id || match.location_id) ? "selected" : ""}>${esc(c.name)} (${Math.round((c.score || 0) * 100)}%)</option>`
      ).join("");
      return `
        <div class="intake-venue" data-idx="${i}">
          <div class="intake-venue-top">
            <div>
              <div class="intake-venue-name">${esc(v.name)}</div>
              <div class="intake-venue-meta">${esc(v.type || "other")}${v.address ? " · " + esc(v.address) : ""}</div>
            </div>
            <span class="intake-pill ${existing ? "existing" : "new"}">${existing ? "Existing venue" : "New venue"}</span>
          </div>
          ${existing ? `<div class="intake-venue-meta">Matched to <b>${esc(match.location_name)}</b> · ${Math.round((match.score || 0) * 100)}% similar</div>` : ""}
          <div class="intake-venue-actions">
            <label><input type="radio" name="intake-venue-action-${i}" value="link" ${action === "link" ? "checked" : ""} ${existing || candidates ? "" : "disabled"} onchange="AiIntake.syncVenueAction(${i})" /> Link existing</label>
            <label><input type="radio" name="intake-venue-action-${i}" value="create" ${action === "create" ? "checked" : ""} onchange="AiIntake.syncVenueAction(${i})" /> Create new</label>
            <label><input type="radio" name="intake-venue-action-${i}" value="skip" ${action === "skip" ? "checked" : ""} onchange="AiIntake.syncVenueAction(${i})" /> Skip</label>
          </div>
          <div class="field" id="intake-link-wrap-${i}" style="${action === "link" ? "" : "display:none"}">
            <label class="field-label">Existing venue</label>
            <select class="field-input" id="intake-link-${i}">
              ${candidates || `<option value="">No close match — pick Create new or search Venues</option>`}
            </select>
          </div>
          <div class="intake-venue-grid" id="intake-create-wrap-${i}" style="${action === "create" ? "" : "display:none"}">
            <div class="field"><label class="field-label">Name</label><input class="field-input" id="intake-v-name-${i}" value="${esc(v.name)}" /></div>
            <div class="field"><label class="field-label">Type</label>
              <select class="field-input" id="intake-v-type-${i}">
                ${["restaurant","bar","park","venue","museum","garden","shop","landmark","activity","other"].map(t =>
                  `<option value="${t}" ${v.type === t ? "selected" : ""}>${t}</option>`).join("")}
              </select>
            </div>
            <div class="field span-2"><label class="field-label">Address</label><input class="field-input" id="intake-v-address-${i}" value="${esc(v.address || "")}" /></div>
            <div class="field span-2"><label class="field-label">Description</label><textarea class="field-input field-textarea" id="intake-v-desc-${i}" rows="2">${esc(v.description || "")}</textarea></div>
            <div class="field"><label class="field-label">Price</label><input class="field-input" id="intake-v-price-${i}" value="${esc(v.price_range || "")}" /></div>
            <div class="field"><label class="field-label">Hours</label><input class="field-input" id="intake-v-hours-${i}" value="${esc(v.hours || "")}" /></div>
            <div class="field"><label class="field-label">Website</label><input class="field-input" id="intake-v-web-${i}" value="${esc(v.website || "")}" /></div>
            <div class="field"><label class="field-label">Setting</label>
              <select class="field-input" id="intake-v-setting-${i}">
                ${["indoor","outdoor","mixed"].map(s => `<option value="${s}" ${v.setting === s ? "selected" : ""}>${s}</option>`).join("")}
              </select>
            </div>
            <div class="field span-2"><label class="field-label">Tags</label><input class="field-input" id="intake-v-tags-${i}" value="${esc((v.tags || []).join(", "))}" /></div>
            <div class="field span-2"><label class="field-label">Region</label><input class="field-input" id="intake-v-region-${i}" value="${esc(v.region || "")}" /></div>
          </div>
        </div>`;
    }).join("");
  }

  function syncVenueAction(i) {
    const action = document.querySelector(`input[name="intake-venue-action-${i}"]:checked`)?.value;
    const linkWrap = $(`intake-link-wrap-${i}`);
    const createWrap = $(`intake-create-wrap-${i}`);
    if (linkWrap) linkWrap.style.display = action === "link" ? "" : "none";
    if (createWrap) createWrap.style.display = action === "create" ? "" : "none";
  }

  function renderTimeline(steps, venues) {
    const wrap = $("intake-timeline");
    if (!steps.length) {
      wrap.innerHTML = `<p class="empty-state">No timeline stops extracted.</p>`;
      return;
    }
    wrap.innerHTML = steps.map((s, i) => `
      <div class="intake-stop" data-idx="${i}">
        <div class="intake-stop-top">
          <div class="intake-venue-name">Stop ${i + 1}${s.venue_name ? " · " + esc(s.venue_name) : ""}</div>
        </div>
        <div class="intake-stop-fields">
          <input class="field-input" id="intake-t-time-${i}" placeholder="7:00 PM" value="${esc(s.time || "")}" />
          <input class="field-input" id="intake-t-dur-${i}" placeholder="90 min" value="${esc(s.duration || "")}" />
          <select class="field-input" id="intake-t-venue-${i}">
            ${venues.map((v, vi) => `<option value="${vi}" ${s.venue_index === vi ? "selected" : ""}>${esc(v.name)}</option>`).join("")}
          </select>
        </div>
        <textarea class="field-input field-textarea" id="intake-t-notes-${i}" rows="2" style="margin-top:8px">${esc(s.notes || "")}</textarea>
      </div>`).join("");
  }

  async function extract() {
    if (extracting) return;
    setError("");
    const notes = $("intake-notes").value.trim();
    const url = $("intake-url").value.trim();
    if (!files.length && !notes && !url) {
      setError("Add a screenshot, flyer photo, pasted event text, or event link");
      return;
    }
    extracting = true;
    const btn = $("intake-extract-btn");
    btn.disabled = true;
    btn.innerHTML = '<span class="ai-spinner"></span> Extracting…';
    setStatus('<span class="ai-spinner"></span> Parsing into Intake — nothing is saved yet…');
    try {
      const form = new FormData();
      files.forEach(item => form.append("images", item.file, item.file.name));
      form.append("notes", notes);
      form.append("url", url);
      form.append("region", $("intake-region").value.trim());
      form.append("vibe", $("intake-vibe").value.trim());
      const data = await api("/ai/intake/extract", { method: "POST", body: form });
      fillReview(data);
      setStatus("Staged in Intake. Review and clean the fields, then choose a save option. Venues and packages are still unchanged.");
      toast("Parsed into Intake ✓");
    } catch (e) {
      setError(e.message);
      setStatus("");
    } finally {
      extracting = false;
      btn.disabled = false;
      btn.textContent = "Parse into Intake";
    }
  }

  function collectVenues() {
    return (draft?.venues || []).map((v, i) => {
      const action = document.querySelector(`input[name="intake-venue-action-${i}"]:checked`)?.value || v.action || "create";
      const locationId = parseInt($(`intake-link-${i}`)?.value, 10) || v.location_id || v.match?.location_id || null;
      const venue = {
        name: $(`intake-v-name-${i}`)?.value.trim() || v.name,
        type: $(`intake-v-type-${i}`)?.value || v.type,
        address: $(`intake-v-address-${i}`)?.value.trim() || v.address || "",
        description: $(`intake-v-desc-${i}`)?.value.trim() || v.description || "",
        price_range: $(`intake-v-price-${i}`)?.value.trim() || v.price_range || "",
        hours: $(`intake-v-hours-${i}`)?.value.trim() || v.hours || "",
        website: $(`intake-v-web-${i}`)?.value.trim() || v.website || "",
        setting: $(`intake-v-setting-${i}`)?.value || v.setting || "mixed",
        tags: ($(`intake-v-tags-${i}`)?.value || (v.tags || []).join(",")).split(",").map(s => s.trim()).filter(Boolean),
        region: $(`intake-v-region-${i}`)?.value.trim() || v.region || "",
      };
      return { action, location_id: locationId, venue, match: v.match };
    });
  }

  function collectPackage() {
    const hoursRaw = $("intake-duration-hours").value;
    const timeline = (draft?.package?.timeline || []).map((_, i) => ({
      venue_index: parseInt($(`intake-t-venue-${i}`)?.value, 10),
      time: $(`intake-t-time-${i}`)?.value.trim() || "",
      duration: $(`intake-t-dur-${i}`)?.value.trim() || "",
      notes: $(`intake-t-notes-${i}`)?.value.trim() || "",
    }));
    return {
      title: $("intake-title").value.trim(),
      category: $("intake-category").value,
      setting: $("intake-setting").value,
      tagline: $("intake-tagline").value.trim(),
      description: $("intake-description").value.trim(),
      cost_estimate: $("intake-cost").value.trim(),
      duration: $("intake-duration").value.trim(),
      duration_hours: hoursRaw === "" ? null : parseFloat(hoursRaw),
      region: $("intake-pkg-region").value.trim(),
      seasons: [...document.querySelectorAll("#intake-seasons input:checked")].map(c => c.value),
      prep: $("intake-prep").value.split("\n").map(s => s.trim()).filter(Boolean),
      timeline,
    };
  }

  async function saveDraft(mode = "both", openDesigner = false) {
    if (!draft) { setError("Parse a source into Intake first"); return; }
    setError("");
    const buttons = [
      $("intake-save-locations-btn"),
      $("intake-save-package-btn"),
      $("intake-save-btn"),
      $("intake-save-open-btn"),
    ];
    buttons.forEach(btn => { if (btn) btn.disabled = true; });
    try {
      const result = await api("/ai/intake/save-draft", {
        method: "POST",
        body: { commit_mode: mode, package: collectPackage(), venues: collectVenues() },
      });
      if (window.Admin && Admin.loadLocations) await Admin.loadLocations();
      if (mode === "locations_only") {
        toast(`Saved ${result.created_location_ids?.length || 0} location(s) ✓`);
        if (window.Admin && Admin.switchTab) Admin.switchTab("locations");
      } else if (openDesigner && window.Admin && Admin.editPackage && result.package?.id) {
        toast("Draft package saved ✓");
        await Admin.editPackage(result.package.id);
      } else {
        toast("Draft package saved ✓");
        if (window.Admin && Admin.switchTab) Admin.switchTab("packages");
      }
    } catch (e) {
      setError(e.message);
    } finally {
      buttons.forEach(btn => { if (btn) btn.disabled = false; });
    }
  }

  document.addEventListener("DOMContentLoaded", bind);

  return { onShow, reset, extract, removeFile, syncVenueAction, saveDraft, showDraft: fillReview };
})();
window.AiIntake = AiIntake;
