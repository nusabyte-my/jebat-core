// JEBAT pages, Neovim session layer. Progressive enhancement only: every page is a complete
// document without this file. The gate rules are copied from jebat/tools/__init__.py
// (classify_command), the prompt text from jebat/core/agent_loop.py (_should_approve_tool), and
// the ledger record shape and hashing from jebat/harness/ledger.py. Keep them in sync; the test
// tests/test_landing_gate_parity.py fails when they drift.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/* ================= gate rules (mirror of classify_command) ================= */
const DANGEROUS_PATTERNS = [
  /rm\s+-rf\s+\//, /dd\s+if=\/dev\/zero/, /:\(\)\s*\{/, /chmod\s+-R\s+777\s+\//,
  />\s*\/dev\/sd[a-z]/, /mkfs\./, /wget.*\|\s*(sh|bash)/, /curl.*\|\s*(sh|bash)/, /sudo\s+rm/,
];
const PATTERN_SOURCE = [
  "rm\\s+-rf\\s+/", "dd\\s+if=/dev/zero", ":\\(\\)\\s*\\{", "chmod\\s+-R\\s+777\\s+/",
  ">\\s*/dev/sd[a-z]", "mkfs\\.", "wget.*\\|\\s*(sh|bash)", "curl.*\\|\\s*(sh|bash)", "sudo\\s+rm",
];
const DANGEROUS_KEYWORDS = ["rm", "dd", "chmod", "sudo", "mkfs", ":(){", "> /dev/"];

export function classifyCommand(command) {
  for (let i = 0; i < DANGEROUS_PATTERNS.length; i++) {
    if (DANGEROUS_PATTERNS[i].test(command)) return { tier: "dangerous", rule: `pattern ${PATTERN_SOURCE[i]}` };
  }
  for (const kw of DANGEROUS_KEYWORDS) {
    if (command.includes(kw)) return { tier: "confirm", rule: `keyword "${kw}"` };
  }
  return { tier: "auto", rule: "no rule matched" };
}

