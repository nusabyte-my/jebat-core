#!/usr/bin/env node
// JEBAT assisted installer — cross-platform (Windows / macOS / Linux).
// Auto-detects the Python runtime and IDE installations, shows a plan,
// and asks before every mutating step. --yes skips prompts; --dry-run
// changes nothing.
//
// Usage: npx @nusabyte/jebat setup [--dry-run] [--yes] [--ide=cursor,vscode]

import { spawnSync } from 'child_process';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';
import { platform, homedir } from 'os';
import fs from 'fs';

import {
  warnOnce, hasCommand, findPython, venvPython, hasJebat,
  installJebat, JEBAT_VERSION,
} from './jebat.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

// ── console ───────────────────────────────────────────────────────────
const DIM = process.stdout.isTTY ? '\x1b[2m' : '';
const BOLD = process.stdout.isTTY ? '\x1b[1m' : '';
const GREEN = process.stdout.isTTY ? '\x1b[32m' : '';
const YELLOW = process.stdout.isTTY ? '\x1b[33m' : '';
const RESET = process.stdout.isTTY ? '\x1b[0m' : '';

function say(msg = '') { console.log(msg); }
function ok(msg) { say(`  ${GREEN}✓${RESET} ${msg}`); }
function warn(msg) { say(`  ${YELLOW}!${RESET} ${msg}`); }
function skip(msg) { say(`  ${DIM}· ${msg}${RESET}`); }
function head(msg) { say(`\n${BOLD}${msg}${RESET}`); }

// ── prompts ───────────────────────────────────────────────────────────
function ask(question, { def = true } = {}) {
  if (!process.stdin.isTTY) return def;
  const hint = def ? '[Y/n]' : '[y/N]';
  process.stdout.write(`  ${question} ${hint} `);
  const r = spawnSync('node', ['-e', `
    let b=''; process.stdin.setEncoding('utf8');
    process.stdin.on('data', d => b += d);
    process.stdin.on('end', () => process.stdout.write(b.trim().toLowerCase()));
  `], { encoding: 'utf8', stdio: ['inherit', 'pipe', 'ignore'] });
  const answer = (r.stdout || '').trim();
  if (!answer) return def;
  return answer === 'y' || answer === 'yes';
}


// ── IDE detection ─────────────────────────────────────────────────────
// Each probe: [id, label, configHint, existsFn]. All reads are read-only.
const IDE_PROBES = [
  {
    id: 'cursor', label: 'Cursor', hint: 'Cursor MCP config',
    exists: () => [
      join(homedir(), '.cursor', 'mcp.json'),
      process.env.APPDATA && join(process.env.APPDATA, 'Cursor', '.cursor', 'mcp.json'),
      process.env.HOME && join(process.env.HOME, '.cursor', 'mcp.json'),
    ].filter(Boolean).some((p) => fs.existsSync(p)),
  },
  {
    id: 'vscode', label: 'VS Code', hint: 'VS Code mcp.json (.vscode or user profile)',
    exists: () => [
      process.env.APPDATA && join(process.env.APPDATA, 'Code', 'User', 'mcp.json'),
      process.env.HOME && join(process.env.HOME, '.vscode', 'mcp.json'),
      hasCommand('code'),
    ].some(Boolean),
  },
  {
    id: 'windsurf', label: 'Windsurf', hint: 'Windsurf MCP config',
    exists: () => [
      process.env.APPDATA && join(process.env.APPDATA, 'Windsurf', '.codeium', 'windsurf', 'mcp_config.json'),
      process.env.HOME && join(process.env.HOME, '.codeium', 'windsurf', 'mcp_config.json'),
    ].filter(Boolean).some((p) => fs.existsSync(p)),
  },
  {
    id: 'claude', label: 'Claude Desktop', hint: 'claude_desktop_config.json',
    exists: () => [
      process.env.APPDATA && join(process.env.APPDATA, 'Claude', 'claude_desktop_config.json'),
      process.env.HOME && join(process.env.HOME, 'Library', 'Application Support', 'Claude', 'claude_desktop_config.json'),
      process.env.HOME && join(process.env.HOME, '.claude', 'claude_desktop_config.json'),
    ].filter(Boolean).some((p) => fs.existsSync(p)),
  },
];

