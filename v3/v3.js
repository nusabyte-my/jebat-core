/* JEBAT landing v3 (/v3/): recorded captures, tool-gate explorer, install tabs, copy.
   Nothing here runs a command or contacts anything except the capture file. */
'use strict';

const CAPTURES_URL = '../assets/jebat-cli-captures.json';
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const live = $('#live');
const announce = msg => { live.textContent = ''; requestAnimationFrame(() => { live.textContent = msg; }); };

/* Roving focus for tablists and radiogroups: arrows, Home, End. */
function rove(items, onPick, selAttr) {
  const pick = (item, focus) => {
    items.forEach(el => {
      const on = el === item;
      el.setAttribute(selAttr, String(on));
      el.tabIndex = on ? 0 : -1;
    });
    if (focus) item.focus();
    onPick(item);
  };
  items.forEach((item, i) => {
    item.addEventListener('click', () => pick(item, false));
    item.addEventListener('keydown', e => {
      const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
      let next = null;
      if (e.key in keys) next = items[(i + keys[e.key] + items.length) % items.length];
      else if (e.key === 'Home') next = items[0];
      else if (e.key === 'End') next = items[items.length - 1];
      if (next) { e.preventDefault(); pick(next, true); }
    });
  });
}

/* ---------- recorded captures ---------- */
let captures = null;
let currentCapture = 'status';
const termOut = $('#term-out');
const termErr = $('#term-error');
const termTabs = $$('#term-tabs [role="tab"]');

function renderCapture(key) {
  currentCapture = key;
  const tab = termTabs.find(t => t.dataset.capture === key);
  termOut.setAttribute('aria-labelledby', tab.id);
  if (!captures) return;
  const c = captures.commands[key];
  termOut.textContent = '';
  const prompt = document.createElement('span');
  prompt.className = 'prompt';
  prompt.textContent = '$ ' + c.command;
  termOut.append(prompt, '\n' + c.output);
}

function renderWorkflows() {
  const box = $('#wf-rows');
  box.textContent = '';
  box.setAttribute('aria-busy', 'false');
  const out = captures && captures.commands.workflow ? captures.commands.workflow.output : '';
  const rows = out.split('\n').map(l => l.match(/^([a-z0-9-]+):\s*(.+)$/)).filter(Boolean);
  if (!rows.length) {
    const p = document.createElement('p');
    p.className = 'rows-empty';
    p.textContent = 'The recorded workflow list did not load. Retry above, or run jebat workflow list after installing.';
    box.append(p);
    return;
  }
  rows.forEach(([, name, desc]) => {
    const row = document.createElement('div');
    row.className = 'row';
    const code = document.createElement('code');
    code.textContent = name;
    const p = document.createElement('p');
    p.textContent = desc;
    row.append(code, p);
    box.append(row);
  });
}

