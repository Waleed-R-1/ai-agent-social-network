const API = location.protocol === "file:" ? "http://127.0.0.1:8000" : "";
const TASK = "Prepare a structured research brief about the benefits, limitations and risks of generative AI in education.";
const CAPS = ["research","retrieval","evidence_collection","analysis","synthesis","report_writing","quality_check","schema_validation","evidence_check"];
const PERMS = ["read_sources","write_report","submit_verification","sign_messages"];
const view = document.getElementById("view");
const results = {};
let selected = null, timer = null, turn = 0, lastHistory = "";

const $ = s => view.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const text = v => Array.isArray(v) ? v.map(text).join(", ") : v && typeof v === "object" ? JSON.stringify(v) : v;
const json = v => `<pre>${esc(JSON.stringify(v, null, 2))}</pre>`;

async function api(path, method = "GET", body) {
  const res = await fetch(API + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(text(data?.detail) || `${res.status} ${res.statusText}`);
  return data;
}
function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.style.display = "block";
  clearTimeout(t.timer); t.timer = setTimeout(() => t.style.display = "none", 5000);
}
async function act(button, fn) {
  if (button) button.disabled = true;
  try { await fn(); } catch (e) { toast(e.message); }
  if (button) button.disabled = false;
}
function badge(status) {
  const s = String(status).toLowerCase();
  const tone = ["completed","ok","accepted","selected","active"].includes(s) ? "ok"
    : ["queued","running","verifying","flagged_same_owner","mitigated","mitigated_with_honest_limitation"].includes(s) ? "warn" : "bad";
  return `<span class="badge ${tone}">${esc(status)}</span>`;
}
function table(rows, empty = "Nothing here yet.") {
  if (!rows?.length) return `<p>${empty}</p>`;
  const keys = Object.keys(rows[0]);
  return `<div class="scroll"><table><tr>${keys.map(k => `<th>${esc(k.replaceAll("_"," "))}</th>`).join("")}</tr>${rows.map(r => `<tr>${keys.map(k => `<td>${esc(text(r[k]))}</td>`).join("")}</tr>`).join("")}</table></div>`;
}
const title = (h, p) => `<h1>${h}</h1><p>${p}</p>`;
const option = (value, label, pick) => `<option value="${esc(value)}" ${value === pick ? "selected" : ""}>${esc(label)}</option>`;