/* ================= ledger (mirror of jebat/harness/ledger.py) ================= */
const ZERO = "0".repeat(64);
const asciiEscape = (s) => s.replace(/[\u007f-\uffff]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
export function canonical(v) {
  if (v === null || typeof v !== "object") return asciiEscape(JSON.stringify(v));
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  return "{" + Object.keys(v).sort().map((k) => asciiEscape(JSON.stringify(k)) + ":" + canonical(v[k])).join(",") + "}";
}
async function sha(s) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function strftimeZ(d) {
  const p = (n) => String(n).padStart(2, "0");
  const off = -d.getTimezoneOffset();
  const z = (off >= 0 ? "+" : "-") + p(Math.floor(Math.abs(off) / 60)) + p(Math.abs(off) % 60);
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${z}`;
}
const ledger = { records: [], tampered: null };
let appendQueue = Promise.resolve();
// Appends run one at a time so two quick checks never read the same prev_hash.
export function record(actor, action, input, output, metadata) {
  const run = appendQueue.then(() => recordNow(actor, action, input, output, metadata));
  appendQueue = run.catch(() => {});
  return run;
}
export const ledgerRecords = () => ledger.records;
async function recordNow(actor, action, input, output, metadata) {
  const now = new Date();
  const ns = BigInt(now.getTime()) * 1000000n + BigInt(Math.floor(performance.now() * 1000) % 1000000);
  const prev = ledger.records.length ? ledger.records[ledger.records.length - 1].hash : ZERO;
  const rec = {
    id: (await sha(`${ns}${actor}${action}`)).slice(0, 16),
    ts: strftimeZ(now), actor, action,
    input_hash: await sha(canonical(input)),
    output_hash: await sha(canonical(output)),
    parent_id: null, prev_hash: prev, metadata: metadata || {},
  };
  rec.hash = await sha(canonical(rec));
  ledger.records.push(rec);
  return rec;
}
export async function verify() {
  let prev = ZERO;
  for (let i = 0; i < ledger.records.length; i++) {
    const { hash, ...rest } = ledger.records[i];
    if (rest.prev_hash !== prev || (await sha(canonical(rest))) !== hash) return { ok: false, index: i };
    prev = hash;
  }
  return { ok: true, index: -1 };
}

/* ================= shared editor state ================= */
const diag = { e: 0, w: 0, i: 0 };
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage blocked: the setting lasts for this page only */ } },
};
const bus = new EventTarget();
const ICON = { error: "\uF057", warn: "\uF071", info: "\uF05A", check: "\uF00C", bug: "\uF188", bolt: "\uF0E7", copy: "\uF0C5" };
// nvim-notify style toast. Visual only (aria-hidden): every event also lands in a real live region.
export function notify(title, body, kind = "info", ms = 3200) {
  const box = document.getElementById("toasts");
  if (!box) return;
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  const icon = { ok: ICON.check, err: ICON.error, info: ICON.info }[kind] || ICON.info;
  t.innerHTML = `<div class="t-title"><span class="ic">${icon}</span><span></span></div><div class="t-body"></div>`;
  t.querySelector(".t-title span:last-child").textContent = title;
  t.querySelector(".t-body").textContent = body;
  box.append(t);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 220); }, ms);
}
const emit = (name, detail) => bus.dispatchEvent(new CustomEvent(name, { detail }));

/* ================= gate terminal ================= */
const SIGN = { dangerous: ["E", "error"], confirm: ["W", "warn"], auto: ["I", "info"] };

function initGate() {
  const form = $("#gate-form"), input = $("#gate-cmd"), out = $("#gate-out");
  const box = $("#ledger"), list = $("#ledger-list"), status = $("#ledger-status");
  const tamperBtn = $("#ledger-tamper"), verifyBtn = $("#ledger-verify");
  if (!form || !window.crypto?.subtle) return; // insecure context: keep the static example
  box.hidden = false;
  const short = (h) => `${h.slice(0, 8)}…${h.slice(-4)}`;

  function renderLedger(brokenAt = -1) {
    list.replaceChildren(...ledger.records.map((r, i) => {
      const li = document.createElement("li");
      if (i === ledger.records.length - 1) li.classList.add("fresh");
      if (i === brokenAt) li.classList.add("broken");
      li.innerHTML = `<span class="n">${i + 1}</span><span class="h">hash ${short(r.hash)} <span class="prev">prev ${short(r.prev_hash)}</span> ${r.action}</span>`;
      return li;
    }));
    if (!ledger.records.length) list.innerHTML = '<li><span class="n">~</span><span class="h prev">empty: check a command to add the first record</span></li>';
    tamperBtn.disabled = ledger.records.length === 0;
    verifyBtn.disabled = ledger.records.length === 0;
  }

  async function decide(cmd, tier, approved) {
    await record("you", "terminal", { command: cmd }, { approved, tier }, { mode: "auto", page: "jebat.online" });
    const n = ledger.records.length;
    status.className = "ledger-status";
    status.textContent = n === 1
      ? "Record 1 appended. Its prev field is 64 zeros, the start of the chain."
      : `Record ${n} appended. Its prev field is the hash of record ${n - 1}.`;
    notify("ledger", `record ${n} ${approved ? "approved" : "refused"}: ${tier}`, approved ? "ok" : "err");
    renderLedger();
  }

  function show(cmd) {
    const { tier, rule } = classifyCommand(cmd);
    const T = tier.toUpperCase();
    const [sign, sev] = SIGN[tier];
    diag[sign.toLowerCase()]++;
    emit("diag");
    const what = rule.startsWith("pattern") ? "matched pattern" : rule.startsWith("keyword") ? "matched keyword" : "no rule matched";
    out.innerHTML = `<p class="diag diag-${sev}"><span class="sign" aria-hidden="true">${sign}</span><span><span class="sev">${T}</span> <span class="virt">${what}</span> ${rule === "no rule matched" ? "" : "<code></code>"}</span></p>`;
    const code = $("code", out);
    if (code) code.textContent = rule.replace(/^pattern |^keyword /, "").replace(/^"|"$/g, "");
    if (tier === "auto") {
      const p = document.createElement("p");
      p.className = "result-ok";
      p.textContent = "Runs without a prompt.";
      out.append(p);
      decide(cmd, tier, true);
      return;
    }
    const float = document.createElement("div");
    float.className = "float";
    float.innerHTML = '<div class="float-title"><span>approval</span><span>terminal</span></div><pre class="ask"></pre><div class="decide"><button type="button" class="btn" data-v="y">Approve <span class="key" aria-hidden="true">Y</span></button><button type="button" class="btn" data-v="n">Deny <span class="key" aria-hidden="true">n</span></button></div>';
    $(".ask", float).textContent = `[${T}] terminal: ${cmd}\nProceed? [Y/n]: `;
    const hint = document.createElement("p");
    hint.className = "hint";
    hint.textContent = "With no person at the prompt, the call is refused.";
    out.append(float, hint);
    const row = $(".decide", float);
    row.addEventListener("click", async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const approved = b.dataset.v === "y";
      $$("button", row).forEach((x) => (x.disabled = true));
      const res = document.createElement("p");
      res.className = approved ? "result-ok" : "result-stop";
      res.textContent = approved ? "Approved. It runs, and the approval is on the record." : "Denied. Nothing runs, and the refusal is on the record.";
      hint.replaceWith(res);
      await decide(cmd, tier, approved);
    });
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const cmd = input.value.trim();
    // Python's \s and JS's \s differ on control characters, so refuse them rather than disagree with the source.
    // eslint-disable-next-line no-control-regex
    if (/[\u0000-\u001f\u007f\ufeff]/.test(cmd)) {
      input.setAttribute("aria-invalid", "true");
      out.innerHTML = '<p class="hint">That command contains control characters. Type it as plain text.</p>';
      input.focus();
      return;
    }
    if (!cmd) {
      input.setAttribute("aria-invalid", "true");
      out.innerHTML = '<p class="hint">Type a command first, for example <code>git status</code>.</p>';
      input.focus();
      return;
    }
    input.removeAttribute("aria-invalid");
    $$(".chip", form).forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.cmd === cmd)));
    show(cmd);
  });
  $$(".chip", form).forEach((c) => c.addEventListener("click", () => { input.value = c.dataset.cmd; form.requestSubmit(); }));

  verifyBtn.addEventListener("click", async () => {
    const v = await verify();
    status.className = "ledger-status " + (v.ok ? "ok" : "bad");
    status.textContent = v.ok ? `Chain intact: ${ledger.records.length} records verified.` : `Chain broken at record ${v.index + 1}: its hash no longer matches its contents.`;
    notify("verify", v.ok ? `${ledger.records.length} records, chain intact` : `chain broken at record ${v.index + 1}`, v.ok ? "ok" : "err");
    renderLedger(v.index);
  });
  tamperBtn.addEventListener("click", async () => {
    const first = ledger.records[0];
    if (!first) return;
    if (ledger.tampered === null) {
      ledger.tampered = first.output_hash;
      first.output_hash = await sha("edited:" + first.output_hash);
      tamperBtn.textContent = "undo edit";
      status.className = "ledger-status";
      status.textContent = "Record 1's output hash was changed after the fact. Run verify.";
    } else {
      first.output_hash = ledger.tampered;
      ledger.tampered = null;
      tamperBtn.textContent = "edit entry 1";
      status.className = "ledger-status";
      status.textContent = "Edit undone. Run verify again.";
    }
    renderLedger();
  });
  renderLedger();
  // The static example is not counted as a diagnostic; only checks the visitor runs are.
  const { tier } = classifyCommand(input.value.trim());
  show(input.value.trim());
  diag[SIGN[tier][0].toLowerCase()]--;
  emit("diag");
}

/* ================= recorded sessions: tabs ================= */
function initTabs() {
  const term = $("#term");
  if (!term) return;
  const tablist = $('[role="tablist"]', term), tabs = $$('[role="tab"]', term);
  tablist.hidden = false;
  term.classList.add("is-tabbed");
  const select = (tab, focus) => {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
    if (focus) tab.focus();
  };
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => select(t));
    t.addEventListener("keydown", (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (d) { e.preventDefault(); select(tabs[(i + d + tabs.length) % tabs.length], true); }
      if (e.key === "Home") { e.preventDefault(); select(tabs[0], true); }
      if (e.key === "End") { e.preventDefault(); select(tabs[tabs.length - 1], true); }
    });
  });
  select(tabs[0]);
}

/* ================= copy ================= */
function initCopy() {
  $$("[data-copyline]").forEach((btn) => {
    let t;
    btn.addEventListener("click", async () => {
      clearTimeout(t);
      try {
        await navigator.clipboard.writeText(btn.dataset.copyline);
        btn.dataset.state = "done";
        btn.textContent = "Copied";
        notify("clipboard", "command copied", "ok", 1800);
        t = setTimeout(() => { btn.dataset.state = ""; btn.textContent = "Copy"; }, 2000);
      } catch {
        notify("clipboard", "could not copy", "err");
      }
    });
  });
  $$(".copy").forEach((btn) => {
    // The first Copy button in a section owns that section's status line; the
    // extra section-level buttons (e.g. the CLI sheet) report in the toast so
    // they do not hijack the install/remote status readers.
    const section = btn.closest("section") || document;
    const peers = [...section.querySelectorAll(".copy")];
    const status = peers[0] === btn ? section.querySelector(".copy-status") : null;
    const lines = (() => {
      const src = document.getElementById(btn.dataset.copy);
      return src ? Math.max(1, src.innerText.trim().split("\n").length) : 0;
    })();
    let timer;
    btn.addEventListener("click", async () => {
      clearTimeout(timer);
      const text = document.getElementById(btn.dataset.copy).innerText.trim();
      try {
        if (!navigator.clipboard) throw new Error("no clipboard");
        await navigator.clipboard.writeText(text);
        btn.dataset.state = "done";
        btn.textContent = "Copied";
        if (status) {
          status.className = "copy-status";
          status.textContent = lines === 3
            ? "Three lines copied. Paste them into a terminal one at a time."
            : `${lines} line${lines === 1 ? "" : "s"} copied. Paste into a terminal.`;
        }
        notify("clipboard", "command copied", "ok", 2200);
        timer = setTimeout(() => { btn.dataset.state = ""; btn.textContent = "Copy"; if (status) status.textContent = ""; }, 2400);
      } catch {
        btn.dataset.state = "error";
        btn.textContent = "Copy";
        if (status) {
          status.className = "copy-status error";
          status.textContent = "The browser blocked clipboard access. Select the text and copy them by hand.";
        }
      }
    });
  });
}

/* ================= install ================= */
function openInstallModal() {
  const overlay = document.getElementById('install-modal-overlay');
  const result = document.getElementById('install-modal-result');
  // Re-parent to <body>: the overlay ships inside a scroll-reveal section whose
  // transform makes it the containing block for position:fixed, pinning the
  // "fullscreen" overlay to the section instead of the viewport.
  if (overlay && overlay.parentElement !== document.body) document.body.appendChild(overlay);
  if (overlay) { overlay.style.display = 'flex'; }
  if (result) { result.textContent = ''; result.className = 'install-modal-result'; }
}

function closeInstallModal() {
  const overlay = document.getElementById('install-modal-overlay');
  if (overlay) { overlay.style.display = 'none'; }
}

function checkInstallStatus() {
  const result = document.getElementById('install-modal-result');
  if (!result) return;
  result.className = 'install-modal-result';
  result.textContent = 'Checking the latest published version…';
  fetch('/.well-known/jebat-version', { cache: 'no-store' })
    .then((res) => {
      if (!res.ok) throw new Error('version endpoint missing');
      return res.text();
    })
    .then((txt) => {
      const v = txt.trim();
      result.textContent = `Latest published: ${v} — run \`jebat --version\` in your terminal and compare.`;
      result.className = 'install-modal-result ok';
    })
    .catch(() => {
      result.textContent = 'Version check unavailable. Run `jebat --version` in your terminal to verify your install.';
      result.className = 'install-modal-result';
    });
}

