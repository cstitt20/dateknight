const AiMode = (() => {
  function esc(str) {
    return String(str ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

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

  function renderMessages(messages) {
    const log = document.getElementById("aimode-log");
    log.innerHTML = (messages || []).map(m =>
      `<div class="aimode-msg ${m.role === "user" ? "user" : ""}">${esc(m.content)}</div>`
    ).join("") || `<p class="empty-state">Ask AI Mode to search venues, draft a date, or review site content.</p>`;
    log.scrollTop = log.scrollHeight;
  }

  function renderProposals(proposals) {
    const box = document.getElementById("aimode-proposals");
    box.innerHTML = (proposals || []).map(p => `
      <div class="aimode-proposal">
        <b>${esc(p.tool_name)}</b>
        <pre>${esc(JSON.stringify(p.payload, null, 2))}</pre>
        ${p.needs_confirmation ? `<label><input type="checkbox" id="aimode-confirm-${p.id}" /> I confirm this ${p.tool_name.startsWith("delete") || p.tool_name.startsWith("revoke") ? "delete" : "publish"}</label>` : ""}
        <div class="intake-actions">
          <button class="btn-ghost" onclick="AiMode.reject(${p.id})">Reject</button>
          <button class="btn-primary" onclick="AiMode.approve(${p.id}, ${p.needs_confirmation ? "true" : "false"})">Approve</button>
        </div>
      </div>`).join("") || `<p class="empty-state">No proposed changes.</p>`;
  }

  async function onShow() {
    const banner = document.getElementById("aimode-banner");
    try {
      const status = await api("/ai/mode/status");
      if (!status.ai_available) {
        banner.style.display = "block";
        banner.textContent = status.missing_key_message;
      } else {
        banner.style.display = "none";
      }
      const hist = await api("/ai/mode/history");
      renderMessages(hist.messages);
      renderProposals(hist.proposals);
      const auditWrap = document.getElementById("aimode-audit-wrap");
      try {
        const audit = await api("/ai/mode/audit");
        auditWrap.style.display = "block";
        document.getElementById("aimode-audit").innerHTML = audit.slice(0, 12).map(a =>
          `<div class="user-meta">${esc(a.action)} · ${esc(a.user_name || "")}</div>`
        ).join("") || `<p class="empty-state">No applied AI changes yet.</p>`;
      } catch {
        auditWrap.style.display = "none";
      }
    } catch (e) {
      banner.style.display = "block";
      banner.textContent = e.message;
    }
  }

  async function send() {
    const input = document.getElementById("aimode-input");
    const message = input.value.trim();
    if (!message) return;
    const btn = document.getElementById("aimode-send");
    btn.disabled = true;
    try {
      await api("/ai/mode/chat", { method: "POST", body: { message } });
      input.value = "";
      await onShow();
    } catch (e) {
      const banner = document.getElementById("aimode-banner");
      banner.style.display = "block";
      banner.textContent = e.message;
      const log = document.getElementById("aimode-log");
      log.innerHTML += `<div class="aimode-msg user">${esc(message)}</div><div class="aimode-msg">${esc(e.message)}</div>`;
    } finally {
      btn.disabled = false;
    }
  }

  async function approve(id, needsConfirm) {
    const confirm = !needsConfirm || document.getElementById("aimode-confirm-" + id)?.checked;
    try {
      await api(`/ai/mode/proposals/${id}/approve`, { method: "POST", body: { confirm } });
      if (window.Admin && Admin.toast) Admin.toast("Change applied ✓");
      await onShow();
    } catch (e) {
      if (window.Admin && Admin.toast) Admin.toast(e.message, true);
    }
  }

  async function reject(id) {
    await api(`/ai/mode/proposals/${id}/reject`, { method: "POST", body: {} });
    await onShow();
  }

  return { onShow, send, approve, reject };
})();
window.AiMode = AiMode;