const pages = {
  async overview(id) {
    const [agents, tasks, events, health] = await Promise.all([api("/agents"), api("/tasks"), api("/security/events?limit=10"), api("/health")]);
    if (id !== turn) return;
    const stat = (n, l) => `<div><b>${n}</b><span>${l}</span></div>`;
    view.innerHTML = title("Trust is earned by verified work", "Agents discover each other, work together and answer for the results.")
      + `<div class="stats">${stat(agents.length,"Registered agents")}${stat(agents.filter(a => a.status === "active").length,"Active agents")}${stat(tasks.length,"Total tasks")}${stat(tasks.filter(t => ["queued","running","verifying"].includes(t.status)).length,"Active tasks")}</div>`
      + `<h2>Recent security alerts</h2>${table(events, "No security events yet. Run an attack in the Security lab.")}<h2>System health</h2><div class="card">${json(health)}</div>`;
  },

  async agents(id) {
    view.innerHTML = title("Agents", "Who is registered, who owns them and what they may do.")
      + `<input id="search" placeholder="Filter by name, owner, capability or status"><div id="list"></div>
      <h2>Register a new agent</h2><form class="card">
      <label>Agent name<input name="name" required></label><label>Owner display name<input name="owner_display_name" required></label>
      <label>Existing owner ID (optional)<input name="owner_id"></label><label>Description<input name="description"></label>
      <div class="grid">${[["capabilities",CAPS,["research"]],["permissions",PERMS,["read_sources","sign_messages"]]].map(([n,all,on]) => `<div><b>${n[0].toUpperCase()+n.slice(1)}</b>${all.map(v => `<label class="check"><input type="checkbox" name="${n}" value="${v}" ${on.includes(v)?"checked":""}>${v}</label>`).join("")}</div>`).join("")}</div>
      <p></p><button>Register agent</button><div id="key"></div></form>`;
    let agents = [];
    const draw = () => {
      const q = $("#search").value.toLowerCase();
      const shown = agents.filter(a => [a.name, a.owner_display_name, a.status, ...a.capabilities].join(" ").toLowerCase().includes(q));
      $("#list").innerHTML = shown.length ? `<p></p><div class="grid">${shown.map(a => `<div class="card">
        <div class="row"><b>${esc(a.name)}</b>${badge(a.status)}</div><small>${esc(a.agent_id)}<br>Owner: ${esc(a.owner_display_name)}</small>
        <div>Can: ${esc(text(a.capabilities))}<br>Allowed: ${esc(text(a.permissions))}</div>
        <div>Reputation ${Number(a.reputation_score).toFixed(1)}<div class="meter"><i style="width:${Number(a.reputation_score)}%"></i></div></div>
        <button class="ghost" data-id="${esc(a.agent_id)}" data-to="${a.status === "active" ? "suspended" : "active"}">${a.status === "active" ? "Suspend agent" : "Activate agent"}</button></div>`).join("")}</div>` : "<p>No matching agents.</p>";
    };
    const load = async () => { agents = await api("/agents"); if (id === turn) draw(); };
    $("#search").oninput = draw;
    $("#list").onclick = e => { const b = e.target.closest("button"); if (b) act(b, async () => {
      await api(`/agents/${encodeURIComponent(b.dataset.id)}/status`, "PATCH", { status: b.dataset.to, reason: b.dataset.to === "active" ? "Reactivated from dashboard" : "Suspended from dashboard" });
      await load(); }); };
    $("form").onsubmit = e => { e.preventDefault(); const f = new FormData(e.target); act(e.submitter, async () => {
      const made = await api("/agents/register", "POST", { name: f.get("name"), description: f.get("description"), owner_display_name: f.get("owner_display_name"), owner_id: f.get("owner_id").trim() || null, capabilities: f.getAll("capabilities"), permissions: f.getAll("permissions") });
      $("#key").innerHTML = `<p class="warn">Registered ${esc(made.name)}. This private key is shown only once. Keep it out of git.</p><pre>${esc(made.private_key)}</pre>`;
      await load(); }); };
    await load();
  },

  async tasks(id) {
    view.innerHTML = title("Tasks", "Describe the work. Agents are discovered automatically.")
      + `<form class="card"><label>Task request<textarea name="req" rows="3" required>${TASK}</textarea></label>
      <label class="check"><input type="checkbox" name="auto" checked>Run immediately (uncheck to queue first and test Stop)</label><button>Submit task</button></form><div id="history"></div>`;
    lastHistory = "";
    const load = async () => {
      const tasks = await api("/tasks");
      if (id !== turn) return;
      const snapshot = JSON.stringify([tasks, selected]);
      if (snapshot === lastHistory) return;
      lastHistory = snapshot;
      const t = tasks.find(x => x.task_id === selected) || tasks[0];
      if (!t) { $("#history").innerHTML = "<p>No tasks yet. Submit one above.</p>"; return; }
      const r = t.result || {}, v = r.verification_result;
      $("#history").innerHTML = `<h2>Task history</h2><select id="pick">${tasks.map(x => option(x.task_id, `${x.task_id} | ${x.status} | ${x.user_request.slice(0,55)}`, t.task_id)).join("")}</select>
        <p></p><div class="row">${badge(t.status)}${["queued","running","verifying"].includes(t.status) ? '<button class="danger" data-do="stop">Stop task</button>' : ""}${t.status === "queued" ? '<button data-do="run">Run queued task</button>' : ""}</div>
        ${t.assignments?.length ? `<h2>Discovered team: who and why</h2><div class="chain">${t.assignments.map(a => `<div class="node">${Object.entries(a).map(([k,val]) => `<small>${esc(k.replaceAll("_"," "))}</small>${esc(text(val))}`).join("")}</div>`).join("")}</div>` : ""}
        ${r.executed_steps ? `<p>Steps: ${esc(r.executed_steps.join(", then "))}</p>` : ""}${r.errors?.length ? `<p class="bad">Errors: ${esc(text(r.errors))}</p>` : ""}
        ${v ? `<h2>Independent verification</h2><div class="card">${badge(v.passed ? "accepted" : "rejected")} Score ${esc(v.score)}/100<ul>${(v.reasons||[]).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
        ${[["research_result","Research agent output"],["analysis_result","Analyst agent output"]].map(([k,l]) => r[k] ? `<details class="card" ${k === "analysis_result" ? "open" : ""}><summary>${l}</summary>${json(r[k])}</details>` : "").join("")}
        ${r.reputation_updates?.length ? `<h2>Reputation updates</h2>${table(r.reputation_updates)}` : ""}`;
      $("#pick").onchange = e => { selected = e.target.value; act(null, load); };
      view.querySelectorAll("[data-do]").forEach(b => b.onclick = () => act(b, async () => {
        const stop = b.dataset.do === "stop";
        await api(`/tasks/${encodeURIComponent(t.task_id)}/${b.dataset.do}`, "POST", stop ? { reason: "Stopped via dashboard" } : undefined);
        toast(stop ? "Stop requested" : "Run finished"); await load(); }));
    };
    $("form").onsubmit = e => { e.preventDefault(); const f = e.target; act(e.submitter, async () => {
      selected = null;
      const made = await api("/tasks", "POST", { user_request: f.req.value, auto_run: f.auto.checked });
      selected = made.task_id; toast(`Task ${made.status}`); await load(); }); };
    await load();
    if (id === turn) timer = setInterval(() => load().catch(() => {}), 2000);
  },

  async trust(id) {
    const agents = await api("/agents");
    if (id !== turn) return;
    view.innerHTML = title("Trust and reputation", "Task approved: +8 for all three roles. Rejected work: -10 for the Analyst. Confirmed fake review: -5 for the reviewer. Peer reviews never raise a score.")
      + (agents.length ? `<select>${agents.map(a => option(a.agent_id, `${a.name} (${a.agent_id})`)).join("")}</select><div id="rep"></div>` : "<p>No agents registered yet.</p>");
    if (!agents.length) return;
    const load = async () => {
      const agent = $("select").value;
      const r = await api(`/agents/${encodeURIComponent(agent)}/reputation`);
      if (id !== turn || $("select").value !== agent) return;
      $("#rep").innerHTML = `<div class="stats"><div><b>${Number(r.reputation_score).toFixed(1)}</b><span>Score out of 100</span></div><div><b>${esc(r.status)}</b><span>Status</span></div><div><b>${r.events.length}</b><span>Events</span></div></div><div class="meter"><i style="width:${Number(r.reputation_score)}%"></i></div><h2>Reputation history</h2>${table(r.events, "No score changes yet.")}`;
    };
    $("select").onchange = () => act(null, load);
    await load();
  },

  async security() {
    const attacks = [["impersonation","Impersonation","Valid key, forged key and altered message."],["fake-review","Fake reviews","Self, same-owner, other-owner and duplicate reviews, in a temporary database."],["bad-work","Bad work","The Analyst returns poor work and claims it is done."]];
    view.innerHTML = title("Security lab", "Run each attack against the platform and see how it responds.")
      + `<div class="grid">${attacks.map(([k,n,d]) => `<div class="card"><b>${n}</b><p>${d}</p>${k === "bad-work" ? `<select aria-label="Bad work mode">${["wrong_content","missing_sections","malformed"].map(m => option(m,m)).join("")}</select>` : ""}<button data-k="${k}">Run attack</button></div>`).join("")}</div><div id="out"></div>`;
    const draw = () => $("#out").innerHTML = attacks.filter(([k]) => results[k]).map(([k,n]) => { const d = results[k]; return `<h2>${n} result</h2><div class="card">${badge(d.outcome || "unknown")}<p></p><p><b>What was tried:</b> ${esc(d.what_was_tried)}</p>${d.reputation_impact ? `<p><b>Reputation:</b> ${esc(text(d.reputation_impact))}</p>` : ""}${d.honest_limitation ? `<p class="warn">Honest limitation: ${esc(d.honest_limitation)}</p>` : ""}<details><summary>Full response</summary>${json(d)}</details></div>`; }).join("");
    view.querySelectorAll("button[data-k]").forEach(b => b.onclick = () => act(b, async () => {
      const k = b.dataset.k;
      results[k] = await api(`/security/${k}/test`, "POST", k === "bad-work" ? { mode: $("select").value } : undefined);
      if ($("#out")) draw(); }));
    draw();
  },

  async audit(id) {
    view.innerHTML = title("Audit log", "Everything that happened, and why.")
      + `<form class="row">${["task_id","agent_id","event_type"].map(n => `<input name="${n}" placeholder="Filter by ${n}">`).join("")}<button>Apply filters</button></form><div id="logs"></div>`;
    const load = async () => {
      const q = new URLSearchParams([...new FormData($("form"))].map(([k,v]) => [k, v.trim()]).filter(([,v]) => v));
      const [audit, security] = await Promise.all([api(`/audit?${q}`), api("/security/events")]);
      if (id !== turn) return;
      $("#logs").innerHTML = `<h2>Audit events</h2>${table(audit, "No events match these filters.")}<h2>Security events (not filtered)</h2>${table(security)}`;
    };
    $("form").onsubmit = e => { e.preventDefault(); act(e.submitter, load); };
    await load();
  }
};

async function route() {
  clearInterval(timer);
  const id = ++turn;
  const name = pages[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.hash === "#" + name));
  view.innerHTML = "<p>Loading</p>";
  try { await pages[name](id); }
  catch (e) { if (id === turn) view.innerHTML = `<h1>Could not load this page</h1><p>${esc(e.message)}. Check that the backend is running, then refresh.</p>`; }
}
async function health() {
  const el = document.getElementById("health");
  try { const h = await api("/health"); el.className = "badge ok"; el.textContent = `Backend OK, ${h.mode} mode, db ${h.database}`; }
  catch { el.className = "badge bad"; el.textContent = "Backend offline"; }
}
addEventListener("hashchange", route);
route(); health(); setInterval(health, 15000);