/* wire up on DOM ready */
initCopy();

/* This file loads as <script type="module">, so its functions live in module
   scope — invisible to the inline onclick="" handlers in the HTML. Publish the
   three modal handlers on window so those handlers resolve. */
window.openInstallModal = openInstallModal;
window.closeInstallModal = closeInstallModal;
window.checkInstallStatus = checkInstallStatus;

/* ================= the editor ================= */
const PAGES = [
  ["jebat.md", "landing/", "Agents that ask before they act. The gate demo, rules, sessions, install."],
  ["docs", "docs", "Installation, configuration, CLI, MCP, deployment and API reference."],
  ["install.html", "install.html", "Installer options, IDE and MCP setup."],
  ["harness.html", "harness.html", "The governed autonomy loop, gates and evidence."],
  ["news/", "news/", "AI, tooling and CVE news, refreshed on a schedule."],
  ["legal/privacy.md", "legal/privacy.html", "Privacy notice: no trackers on the site, opt-in local telemetry in the software."],
  ["legal/terms.md", "legal/terms.html", "Terms of use for the site, docs and MIT-licensed software."],
  ["legal/acceptable-use.md", "legal/acceptable-use.html", "Security tools only on systems you own or are authorised to test."],
  ["legal/security.md", "legal/security.html", "How to report a vulnerability, response targets, safe harbour."],
  ["proof.html", "proof.html", "Tool-call pipeline, project audit, features, memory, routing, deployment."],
  ["enterprise/", "enterprise/", "Managed and on-premises deployments by NusaByte."],
];
const KEYS = [
  ["j / k", "next or previous line"], ["{ / }", "previous or next section"], ["gg / G", "top or bottom"],
  ["za", "toggle the fold under the cursor"], ["zR / zM", "open or close all folds"],
  ["/", "find a file (Telescope)"], [":", "command line, try :help"], ["\\", "leader menu"],
  ["\\x", "intel panel: exploited CVEs and news"], ["?", "this list"], ["Esc", "close, back to NORMAL"],
];
const LEADER = [
  ["f", "find a file", "find"], ["e", "toggle the file tree", "tree"], ["i", "go to install", "install"],
  ["g", "go to the gate", "gate"], ["d", "open the docs", "docs"], ["l", "open the legal pages", "legal"],
  ["x", "intel: exploited CVEs and news", "intel"], ["k", "turn shortcuts off", "keysoff"],
];

