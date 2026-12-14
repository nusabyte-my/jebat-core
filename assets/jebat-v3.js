/* JEBAT landing v3: recorded-output replay, install tabs, copy. No agent execution. */
'use strict';

const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

/* Roving-tabindex tablist with arrow / Home / End keys. */
function initTablist(list, onSelect) {
  const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
  const select = (tab, focus) => {
    tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
    });
    if (focus) tab.focus();
    onSelect(tab);
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => select(tab, false));
    tab.addEventListener('keydown', e => {
      let next = null;
      if (e.key === 'ArrowRight') next = tabs[(i + 1) % tabs.length];
      else if (e.key === 'ArrowLeft') next = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (e.key === 'Home') next = tabs[0];
      else if (e.key === 'End') next = tabs[tabs.length - 1];
      if (next) { e.preventDefault(); select(next, true); }
    });
  });
}

/* Terminal: type the recorded command, then reveal its recorded output. */
const termTabs = document.querySelector('.term-tabs');
const replayBtn = document.getElementById('term-replay');
let replayTimer = 0;

function showCapture(panel, animate) {
  window.clearTimeout(replayTimer);
  const cmd = panel.querySelector('.cmd');
  const out = panel.querySelector('.out');
  const full = cmd.dataset.full || cmd.textContent;
  cmd.dataset.full = full;
  if (!animate || reducedMotion.matches) {
    cmd.textContent = full;
    cmd.classList.remove('is-typing');
    out.classList.remove('is-hidden');
    replayBtn.disabled = false;
    replayBtn.removeAttribute('aria-busy');
    return;
  }
  replayBtn.disabled = true;
  replayBtn.setAttribute('aria-busy', 'true');
  out.classList.add('is-hidden');
  cmd.classList.add('is-typing');
  cmd.textContent = '';
  let i = 0;
  const step = () => {
    i += 1;
    cmd.textContent = full.slice(0, i);
    if (i < full.length) { replayTimer = window.setTimeout(step, 38); return; }
    replayTimer = window.setTimeout(() => {
      cmd.classList.remove('is-typing');
      out.classList.remove('is-hidden');
      replayBtn.disabled = false;
      replayBtn.removeAttribute('aria-busy');
    }, 220);
  };
  replayTimer = window.setTimeout(step, 180);
}

function activePanel() {
  return document.querySelector('.term .cap:not([hidden])');
}

if (termTabs && replayBtn) {
  initTablist(termTabs, tab => {
    document.querySelectorAll('.term .cap').forEach(p => { p.hidden = p.id !== tab.getAttribute('aria-controls'); });
    showCapture(activePanel(), true);
  });
  replayBtn.addEventListener('click', () => showCapture(activePanel(), true));
  /* Replay once when the terminal first scrolls into view. */
  const term = document.querySelector('.term');
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) { io.disconnect(); showCapture(activePanel(), true); }
    }, { threshold: 0.4 });
    io.observe(term);
  }
}

/* Install methods. Commands mirror the main landing page (assets/jebat-landing.js). */
const INSTALL = {
  cli: {
    req: '<strong>Requires:</strong> Python 3.11+ with venv support, Git, curl and Bash on Linux, macOS or WSL. The installer downloads dependencies and may provision local inference.',
    cmd: null
  },
  npx: {
    req: '<strong>Requires:</strong> Node.js 18+ with npm and Python 3.11+. First use may download the installer and dependencies. No repository clone is needed.',
    cmd: '# Requires Node.js and Python 3.11+ already installed\nnpx @nusabyte/jebat mcp serve --transport stdio\n\n# Check the local setup\nnpx @nusabyte/jebat doctor'
  },
  docker: {
    req: '<strong>Requires:</strong> Docker Engine with Compose, a JEBAT checkout, <code>.env.production</code> with a server API key, and the external network and data volume declared in the Compose file. Keep the port private or put authenticated access behind TLS.',
    cmd: '# From a configured checkout: review external networks, volumes and env_file first\ndocker compose -f infra/vps/vps/docker-compose.mcp.yml config\n\n# Start only after providing the required environment and credentials\ndocker compose -f infra/vps/vps/docker-compose.mcp.yml up -d\n\n# Inspect the actual health result\ndocker inspect --format \'{{.State.Health.Status}}\' jebat-mcp'
  },
  ide: {
    req: '<strong>Requires:</strong> JEBAT installed on the IDE\u2019s machine and an MCP-capable IDE. This step does not install JEBAT or configure a model provider.',
    cmd: '# Print the templates, then copy the section for your IDE\njebat mcp ide-config\n\n# Local stdio server entry for your IDE configuration\n# command: jebat\n# args: ["mcp", "serve", "--transport", "stdio"]'
  }
};

const installCmd = document.getElementById('install-cmd');
const installReq = document.getElementById('install-req');
const installPanel = document.getElementById('install-panel');
const seg = document.querySelector('.seg');
if (installCmd && seg) {
  INSTALL.cli.cmd = installCmd.textContent;
  initTablist(seg, tab => {
    const m = INSTALL[tab.dataset.method];
    if (!m) return;
    installCmd.textContent = m.cmd;
    installReq.innerHTML = m.req;
    installPanel.setAttribute('aria-labelledby', tab.id);
    setCopyState('', '');
  });
}

/* Copy with loading, success and error states. */
const copyBtn = document.getElementById('copy-install');
const copyStatus = document.getElementById('copy-status');
let copyReset = 0;

function setCopyState(state, message) {
  window.clearTimeout(copyReset);
  if (!copyBtn) return;
  copyBtn.dataset.state = state;
  copyBtn.textContent = state === 'success' ? 'Copied' : state === 'error' ? 'Retry' : 'Copy';
  copyStatus.textContent = message;
  copyStatus.classList.toggle('is-error', state === 'error');
}

if (copyBtn) {
  copyBtn.addEventListener('click', async () => {
    if (copyBtn.disabled) return;
    copyBtn.disabled = true;
    copyBtn.setAttribute('aria-busy', 'true');
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('unavailable');
      await navigator.clipboard.writeText(installCmd.textContent);
      setCopyState('success', 'Commands copied. Read the installer before running it.');
      copyReset = window.setTimeout(() => setCopyState('', ''), 2400);
    } catch (err) {
      setCopyState('error', 'Clipboard access was blocked. Select the commands and copy them manually, or allow clipboard access and retry.');
    } finally {
      copyBtn.disabled = false;
      copyBtn.removeAttribute('aria-busy');
    }
  });
}
