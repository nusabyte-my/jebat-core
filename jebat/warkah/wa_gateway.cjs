#!/usr/bin/env node
// jebat/warkah/wa_gateway.cjs — Warkah's own baileys gateway.
//
// A sibling to wa-baileys/app/index.js (same library, same proven
// patterns) but owned by warkah: it exists to pair ONE WhatsApp
// account to the warkah daemon and fold messages both ways.
//
//   - QR pairing: /pair.js POSTs {qr} -> this gateway starts a
//     multi-file-auth session and returns the QR string; the CLI
//     renders it. Phone scans -> connection opens -> pairing record
//     is written to the warkah workspace (admin = the scanner's jid).
//   - Inbound: messages.upsert -> POST to the daemon webhook with the
//     warkah bearer token (never trust the sender field alone).
//   - Outbound: daemon's WhatsAppChannel.send hits /send here.
//   - Status: /status -> {connected, paired, admin, qr_live}.
//
// Session creds stay in the gateway's node_modules-adjacent dir,
// gitignored. Stdout is JSON per line; QR is ALSO rendered to the
// terminal when run interactively (npm i qrcode-terminal).
'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');

// Resolve baileys from a --modules dir, else cwd.
const modulesDir = process.env.WARKAH_WA_MODULES || process.cwd();
const { default: makeWASocket, useMultiFileAuthState, DisconnectReason } =
    require(require.resolve('@whiskeysockets/baileys', { paths: [modulesDir] }));

const PORT = parseInt(process.env.WARKAH_WA_GATEWAY_PORT || '8792', 10);
const SESSION_DIR = process.env.WARKAH_WA_SESSION ||
    path.join(process.env.HOME || '.', '.warkah', 'wa-session');
const WARKAH_URL = process.env.WARKAH_URL || 'http://127.0.0.1:8791';
const WARKAH_TOKEN = process.env.WARKAH_TOKEN || '';
const PAIR_FILE = process.env.WARKAH_WA_PAIR_FILE || '';

let sock = null;
let connected = false;
let lastQr = null;
let started = false;

fs.mkdirSync(SESSION_DIR, { recursive: true });

function log(obj) {
    process.stdout.write(JSON.stringify({ ts: Date.now(), ...obj }) + '\n');
}

function pairRecordPath() {
    return PAIR_FILE ||
        path.join(process.env.HOME || '.', '.warkah', 'wa-pair.json');
}

function readPair() {
    try { return JSON.parse(fs.readFileSync(pairRecordPath(), 'utf8')); }
    catch { return null; }
}

function writePair(rec) {
    const p = pairRecordPath();
    fs.mkdirSync(path.dirname(p), { recursive: true });
    // MERGE, never overwrite: every connection:open rewrites the pair
    // record; a plain overwrite would wipe operator-added admins and
    // LID mappings on each reconnect. Current wins for identity
    // fields; lists are unioned.
    const prev = readPair() || {};
    const merged = { ...prev, ...rec };
    const admins = new Set([...(prev.admins || []), ...(rec.admins || [])]);
    merged.admins = [...admins];
    fs.writeFileSync(p, JSON.stringify(merged, null, 2));
    log({ event: 'pair.recorded', ...merged });
}

async function postToDaemon(pathname, body) {
    return fetch(WARKAH_URL + pathname, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            ...(WARKAH_TOKEN ? { Authorization: `Bearer ${WARKAH_TOKEN}` } : {}),
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(15000),
    });
}