let intelItems = [];
function initEditor() {
  const sl = $("#statusline"), bar = $("#cmdline-bar");
  if (!sl || !bar) return;
  const base = new URL($('link[rel="stylesheet"][href*="jebat-buffer"]').href).href.replace(/assets\/jebat-buffer\.css.*$/, "");
  const mode = $("#sl-mode"), file = $("#sl-file"), pct = $("#sl-pct"), pos = $("#sl-pos"), slDiag = $("#sl-diag");
  const msg = $("#cmd-msg"), modeEl = $("#cmd-mode"), form = $("#cmdline"), cmdInput = $("#cmd-input");
  const ts = $("#telescope"), tsInput = $("#ts-input"), tsList = $("#ts-results"), tsPrev = $("#ts-preview"), tsCount = $("#ts-count");
  const wk = $("#whichkey"), wkGrid = $("#wk-grid"), scrim = $("#scrim");
  const layout = $("#layout"), treeBtn = $("#tree-toggle"), keysBtn = $("#keys-toggle");
  const winbarCur = $("#winbar-cur");
  sl.hidden = false; bar.hidden = false; treeBtn.hidden = false;
  if (keysBtn) keysBtn.hidden = false;
  document.body.classList.add("nv-on");

  /* ---- numbered lines ---- */
  const lines = $$("main .buf .md").flatMap((md) => [...md.children].flatMap((el) => (el.matches("ul, ol") ? [...el.children] : [el])))
    .filter((el) => !el.hidden && !el.matches(".copy-status, .keys-toggle") && el.getClientRects().length);
  lines.forEach((el) => el.classList.add("ln"));
  // The gutter number sits on the first visual line of its block, like a wrapped line in Neovim.
  const measure = () => lines.forEach((el) => el.style.setProperty("--lh", getComputedStyle(el).lineHeight));
  measure();
  addEventListener("resize", measure, { passive: true });
  let cursor = 0, number = true, relative = true;
  const paintNumbers = () => {
    lines.forEach((el, i) => {
      el.classList.toggle("cursorline", i === cursor);
      if (!number) { el.removeAttribute("data-ln"); return; }
      el.dataset.ln = relative && i !== cursor ? String(Math.abs(i - cursor)) : String(i + 1);
      el.classList.toggle("cursorline", i === cursor);
    });
    pos.textContent = `${cursor + 1}:1`;
    const sec = lines[cursor]?.closest(".buf, .foot");
    const name = sec?.dataset.file || (sec?.classList.contains("foot") ? "footer" : "");
    if (name) {
      file.textContent = "~/jebat/" + name;
      if (winbarCur) winbarCur.textContent = name;
      $$('.tree a[href^="#"]').forEach((a) => {
        const on = Boolean(sec.id && a.getAttribute("href") === "#" + sec.id);
        if (on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
      });
    }
  };
  const setCursor = (i, scroll) => {
    cursor = Math.max(0, Math.min(lines.length - 1, i));
    paintNumbers();
    if (scroll) {
      const r = lines[cursor].getBoundingClientRect();
      const top = 100, bottom = innerHeight - 90;
      if (r.top < top || r.bottom > bottom) {
        movingUntil = Date.now() + 700;
        lines[cursor].scrollIntoView({ block: "center", behavior: "instant" });
      }
    }
  };
  let movingUntil = 0;
  const followScroll = () => {
    if (Date.now() < movingUntil) return;
    const target = innerHeight * 0.35;
    let best = 0, bestD = Infinity;
    lines.forEach((el, i) => { const d = Math.abs(el.getBoundingClientRect().top - target); if (d < bestD) { bestD = d; best = i; } });
    if (scrollY < 4) best = 0;
    if (best !== cursor) { cursor = best; paintNumbers(); }
  };
  let raf = 0;
  addEventListener("scroll", () => {
    if (raf) return;
    raf = requestAnimationFrame(() => {
      raf = 0;
      followScroll();
      const max = document.documentElement.scrollHeight - innerHeight;
      pct.textContent = scrollY <= 2 ? "Top" : scrollY >= max - 2 ? "Bot" : Math.round((scrollY / max) * 100) + "%";
    });
  }, { passive: true });
  paintNumbers();
  // a click sets the cursor; the scroll it may cause must not move the cursor somewhere else
  lines.forEach((el, i) => el.addEventListener("click", () => { movingUntil = Date.now() + 600; cursor = i; paintNumbers(); }));
  document.addEventListener("focusin", (e) => { const i = lines.findIndex((l) => l.contains(e.target)); if (i >= 0) { movingUntil = Date.now() + 600; cursor = i; paintNumbers(); } });

  /* ---- diagnostics in the statusline ---- */
  const paintDiag = () => {
    slDiag.innerHTML = diag.e + diag.w + diag.i
      ? `<span class="e"><span class="ic">${ICON.error}</span> ${diag.e}</span>&nbsp;<span class="w"><span class="ic">${ICON.warn}</span> ${diag.w}</span>&nbsp;<span class="i"><span class="ic">${ICON.info}</span> ${diag.i}</span>`
      : "";
  };
  bus.addEventListener("diag", paintDiag);
  paintDiag();

  /* ---- modes and messages ---- */
  let current = "NORMAL";
  const setMode = (m) => {
    current = m; mode.textContent = m; mode.className = "sl-mode " + m.toLowerCase();
    const sep = document.getElementById("sl-sep-mode");
    if (sep) sep.className = "sep from-mode " + m.toLowerCase();
    modeEl.textContent = m === "INSERT" || m === "VISUAL" ? `-- ${m} --` : "";
  };
  const say = (text, kind = "") => { msg.textContent = text; msg.className = "cmd-msg" + (kind ? " " + kind : ""); };
  document.addEventListener("focusin", (e) => {
    if (e.target === cmdInput || e.target === tsInput) return;
    if (e.target.matches("input, textarea")) setMode("INSERT");
  });
  document.addEventListener("focusout", (e) => {
    if (e.target === cmdInput || e.target === tsInput) return;
    if (e.target.matches("input, textarea") && current === "INSERT") setMode("NORMAL");
  });
  document.addEventListener("selectionchange", () => {
    if (current === "INSERT" || current === "COMMAND") return;
    const s = getSelection();
    const visual = s && !s.isCollapsed && $("#main")?.contains(s.anchorNode);
    if (visual && current !== "VISUAL") setMode("VISUAL");
    if (!visual && current === "VISUAL") setMode("NORMAL");
  });

  /* ---- shortcuts on/off (WCAG 2.1.4) ---- */
  let keysOn = store.get("jebat.keys") !== "off";
  const setKeys = (on) => {
    keysOn = on;
    store.set("jebat.keys", on ? "on" : "off");
    if (keysBtn) keysBtn.setAttribute("aria-pressed", String(on));
  };
  setKeys(keysOn);
  if (!keysOn) say("Keyboard shortcuts are off. Turn them on in the footer.");
  else {
    const nav = performance.getEntriesByType("navigation")[0];
    const ms = Math.round(nav ? nav.domContentLoadedEventEnd || performance.now() : performance.now());
    say(`${ms} ms to interactive on this visit. Press ? for keys, : for commands, / to find, \\x for intel.`);
  }
  keysBtn?.addEventListener("click", () => { setKeys(!keysOn); say(`Shortcuts ${keysOn ? "on" : "off"}.`); });

  /* ---- file tree ---- */
  const desktop = () => matchMedia("(min-width: 1024px)").matches;
  const treeOpen = () => (desktop() ? !layout.classList.contains("tree-closed") : layout.classList.contains("tree-open"));
  const syncTree = () => treeBtn.setAttribute("aria-expanded", String(treeOpen()));
  const toggleTree = () => {
    if (desktop()) layout.classList.toggle("tree-closed"); else layout.classList.toggle("tree-open");
    syncTree();
  };
  treeBtn.addEventListener("click", toggleTree);
  $$(".tree a").forEach((a) => a.addEventListener("click", () => { if (!desktop()) { layout.classList.remove("tree-open"); syncTree(); } }));
  matchMedia("(min-width: 1024px)").addEventListener("change", syncTree);
  syncTree();

  /* ---- file tree: folders fold on click (neo-tree) ---- */
  const FOLD_KEY = "jebat.tree.closed";
  const closedSet = new Set((store.get(FOLD_KEY) || "").split("|").filter(Boolean));
  $$(".tree li").forEach((li) => {
    const kids = li.querySelector(":scope > ul");
    const head = li.querySelector(":scope > a, :scope > .dir");
    if (!kids || !head) return;
    li.classList.add("has-kids");
    const name = head.textContent.trim();
    const glyph = head.querySelector(".glyph"), icon = head.querySelector(".ic");
    const set = (open) => {
      kids.hidden = !open;
      head.setAttribute("aria-expanded", String(open));
      if (glyph) glyph.textContent = open ? "▾" : "▸";
      if (icon) icon.textContent = open ? "\uE5FE" : "\uE5FF";
      if (open) closedSet.delete(name); else closedSet.add(name);
      store.set(FOLD_KEY, [...closedSet].join("|"));
    };
    if (head.matches(".dir")) { head.tabIndex = 0; head.setAttribute("role", "button"); }
    head.classList.add("fold-btn");
    head.setAttribute("aria-controls", (kids.id ||= "tree-" + Math.random().toString(36).slice(2, 8)));
    set(!closedSet.has(name));
    const toggle = (e) => { e.preventDefault(); set(kids.hidden); };
    head.addEventListener("click", toggle);
    head.addEventListener("keydown", (e) => {
      if (head.matches(".dir") && (e.key === "Enter" || e.key === " ")) toggle(e);
      if (e.key === "ArrowLeft" && !kids.hidden) toggle(e);
      if (e.key === "ArrowRight" && kids.hidden) toggle(e);
    });
  });

  /* ---- navigation ---- */
  const sections = () => $$("main .buf, main .foot");
  const go = (el) => {
    if (!el) return;
    const i = lines.findIndex((l) => el.contains(l));
    movingUntil = Date.now() + 700;
    el.scrollIntoView({ block: "start", behavior: "instant" });
    if (i >= 0) { cursor = i; paintNumbers(); }
    const h = $("h1, h2", el);
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  };
  const goHref = (href) => {
    if (href.startsWith("#")) { const el = $(href); if (el) { go(el); return true; } }
    location.href = /^https?:/.test(href) ? href : base + href;
    return true;
  };
  const sectionIndex = () => sections().findIndex((s) => s.contains(lines[cursor]));

  /* ---- floats: shared open/close ---- */
  let opener = null, openFloat = null;
  const closeFloats = (restore = true, keepOpener = false) => {
    const ae = document.activeElement;
    if (ae && (ts.contains(ae) || form.contains(ae) || wk.contains(ae) || ae === wk)) ae.blur();
    [ts, wk].forEach((f) => (f.hidden = true));
    scrim.hidden = true;
    form.hidden = true;
    if (openFloat) { setMode("NORMAL"); if (!msg.textContent.startsWith("E")) say(""); }
    openFloat = null;
    if (restore && opener && document.contains(opener)) opener.focus({ preventScroll: true });
    if (!keepOpener) opener = null;
  };
  const open = (kind) => {
    if (!openFloat && !opener) opener = document.activeElement;
    closeFloats(false, true);
    openFloat = kind;
    if (kind === "telescope") { scrim.hidden = false; ts.hidden = false; tsInput.value = ""; drawResults(""); tsInput.focus(); }
    if (kind === "cmd") { setMode("COMMAND"); form.hidden = false; say(""); msg.textContent = ""; cmdInput.value = ""; cmdInput.focus(); }
    if (kind === "help" || kind === "leader") {
      const rows = kind === "help" ? KEYS.map(([k, d]) => [k, d]) : LEADER.map(([k, d]) => ["\\" + k, d]);
      $("#wk-title").textContent = kind === "help"
        ? "Keys. Shortcuts never fire while you type in a field. Esc closes."
        : "Leader (\\). Press a key, or Esc to cancel.";
      wkGrid.innerHTML = rows.map(([k, d]) => `<div><dt>${k}</dt><dd>${d}</dd></div>`).join("");
      wk.hidden = false;
      wk.tabIndex = -1;
      wk.focus();
    }
  };
  scrim.addEventListener("click", () => closeFloats());
  document.addEventListener("pointerdown", (e) => {
    if ((openFloat === "help" || openFloat === "leader") && !wk.contains(e.target)) closeFloats(false);
  });
  wk.addEventListener("focusout", (e) => {
    if ((openFloat === "help" || openFloat === "leader") && !wk.contains(e.relatedTarget)) closeFloats(false);
  });

  /* ---- Telescope ---- */
  // filled by the intel feed when it loads
  const items = () => [
    ...sections().filter((s) => s.id).map((s) => {
      const h = $("h1, h2", s);
      const preview = [...$$(".md > *", s)].slice(0, 5).map((el) => (el.matches("h1, h2") ? `<div class="pv-h"><span class="pv-mk">${el.matches("h1") ? "#" : "##"}</span> ${escapeHtml(el.textContent.replace(/^#+/, "").trim())}</div>` : `<div>${escapeHtml(el.textContent.trim().slice(0, 160))}</div>`)).join("");
      return { name: s.dataset.file || s.id, where: h ? h.textContent.replace(/^#+/, "").trim() : "", href: "#" + s.id, preview };
    }),
    ...PAGES.filter(([name]) => !sections().some((s) => s.dataset.file === name)).map(([name, href, d]) => ({ name, where: "", href, preview: `<div class="pv-h">${escapeHtml(name)}</div><div>${escapeHtml(d)}</div>` })),
    ...intelItems.map((it) => ({ name: it.key, where: it.title.slice(0, 60), href: it.href, preview: `<div class="pv-h">${escapeHtml(it.key)}</div><div>${escapeHtml(it.title)}</div><div>${escapeHtml(it.sub)}</div><div>${escapeHtml(it.when)}</div>` })),
  ];
  let shown = [], sel = 0;
  const fuzzy = (q, t) => { let i = 0; for (const c of t.toLowerCase()) if (c === q[i]) i++; return i === q.length; };
  const drawResults = (q) => {
    const all = items();
    shown = all.filter((it) => fuzzy(q.toLowerCase().trim(), it.name + " " + it.where));
    sel = Math.min(sel, Math.max(shown.length - 1, 0));
    if (!q) sel = 0;
    tsList.innerHTML = shown.map((it, i) => `<li role="none"><a href="${it.href}" id="ts-opt-${i}" role="option" tabindex="-1" aria-selected="${i === sel}"><span>${escapeHtml(it.name)}</span><span class="where">${escapeHtml(it.where)}</span></a></li>`).join("") || '<li role="none" class="ts-preview">No match.</li>';
    tsCount.textContent = `${shown.length} / ${all.length}`;
    tsPrev.innerHTML = shown[sel]?.preview || "";
    if (shown.length) tsInput.setAttribute("aria-activedescendant", "ts-opt-" + sel); else tsInput.removeAttribute("aria-activedescendant");
  };
  tsInput.addEventListener("input", () => { sel = 0; drawResults(tsInput.value); });
  tsInput.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!shown.length) return;
      sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length;
      drawResults(tsInput.value);
    }
    if (e.key === "Enter" && shown[sel]) { e.preventDefault(); const h = shown[sel].href; closeFloats(false); goHref(h); }
  });
  tsList.addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (!a) return;
    e.preventDefault();
    closeFloats(false);
    goHref(a.getAttribute("href"));
  });

  /* ---- command line ---- */
  const JUMP = { install: "#install", gate: "#gate", sessions: "#sessions", faq: "#faq", why: "#why", top: "#top" };
  const runCommand = (raw) => {
    const c = raw.trim().replace(/^:/, "");
    closeFloats(true, true);
    if (!c) { opener = null; return; }
    if (/^\d+$/.test(c)) { setCursor(Number(c) - 1, true); return; }
    if (JUMP[c]) { if ($(JUMP[c])) { go($(JUMP[c])); return; } goHref("landing/" + JUMP[c]); return; }
    if (c === "docs") { goHref("docs"); return; }
    if (c === "legal") { goHref("legal/"); return; }
    if (c === "help" || c === "h") { open("help"); return; }
    opener = null;
    if (c === "tree" || c === "NvimTreeToggle" || c === "Neotree") { toggleTree(); return; }
    if (["intel", "Intel", "Trouble", "copen", "cw"].includes(c)) { toggleIntel(true); return; }
    if (c === "cclose" || c === "ccl") { toggleIntel(false); return; }
    const lane = c.match(/^intel\s+(\w+)$/);
    if (lane) { toggleIntel(true, lane[1]); return; }
    if (c === "keys off" || c === "keys on") { setKeys(c === "keys on"); say(`Shortcuts ${c.slice(5)}.`); return; }
    if (c === "set nu" || c === "set number") { number = true; paintNumbers(); return; }
    if (c === "set nonu" || c === "set nonumber") { number = false; paintNumbers(); return; }
    if (c === "set rnu" || c === "set relativenumber") { number = true; relative = true; paintNumbers(); return; }
    if (c === "set nornu" || c === "set norelativenumber") { relative = false; paintNumbers(); return; }
    const ed = c.match(/^e(?:dit)?\s+(.+)$/);
    if (ed) {
      const want = ed[1].trim();
      const hit = items().find((it) => it.name === want || it.name.endsWith("/" + want) || it.name.replace(/\.md$/, "") === want.replace(/\.md$/, ""));
      if (hit) { goHref(hit.href); return; }
      say(`E37: Can't find file "${want}" in this site. Try / to search.`, "err");
      return;
    }
    if (c === "w" || c === "w!" || c === "wq" || c === "x") { say("E45: 'readonly' option is set. The source is on GitHub.", "err"); return; }
    if (c === "q" || c === "q!" || c === "qa") { say("Nothing to quit. Close the tab whenever you like."); return; }
    say(`E492: Not an editor command: ${c}`, "err");
    opener = null;
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); runCommand(cmdInput.value); });
  cmdInput.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); closeFloats(); }
    if (e.key === "Backspace" && !cmdInput.value) { e.preventDefault(); closeFloats(); }
  });
  cmdInput.addEventListener("blur", () => { if (openFloat === "cmd") setTimeout(() => { if (openFloat === "cmd" && document.activeElement !== cmdInput) closeFloats(false); }, 0); });

  /* ---- intel panel (trouble.nvim style): assets/news.json, refreshed by scripts/fetch_news.py ---- */
  const intel = $("#intel"), intelTabs = $("#intel-tabs"), intelList = $("#intel-list"), intelMeta = $("#intel-meta");
  const slIntel = $("#sl-intel"), slIntelN = $("#sl-intel-n");
  const LANES = [
    ["cve", "exploited CVEs", ICON.bug], ["news", "security news", "\uF1EA"], ["ai", "AI", "\uF544"],
    ["tools", "tools", "\uF0AD"], ["ideas", "ideas", "\uF0EB"], ["hands_on", "hands-on", "\uF120"],
  ];
  let feed = null, lane = "cve", isel = 0, intelOpener = null;
  const intelOpen = () => !intel.hidden;
  const fmtDate = (d) => (d || "").slice(0, 10);
  const laneItems = (key) => (feed?.[key] || []).map((x) => key === "cve"
    ? { key: x.id, title: x.product, sub: x.name, when: fmtDate(x.added), href: `https://nvd.nist.gov/vuln/detail/${encodeURIComponent(x.id)}`, sign: "e" }
    : { key: x.source || key, title: x.title, sub: x.summary || "", when: fmtDate(x.date), href: x.url, sign: "i" });
  const drawIntel = () => {
    intelTabs.innerHTML = LANES.map(([k, label, icon]) => `<button type="button" role="tab" id="itab-${k}" aria-selected="${k === lane}" tabindex="${k === lane ? 0 : -1}"><span class="ic" aria-hidden="true">${icon}</span>${label}<span class="count">${feed?.[k]?.length ?? ""}</span></button>`).join("");
    const items = laneItems(lane);
    isel = Math.min(isel, Math.max(items.length - 1, 0));
    intelList.setAttribute("aria-labelledby", "itab-" + lane);
    intelList.innerHTML = items.length
      ? items.map((it, i) => `<li role="none"><a role="option" id="iopt-${i}" href="${escapeHtml(it.href)}" target="_blank" rel="noopener" tabindex="-1" aria-selected="${i === isel}"><span class="sign ${it.sign}" aria-hidden="true">${it.sign === "e" ? ICON.error : ICON.info}</span><span class="key">${escapeHtml(it.key)}</span><span class="what">${escapeHtml(it.title)} <span class="sub">${escapeHtml(it.sub)}</span></span><span class="when">${escapeHtml(it.when)}</span></a></li>`).join("")
      : '<li class="intel-empty" role="none">Nothing in this lane.</li>';
    if (items.length) intelList.setAttribute("aria-activedescendant", "iopt-" + isel); else intelList.removeAttribute("aria-activedescendant");
    if (feed) {
      const age = Math.round((Date.now() - Date.parse(feed.updated)) / 86400000);
      intelMeta.innerHTML = `<span>updated ${escapeHtml(fmtDate(feed.updated))}${age > 0 ? ` (${age} day${age === 1 ? "" : "s"} ago)` : ""}</span><a href="${base}news/${lane}/">open news/${lane}/</a>`;
    }
  };
  const loadIntel = async () => {
    if (feed) return true;
    try {
      const nv = document.querySelector('meta[name="jebat-news-v"]')?.content || "";
      const r = await fetch(base + "assets/news.json" + (nv ? "?v=" + encodeURIComponent(nv) : ""), { cache: "no-cache" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      feed = await r.json();
      intelItems = [...laneItems("cve"), ...laneItems("news")];
      slIntel.hidden = false;
      slIntelN.textContent = String(feed.cve?.length ?? 0);
      // freshness: make the chip's tooltip carry the feed's updated date
      slIntel.title = `Intel feed updated ${fmtDate(feed.updated)}`;
      slIntel.setAttribute("aria-label", `Intel: ${feed.cve?.length ?? 0} exploited CVEs, updated ${fmtDate(feed.updated)}`);
      return true;
    } catch (err) {
      intelList.innerHTML = `<li class="intel-empty" role="none">Could not load the feed (${escapeHtml(String(err.message || err))}). <button type="button" class="btn" id="intel-retry">Retry</button> or open <a href="${base}news/">news/</a>.</li>`;
      $("#intel-retry")?.addEventListener("click", async () => { if (await loadIntel()) drawIntel(); });
      notify("intel", "feed did not load", "err");
      return false;
    }
  };
  const toggleIntel = async (open = !intelOpen(), toLane) => {
    if (toLane && LANES.some(([k]) => k === toLane)) lane = toLane;
    if (!open) {
      const hadFocus = intel.contains(document.activeElement);
      intel.hidden = true; document.body.classList.remove("intel-open"); slIntel.setAttribute("aria-expanded", "false");
      const back = intelOpener && document.contains(intelOpener) && !intelOpener.closest("[hidden], #whichkey, #telescope, #cmdline") ? intelOpener : null;
      if (back && back !== document.body) back.focus({ preventScroll: true });
      // focus must never stay inside the hidden panel, or every shortcut is swallowed
      if (hadFocus && (intel.contains(document.activeElement) || document.activeElement === document.body)) $("#main").focus({ preventScroll: true });
      intelOpener = null; return;
    }
    const ae = document.activeElement;
    if (!intelOpener && ae && !ae.closest("#whichkey, #telescope, #cmdline, #intel")) intelOpener = ae;
    intel.hidden = false; document.body.classList.add("intel-open"); slIntel.setAttribute("aria-expanded", "true");
    intelList.innerHTML = '<li class="intel-empty" role="none" aria-busy="true">Loading assets/news.json</li>';
    if (await loadIntel()) drawIntel();
    intelList.focus({ preventScroll: true });
  };
  slIntel.addEventListener("click", () => toggleIntel());
  $("#intel-close").addEventListener("click", () => toggleIntel(false));
  intelTabs.addEventListener("click", (e) => { const b = e.target.closest("[role=tab]"); if (!b) return; lane = b.id.slice(5); isel = 0; drawIntel(); b.focus(); });
  intelTabs.addEventListener("keydown", (e) => {
    const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!d) return;
    e.preventDefault();
    const i = (LANES.findIndex(([k]) => k === lane) + d + LANES.length) % LANES.length;
    lane = LANES[i][0]; isel = 0; drawIntel(); $("#itab-" + lane).focus();
  });
  intelList.addEventListener("keydown", (e) => {
    const n = laneItems(lane).length;
    const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[e.key];
    if (step && n) { e.preventDefault(); e.stopPropagation(); isel = (isel + step + n) % n; drawIntel(); $("#iopt-" + isel)?.scrollIntoView({ block: "nearest" }); return; }
    if (e.key === "Enter" && n) { e.preventDefault(); $("#iopt-" + isel)?.click(); return; }
    if (e.key === "Tab" && !e.shiftKey) return;
    if (e.key === "q" || e.key === "Escape") { e.preventDefault(); e.stopPropagation(); toggleIntel(false); }
  });
  // the statusline count is shown once the feed is fetched; fetch it when the browser is idle
  (window.requestIdleCallback || ((f) => setTimeout(f, 800)))(() => loadIntel());

  /* ---- folds ---- */
  const foldAt = () => lines[cursor]?.closest("details") || (lines[cursor]?.matches("details") ? lines[cursor] : null);

  /* ---- key handling ---- */
  let pending = "";
  let pendingAt = 0;
  document.addEventListener("keydown", (e) => {
    if (openFloat) {
      if (e.key === "Escape") { e.preventDefault(); closeFloats(); return; }
      if (openFloat === "leader" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const hit = LEADER.find(([k]) => k === e.key);
        e.preventDefault();
        closeFloats(!hit || !['find'].includes(hit[2]), hit && hit[2] === 'find');
        if (!hit) return;
        const act = hit[2];
        if (act === "find") open("telescope");
        if (act === "tree") toggleTree();
        if (act === "install") runCommand("install");
        if (act === "gate") runCommand("gate");
        if (act === "docs") goHref("docs");
        if (act === "legal") goHref("legal/");
        if (act === "intel") toggleIntel(true);
        if (act === "keysoff") { setKeys(false); say("Shortcuts off. Turn them on in the footer."); }
        return;
      }
      if (openFloat === "help" && e.key === "Tab" && wk.contains(document.activeElement)) e.preventDefault();
      if (openFloat === "telescope" && e.key === "Tab") { e.preventDefault(); tsInput.focus(); }
      return;
    }
    if (["Shift", "Control", "Alt", "Meta", "CapsLock"].includes(e.key)) return;
    if (!keysOn || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.closest("input, textarea, select, [contenteditable]")) { if (e.key === "Escape") e.target.blur(); return; }
    if (e.target.closest("#intel")) return;
    const now = Date.now();
    const seq = (now - pendingAt < 700 ? pending : "") + e.key;
    pending = ""; pendingAt = now;
    const list = sections();
    switch (seq) {
      case "j": e.preventDefault(); setCursor(cursor + 1, true); return;
      case "k": e.preventDefault(); setCursor(cursor - 1, true); return;
      case "}": go(list[Math.min(sectionIndex() + 1, list.length - 1)]); return;
      case "{": go(list[Math.max(sectionIndex() - (lines[cursor] === lines.find((l) => list[sectionIndex()]?.contains(l)) ? 1 : 0), 0)]); return;
      case "G": movingUntil = now + 700; scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }); setCursor(lines.length - 1, false); return;
      case "gg": movingUntil = now + 700; scrollTo({ top: 0, behavior: "instant" }); setCursor(0, false); return;
      case "za": { const f = foldAt(); if (f) f.open = !f.open; else say("E490: No fold found", "err"); return; }
      case "zo": { const f = foldAt(); if (f) f.open = true; return; }
      case "zc": { const f = foldAt(); if (f) f.open = false; return; }
      case "zR": $$("details.fold").forEach((d) => (d.open = true)); return;
      case "zM": $$("details.fold").forEach((d) => (d.open = false)); return;
      case "/": e.preventDefault(); open("telescope"); return;
      case ":": e.preventDefault(); open("cmd"); return;
      case "?": e.preventDefault(); open("help"); return;
      case "\\": e.preventDefault(); open("leader"); return;
      case "Escape": if (intelOpen()) toggleIntel(false); say(""); return;
      case "g": case "z": pending = seq; pendingAt = now; return;
      default: return;
    }
  });
}