function detectIdes() {
  return IDE_PROBES.filter((p) => { try { return p.exists(); } catch { return false; } });
}

// ── runtime detection ─────────────────────────────────────────────────
function detectRuntime() {
  const venv = venvPython();
  if (venv && hasJebat(venv)) return { kind: 'venv', py: venv, note: `${venv[0]} (JEBAT venv)` };
  const sys = findPython();
  if (sys && hasJebat(sys)) return { kind: 'system', py: sys, note: `${sys.join(' ')} (system, JEBAT importable)` };
  if (venv) return { kind: 'venv-partial', py: venv, note: `${venv[0]} (venv present, JEBAT missing)` };
  if (sys) return { kind: 'python-only', py: sys, note: `${sys.join(' ')} (no JEBAT)` };
  return { kind: 'missing', py: null, note: 'Python 3.11+ not found' };
}

// ── plan ──────────────────────────────────────────────────────────────
function buildPlan(rt, ides) {
  const plan = [];
  const py = rt.py || findPython();

  if (rt.kind === 'missing') {
    plan.push({ key: 'python', title: 'Install Python 3.11+', done: false });
    return plan;
  }
  if (rt.kind !== 'venv' && rt.kind !== 'system') {
    plan.push({ key: 'runtime', title: 'Install JEBAT runtime (bootstrap → $JEBAT_HOME/venv)', done: false });
  }
  plan.push({
    key: 'config', title: 'Write MCP config into detected IDEs',
    ides, done: false,
  });
  plan.push({ key: 'verify', title: 'Verify: jebat doctor + jebat mcp ide-config', done: false });
  return plan;
}

// ── IDE config writing ────────────────────────────────────────────────
function serverSpec(selfPath) {
  return { command: process.execPath, args: [selfPath, 'mcp', 'serve', '--transport', 'stdio'] };
}

function mergeJsonConfig(path, serverKey, server, dryRun) {
  let raw = {};
  if (fs.existsSync(path)) {
    try { raw = JSON.parse(fs.readFileSync(path, 'utf8')); } catch { raw = {}; warnOnce(`${path} is not valid JSON; it will be replaced with a minimal config.`); }
  }
  const containers = ['mcpServers', 'servers'];
  for (const c of containers) {
    if (raw[c] && typeof raw[c] === 'object') { raw[c][serverKey] = server; return { path, body: raw, written: true }; }
  }
  raw.mcpServers = { ...(raw.mcpServers || {}), [serverKey]: server };
  return { path, body: raw, written: true };
}

const IDE_WRITE = {
  cursor: (spec, dry) => mergeJsonConfig(
    [process.env.APPDATA && join(process.env.APPDATA, 'Cursor', '.cursor', 'mcp.json'),
     join(homedir(), '.cursor', 'mcp.json')].filter(Boolean).find((p) => fs.existsSync(p))
      || join(homedir(), '.cursor', 'mcp.json'),
    'jebat', spec, dry),
  vscode: (spec, dry) => mergeJsonConfig(
    [process.env.APPDATA && join(process.env.APPDATA, 'Code', 'User', 'mcp.json'),
     join(homedir(), '.vscode', 'mcp.json')].filter(Boolean).find((p) => fs.existsSync(p))
      || join(process.env.APPDATA || homedir(), 'Code', 'User', 'mcp.json'),
    'jebat', spec, dry),
  windsurf: (spec, dry) => mergeJsonConfig(
    [process.env.APPDATA && join(process.env.APPDATA, 'Windsurf', '.codeium', 'windsurf', 'mcp_config.json'),
     join(homedir(), '.codeium', 'windsurf', 'mcp_config.json')].filter(Boolean).find((p) => fs.existsSync(p))
      || join(homedir(), '.codeium', 'windsurf', 'mcp_config.json'),
    'jebat', spec, dry),
  claude: (spec, dry) => mergeJsonConfig(
    [process.env.APPDATA && join(process.env.APPDATA, 'Claude', 'claude_desktop_config.json'),
     join(homedir(), 'Library', 'Application Support', 'Claude', 'claude_desktop_config.json')].filter(Boolean).find((p) => fs.existsSync(p))
      || join(process.env.APPDATA || homedir(), 'Claude', 'claude_desktop_config.json'),
    'jebat', spec, dry),
};

