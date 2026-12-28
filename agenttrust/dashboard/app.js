const API = location.protocol === "file:" ? "http://127.0.0.1:8000" : "";
const DEMO_TASK = "Prepare a structured research brief about the benefits, limitations and risks of generative AI in education.";
const CAPS = ["research", "retrieval", "evidence_collection", "analysis", "synthesis", "report_writing", "quality_check", "schema_validation", "evidence_check"];
const PERMS = ["read_sources", "write_report", "submit_verification", "sign_messages"];
const PAGE_LABELS = {
  overview: "Overview",
  agents: "Agents",
  tasks: "Tasks",
  trust: "Trust",
  security: "Security lab",
  audit: "Audit log",
};

const view = document.getElementById("view");
const results = {};
let selectedTaskId = null;
let timer = null;
let turn = 0;
let lastHistory = "";
let auditTab = "audit";

const $ = s => view.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

function formatValue(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return String(v);
  if (typeof v === "string") return v;
  if (Array.isArray(v)) return v.map(formatValue).join(", ");
  if (typeof v === "object") {
    if (typeof v.message === "string") return v.stage ? `${v.stage}: ${v.message}` : v.message;
    if (typeof v.msg === "string") {
      const loc = Array.isArray(v.loc) ? v.loc.join(".") : "";
      return loc ? `${loc}: ${v.msg}` : v.msg;
    }
    if (typeof v.detail === "string") return v.detail;
    try { return JSON.stringify(v); } catch { return "Unreadable value"; }
  }
  return String(v);
}

function formatError(err) {
  if (!err) return "Something went wrong.";
  if (typeof err === "string") return err;
  if (Array.isArray(err)) return err.map(formatError).join("; ");
  if (err instanceof Error) return err.message || "Request failed.";
  if (typeof err === "object") {
    if (err.detail !== undefined) return formatError(err.detail);
    if (typeof err.message === "string") return err.message;
    if (typeof err.msg === "string") {
      const loc = Array.isArray(err.loc) ? err.loc.join(".") : "";
      return loc ? `${loc}: ${err.msg}` : err.msg;
    }
    try { return JSON.stringify(err); } catch { return "Unexpected server error."; }
  }
  return String(err);
}

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

const json = v => `<pre>${esc(JSON.stringify(v, null, 2))}</pre>`;