/* ================= workflow diagrams light up in order ================= */
function initFlows() {
  if (!document.documentElement?.classList) return; // not a browser page (the parity test imports this file in Node)
  document.documentElement.classList.add("js-ready");
  const flows = $$(".flow");
  if (!flows.length || !("IntersectionObserver" in window)) { flows.forEach((f) => f.classList.add("lit")); return; }
  const io = new IntersectionObserver((entries) => entries.forEach((en) => {
    if (en.isIntersecting) { en.target.classList.add("lit"); io.unobserve(en.target); }
  }), { threshold: 0.25 });
  flows.forEach((f) => io.observe(f));
}

/* ================= sections arrive as they scroll into view ================= */
// A deep link jumps before fonts and the replay settle; land on the anchor again once they have.
function settleHash() {
  if (!location.hash || !document.fonts) return;
  let target = null;
  try { target = document.querySelector(decodeURIComponent(location.hash)); } catch { return; }
  if (!target) return;
  const land = () => { if (Math.abs(target.getBoundingClientRect().top) > 140) target.scrollIntoView({ block: "start", behavior: "instant" }); };
  document.fonts.ready.then(() => requestAnimationFrame(land));
  addEventListener("load", () => setTimeout(land, 300), { once: true });
}

function initReveal() {
  if (!document.documentElement?.classList) return;
  settleHash();
  const blocks = $$("main .buf:not(.hero), .foot");
  if (!("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    blocks.forEach((b) => b.classList.add("seen"));
    return;
  }
  const io = new IntersectionObserver((entries) => entries.forEach((en) => {
    if (en.isIntersecting) { en.target.classList.add("seen"); io.unobserve(en.target); }
  }), { rootMargin: "0px 0px -8% 0px", threshold: 0.05 });
  blocks.forEach((b) => {
    // anything already on screen (a deep link, a reload half way down) shows at once
    const r = b.getBoundingClientRect();
    if (r.top < innerHeight && r.bottom > 0) b.classList.add("seen"); else io.observe(b);
  });
}

/* ================= replay of a recorded session (assets/jebat-session.json) ================= */
function initReplay() {
  const box = $("#replay");
  if (!box) return;
  const pre = $("pre", box), playBtn = $("#replay-play"), meta = $("#replay-meta");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let data = null, timer = 0, running = false;
  const write = (cls, text) => { const s = document.createElement("span"); if (cls) s.className = cls; s.textContent = text; pre.append(s); };
  const caret = () => { $(".r-caret", pre)?.remove(); const c = document.createElement("span"); c.className = "r-caret"; c.setAttribute("aria-hidden", "true"); pre.append(c); };
  const finish = () => { running = false; playBtn.textContent = "replay"; playBtn.disabled = false; caret(); };
  const renderAll = () => {
    pre.textContent = "";
    data.steps.forEach((s) => { write("r-cmd", `$ ${s.cmd}\n`); write("", s.events.map((e) => e[1]).join("")); });
    finish();
  };
  const play = () => {
    if (!data || running) return;
    if (reduced) { renderAll(); return; }
    running = true; playBtn.disabled = true; playBtn.textContent = "playing";
    pre.textContent = "";
    const queue = [];
    let t = 0;
    data.steps.forEach((s) => {
      t += 500; queue.push([t, "r-cmd", `$ ${s.cmd}\n`]);
      s.events.forEach(([dt, text]) => queue.push([t + dt * 1000, "", text]));
      t += (s.events.at(-1)?.[0] || 0) * 1000 + 700;
    });
    const start = performance.now();
    const tick = () => {
      const now = performance.now() - start;
      while (queue.length && queue[0][0] <= now) { const [, cls, text] = queue.shift(); $(".r-caret", pre)?.remove(); write(cls, text); caret(); pre.scrollTop = pre.scrollHeight; }
      if (queue.length) timer = requestAnimationFrame(tick); else finish();
    };
    caret();
    timer = requestAnimationFrame(tick);
  };
  playBtn.addEventListener("click", play);
  (() => { const u = new URL("../assets/jebat-session.json", $('script[src*="jebat-buffer.js"]').src); u.searchParams.set("v", "2027"); return fetch(u); })().then((r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }).then((d) => {
    data = d;
    meta.textContent = `recorded ${d.recorded}, ${d.environment}. Timings are the real ones.`;
    playBtn.hidden = false;
    renderAll();
    if (!reduced && "IntersectionObserver" in window) {
      const io = new IntersectionObserver((en) => { if (en[0].isIntersecting) { io.disconnect(); play(); } }, { threshold: 0.4 });
      io.observe(box);
    }
  }).catch((err) => { meta.textContent = `The recording did not load (${err.message}). The captures below are the same output.`; });
}

/* ================= scrollbar marks (satellite.nvim) ================= */
function initSatellite() {
  if (typeof document.body?.classList?.contains !== "function" || !document.body.classList.contains("nv-on")) return;
  const bar = document.createElement("div");
  bar.className = "satellite";
  bar.setAttribute("aria-hidden", "true");
  document.body.append(bar);
  const thumb = document.createElement("div");
  thumb.className = "sat-thumb";
  bar.append(thumb);
  const paint = () => {
    const H = document.documentElement.scrollHeight, h = bar.clientHeight;
    if (!H || !h) return;
    thumb.style.top = `${(scrollY / H) * h}px`;
    thumb.style.height = `${Math.max(24, (innerHeight / H) * h)}px`;
  };
  const marks = () => {
    $$(".sat-mark", bar).forEach((m) => m.remove());
    const H = document.documentElement.scrollHeight, h = bar.clientHeight;
    $$("main h2, main .diag-error").forEach((el) => {
      const m = document.createElement("div");
      m.className = "sat-mark " + (el.matches("h2") ? "h2" : "err");
      m.style.top = `${((el.getBoundingClientRect().top + scrollY) / H) * h}px`;
      m.addEventListener("click", () => el.scrollIntoView({ block: "start", behavior: "instant" }));
      bar.append(m);
    });
  };
  addEventListener("scroll", () => requestAnimationFrame(paint), { passive: true });
  addEventListener("resize", () => { marks(); paint(); }, { passive: true });
  bus.addEventListener("diag", () => setTimeout(marks, 50));
  marks(); paint();
}

/* ================= footer folds ================= */
function initFooter() {
  const groups = $$(".foot-group");
  if (!groups.length) return;
  groups.forEach((g) => { g.querySelector("summary").dataset.count = `${$$(".foot-links a", g).length} links`; });
  const mq = matchMedia("(max-width: 760px)");
  // wide screens: the label is just a label, not a control, so it leaves the tab order
  const sync = () => groups.forEach((g) => { g.open = !mq.matches; g.querySelector("summary").tabIndex = mq.matches ? 0 : -1; });
  // wide screens always show every row; on a phone the groups start folded
  mq.addEventListener("change", sync);
  sync();
  groups.forEach((g) => g.querySelector("summary").addEventListener("click", (e) => { if (!mq.matches) e.preventDefault(); }));
}

function escapeHtml(s) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

initGate();
initTabs();
initCopy();
initEditor();
initFooter();
initFlows();
initReveal();
initReplay();
initSatellite();
// the CLI feature tour is a static directory list + stacked sections: no script needed.



// 2027 welcome: one restrained, non-blocking note per visitor. It never traps
// focus or hides the page, and the closed state persists in localStorage so a
// reader is not shown the same offer on every visit (popup guides: cap
// frequency per visitor, suppress after dismissal, avoid stacking).
(() => {
  const popup = document.getElementById("welcome-2027");
  if (!popup) return;
  const KEY = "jebat.welcome.2027";
  const SEEN = "jebat.seen";
  const returning = store.get(KEY) === "1" || store.get(SEEN) === "1";
  try { store.set(SEEN, "1"); } catch (_) {}
  if (returning) {
    // Returning readers get the lighter "welcome back" variant once.
    if (store.get("jebat.welcome.back") === "1") return;
    popup.querySelectorAll(".welcome-more").forEach((el) => { el.hidden = false; });
    popup.querySelector(".welcome-kicker").textContent = "2027 · welcome back";
    store.set("jebat.welcome.back", "1");
  }
  const close = () => {
    popup.hidden = true;
    store.set(KEY, "1");
    store.set("jebat.welcome.back", "1");
    document.removeEventListener("keydown", onKey);
  };
  const onKey = (event) => { if (event.key === "Escape") close(); };
  popup.querySelectorAll("[data-welcome-close]").forEach((b) => b.addEventListener("click", close));
  popup.querySelector("a[href='#cli']")?.addEventListener("click", close);
  document.addEventListener("keydown", onKey);
  // Appears after the first paint so it never competes with the fold.
  setTimeout(() => { if (store.get(KEY) !== "1") popup.hidden = false; }, 700);
})();