async function loadCaptures() {
  termErr.hidden = true;
  termOut.hidden = false;
  termOut.setAttribute('aria-busy', 'true');
  termOut.textContent = 'Loading recorded output\u2026';
  try {
    const res = await fetch(CAPTURES_URL, { cache: 'no-cache' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (!data || !data.commands || !data.commands.status) throw new Error('unexpected shape');
    captures = data;
    $('#term-date').textContent = 'captured ' + data.captured_on;
    termOut.setAttribute('aria-busy', 'false');
    renderCapture(currentCapture);
  } catch (err) {
    termOut.hidden = true;
    termOut.setAttribute('aria-busy', 'false');
    termErr.hidden = false;
  }
  renderWorkflows();
}

rove(termTabs, t => renderCapture(t.dataset.capture), 'aria-selected');
$('#term-retry').addEventListener('click', loadCaptures);
loadCaptures();

/* ---------- tool-gate explorer: mirrors _should_approve_tool() in auto mode ---------- */
const gate = { tier: 'auto', op: 'approve' };
const step = name => $(`#path [data-step="${name}"]`);

function evaluate({ tier, op }) {
  if (tier === 'auto') return { approve: 'Auto-tier calls pass without a prompt.', ran: true };
  const label = tier.toUpperCase();
  if (op === 'approve') return { approve: `The operator sees "[${label}] tool: detail. Proceed? [Y/n]" and answers yes.`, ran: true, waited: true };
  if (op === 'decline') return { approve: `The operator sees "[${label}] tool: detail. Proceed? [Y/n]" and answers no.`, ran: false, reason: 'the operator declined' };
  return { approve: 'No interactive operator is attached, so the call is rejected without a prompt.', ran: false, reason: 'nobody was there to approve it' };
}

function renderGate() {
  const r = evaluate(gate);
  $('#operator-wrap').hidden = gate.tier === 'auto';
  $('#approve-text').textContent = r.approve;
  step('lookup').dataset.state = 'done';
  step('classify').dataset.state = 'done';
  step('approve').dataset.state = r.ran ? (r.waited ? 'wait' : 'done') : 'stop';
  step('execute').dataset.state = r.ran ? 'done' : 'skip';
  step('record').dataset.state = 'done';
  const verdict = $('#verdict');
  verdict.className = 'verdict ' + (r.ran ? 'ran' : 'refused');
  verdict.textContent = '';
  const b = document.createElement('b');
  b.textContent = r.ran ? 'RAN' : 'REFUSED';
  const code = document.createElement('code');
  code.textContent = r.ran ? 'approved=True' : 'approved=False';
  verdict.append(b, r.ran
    ? 'The call executed and was recorded with '
    : `The tool did not run because ${r.reason}. The step is recorded with `, code, '.');
}

rove($$('#tier-pick [role="radio"]'), el => { gate.tier = el.dataset.tier; renderGate(); }, 'aria-checked');
rove($$('#op-pick [role="radio"]'), el => { gate.op = el.dataset.op; renderGate(); }, 'aria-checked');
renderGate();

/* ---------- install methods ---------- */
const INSTALL = {
  setup: {
    req: 'Requires Node.js 18+ or Bun 1.0+. Works on Windows without bash. Detects Python and installed IDEs and asks before each step.',
    code: '# Preview the plan without changing anything\nnpx @nusabyte/jebat setup --dry-run\n\n# Run it, answering each prompt\nnpx @nusabyte/jebat setup\n\n# With Bun instead of npm\nbunx @nusabyte/jebat setup'
  },
  script: {
    req: 'Requires Python 3.11+ with venv, Git, curl, and Bash on Linux, macOS, or WSL. Read the script before running it: it downloads dependencies and may set up local inference.',
    code: '# Download and read the installer first\ncurl -fsSL https://jebat.online/install.sh -o install-jebat.sh\nless install-jebat.sh\nbash install-jebat.sh --mcp'
  },
  ide: {
    req: 'For a machine that already has JEBAT. This prints configuration; it does not install JEBAT or set up a model provider.',
    code: '# Print templates for your IDE\njebat mcp ide-config\n\n# Local stdio server entry\n{\n  "mcpServers": {\n    "jebat": {\n      "command": "jebat",\n      "args": ["mcp", "serve", "--transport", "stdio"]\n    }\n  }\n}'
  },
  docker: {
    req: 'Requires Docker Engine with Compose, a JEBAT checkout, and .env.production with a server API key. Keep the port private or behind authenticated TLS.',
    code: '# Review the rendered configuration first\ndocker compose -f infra/vps/vps/docker-compose.mcp.yml config\n\n# Start once credentials are in place\ndocker compose -f infra/vps/vps/docker-compose.mcp.yml up -d\n\n# Read the real health status\ndocker inspect --format \'{{.State.Health.Status}}\' jebat-mcp'
  }
};
function renderInstall(tab) {
  const m = INSTALL[tab.dataset.method];
  $('#inst-panel').setAttribute('aria-labelledby', tab.id);
  $('#inst-req').textContent = m.req;
  $('#inst-code').textContent = m.code;
  $('#inst-note').textContent = '';
}
const instTabs = $$('#inst-tabs [role="tab"]');
rove(instTabs, renderInstall, 'aria-selected');
renderInstall(instTabs[0]);

/* ---------- copy ---------- */
$$('[data-copy]').forEach(btn => {
  btn.addEventListener('click', async () => {
    const src = document.getElementById(btn.dataset.copy);
    const note = document.getElementById(btn.dataset.note);
    try {
      if (!navigator.clipboard || !window.isSecureContext) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(src.textContent);
      note.className = 'copy-note ok';
      note.textContent = 'Copied to the clipboard.';
    } catch (err) {
      const range = document.createRange();
      range.selectNodeContents(src);
      const sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      note.className = 'copy-note err';
      note.textContent = 'The browser blocked clipboard access. The text is selected: press Ctrl+C or Cmd+C.';
    }
    announce(note.textContent);
  });
});