function writeIdeConfigs(ides, selfPath, dryRun) {
  const results = [];
  for (const ide of ides) {
    const writer = IDE_WRITE[ide.id];
    if (!writer) continue;
    if (dryRun) { skip(`[dry-run] would write ${ide.label} config: ${ide.hint}`); results.push({ ide: ide.id, dry: true }); continue; }
    const { path, body } = writer(serverSpec(selfPath), dryRun);
    fs.mkdirSync(dirname(path), { recursive: true });
    fs.writeFileSync(path, JSON.stringify(body, null, 2) + '\n');
    ok(`${ide.label}: ${path}`);
    results.push({ ide: ide.id, path });
  }
  return results;
}

// ── main flow ─────────────────────────────────────────────────────────
export async function runSetup(args, { selfPath } = {}) {
  const dryRun = args.includes('--dry-run');
  const assumeYes = args.includes('--yes') || args.includes('-y');
  const ideFlag = args.find((a) => a.startsWith('--ide='));
  const ideFilter = ideFlag ? ideFlag.split('=')[1].split(',').map((s) => s.trim()).filter(Boolean) : null;

  head(`JEBAT ${JEBAT_VERSION} — assisted setup`);
  if (dryRun) warn('Dry run: nothing will be written or installed.\n');

  // 1. Detect runtime
  head('Detecting environment');
  const rt = detectRuntime();
  say(`  platform   ${platform()} ${process.arch}`);
  say(`  runtime    ${rt.note}`);
  const idesAll = detectIdes();
  const ides = ideFilter ? idesAll.filter((i) => ideFilter.includes(i.id)) : idesAll;
  if (ides.length) {
    for (const i of ides) ok(`IDE found: ${i.label} — ${i.hint}`);
  } else {
    skip('no supported IDE detected (Cursor / VS Code / Windsurf / Claude Desktop)');
  }

  const plan = buildPlan(rt, ides);

  // 2. Show plan + confirm
  head('Plan');
  plan.forEach((p, i) => say(`  ${i + 1}. ${p.title}${p.ides ? ` (${p.ides.map((x) => x.label).join(', ')})` : ''}`));
  if (dryRun) { say('\nDry run complete — nothing was changed.'); return 0; }
  if (!assumeYes && !ask('\nProceed with this plan?', { def: true })) { skip('cancelled — nothing changed'); return 0; }

  // 3. Execute
  for (const stepItem of plan) {
    if (stepItem.key === 'python') {
      head('Python required');
      say(`  Install Python 3.11+ from https://python.org (Windows: tick "Add to PATH"), then re-run: npx @nusabyte/jebat setup`);
      return 1;
    }
    if (stepItem.key === 'runtime') {
      head('Installing JEBAT runtime');
      const okInstall = await installJebat();
      if (!okInstall) return 1;
    }
    if (stepItem.key === 'config') {
      if (!stepItem.ides.length) { skip('no IDE selected — skipping config write'); continue; }
      head('Configuring IDEs');
      const chosen = assumeYes ? stepItem.ides : stepItem.ides.filter((i) => ask(`Write MCP config for ${i.label}?`, { def: true }));
      writeIdeConfigs(chosen, selfPath, dryRun);
    }
    if (stepItem.key === 'verify') {
      head('Verification');
      const py = venvPython() || findPython();
      if (py && hasJebat(py)) {
        ok(`jebat CLI importable via ${py.join(' ')}`);
        const r = spawnSync(py[0], [...py.slice(1), '-m', 'jebat_cli_new', 'doctor'], { stdio: 'inherit', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
        if (r.status !== 0) warn('doctor reported issues (see above) — setup continues');
      } else {
        warn('jebat CLI not importable yet — re-run setup or: npx @nusabyte/jebat');
      }
    }
  }

  head('Done');
  say(`  Start it:  npx @nusabyte/jebat repl`);
  say(`  IDEs:      restart your IDE, then confirm the jebat MCP server appears`);
  return 0;
}
