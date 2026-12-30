const SuperAdmin = (() => {
  async function api(path, opts = {}) {
    const res = await fetch("/api" + path, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Request failed");
    return data;
  }

  function esc(str) {
    return String(str ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  async function afterAuth() {
    try {
      const status = await fetch("/api/ai/mode/status", { credentials: "same-origin" });
      document.getElementById("nav-aimode").style.display = status.ok ? "" : "none";
    } catch {
      document.getElementById("nav-aimode").style.display = "none";
    }
  }

  async function createInvite() {
    const out = document.getElementById("invite-created");
    try {
      const invite = await api("/invites", { method: "POST", body: {
        name: document.getElementById("invite-name").value.trim(),
        email: document.getElementById("invite-email").value.trim(),
        expires_hours: document.getElementById("invite-hours").value,
      }});
      const url = invite.url.startsWith("http") ? invite.url : location.origin + invite.url;
      out.innerHTML = `Copy this link: <b>${esc(url)}</b>`;
      if (window.Admin && Admin.toast) Admin.toast("Invite created ✓");
      loadInvites();
    } catch (e) {
      out.textContent = e.message;
    }
  }

  async function loadInvites() {
    const rows = await api("/invites");
    const list = document.getElementById("invites-list");
    list.innerHTML = rows.map(r => `
      <div class="user-row">
        <div class="user-body">
          <div class="user-name">${esc(r.name || r.email || "Open invite")}</div>
          <div class="user-meta">${esc(r.status)} · expires ${esc((r.expires_at || "").slice(0, 16))}</div>
          <div class="user-meta">${esc(r.url.startsWith("http") ? r.url : location.origin + r.url)}</div>
        </div>
        <span class="status-pill ${r.status === "pending" ? "published" : "draft"}">${esc(r.status)}</span>
        ${r.status === "pending" ? `<button class="btn-ghost btn-sm" onclick="SuperAdmin.revokeInvite(${r.id})">Revoke</button>` : ""}
      </div>`).join("") || `<p class="empty-state">No invites yet.</p>`;
  }

  async function revokeInvite(id) {
    await api(`/invites/${id}/revoke`, { method: "POST", body: {} });
    loadInvites();
  }

  async function loadSite() {
    const data = await api("/admin/site-content");
    document.getElementById("site-headline").value = data.hero_headline || "";
    document.getElementById("site-sub").value = data.hero_subheadline || "";
    document.getElementById("site-announce").value = data.announcement || "";
    document.getElementById("site-featured").value = (data.featured_ids || []).join(", ");
    document.getElementById("site-ai-creators").checked = !!data.ai_mode_creators;
    const audit = await api("/ai/mode/audit");
    document.getElementById("site-audit").innerHTML = audit.length
      ? audit.map(a => `<div class="user-meta">${esc(a.created_at)} · ${esc(a.user_name || "")} · ${esc(a.action)}</div>`).join("")
      : `<p class="empty-state">No AI changes applied yet.</p>`;
  }

  async function saveSite() {
    await api("/admin/site-content", { method: "PUT", body: {
      hero_headline: document.getElementById("site-headline").value.trim(),
      hero_subheadline: document.getElementById("site-sub").value.trim(),
      announcement: document.getElementById("site-announce").value.trim(),
      featured_ids: document.getElementById("site-featured").value,
      ai_mode_creators: document.getElementById("site-ai-creators").checked,
    }});
    if (window.Admin && Admin.toast) Admin.toast("Site content saved ✓");
    loadSite();
    afterAuth();
  }

  return { afterAuth, createInvite, loadInvites, revokeInvite, loadSite, saveSite };
})();
window.SuperAdmin = SuperAdmin;