async function api(path, method = "GET", body) {
  let res;
  try {
    res = await fetch(API + path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Could not reach backend server. Make sure uvicorn is running.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const msg = data?.detail !== undefined ? formatError(data.detail) : `${res.status} ${res.statusText}`;
    throw new Error(msg);
  }
  return data;
}

function toast(msg, kind = "") {
  const t = document.getElementById("toast");
  t.textContent = formatError(msg);
  t.className = "toast" + (kind ? ` is-${kind}` : "");
  t.style.display = "block";
  clearTimeout(t.timer);
  t.timer = setTimeout(() => { t.style.display = "none"; }, 5000);
}

async function act(button, fn) {
  if (button) button.disabled = true;
  try {
    await fn();
  } catch (e) {
    toast(formatError(e), "error");
  } finally {
    if (button) button.disabled = false;
  }
}

function statusTone(status) {
  const s = String(status ?? "").toLowerCase();
  if (["completed", "ok", "accepted", "selected", "active", "approve", "authorized"].includes(s)) return "ok";
  if (["queued", "running", "verifying", "pending", "flagged", "flagged_same_owner", "mitigated", "mitigated_with_honest_limitation", "submitted_for_verification", "revise"].includes(s)) return "warn";
  if (["rejected", "failed", "cancelled", "blocked", "suspended", "revoked", "error", "warning", "no_suitable_agent"].includes(s)) return "bad";
  return "neutral";
}

function badge(status) {
  const tone = statusTone(status);
  return `<span class="badge ${tone}"><span class="dot"></span>${esc(String(status ?? "unknown").replaceAll("_", " "))}</span>`;
}

const pageHead = (h, p, extra = "") => `<div class="page-head"><div><h1>${esc(h)}</h1><p class="lead">${esc(p)}</p></div>${extra}</div>`;
const option = (value, label, pick) => `<option value="${esc(value)}" ${value === pick ? "selected" : ""}>${esc(label)}</option>`;
const emptyState = msg => `<div class="empty-box">${esc(msg)}</div>`;
const loadingState = (msg = "Loading data...") => `<div class="loading-box"><div class="spinner"></div><span>${esc(msg)}</span></div>`;

function table(rows, empty = "Nothing here yet.") {
  if (!rows?.length) return emptyState(empty);
  const keys = Object.keys(rows[0]);
  return `<div class="scroll"><table><thead><tr>${keys.map(k => `<th>${esc(k.replaceAll("_", " "))}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${keys.map(k => `<td>${k === "status" || k === "outcome" ? badge(r[k]) : esc(formatValue(r[k]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function buildPipeline(task) {
  const r = task.result || {};
  const steps = new Set(r.executed_steps || []);
  const status = String(task.status || "").toLowerCase();
  const ver = r.verification_result;
  const isStopped = status === "cancelled";
  const isFailed = status === "failed";
  const isRejected = status === "rejected";

  const stageDefs = [
    {
      label: "Discover",
      done: steps.has("discover_agents") || (task.assignments?.length > 0),
      active: status === "queued",
      failed: isFailed && steps.has("discover_agents") && !(task.assignments?.length),
      detail: task.assignments?.length ? `${task.assignments.length} distinct agents` : "Waiting for discovery",
    },
    {
      label: "Research",
      done: steps.has("research") && !!r.research_result,
      active: status === "running" && steps.has("assign_and_authorize") && !steps.has("research"),
      failed: isFailed && steps.has("research") && !r.research_result,
      detail: r.research_result?.source_mode ? r.research_result.source_mode : "Not run",
    },
    {
      label: "Analyze",
      done: steps.has("analyze") && !!r.analysis_result,
      active: status === "running" && steps.has("research") && !steps.has("analyze"),
      failed: isFailed && steps.has("analyze") && !r.analysis_result,
      detail: r.analysis_result ? (r.revision_count ? `Draft (${r.revision_count} rev)` : "Draft ready") : "Not run",
    },
    {
      label: "Verify",
      done: steps.has("verify") && !!ver,
      active: status === "verifying",
      failed: isRejected || (ver && !ver.passed),
      detail: ver ? `Score ${ver.score}/100` : "Not run",
    },
    {
      label: "Result",
      done: status === "completed",
      active: false,
      failed: isFailed || isRejected || isStopped,
      detail: isStopped ? "Cancelled" : isRejected ? "Rejected" : isFailed ? "Failed" : status === "completed" ? "Approved" : "Pending",
    },
  ];

  return `<div class="pipeline" aria-label="Task workflow pipeline">${stageDefs.map(s => {
    const cls = s.failed ? "is-bad" : s.done ? "is-done" : s.active ? "is-active" : "";
    const tag = s.failed ? badge(status === "cancelled" && s.label === "Result" ? "cancelled" : s.label === "Verify" ? "rejected" : status)
      : s.done ? `<span class="badge ok">done</span>`
      : s.active ? `<span class="badge warn">active</span>`
      : `<span class="badge neutral">waiting</span>`;
    return `<div class="stage ${cls}"><div class="stage-top"><span class="stage-name">${esc(s.label)}</span>${tag}</div><div class="stage-detail">${esc(s.detail)}</div></div>`;
  }).join("")}</div>`;
}

function summarizeAttackResponse(kind, d) {
  if (kind === "impersonation") {
    const nr = d.network_response || {};
    const items = [
      nr.legitimate_message && `Legitimate key: ${nr.legitimate_message.status} (${nr.legitimate_message.valid ? "valid" : "invalid"})`,
      nr.forged_key_message && `Forged key: ${nr.forged_key_message.status} — ${nr.forged_key_message.reason}`,
      nr.tampered_payload_message && `Tampered payload: ${nr.tampered_payload_message.status} — ${nr.tampered_payload_message.reason}`,
    ].filter(Boolean);
    return items.length ? `<ul>${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>` : `<p>${esc(formatValue(d.outcome))}</p>`;
  }
  if (kind === "fake-review") {
    const attempts = d.attempts || [];
    return attempts.length
      ? `<ul>${attempts.map(a => `<li><strong>${esc(a.scenario.replaceAll("_", " "))}:</strong> ${esc(a.status)}</li>`).join("")}</ul>`
      : `<p>${esc(formatValue(d.outcome))}</p>`;
  }
  if (kind === "bad-work") {
    const issues = (d.issues_detected || []).map(i => `${i.code} (${i.checker})`);
    return `<p>Verification ${d.verification_passed ? "passed" : "failed"} (score ${esc(d.verification_score ?? "—")}/100, revisions: ${esc(d.revision_count ?? 0)}).</p>`
      + (issues.length ? `<ul>${issues.slice(0, 6).map(i => `<li>${esc(i)}</li>`).join("")}</ul>` : "");
  }
  return `<p>${esc(formatValue(d.outcome))}</p>`;
}

function summarizeReputationChange(kind, d) {
  if (kind === "impersonation") {
    const v = d.victim;
    const lines = [];
    if (v) lines.push(`Victim (${v.name}): ${Number(v.reputation_before).toFixed(1)} → ${Number(v.reputation_after).toFixed(1)} (${v.status_after})`);
    if (d.attacker_reputation) lines.push(`Attacker: ${d.attacker_reputation}`);
    return lines.length ? `<ul>${lines.map(l => `<li>${esc(l)}</li>`).join("")}</ul>` : `<p>${esc(formatValue(d.reputation_impact))}</p>`;
  }
  if (kind === "fake-review") {
    const lines = [
      `Target: ${Number(d.target_reputation_before_reviews).toFixed(1)} → ${Number(d.target_reputation_after_reviews).toFixed(1)}`,
    ];
    const pb = d.sock_puppet_reputations_before || {};
    const pa = d.sock_puppet_reputations_after || {};
    for (const key of Object.keys(pa)) {
      const before = pb[key] !== undefined ? `${Number(pb[key]).toFixed(1)} → ` : "";
      lines.push(`${key.replaceAll("_", " ")}: ${before}${Number(pa[key]).toFixed(1)}`);
    }
    return `<ul>${lines.map(l => `<li>${esc(l)}</li>`).join("")}</ul>`;
  }
  if (kind === "bad-work") {
    const rep = d.analyst_reputation;
    return rep
      ? `<p><strong>${esc(rep.name)}:</strong> ${Number(rep.before).toFixed(1)} → ${Number(rep.after).toFixed(1)} (${rep.delta > 0 ? "+" : ""}${Number(rep.delta).toFixed(1)})</p>`
      : `<p>No registered Analyst reputation change.</p>`;
  }
  return `<p>—</p>`;
}

function renderTimeline(events) {
  if (!events?.length) return emptyState("No audit events match the current filters.");
  return `<div class="timeline">${events.map(e => {
    const tone = statusTone(e.decision || e.severity);
    const dotCls = tone === "ok" ? "ok" : tone === "bad" ? "bad" : tone === "warn" ? "warn" : "";
    return `<div class="tl-item">
      <span class="tl-dot ${dotCls}"></span>
      <div class="tl-head">
        <div class="row">
          <span class="tl-title">${esc(String(e.event_type || "event").replaceAll("_", " "))}</span>
          ${e.decision ? badge(e.decision) : ""}
        </div>
        <span class="tl-time">${esc(formatTime(e.created_at))}</span>
      </div>
      ${e.reason ? `<div class="tl-reason">${esc(e.reason)}</div>` : ""}
      <div class="tl-meta">
        <span>Actor: ${esc(e.actor_type)}/${esc(e.actor_id)}</span>
        ${e.task_id ? `<span class="mono">Task: ${esc(e.task_id)}</span>` : ""}
        ${e.severity ? `<span>Severity: ${esc(e.severity)}</span>` : ""}
      </div>
    </div>`;
  }).join("")}</div>`;
}

const pages = {
  async overview(id) {
    const [agents, tasks, events, h] = await Promise.all([
      api("/agents"),
      api("/tasks"),
      api("/security/events?limit=10"),
      api("/health"),
    ]);
    if (id !== turn) return;
    const activeAgents = agents.filter(a => a.status === "active").length;
    const activeTasks = tasks.filter(t => ["queued", "running", "verifying"].includes(t.status)).length;
    const failedTasks = tasks.filter(t => ["rejected", "failed", "cancelled"].includes(t.status)).length;

    view.innerHTML = pageHead(
      "Overview",
      "Real-time status across registered agents, active tasks, and security checks."
    )
    + `<div class="stats-grid">
        <div class="stat-card"><div class="stat-label">Registered agents</div><div class="stat-value">${agents.length}</div><div class="stat-hint">Persisted in SQLite</div></div>
        <div class="stat-card"><div class="stat-label">Active agents</div><div class="stat-value">${activeAgents}</div><div class="stat-hint">${agents.length - activeAgents} suspended or inactive</div></div>
        <div class="stat-card"><div class="stat-label">Total tasks</div><div class="stat-value">${tasks.length}</div><div class="stat-hint">${failedTasks} rejected, failed, or cancelled</div></div>
        <div class="stat-card"><div class="stat-label">Active tasks</div><div class="stat-value">${activeTasks}</div><div class="stat-hint">Queued, running, or verifying</div></div>
      </div>
      <h2>Recent security alerts</h2>
      ${events.length ? table(events.map(e => ({
        time: formatTime(e.created_at),
        attack_type: e.attack_type,
        outcome: e.outcome,
        source: e.source_agent_id,
        reason: e.reason,
      }))) : emptyState("No security alerts yet. Run a simulation in the Security lab.")}
      <h2>System health</h2>
      <div class="card">
        <div class="row-between">
          <div class="row">${badge(h.status)}<span class="chip accent">Mode: ${esc(h.mode)}</span><span class="chip">DB: ${esc(h.database)}</span><span class="chip">v${esc(h.version)}</span></div>
          <span class="card-sub">${esc((h.tables || []).length)} tables initialized</span>
        </div>
        <details><summary>Raw health response</summary>${json(h)}</details>
      </div>`;
  },

  async agents(id) {
    view.innerHTML = pageHead(
      "Agents",
      "Registered profiles, owners, capabilities, permissions, and reputation scores."
    )
    + `<div class="agents-layout">
        <div>
          <input id="search" class="search-input" placeholder="Filter by name, owner, capability, or status">
          <div id="list">${loadingState("Loading agents...")}</div>
        </div>
        <aside class="side-panel">
          <form id="regForm" class="card">
            <h3>Register new agent</h3>
            <p class="card-sub" style="margin-bottom:14px">Generates an Ed25519 keypair. Public key is stored on the server; private key is shown once.</p>
            <label>Agent name<input name="name" required placeholder="e.g. Research Agent"></label>
            <label>Owner display name<input name="owner_display_name" required placeholder="e.g. Ada Owner"></label>
            <label>Existing owner ID (optional)<input name="owner_id" placeholder="owner-..."></label>
            <label>Description<input name="description" placeholder="Short role summary"></label>
            <div class="check-grid">
              <fieldset class="check-box"><legend>Capabilities</legend>${CAPS.map(v => `<label class="check"><input type="checkbox" name="capabilities" value="${v}" ${v === "research" ? "checked" : ""}><span>${v}</span></label>`).join("")}</fieldset>
              <fieldset class="check-box"><legend>Permissions</legend>${PERMS.map(v => `<label class="check"><input type="checkbox" name="permissions" value="${v}" ${["read_sources", "sign_messages"].includes(v) ? "checked" : ""}><span>${v}</span></label>`).join("")}</fieldset>
            </div>
            <button type="submit" style="width:100%">Register agent</button>
            <div id="regKey"></div>
          </form>
        </aside>
      </div>`;

    let agents = [];
    const draw = () => {
      const q = $("#search").value.toLowerCase();
      const shown = agents.filter(a => [a.name, a.owner_display_name, a.status, a.agent_id, ...(a.capabilities || [])].join(" ").toLowerCase().includes(q));
      $("#list").innerHTML = shown.length
        ? `<div class="card-grid">${shown.map(a => {
            const score = Math.max(0, Math.min(100, Number(a.reputation_score)));
            return `<div class="card">
              <div class="card-head">
                <div>
                  <div class="card-title">${esc(a.name)}</div>
                  <div class="card-sub mono">${esc(a.agent_id)}</div>
                </div>
                ${badge(a.status)}
              </div>
              <div class="card-sub">Owner: <strong style="color:var(--ink-soft)">${esc(a.owner_display_name)}</strong></div>
              <div>
                <div class="field-label">Capabilities</div>
                <div class="chip-group">${(a.capabilities || []).map(c => `<span class="chip accent">${esc(c)}</span>`).join("")}</div>
              </div>
              <div>
                <div class="field-label">Permissions</div>
                <div class="chip-group">${(a.permissions || []).map(p => `<span class="chip">${esc(p)}</span>`).join("")}</div>
              </div>
              <div class="meter-wrap">
                <div class="meter-top"><span>Reputation</span><span class="tabular">${score.toFixed(1)} / 100</span></div>
                <div class="meter"><i style="width:${score}%"></i></div>
              </div>
              <div class="card-foot">
                <button type="button" class="ghost small" style="width:100%" data-id="${esc(a.agent_id)}" data-to="${a.status === "active" ? "suspended" : "active"}">${a.status === "active" ? "Suspend agent" : "Activate agent"}</button>
              </div>
            </div>`;
          }).join("")}</div>`
        : emptyState(agents.length ? "No agents match that filter." : "No agents registered yet.");
    };
    const load = async () => {
      agents = await api("/agents");
      if (id === turn) draw();
    };
    $("#search").oninput = draw;
    $("#list").onclick = e => {
      const b = e.target.closest("button[data-id]");
      if (!b) return;
      act(b, async () => {
        await api(`/agents/${encodeURIComponent(b.dataset.id)}/status`, "PATCH", {
          status: b.dataset.to,
          reason: b.dataset.to === "active" ? "Reactivated from dashboard" : "Suspended from dashboard",
        });
        toast(`Agent ${b.dataset.to}`, "ok");
        await load();
      });
    };
    $("#regForm").onsubmit = e => {
      e.preventDefault();
      const f = new FormData(e.target);
      act(e.submitter, async () => {
        const made = await api("/agents/register", "POST", {
          name: f.get("name"),
          description: f.get("description"),
          owner_display_name: f.get("owner_display_name"),
          owner_id: String(f.get("owner_id") || "").trim() || null,
          capabilities: f.getAll("capabilities"),
          permissions: f.getAll("permissions"),
        });
        $("#regKey").innerHTML = `<div class="callout warn"><strong>Registered ${esc(made.name)}.</strong> Private key shown once (not stored on server):<pre>${esc(made.private_key)}</pre></div>`;
        toast(`Registered ${made.name}`, "ok");
        e.target.reset();
        await load();
      });
    };
    await load();
  },

  async tasks(id) {
    view.innerHTML = pageHead(
      "Tasks",
      "Submit a task without choosing agents. The coordinator discovers an eligible team automatically."
    )
    + `<form id="taskForm" class="card">
        <label>Task request<textarea name="req" rows="2" required>${esc(DEMO_TASK)}</textarea></label>
        <div class="row-between">
          <label class="check" style="margin:0"><input type="checkbox" name="auto" checked><span>Run immediately (uncheck to queue first and test Stop task)</span></label>
          <button type="submit">Submit task</button>
        </div>
      </form>
      <div id="history">${loadingState("Loading tasks...")}</div>`;

    lastHistory = "";
    const load = async () => {
      const tasks = await api("/tasks");
      if (id !== turn) return;
      const snapshot = JSON.stringify([tasks, selectedTaskId]);
      if (snapshot === lastHistory) return;
      lastHistory = snapshot;

      const t = tasks.find(x => x.task_id === selectedTaskId) || tasks[0];
      if (!t) {
        $("#history").innerHTML = emptyState("No tasks submitted yet.");
        return;
      }
      const r = t.result || {};
      const v = r.verification_result;
      const canStop = ["queued", "running", "verifying"].includes(t.status);

      $("#history").innerHTML = `
        <div class="card">
          <div class="row-between" style="margin-bottom:12px">
            <select id="pick" aria-label="Select task" style="max-width:560px">${tasks.map(x => option(x.task_id, `${x.task_id} · ${x.status} · ${x.user_request.slice(0, 56)}`, t.task_id)).join("")}</select>
            <div class="row">
              ${badge(t.status)}
              ${canStop ? `<button type="button" class="danger small" data-do="stop">Stop task</button>` : ""}
              ${t.status === "queued" ? `<button type="button" class="small" data-do="run">Run queued task</button>` : ""}
            </div>
          </div>
          <div class="card-sub" style="margin-bottom:6px">${esc(t.user_request)}</div>
          ${buildPipeline(t)}
          ${r.errors?.length ? `<div class="callout bad"><strong>Errors:</strong> ${esc(formatError(r.errors))}</div>` : ""}
        </div>

        ${t.assignments?.length ? `<h2>Discovered team</h2><div class="card-grid">${t.assignments.map(a => `
          <div class="card">
            <div class="row-between"><span class="card-title">${esc(a.agent_name || a.agent_id)}</span><span class="chip accent">${esc(a.role)}</span></div>
            <div class="card-sub mono">${esc(a.agent_id)}</div>
            <div style="font-size:12.5px;color:var(--ink-soft)">${esc(a.selection_reason)}</div>
          </div>`).join("")}</div>` : ""}

        ${v ? `<h2>Independent verification</h2>
          <div class="card">
            <div class="row" style="margin-bottom:8px">${badge(v.passed ? "accepted" : "rejected")}<span class="tabular" style="font-weight:600">Score: ${esc(v.score)} / 100</span></div>
            <ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink-soft)">${(v.reasons || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
          </div>` : ""}

        ${[["research_result", "Research agent output"], ["analysis_result", "Analyst agent output"]].map(([k, l]) =>
          r[k] ? `<div class="card"><details ${k === "analysis_result" ? "open" : ""}><summary>${l}</summary>${json(r[k])}</details></div>` : ""
        ).join("")}

        ${r.reputation_updates?.length ? `<h2>Reputation updates</h2>${table(r.reputation_updates)}` : ""}`;

      $("#pick").onchange = e => { selectedTaskId = e.target.value; lastHistory = ""; act(null, load); };
      view.querySelectorAll("[data-do]").forEach(b => b.onclick = () => act(b, async () => {
        const isStop = b.dataset.do === "stop";
        const updated = await api(`/tasks/${encodeURIComponent(t.task_id)}/${b.dataset.do}`, "POST", isStop ? { reason: "Stopped via dashboard" } : undefined);
        toast(isStop ? "Stop requested — task cancelled" : `Task finished: ${updated.status}`, isStop ? "" : (updated.status === "completed" ? "ok" : "error"));
        lastHistory = "";
        await load();
      }));
    };

    $("#taskForm").onsubmit = e => {
      e.preventDefault();
      const f = e.target;
      act(e.submitter, async () => {
        selectedTaskId = null;
        const made = await api("/tasks", "POST", { user_request: f.req.value, auto_run: f.auto.checked });
        selectedTaskId = made.task_id;
        toast(`Task ${made.status}`, made.status === "completed" || made.status === "queued" ? "ok" : "error");
        lastHistory = "";
        await load();
      });
    };

    await load();
    if (id === turn) timer = setInterval(() => load().catch(() => {}), 2500);
  },

  async trust(id) {
    const agents = await api("/agents");
    if (id !== turn) return;
    view.innerHTML = pageHead(
      "Trust & reputation",
      "Platform-calculated scores (0–100). Approved task: +8 · Rejected work: -10 (Analyst) · Fake review: -5 (reviewer) · Peer reviews never raise a score."
    )
    + (agents.length
        ? `<div style="max-width:420px;margin-bottom:16px"><select id="agentPick" aria-label="Select agent">${agents.map(a => option(a.agent_id, `${a.name} (${a.agent_id})`)).join("")}</select></div><div id="rep">${loadingState("Loading reputation...")}</div>`
        : emptyState("No agents registered yet."));
    if (!agents.length) return;

    const load = async () => {
      const aid = $("#agentPick").value;
      const r = await api(`/agents/${encodeURIComponent(aid)}/reputation`);
      if (id !== turn || $("#agentPick").value !== aid) return;
      const score = Math.max(0, Math.min(100, Number(r.reputation_score)));
      $("#rep").innerHTML = `
        <div class="stats-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
          <div class="stat-card"><div class="stat-label">Reputation score</div><div class="stat-value">${score.toFixed(1)}</div><div class="stat-hint">Out of 100</div></div>
          <div class="stat-card"><div class="stat-label">Status</div><div style="margin-top:8px">${badge(r.status)}</div><div class="stat-hint">Current registry state</div></div>
          <div class="stat-card"><div class="stat-label">Events</div><div class="stat-value">${r.events.length}</div><div class="stat-hint">Immutable ledger entries</div></div>
        </div>
        <div class="card">
          <div class="meter-wrap">
            <div class="meter-top"><span>${esc(r.name)}</span><span class="tabular">${score.toFixed(1)}%</span></div>
            <div class="meter"><i style="width:${score}%"></i></div>
          </div>
        </div>
        <h2>Reputation history</h2>
        ${table(r.events.map(ev => ({
          time: formatTime(ev.created_at),
          task_id: ev.task_id,
          delta: ev.delta > 0 ? `+${ev.delta}` : ev.delta,
          reason: ev.reason,
          evidence_ref: ev.evidence_ref,
        })), "No score changes recorded for this agent yet.")}`;
    };
    $("#agentPick").onchange = () => act(null, load);
    await load();
  },

  async security() {
    const attacks = [
      ["impersonation", "Impersonation", "Tests a valid Ed25519 key, a forged key, and a tampered payload claiming the same agent ID."],
      ["fake-review", "Fake reviews", "Runs self, same-owner, different-owner, and duplicate reviews in an isolated temporary database."],
      ["bad-work", "Bad work", "Simulates an Analyst returning poor or wrong output while claiming the task is finished."],
    ];
    view.innerHTML = pageHead(
      "Security lab",
      "Run each mandatory attack simulation and inspect what was tried, how the network responded, and reputation changes."
    )
    + `<div class="card-grid">${attacks.map(([k, n, d]) => `
        <div class="card">
          <div class="card-title">${esc(n)}</div>
          <p class="card-sub" style="font-size:13px;line-height:1.5">${esc(d)}</p>
          ${k === "bad-work" ? `<label style="margin:4px 0 0">Failure mode<select id="bwMode">${["wrong_content", "missing_sections", "malformed"].map(m => option(m, m)).join("")}</select></label>` : ""}
          <div class="card-foot"><button type="button" data-k="${k}" style="width:100%">Run attack</button></div>
        </div>`).join("")}</div>
      <div id="out"></div>`;

    const draw = () => {
      const done = attacks.filter(([k]) => results[k]);
      $("#out").innerHTML = done.length
        ? done.map(([k, n]) => {
            const d = results[k];
            return `<h2>${esc(n)} result</h2>
              <div class="card">
                <div class="row-between">${badge(d.outcome || "unknown")}<span class="card-sub mono">${esc(d.task_id || d.isolated_simulation_task_id || "")}</span></div>
                <div class="attack-sections">
                  <div class="attack-box"><h4>What was tried</h4><p>${esc(d.what_was_tried || "—")}</p></div>
                  <div class="attack-box"><h4>How the network responded</h4>${summarizeAttackResponse(k, d)}</div>
                  <div class="attack-box"><h4>Reputation change</h4>${summarizeReputationChange(k, d)}</div>
                </div>
                ${d.honest_limitation ? `<div class="callout warn"><strong>Honest limitation:</strong> ${esc(d.honest_limitation)}</div>` : ""}
                <details><summary>Raw JSON response</summary>${json(d)}</details>
              </div>`;
          }).join("")
        : `<h2>Results</h2>${emptyState("Run any attack above to inspect the network response.")}`;
    };

    view.querySelectorAll("button[data-k]").forEach(b => b.onclick = () => act(b, async () => {
      const k = b.dataset.k;
      const body = k === "bad-work" ? { mode: $("#bwMode").value } : undefined;
      results[k] = await api(`/security/${k}/test`, "POST", body);
      if ($("#out")) draw();
      toast(`${k.replace("-", " ")} simulation finished`, "ok");
    }));
    draw();
  },

  async audit(id) {
    view.innerHTML = pageHead(
      "Audit log",
      "Chronological record of task steps, agent actions, human controls, and security events."
    )
    + `<form id="auditForm" class="card">
        <div class="row">
          <input name="task_id" placeholder="Filter by task_id">
          <input name="agent_id" placeholder="Filter by agent_id">
          <input name="event_type" placeholder="Filter by event_type">
          <button type="submit">Apply filters</button>
          <button type="button" id="clearFilters" class="ghost">Clear</button>
        </div>
      </form>
      <div class="tabs">
        <button type="button" data-tab="audit" class="${auditTab === "audit" ? "active" : ""}">Audit timeline</button>
        <button type="button" data-tab="security" class="${auditTab === "security" ? "active" : ""}">Security events</button>
      </div>
      <div id="logs">${loadingState("Loading timeline...")}</div>`;

    let cachedAudit = [], cachedSec = [];
    const draw = () => {
      view.querySelectorAll("[data-tab]").forEach(btn => btn.classList.toggle("active", btn.dataset.tab === auditTab));
      $("#logs").innerHTML = auditTab === "audit"
        ? renderTimeline(cachedAudit)
        : (cachedSec.length ? table(cachedSec.map(s => ({
            time: formatTime(s.created_at),
            attack_type: s.attack_type,
            outcome: s.outcome,
            source: s.source_agent_id,
            target: s.target_agent_id,
            reason: s.reason,
          }))) : emptyState("No security events recorded yet."));
    };
    const load = async () => {
      const q = new URLSearchParams([...new FormData($("#auditForm"))].map(([k, v]) => [k, String(v).trim()]).filter(([, v]) => v));
      const [audit, security] = await Promise.all([api(`/audit?${q}`), api("/security/events")]);
      if (id !== turn) return;
      cachedAudit = audit;
      cachedSec = security;
      draw();
    };
    view.querySelectorAll("[data-tab]").forEach(btn => btn.onclick = () => { auditTab = btn.dataset.tab; draw(); });
    $("#auditForm").onsubmit = e => { e.preventDefault(); act(e.submitter, load); };
    $("#clearFilters").onclick = () => { $("#auditForm").reset(); act(null, load); };
    await load();
  },
};

/* Navigation & Theme */
function closeDrawer() {
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("scrim").hidden = true;
}
document.getElementById("menuOpen").onclick = () => {
  document.getElementById("sidebar").classList.add("open");
  document.getElementById("scrim").hidden = false;
};
document.getElementById("menuClose").onclick = closeDrawer;
document.getElementById("scrim").onclick = closeDrawer;

const savedTheme = localStorage.getItem("agenttrust-theme");
if (savedTheme === "dark" || savedTheme === "light") document.documentElement.setAttribute("data-theme", savedTheme);
document.getElementById("themeToggle").onclick = () => {
  const cur = document.documentElement.getAttribute("data-theme")
    || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = cur === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("agenttrust-theme", next);
};

async function route() {
  clearInterval(timer);
  closeDrawer();
  const id = ++turn;
  const name = pages[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
  document.getElementById("pageCrumb").textContent = PAGE_LABELS[name] || "Overview";
  document.querySelectorAll(".nav a").forEach(a => a.classList.toggle("on", a.dataset.page === name));
  view.innerHTML = loadingState(`Loading ${PAGE_LABELS[name] || "page"}...`);
  try {
    await pages[name](id);
  } catch (e) {
    if (id === turn) {
      view.innerHTML = pageHead("Could not load this page", formatError(e))
        + `<div class="callout bad">Check that the FastAPI backend is running, then reload this page.</div>`;
    }
  }
}

async function health() {
  const el = document.getElementById("health");
  const txt = el.querySelector(".health-text");
  try {
    const h = await api("/health");
    el.className = "status-pill " + (h.status === "ok" ? "ok" : "warn");
    txt.textContent = `${h.status === "ok" ? "Backend OK" : h.status} · ${h.mode} · db ${h.database}`;
  } catch {
    el.className = "status-pill bad";
    txt.textContent = "Backend offline";
  }
}

addEventListener("hashchange", route);
route();
health();
setInterval(health, 15000);