async function startSock() {
    if (started) return;
    started = true;
    const { state, saveCreds } = await useMultiFileAuthState(SESSION_DIR);
    sock = makeWASocket({
        auth: state,
        logger: require(require.resolve('pino', { paths: [modulesDir] }))({ level: 'silent' }),
        browser: ['Warkah', 'Chrome', '1.0.0'],
    });
    sock.ev.on('creds.update', saveCreds);

    sock.ev.on('connection.update', (u) => {
        const { connection, lastDisconnect, qr } = u;
        if (qr) {
            lastQr = qr;
            log({ event: 'qr', len: qr.length });
        }
        if (connection === 'close') {
            connected = false;
            const code = lastDisconnect?.error?.output?.statusCode;
            log({ event: 'connection', state: 'close', code });
            started = false;
            if (code !== DisconnectReason.loggedOut) {
                setTimeout(startSock, 5000);
            }
        } else if (connection === 'open') {
            connected = true;
            lastQr = null;
            const me = sock.user?.id || '';
            const admin = (me.split(':')[0] || '').replace(/\D/g, '');
            // Pairing record: the account itself is the admin (the
            // operator's own number — user-operated ToS posture).
            writePair({ admin, jid: me, at: new Date().toISOString() });
            log({ event: 'connection', state: 'open', admin });
        }
    });

    sock.ev.on('messages.upsert', async (m) => {
        // Diagnostic: every upsert is logged (type + count + jid sample)
        // so silent-delivery failures are visible immediately.
        log({ event: 'upsert', type: m.type,
              n: (m.messages || []).length,
              jids: (m.messages || []).map(x => x?.key?.remoteJid || '?')
                  .filter((v, i, a) => a.indexOf(v) === i).slice(0, 4) });
        // 'notify' = live delivery; 'append' = history-sync/late-arriving
        // messages — baileys delivers many 1:1/self messages as append.
        // Accept both; the fromMe/echo/g.us guards below still apply.
        if (m.type !== 'notify' && m.type !== 'append') return;
        for (const msg of m.messages || []) {
            if (!msg || !msg.message) continue;
            const remoteJid = msg.key?.remoteJid || '';
            if (!remoteJid) continue;
            // Two jid shapes: '60...@s.whatsapp.net' (phone) and
            // 'NNN@lid' (WhatsApp's new Linked-ID format — many 1:1
            // chats now deliver as LID). Forward LID digits as-is; the
            // daemon's admin gate decides (unknown sender -> refused,
            // the safe failure). Groups excluded either way.
            if (remoteJid.includes('@g.us')) continue;
            let from;
            if (remoteJid.endsWith('@lid')) {
                from = (remoteJid.split('@')[0] || '').replace(/\D/g, '');
            } else {
                from = (remoteJid.split('@')[0] || '').split(':')[0]
                    .replace(/\D/g, '');
            }
            if (!from) continue;
            // fromMe skip has ONE exception: the admin messaging their
            // own linked account (note-to-self) is the documented
            // self-botting pattern — the ONLY way the paired number
            // can trigger a mission, since the daemon gate only runs
            // missions for the admin. Any other fromMe message (sent
            // BY the account to someone else) is still skipped.
            const pair = readPair();
            const is_admin_self = msg.key?.fromMe &&
                pair && pair.admin && from === pair.admin;
            if (msg.key?.fromMe && !is_admin_self) continue;
            const text = msg.message.conversation ||
                msg.message.extendedTextMessage?.text || '';
            if (!text) continue;
            // Echo-loop guard: our own verdict replies carry the
            // 'Warkah:' prefix; re-ingesting them would spawn a new
            // run per reply (and each costs minutes of 7B inference).
            if (msg.key?.fromMe && text.startsWith('Warkah:')) continue;
            try {
                const res = await postToDaemon('/api/wa/webhook', { from, text });
                const body = await res.json().catch(() => ({}));
                // 409 = single-mission lock held; label it 'busy'
                // instead of the opaque '?'.
                const action = body.action ||
                    (res.status === 409 ? 'busy' : 'error');
                log({ event: 'gate', from: from.slice(0, 16),
                      status: res.status, action,
                      run_id: body.run_id || null,
                      detail: body.error ? String(body.error).slice(0, 80) : null });
            } catch (e) {
                log({ event: 'webhook.error', error: String(e).slice(0, 200) });
            }
        }
    });
}

// ── HTTP surface ───────────────────────────────────────────────────
const server = http.createServer((req, res) => {
    const json = (code, body) => {
        const out = JSON.stringify(body);
        res.writeHead(code, { 'Content-Type': 'application/json',
                              'Content-Length': Buffer.byteLength(out) });
        res.end(out);
    };
    if (req.method === 'GET' && req.url === '/status') {
        return json(200, {
            connected, paired: !!readPair(), admin: readPair()?.admin || null,
            qr_live: !!lastQr,
        });
    }
    if (req.method === 'GET' && (req.url === '/qr' || req.url === '/qr?raw=1')) {
        if (!lastQr) return json(404, { error: 'no live QR — already paired or not started' });
        // rc14 wraps the pairing payload in a wa.me URL; ?raw=1 strips
        // to the bare 2@... fragment for phones that reject the URL form.
        const raw = req.url === '/qr?raw=1' && lastQr.includes('#')
            ? lastQr.split('#').slice(1).join('#') : lastQr;
        return json(200, { qr: raw });
    }
    if (req.method === 'POST' && req.url === '/pair') {
        startSock().then(() => json(202, { started: true }))
                   .catch((e) => json(500, { error: String(e) }));
        return;
    }
    // Accept BOTH /send (native) and /api/v1/send (wa-router contract —
    // the daemon's WhatsAppChannel posts there; the alias keeps the
    // reply path working without daemon-side branching).
    // LID recipients: a raw LID digits string must go to @lid, not
    // @s.whatsapp.net — WhatsApp routes them differently.
    if (req.method === 'POST' && (req.url === '/send' || req.url === '/api/v1/send')) {
        let body = '';
        req.on('data', (c) => (body += c));
        req.on('end', async () => {
            try {
                const { to, message } = JSON.parse(body || '{}');
                if (!sock || !connected) return json(503, { error: 'not connected' });
                const digits = String(to || '').replace(/\D/g, '');
                const is_lid = digits.length > 0 && digits.length !== 12 && digits.length !== 11;
                const suffix = is_lid ? '@lid' : '@s.whatsapp.net';
                await sock.sendMessage(`${digits}${suffix}`, { text: String(message) });
                return json(200, { success: true, backend: 'warkah-baileys' });
            } catch (e) {
                return json(500, { success: false, error: String(e) });
            }
        });
        return;
    }
    json(404, { error: 'not found' });
});

server.listen(PORT, '127.0.0.1', () => {
    log({ event: 'gateway.up', port: PORT, warkah: WARKAH_URL });
});
