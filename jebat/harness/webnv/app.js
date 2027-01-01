/* JEBAT WebUI (Neovim theme) for the Pencak harness server.
   Talks only to this origin's /api/*. No inline script, no third-party code.
   Every string from the server is inserted with textContent, or escaped first. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clock = (ts) => { const d = ts ? new Date(ts * 1000) : new Date(); return d.toTimeString().slice(0, 8); };
  const short = (s, n = 120) => { const v = String(s ?? ""); return v.length > n ? v.slice(0, n) + "…" : v; };

  const VIEWS = [
    ["chat", "chat", "\uF120"], ["mission", "mission", "\uF0E7"], ["tools", "tools", "\uF0AD"],
    ["ledger", "ledger", "\uF132"], ["providers", "providers", "\uF544"], ["events", "events", "\uF09E"],
    ["memory", "memory", "\uF02D"], ["runs", "runs", "\uF135"], ["learning", "learning", "\uF0EB"],
  ];
  const TIERS = ["all", "auto", "default", "confirm", "dangerous"];

  let booted = false;
  const S = {
    token: sessionStorage.getItem("jebat_webui_token") || "",
    view: "chat", sessions: [], active: null, tools: [], tier: "all", tool: null,
    pending: null, busy: false, running: false, events: 0, errors: 0, warns: 0,
    streamLi: null, streamText: "", thinkingLi: null, model: "",
    mem: null, runs: null, learning: null,
  };

  /* ---------- api ---------- */
  // When the page is not served from the harness root (e.g. proxied under
  // /nv/), the API lives under the same prefix so same-origin fetches reach
  // the harness instead of whatever answers at the site root.
  const BASE = (() => {
    const p = location.pathname;
    return p.endsWith("/nv/") || p === "/nv" ? "/nv" : "";
  })();

  async function api(path, opts = {}) {
    const headers = { ...(opts.body ? { "Content-Type": "application/json" } : {}), ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) };
    const url = path.startsWith("/api/") ? BASE + path : path;
    const res = await fetch(url, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
    if (res.status === 401) { askToken(); throw new Error("unauthorized"); }
    let data = null;
    try { data = await res.json(); } catch { data = null; }
    if (!res.ok) throw new Error((data && data.error) || `HTTP ${res.status}`);
    return data;
  }
  const post = (path, body = {}) => api(path, { method: "POST", body });

  /* ---------- feedback ---------- */
  function say(msg, err = false) { const m = $("cmd-msg"); m.textContent = msg; m.classList.toggle("err", err); }
  function toast(kind, title, text) {
    const t = el("div", `toast ${kind}`);
    const h = el("p", "t-title"); h.append(el("span", "ic", kind === "err" ? "\uF057" : kind === "ok" ? "\uF00C" : "\uF05A"), el("span", null, title));
    t.append(h); if (text) t.append(el("p", null, short(text, 160)));
    $("toasts").append(t);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 220); }, 3600);
  }
  function diagCount(kind) {
    if (kind === "e") S.errors++; else S.warns++;
    const d = $("sl-diag"); d.textContent = "";
    if (S.errors) d.append(el("span", "e", `\uF057 ${S.errors} `));
    if (S.warns) d.append(el("span", "w", `\uF071 ${S.warns}`));
  }
  function setMode(mode) {
    const m = $("sl-mode"); const sep = document.querySelector(".sep.from-mode");
    m.textContent = mode;
    const cls = { INSERT: "insert", COMMAND: "command", RUN: "visual" }[mode] || "";
    for (const n of [m, sep]) { n.classList.remove("insert", "command", "visual"); if (cls) n.classList.add(cls); }
  }
  function refreshMode() {
    if (!$("cmdline").hidden) return setMode("COMMAND");
    const a = document.activeElement;
    if (a && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && a.type !== "checkbox"))) return setMode("INSERT");
    setMode(S.running ? "RUN" : "NORMAL");
  }

  /* ---------- markdown (escape first, then a small safe subset) ---------- */
  function md(src) {
    const blocks = [];
    let s = esc(src).replace(/```(\w*)\n([\s\S]*?)```/g, (_, _l, code) => { blocks.push(`<pre><code>${code.replace(/\n$/, "")}</code></pre>`); return `\u0000${blocks.length - 1}\u0000`; });
    s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    s = s.split(/\n{2,}/).map((p) => (/^\u0000\d+\u0000$/.test(p.trim()) ? p : `<p>${p.replace(/\n/g, "<br>")}</p>`)).join("");
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[Number(i)]);
  }

  /* ---------- views ---------- */
  function buildViews() {
    const tabs = $("view-tabs"); const tree = $("tree-views");
    VIEWS.forEach(([id, label, icon], i) => {
      const b = el("button"); b.type = "button"; b.role = "tab"; b.id = `t-${id}`; b.setAttribute("aria-controls", `v-${id}`);
      b.append(el("span", "k", String(i + 1)), document.createTextNode(label)); b.addEventListener("click", () => show(id)); tabs.append(b);
      const li = el("li"); const lb = el("button", "leaf"); lb.type = "button"; lb.dataset.view = id;
      lb.append(el("span", "ic", icon), document.createTextNode(label)); lb.addEventListener("click", () => show(id)); li.append(lb); tree.append(li);
    });
  }
  function show(id) {
    S.view = id;
    for (const [v] of VIEWS) {
      $(`v-${v}`).hidden = v !== id;
      $(`t-${v}`).setAttribute("aria-selected", String(v === id));
    }
    document.querySelectorAll("#tree-views .leaf").forEach((b) => b.setAttribute("aria-current", String(b.dataset.view === id)));
    $("winbar-cur").textContent = id === "chat" ? `chat/${sessionTitle()}` : id;
    if (id === "ledger") loadLedger();
    if (id === "providers") loadProviders();
    if (id === "tools" && !S.tools.length) loadTools();
    if (id === "memory" && !S.mem) loadMemory();
    if (id === "runs" && !S.runs) loadRuns();
    if (id === "learning" && !S.learning) loadLearning();
  }

  /* ---------- sessions (tabline buffers) ---------- */
  const sessionTitle = () => (S.sessions.find((s) => s.id === S.active) || {}).title || "new chat";
  function renderSessions() {
    const ul = $("buffers"); const tree = $("tree-sessions"); ul.textContent = ""; tree.textContent = "";
    S.sessions.forEach((s, i) => {
      const li = el("li"); const b = el("button"); b.type = "button"; b.title = s.title;
      b.setAttribute("aria-current", String(s.id === S.active));
      b.append(el("span", "bufnr", `${i + 1}`), document.createTextNode(short(s.title || "new chat", 22)));
      b.addEventListener("click", () => switchSession(s.id)); li.append(b); ul.append(li);
      const tl = el("li"); const lb = el("button", "leaf"); lb.type = "button"; lb.setAttribute("aria-current", String(s.id === S.active));
      lb.append(el("span", "ic", "\uE73E"), document.createTextNode(short(s.title || "new chat", 26))); lb.addEventListener("click", () => switchSession(s.id));
      tl.append(lb); tree.append(tl);
    });
    if (S.view === "chat") $("winbar-cur").textContent = `chat/${sessionTitle()}`;
  }
  async function loadSessions() { const d = await api("/api/sessions"); S.sessions = d.sessions || []; S.active = d.active; renderSessions(); }
  async function switchSession(id) { const d = await post("/api/session/switch", { id }); S.active = d.active; renderHistory(d.history); renderSessions(); show("chat"); }
  async function newSession() { const d = await post("/api/session/new"); S.active = d.active; renderHistory([]); await loadSessions(); show("chat"); say("new session"); }
  async function closeSession() { const d = await post("/api/session/delete", { id: S.active }); S.active = d.active; await loadSessions(); await loadChat(); say("session deleted"); }

  /* ---------- chat ---------- */
  function line(role, text, extra) {
    const li = el("li", role); const who = el("p", "who", role === "user" ? "you" : role === "assistant" ? "pencak" : role);
    const body = el("div", "body");
    if (role === "assistant") body.innerHTML = md(text); else body.textContent = text;
    const wrap = el("div"); wrap.append(who, body); if (extra) wrap.append(extra);
    li.append(wrap); $("chat-log").append(li); li.scrollIntoView({ block: "end" });
    return li;
  }
  function diagLine(kind, text) {
    const li = el("li", "tool"); const d = el("p", `diag diag-${kind}`);
    d.append(el("span", "sign", kind === "error" ? "E" : kind === "warn" ? "W" : "I"), el("span", "virt", text));
    const wrap = el("div"); wrap.append(d); li.append(wrap); $("chat-log").append(li); li.scrollIntoView({ block: "end" });
  }
  function renderHistory(h) { $("chat-log").textContent = ""; (h || []).forEach((m) => line(m.role, m.content || "")); }
  async function loadChat() { const d = await api("/api/chat"); renderHistory(d.history); }
  function thinking() { if (S.thinkingLi) return; S.thinkingLi = line("assistant", ""); S.thinkingLi.classList.add("thinking"); S.thinkingLi.querySelector(".body").textContent = "thinking"; }
  function unthink() { if (S.thinkingLi) { S.thinkingLi.remove(); S.thinkingLi = null; } }
  async function send(text) {
    if (S.busy || !text.trim()) return;
    S.busy = true; $("chat-send").disabled = true;
    line("user", text); thinking();
    try { await post("/api/chat/send", { message: text }); say("sent"); }
    catch (e) { unthink(); S.busy = false; $("chat-send").disabled = false; diagLine("error", `send failed: ${e.message}`); diagCount("e"); }
  }

  /* ---------- mission ---------- */
  function tl(kind, text, ts) {
    const ol = $("timeline"); const empty = ol.querySelector(".empty"); if (empty) empty.remove();
    const li = el("li"); li.append(el("span", "t", clock(ts)), el("span", kind, text)); ol.append(li); li.scrollIntoView({ block: "nearest" });
  }
  async function saveMission() {
    let criteria;
    const raw = $("criteria-text").value.trim();
    if (raw) { try { criteria = JSON.parse(raw); } catch { say("eval_criteria.json is not valid JSON", true); return false; } }
    await post("/api/mission", { mission: $("mission-text").value, ...(criteria !== undefined ? { criteria } : {}) });
    say("mission saved"); return true;
  }
  async function runMission(task = "") {
    if (!task && !(await saveMission())) return;
    const confirmed = $("run-confirmed").checked;
    S.running = true; refreshMode(); $("timeline").textContent = ""; $("run-state").textContent = "running";
    await post("/api/run", { task, iterations: Number($("iterations").value) || 3, confirmed });
    show("mission"); toast("info", "mission started", confirmed ? "confirm-tier tools pre-approved" : "confirm-tier tools will stop");
  }
  function renderRuns(runs) {
    const ul = $("tree-runs"); ul.textContent = "";
    if (!runs || !runs.length) { ul.append(el("li", "empty", "no runs yet")); return; }
    runs.slice(0, 12).forEach((r) => {
      const li = el("li"); const b = el("button", "leaf"); b.type = "button"; b.title = r.task || "";
      const v = r.verdict || r.status || "";
      const cls = /PASS/.test(v) ? "v-pass" : /FAIL|ERROR|error/.test(v) ? "v-fail" : "v-adv";
      b.append(el("span", "ic", "\uF0E7"), document.createTextNode(short(r.task || r.run_id, 20)), el("span", `n ${cls}`, v));
      b.addEventListener("click", () => { if (r.run_id && r.run_id !== "pending") traceRun(r.run_id); });
      li.append(b); ul.append(li);
    });
  }

  /* ---------- tools + approval ---------- */
  async function loadTools(refresh = false) {
    $("tool-list").textContent = ""; $("tool-list").append(el("li", null, "loading the MCP catalogue…"));
    try { const d = await api(`/api/mcp/tools${refresh ? "?refresh=1" : ""}`); S.tools = d.tools || []; }
    catch (e) { $("tool-list").textContent = ""; $("tool-list").append(el("li", null, `MCP unreachable: ${e.message}`)); return; }
    renderTiers(); renderTools(); $("sl-tools").textContent = `${S.tools.length} tools`;
  }
  function tierCounts() { const c = {}; S.tools.forEach((t) => { c[t.tier] = (c[t.tier] || 0) + 1; }); return c; }
  function renderTiers() {
    const c = tierCounts(); const chips = $("tier-chips"); const tree = $("tree-tiers"); chips.textContent = ""; tree.textContent = "";
    TIERS.filter((t) => t === "all" || c[t]).forEach((t) => {
      const n = t === "all" ? S.tools.length : c[t];
      const b = el("button", "chip", `${t} ${n}`); b.type = "button"; b.setAttribute("aria-pressed", String(S.tier === t));
      b.addEventListener("click", () => { S.tier = t; renderTiers(); renderTools(); }); chips.append(b);
      if (t === "all") return;
      const li = el("li"); const lb = el("button", "leaf"); lb.type = "button";
      lb.append(el("span", `ic tier-${t}`, "\uF132"), document.createTextNode(t), el("span", "n", String(n)));
      lb.addEventListener("click", () => { S.tier = t; show("tools"); renderTiers(); renderTools(); }); li.append(lb); tree.append(li);
    });
  }
  function renderTools() {
    const q = $("tool-filter").value.trim().toLowerCase(); const ul = $("tool-list"); ul.textContent = "";
    const list = S.tools.filter((t) => (S.tier === "all" || t.tier === S.tier) && (!q || t.name.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q)));
    list.slice(0, 300).forEach((t) => {
      const li = el("li"); li.role = "option"; li.tabIndex = 0; li.setAttribute("aria-selected", String(S.tool && S.tool.name === t.name));
      li.append(el("span", "nm", t.name), el("span", `tier tier-${t.tier}`, t.tier));
      const pick = () => selectTool(t); li.addEventListener("click", pick); li.addEventListener("keydown", (e) => { if (e.key === "Enter") pick(); });
      ul.append(li);
    });
    if (!list.length) ul.append(el("li", null, "no match"));
  }
  function skeleton(schema) {
    const props = (schema && schema.properties) || {}; const req = new Set((schema && schema.required) || []); const out = {};
    for (const [k, v] of Object.entries(props)) if (req.has(k)) out[k] = v.default ?? (v.type === "number" || v.type === "integer" ? 0 : v.type === "boolean" ? false : v.type === "array" ? [] : v.type === "object" ? {} : "");
    return out;
  }
  function selectTool(t) {
    S.tool = t; S.pending = null; $("approval").hidden = true;
    $("tool-name").textContent = `${t.name}  [${t.tier}]`; $("tool-desc").textContent = t.description || "";
    $("tool-args").value = JSON.stringify(skeleton(t.schema), null, 2); $("tool-call").disabled = false; renderTools();
  }
  async function callTool(confirmed = false) {
    if (!S.tool) return;
    let args;
    try { args = confirmed && S.pending ? S.pending.args : JSON.parse($("tool-args").value || "{}"); }
    catch { say("arguments are not valid JSON", true); return; }
    const name = confirmed && S.pending ? S.pending.name : S.tool.name;
    $("tool-call").setAttribute("aria-busy", "true");
    try {
      const res = await post("/api/mcp/call", { name, args, confirmed });
      const action = res.policy && res.policy.action;
      if (!confirmed && action === "confirm") {
        S.pending = { name, args };
        $("approval-tier").textContent = res.tier || ""; $("approval-reason").textContent = res.error || "This call needs your approval.";
        $("approval-args").textContent = `${name}(${JSON.stringify(args, null, 2)})`; $("approval").hidden = false; $("approve").focus();
        $("tool-result").firstChild.textContent = "waiting for your decision"; diagCount("w"); return;
      }
      $("approval").hidden = true; S.pending = null;
      const sc = res.result && res.result.structuredContent;
      if (sc && sc.status === "approval_required") {
        const cli = `jebat tool call ${name} --args '${JSON.stringify(args)}'`;
        $("tool-result").firstChild.textContent = `The harness allowed it, but the MCP server stopped it: ${sc.safetyTier} tools do not run over MCP.\nRun it from the JEBAT CLI, which asks you first:\n\n${cli}\n\n${JSON.stringify(res, null, 2)}`;
        diagCount("w"); toast("info", `${name} needs the CLI`, "the MCP server stops this tier"); return;
      }
      $("tool-result").firstChild.textContent = JSON.stringify(res, null, 2);
      const failed = res.error || (res.result && res.result.isError);
      if (failed) { diagCount("e"); toast("err", `${name} stopped`, res.error || "tool returned an error"); } else toast("ok", `${name} ran`, res.tier);
    } catch (e) { $("tool-result").firstChild.textContent = e.message; diagCount("e"); }
    finally { $("tool-call").removeAttribute("aria-busy"); }
  }

  /* ---------- ledger ---------- */
  function setChain(chain) {
    const ok = chain === "OK"; $("sl-chain").textContent = `ledger ${ok ? "OK" : chain}`;
    const c = $("chain"); c.textContent = ok ? "chain OK" : chain; c.className = `chain ${ok ? "ok" : "bad"}`;
  }
  async function loadLedger() {
    const d = await api("/api/ledger?n=200"); setChain(d.chain);
    const tb = $("ledger-rows"); tb.textContent = "";
    (d.rows || []).slice().reverse().forEach((r) => {
      const tr = el("tr"); const m = r.metadata || {};
      [r.ts, r.actor, r.action, m.initiator || "", (r.hash || "").slice(0, 12), (r.prev_hash || "").slice(0, 12)].forEach((v, i) => tr.append(el("td", i >= 4 ? "h" : null, v)));
      tr.tabIndex = 0; const go = () => (m.run_id ? traceRun(m.run_id) : trace(r.id));
      tr.addEventListener("click", go); tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); }); tb.append(tr);
    });
    if (!tb.children.length) { const tr = el("tr"); const td = el("td", null, "The ledger is empty. Run a mission or call a tool."); td.colSpan = 6; tr.append(td); tb.append(tr); }
  }
  async function trace(id) { const d = await api(`/api/trace?id=${encodeURIComponent(id)}`); const p = $("trace"); p.hidden = false; p.firstChild.textContent = JSON.stringify(d.rows, null, 2); show("ledger"); }
  const traceRun = trace;

  /* ---------- providers ---------- */
  /* ---------- memory core, agentix runs, learning ---------- */
  function kv(dl, rows) {
    dl.textContent = "";
    rows.forEach(([k, v, cls]) => { const dt = el("dt", null, k); const dd = el("dd", cls || null, v == null || v === "" ? "—" : String(v)); dl.append(dt, dd); });
  }
  const pct = (v) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "—");
  const fixed = (v, n = 3) => (typeof v === "number" ? v.toFixed(n) : "—");
  function renderMemory(d) {
    S.mem = d;
    $("mem-scope").textContent = d.project ? `${d.project.name} · ${d.project.root}` : "";
    if (!d.available) { kv($("mem-dream"), [["memory", d.reason]]); return; }
    const dr = d.dream || {}, re = d.retention || {}, kb = d.kb || {};
    kv($("mem-dream"), [["dreams", dr.dream_count], ["last dream", dr.last_dream_at], ["memories", dr.memory_count],
      ["patterns", dr.patterns], ["generalizations", dr.generalizations], ["project traces", d.project && d.project.traces]]);
    kv($("mem-retention"), [["avg strength", fixed(re.avg_strength)], ["healthy", pct(re.healthy_ratio)], ["at risk", re.at_risk]]);
    const kinds = Object.entries(kb.records_by_kind || {}).map(([k, n]) => `${k} ${n}`).join(" · ") || "none";
    const fb = Object.entries(kb.feedback_counts || {}).map(([k, n]) => `${k} ${n}`).join(" · ") || "none";
    kv($("mem-kb"), [["KB records", kinds], ["feedback", fb]]);
    const ul = $("mem-recs"); ul.textContent = "";
    (d.recommendations || []).forEach((r) => {
      const li = el("li"); li.append(el("span", `pri pri-${r.priority}`, r.priority), el("span", "msg", `${r.message} (${r.evidence_count} evidence)`), el("code", null, r.action));
      ul.append(li);
    });
    if (!ul.children.length) ul.append(el("li", "empty", "no recommendations"));
  }
  async function loadMemory() { try { renderMemory(await api("/api/memory")); } catch (e) { say(`memory: ${e.message}`, true); } }
  async function loadLearningRecords() {
    const q = encodeURIComponent($("learning-q").value.trim());
    const kind = encodeURIComponent($("learning-kind").value);
    const d = await api(`/api/learning?limit=50&q=${q}&kind=${kind}`);
    const ul = $("learning-list"); ul.textContent = "";
    if (d.error) { ul.append(el("li", "empty", d.error)); return; }
    (d.records || []).forEach((r) => {
      const li = el("li");
      li.append(el("span", "kind", r.kind), el("span", "msg", r.title || r.record_id), el("span", "muted", `${r.evidence_count} evidence`), el("span", "muted", r.outcome || ""));
      ul.append(li);
    });
    if (!ul.children.length) ul.append(el("li", "empty", "no records for this project"));
    renderTrend(d.trend || []);
  }
  function renderTrend(rows) {
    const ol = $("learning-trend"); ol.textContent = "";
    const max = Math.max(1, ...rows.map((r) => Object.entries(r).filter(([k]) => k !== "day").reduce((a, [, n]) => a + n, 0)));
    rows.forEach((r) => {
      const total = Object.entries(r).filter(([k]) => k !== "day").reduce((a, [, n]) => a + n, 0);
      const li = el("li");
      const bar = el("span", "bar"); bar.style.width = `${Math.round((total / max) * 100)}%`;
      const parts = Object.entries(r).filter(([k]) => k !== "day").map(([k, n]) => `${k} ${n}`).join(" · ");
      li.append(el("span", "day", r.day), bar, el("span", "n", String(total)), el("span", "muted", parts));
      ol.append(li);
    });
    if (!rows.length) ol.append(el("li", "empty", "no dated records yet"));
  }
  async function loadRuns() {
    const d = await api("/api/agentix/runs?limit=50");
    S.runs = d;
    $("runs-root").textContent = d.root || "";
    const ul = $("run-list"); ul.textContent = "";
    if (!d.available) { ul.append(el("li", "empty", d.reason)); return; }
    (d.runs || []).forEach((r) => {
      const li = el("li"); const b = el("button", "leaf"); b.type = "button";
      b.append(el("span", "ic", "\uF0E7"), el("span", "nm", short(r.task || r.run_id, 60)),
        el("span", "muted", r.solution || ""), el("span", "muted", r.model || ""), el("span", "n", `${r.tool_calls} calls`));
      b.addEventListener("click", () => {
        const pre = $("run-detail"); pre.hidden = false;
        pre.firstChild.textContent = JSON.stringify(r, null, 2);
      });
      li.append(b); ul.append(li);
    });
    if (!ul.children.length) ul.append(el("li", "empty", "no runs recorded yet"));
  }
  function renderLearning(d) {
    S.learning = d;
    $("learning-basis").textContent = d.metric_basis || "";
    const re = d.retention_health || {}, v = d.learning_velocity || {}, ev = d.evidence || {};
    kv($("learning-retention"), [["avg strength", fixed(re.avg_strength)], ["healthy", pct(re.healthy_ratio)], ["at risk", re.at_risk], ["quality", fixed((d.quality || {}).average)]]);
    kv($("learning-velocity"), [["per hour (24h)", fixed(v.per_hour_24h, 2)], ["per day (7d)", fixed(v.per_day_7d, 2)], ["per day (30d)", fixed(v.per_day_30d, 2)]]);
    kv($("learning-evidence"), Object.entries(ev).map(([k, e]) => [k, e.count]));
    const dom = $("learning-domains"); dom.textContent = "";
    Object.entries(d.domains || {}).forEach(([name, x]) => {
      const li = el("li"); li.append(el("span", "kind", `L${x.level}`), el("span", "msg", name), el("span", "muted", `${x.memory_count} memories · ${fixed(x.avg_strength, 2)} strength`));
      dom.append(li);
    });
    if (!dom.children.length) dom.append(el("li", "empty", "no tagged domains yet"));
    const recs = $("learning-recs"); recs.textContent = "";
    (d.recommendations || []).forEach((r) => {
      const li = el("li"); li.append(el("span", `pri pri-${r.priority}`, r.priority), el("span", "msg", r.message), el("code", null, r.action), el("span", "muted", `${r.evidence_count} evidence`));
      recs.append(li);
    });
    if (!recs.children.length) recs.append(el("li", "empty", "nothing flagged"));
  }
  async function loadLearning() { try { renderLearning(await api("/api/learning?limit=50")); } catch (e) { say(`learning: ${e.message}`, true); } }

  async function loadProviders() {
    const ul = $("prov-list"); ul.textContent = ""; ul.append(el("li", null, "probing local endpoints…"));
    const d = await api("/api/providers"); ul.textContent = "";
    $("current-model").textContent = `${d.current.model} @ ${d.current.base}`; setModel(d.current.model);
    (d.providers || []).forEach((p) => {
      const li = el("li"); li.tabIndex = 0;
      li.append(el("strong", null, p.name), el("span", `st-${p.status}`, p.status), el("span", "muted", p.base || "enter a base URL"));
      if (p.models && p.models.length) li.append(el("span", "muted", `${p.models.length} models`));
      const pick = () => { $("prov-base").value = p.base; const dl = $("prov-models"); dl.textContent = ""; (p.models || []).forEach((m) => { const o = el("option"); o.value = m; dl.append(o); }); if (p.models && p.models[0]) $("prov-model").value = p.models[0]; $("prov-model").focus(); };
      li.addEventListener("click", pick); li.addEventListener("keydown", (e) => { if (e.key === "Enter") pick(); }); ul.append(li);
    });
  }
  function setModel(m) { S.model = m; $("sl-model").textContent = m || "no model"; }

  /* ---------- events (SSE over fetch, so the bearer token is sent) ---------- */
  function logEvent(ev) {
    S.events++; $("sl-events").textContent = `${S.events} ev`;
    const { type, ts, ...rest } = ev; const li = el("li");
    li.append(el("span", "t", clock(ts)), el("span", "ty", type), el("span", "d", short(JSON.stringify(rest), 240)));
    const ol = $("events"); ol.append(li); while (ol.children.length > 500) ol.firstChild.remove();
    if (S.view === "events") li.scrollIntoView({ block: "nearest" });
  }
  function onEvent(ev) {
    logEvent(ev);
    switch (ev.type) {
      case "stream.open": conn("live"); break;
      case "chat.thinking": if (S.busy) thinking(); break;
      case "chat.stream.start": unthink(); S.streamText = ""; S.streamLi = line("assistant", ""); break;
      case "chat.stream.delta": if (S.streamLi) { S.streamText += ev.delta || ""; S.streamLi.querySelector(".body").textContent = S.streamText; S.streamLi.scrollIntoView({ block: "end" }); } break;
      case "chat.stream.cancel": if (S.streamLi) { S.streamLi.remove(); S.streamLi = null; } break;
      case "chat.stream.end": unthink(); if (!S.streamLi) S.streamLi = line("assistant", ""); S.streamLi.querySelector(".body").innerHTML = md(ev.content || S.streamText); S.streamLi = null; break;
      case "chat.message": if (ev.role === "assistant") { unthink(); line("assistant", ev.content || ""); } break;
      case "chat.done": unthink(); S.busy = false; $("chat-send").disabled = false; loadSessions().catch(() => {}); break;
      case "chat.log": say(ev.content || ""); break;
      case "tool.called": if (ev.source === "autonomy") diagLine("warn", `${ev.tool}(${short(JSON.stringify(ev.args || {}), 100)}) ran without asking`); else if (S.running) tl("", `tool ${ev.tool}`, ev.ts); break;
      case "tool.result": if (ev.source === "autonomy") diagLine(ev.ok ? "info" : "error", `${ev.tool} ${ev.ok ? "returned" : "failed"} [${ev.tier || "?"}]`); if (!ev.ok) diagCount("e"); if (S.running) tl(ev.ok ? "k-gate-pass" : "k-gate-fail", `${ev.tool} ${ev.ok ? "ok" : "stopped"} [${ev.tier || "?"}]`, ev.ts); break;
      case "turn.started": S.running = true; refreshMode(); $("run-state").textContent = `run ${ev.run_id}`; tl("k-verdict", `start: ${short(ev.task, 80)}`, ev.ts); break;
      case "agent.thinking": tl("", `${ev.agent}: ${ev.delta || "thinking"}`, ev.ts); break;
      case "agent.done": tl("", `${ev.agent} done: ${short(ev.result, 90)}`, ev.ts); break;
      case "agent.error": case "agent.failed": case "circuit.open": tl("k-gate-fail", `${ev.type} ${short(JSON.stringify(ev), 100)}`, ev.ts); diagCount("e"); break;
      case "agent.retry": case "gate.warning": tl("", `${ev.type} ${short(ev.reason || ev.agent || "", 90)}`, ev.ts); diagCount("w"); break;
      case "iteration.started": tl("k-verdict", `iteration ${ev.n} of ${ev.of}`, ev.ts); break;
      case "gate.evaluated": tl(ev.passed ? "k-gate-pass" : "k-gate-fail", `gate ${ev.gate}: ${ev.passed ? "pass" : "fail"}. ${short(ev.reason, 80)}`, ev.ts); break;
      case "turn.finished":
        S.running = false; refreshMode(); $("run-state").textContent = `${ev.verdict}`; tl("k-verdict", `verdict ${ev.verdict}`, ev.ts);
        toast(/PASS/.test(ev.verdict) ? "ok" : /FAIL|ERROR/.test(ev.verdict) ? "err" : "info", `mission ${ev.verdict}`, ev.run_id);
        snapshot().catch(() => {}); break;
      case "ledger.written": if (S.view === "ledger") loadLedger().catch(() => {}); break;
      default: break;
    }
  }
  function conn(state) { const c = $("conn"); c.className = `conn ${state}`; $("conn-txt").textContent = state === "live" ? "live" : state === "down" ? "offline" : "connecting"; }
  async function stream() {
    let wait = 1000;
    for (;;) {
      try {
        const res = await fetch(BASE + "/api/events", { headers: S.token ? { Authorization: `Bearer ${S.token}` } : {} });
        if (res.status === 401) { conn("down"); booted = false; askToken(); return; }
        if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
        wait = 1000; const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
        for (;;) {
          const { value, done } = await reader.read(); if (done) break;
          buf += dec.decode(value, { stream: true });
          let i; while ((i = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
            for (const ln of chunk.split("\n")) if (ln.startsWith("data: ")) { try { onEvent(JSON.parse(ln.slice(6))); } catch { /* ignore a bad frame */ } }
          }
        }
      } catch { /* fall through to reconnect */ }
      conn("down"); await new Promise((r) => setTimeout(r, wait)); wait = Math.min(wait * 2, 15000);
    }
  }

  /* ---------- snapshot ---------- */
  async function snapshot() {
    const d = await api("/api/snapshot");
    $("tree-title").textContent = `${d.workspace.replace(/^\/home\/[^/]+/, "~")}/`; $("sl-file").textContent = d.workspace.replace(/^\/home\/[^/]+/, "~");
    $("winbar-root").textContent = d.workspace.replace(/^\/home\/[^/]+/, "~");
    if (document.activeElement !== $("mission-text")) $("mission-text").value = d.mission || "";
    if (document.activeElement !== $("criteria-text")) $("criteria-text").value = d.criteria ? JSON.stringify(d.criteria, null, 2) : "";
    setChain(d.ledger.chain); renderRuns(d.runs);
    if (d.mcp && d.mcp.tools && !S.tools.length) $("sl-tools").textContent = `${d.mcp.tools} tools`;
    if (d.runs && d.runs.some((r) => r.status === "running")) { S.running = true; refreshMode(); }
  }

  /* ---------- token ---------- */
  function askToken() { $("scrim").hidden = false; $("token-float").hidden = false; $("token-input").focus(); }
  $("token-form").addEventListener("submit", (e) => {
    e.preventDefault(); S.token = $("token-input").value.trim(); sessionStorage.setItem("jebat_webui_token", S.token);
    $("scrim").hidden = true; $("token-float").hidden = true; boot();
  });

  /* ---------- command line + keys ---------- */
  const KEYS = [[":", "command line"], ["i", "type a message"], ["1 to 9", "switch view"], ["H / L", "previous / next session"], ["t", "toggle the tree"], ["?", "this help"], ["Esc", "back to normal"],
    [":new", "new session"], [":bd", "delete this session"], [":clear", "clear this chat"], [":run [task]", "run the mission"], [":tool name", "open a tool"], [":verify", "re-check the ledger"], [":refresh", "reload the tool catalogue"], [":memory", "memory core (dream, wiki, records)"], [":runs", "agentix run registry"], [":learn", "SelfLearn analysis"], [":token", "change the token"]];
  function openCmd() { $("cmdline").hidden = false; $("cmd-msg").hidden = true; const i = $("cmd-input"); i.value = ""; i.focus(); refreshMode(); }
  function closeCmd() { $("cmdline").hidden = true; $("cmd-msg").hidden = false; $("cmd-input").blur(); refreshMode(); }
  async function run(cmd) {
    const [head, ...rest] = cmd.trim().replace(/^:/, "").split(/\s+/); const arg = rest.join(" ");
    try {
      if (VIEWS.some(([v]) => v === head)) return show(head);
      switch (head) {
        case "new": case "enew": return await newSession();
        case "bd": case "bdelete": return await closeSession();
        case "clear": await post("/api/chat/clear"); renderHistory([]); return say("chat cleared");
        case "run": return await runMission(arg);
        case "tool": { if (!S.tools.length) await loadTools(); const t = S.tools.find((x) => x.name === arg); show("tools"); if (t) selectTool(t); else { $("tool-filter").value = arg; renderTools(); } return; }
        case "verify": case "ledger": show("ledger"); return;
        case "refresh": show("tools"); return await loadTools(true);
        case "memory": case "dream": case "wiki": { show("memory"); return; }
        case "runs": case "agentix": { show("runs"); return; }
        case "learn": case "selflearn": { show("learning"); return; }
        case "token": return askToken();
        case "help": case "h": return toggleKeys(true);
        case "": return;
        default: say(`E492: Not an editor command: ${head}`, true);
      }
    } catch (e) { say(e.message, true); }
  }
  function toggleKeys(force) {
    const w = $("whichkey"); const open = force ?? w.hidden; w.hidden = !open;
    if (open && !$("wk-grid").children.length) KEYS.forEach(([k, d]) => { const r = el("div"); r.append(el("dt", null, k), el("dd", null, d)); $("wk-grid").append(r); });
  }
  function toggleTree() {
    const l = $("layout"); const wide = matchMedia("(min-width: 1024px)").matches;
    const open = wide ? l.classList.toggle("tree-closed") === false : l.classList.toggle("tree-open");
    $("tree-toggle").setAttribute("aria-expanded", String(open));
  }
  $("cmdline").addEventListener("submit", (e) => { e.preventDefault(); const v = $("cmd-input").value; closeCmd(); run(v); });
  document.addEventListener("keydown", (e) => {
    const a = document.activeElement; const typing = a && (a.tagName === "TEXTAREA" || a.tagName === "INPUT" || a.tagName === "SELECT");
    if (e.key === "Escape") { if (!$("cmdline").hidden) closeCmd(); else if (typing) a.blur(); $("whichkey").hidden = true; refreshMode(); return; }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === ":") { e.preventDefault(); openCmd(); }
    else if (e.key === "i") { e.preventDefault(); show("chat"); $("chat-input").focus(); }
    else if (/^[1-9]$/.test(e.key) && VIEWS[Number(e.key) - 1]) show(VIEWS[Number(e.key) - 1][0]);
    else if (e.key === "?") toggleKeys();
    else if (e.key === "t") toggleTree();
    else if (e.key === "H" || e.key === "L") { const i = S.sessions.findIndex((s) => s.id === S.active); const n = S.sessions[(i + (e.key === "L" ? 1 : -1) + S.sessions.length) % S.sessions.length]; if (n) switchSession(n.id); }
  });
  document.addEventListener("focusin", refreshMode); document.addEventListener("focusout", () => setTimeout(refreshMode, 0));

  /* ---------- wiring ---------- */
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); const t = $("chat-input"); const v = t.value; t.value = ""; t.style.height = ""; send(v); });
  $("chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); } });
  $("chat-input").addEventListener("input", (e) => { const t = e.target; t.style.height = "auto"; t.style.height = `${Math.min(t.scrollHeight, 200)}px`; });
  $("new-session").addEventListener("click", () => newSession().catch((e) => say(e.message, true)));
  $("mem-refresh").addEventListener("click", () => loadMemory());
  document.querySelectorAll("#mem-menu [data-mem]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#mem-menu [data-mem]").forEach((o) => o.setAttribute("aria-selected", String(o === b)));
    ["overview", "records", "trends"].forEach((m) => { $(`mem-${m}`).hidden = m !== b.dataset.mem; });
    if (b.dataset.mem === "records") loadLearningRecords().catch((e) => say(e.message, true));
  }));
  $("learning-go").addEventListener("click", () => loadLearningRecords().catch((e) => say(e.message, true)));
  $("learning-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); loadLearningRecords().catch((x) => say(x.message, true)); } });
  $("runs-refresh").addEventListener("click", () => loadRuns().catch((e) => say(e.message, true)));
  $("learning-refresh").addEventListener("click", () => loadLearning());
  $("tree-toggle").addEventListener("click", toggleTree);
  $("mission-form").addEventListener("submit", (e) => { e.preventDefault(); runMission().catch((x) => say(x.message, true)); });
  $("mission-save").addEventListener("click", () => saveMission().catch((x) => say(x.message, true)));
  $("run-confirmed").addEventListener("change", (e) => { $("confirm-warn").hidden = !e.target.checked; });
  $("tool-filter").addEventListener("input", renderTools);
  $("tool-form").addEventListener("submit", (e) => { e.preventDefault(); callTool(false); });
  $("approve").addEventListener("click", () => callTool(true));
  $("deny").addEventListener("click", () => { S.pending = null; $("approval").hidden = true; $("tool-result").firstChild.textContent = "denied by you; nothing ran"; say("call denied"); });
  $("ledger-refresh").addEventListener("click", () => loadLedger().then(() => say("ledger re-verified")).catch((x) => say(x.message, true)));
  $("prov-test").addEventListener("click", async () => {
    $("prov-out").textContent = "testing…";
    try { const r = await post("/api/provider/test", { base: $("prov-base").value, model: $("prov-model").value }); $("prov-out").textContent = r.ok ? `ok: ${r.reply}` : `failed: ${r.error}`; }
    catch (x) { $("prov-out").textContent = x.message; }
  });
  $("prov-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { const r = await post("/api/provider/switch", { base: $("prov-base").value, model: $("prov-model").value }); setModel(r.model); $("current-model").textContent = `${r.model} @ ${r.base}`; toast("ok", "model switched", r.model); }
    catch (x) { $("prov-out").textContent = x.message; }
  });

  async function boot() {
    try {
      await Promise.all([snapshot(), loadSessions(), loadChat()]);
      api("/api/providers").then((d) => setModel(d.current.model)).catch(() => {});
      if (!S.tools.length) loadTools().catch(() => {});
      say("ready. Press ? for keys.");
      if (!booted) { booted = true; stream(); }
    } catch (e) { if (e.message !== "unauthorized") say(`cannot reach the harness: ${e.message}`, true); }
  }
  buildViews();
  const fromHash = () => { const h = location.hash.replace(/^#\/?/, ""); return VIEWS.some(([v]) => v === h) ? h : "chat"; };
  show(fromHash());
  addEventListener("hashchange", () => show(fromHash()));
  if (!matchMedia("(min-width: 1024px)").matches) $("tree-toggle").setAttribute("aria-expanded", "false");
  boot();
})();
