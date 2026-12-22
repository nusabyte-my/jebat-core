(() => {
  const $ = (id) => document.getElementById(id);
  const state = {
    token: sessionStorage.getItem('pencak_token') || '',
    events: 0, started: 0, source: null,
    tools: [], activeTool: null, chatBusy: false, thinkingEl: null,
    lastSent: null, consoleOpen: true, model: '', temperature: 0.2,
    sessions: [], activeSession: null, streamEl: null, streamText: ''
  };

  const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const short = (s, n = 180) => { const v = String(s ?? ''); return v.length > n ? v.slice(0, n) + '…' : v; };
  const headers = () => state.token ? {Authorization: `Bearer ${state.token}`} : {};

  async function api(path, options = {}) {
    const res = await fetch(path, {...options, headers: {...headers(), ...(options.headers || {})}});
    if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
    return res.json();
  }

  /* ---------- chat ---------- */
  function renderMarkdown(src) {
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const blocks = [];
    // fenced code blocks first — extract so inline markdown never touches them
    let out = esc(src).replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const i = blocks.length;
      blocks.push(`<pre class="code-block"><code data-lang="${esc(lang)}">${code.replace(/\n$/, '')}</code></pre>`);
      return `\x00${i}\x00`;
    });
    // inline markdown
    out = out
      .replace(/^### (.*)$/gm, '<h4>$1</h4>')
      .replace(/^## (.*)$/gm, '<h3>$1</h3>')
      .replace(/^# (.*)$/gm, '<h3>$1</h3>')
      .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
      .replace(/(^|\W)\*([^*\n]+)\*(?=\W|$)/g, '$1<i>$2</i>')
      .replace(/`([^`\n]+)`/g, '<code class="inline-code">$1</code>')
      .replace(/^\s*[-*]\s+(.*)$/gm, '<li>$1</li>')
      .replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, '<ul>$1</ul>');
    // restore code blocks
    out = out.replace(/\x00(\d+)\x00/g, (_, i) => blocks[Number(i)]);
    return out.replace(/\n{2,}/g, '<br><br>').replace(/\n/g, '<br>');
  }

  function addMsg(role, text, cls = '', asMarkdown = false) {
    const el = document.createElement('div');
    el.className = `msg ${role} ${cls}`.trim();
    if (asMarkdown && role === 'assistant') {
      el.innerHTML = renderMarkdown(text);
    } else {
      el.textContent = text;
    }
    $('messages').appendChild(el);
    $('messages').scrollTop = $('messages').scrollHeight;
    return el;
  }

  const QUOTES = [
    'sharpening jurus…', 'asking the ledger…', 'letting Panglima think…',
    'sweeping context…', 'hashing evidence…', 'consulting Mimpi…',
    'tracing intent…', 'quieting noise…', 'aligning scope…',
    'weighing gates…', 'listening to tools…', 'folding time…'
  ];
  let quoteTimer = null;

  function showThinking() {
    if (state.thinkingEl) state.thinkingEl.remove();
    const el = document.createElement('div');
    el.className = 'msg assistant thinking shimmer';
    const span = document.createElement('span');
    el.appendChild(span);
    const rotate = () => { span.textContent = QUOTES[Math.floor(Math.random() * QUOTES.length)]; };
    rotate();
    quoteTimer = setInterval(rotate, 2400);
    $('messages').appendChild(el);
    $('messages').scrollTop = $('messages').scrollHeight;
    state.thinkingEl = el;
  }

  function hideThinking() {
    if (quoteTimer) { clearInterval(quoteTimer); quoteTimer = null; }
    if (state.thinkingEl) { state.thinkingEl.remove(); state.thinkingEl = null; }
  }
  function clog(msg, lvl = 'info') {
    const strip = $('consoleStrip');
    if (!strip) return;
    if (!state.consoleOpen) return;
    strip.classList.add('open');
    const line = document.createElement('div');
    line.className = `console-line ${lvl}`;
    const ts = new Date().toLocaleTimeString();
    line.innerHTML = `<span class="lvl">[${escapeHtml(lvl)}]</span>${escapeHtml(ts)} — ${escapeHtml(msg)}`;
    strip.appendChild(line);
    while (strip.children.length > 80) strip.removeChild(strip.firstChild);
    strip.scrollTop = strip.scrollHeight;
  }

  function autoGrow(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
  }

  async function sendChat() {
    if (state.chatBusy) return;
    const input = $('chatInput');
    const msg = input.value.trim();
    if (!msg) return;
    state.chatBusy = true;
    $('chatSend').disabled = true;
    state.lastSent = msg;
    addMsg('user', msg);
    input.value = '';
    autoGrow(input);
    input.focus();
    showThinking();
    clog(`send: ${short(msg, 60)}`);
    try {
      const out = await api('/api/chat/send', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message: msg, model: state.model || undefined, temperature: state.temperature})
      });
      // reply arrives via SSE chat.message
    } catch (err) {
      hideThinking();
      clog(`error: ${short(err.message, 80)}`, 'err');
      addMsg('error', short(err.message, 200));
      state.chatBusy = false;
      $('chatSend').disabled = false;
    }
  }

  /* ---------- tools ---------- */
  function tierTag(t) { return `<span class="tier-tag ${escapeHtml(t)}">${escapeHtml(t)}</span>`; }

  function renderTools() {
    const list = $('toolsList');
    const q = $('toolsSearch').value.toLowerCase();
    const tier = $('tierFilter').value;
    const filtered = state.tools.filter(t =>
      (!q || t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q))
      && (!tier || t.tier === tier)
    );
    list.innerHTML = '';
    filtered.forEach(t => {
      const row = document.createElement('div');
      row.className = 'tool-row';
      row.setAttribute('role', 'listitem');
      row.tabIndex = 0;
      row.setAttribute('aria-label', `${t.tier} tier tool ${t.name}`);
      row.innerHTML = `<div class="tool-name">${tierTag(t.tier)}${escapeHtml(t.name)}</div><div class="tool-desc">${escapeHtml(short(t.description, 110))}</div>`;
      const show = () => clog(`${t.name} (${t.tier}): ${short(t.description || 'no description', 90)}`);
      row.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); show(); }
      });
      row.addEventListener('click', show);
      list.appendChild(row);
    });
    if (!filtered.length) list.innerHTML = '<p class="hint">no tools match</p>';
  }

  /* tool rows now log to console instead of a detail panel */

  async function loadTools(refresh = false) {
    const pill = $('mcpPill');
    try {
      const out = await api(`/api/mcp/tools${refresh ? '?refresh=1' : ''}`);
      state.tools = out.tools || [];
      pill.textContent = `mcp ${state.tools.length}`;
      pill.classList.remove('bad');
      renderTools();
    } catch (err) {
      pill.textContent = 'mcp offline';
      pill.classList.add('bad');
    }
  }

  /* ---------- events ---------- */
  function eventDetail(e) {
    const ignore = new Set(['type','ts']);
    return Object.entries(e).filter(([k]) => !ignore.has(k)).map(([k,v]) => `${k}=${short(typeof v === 'object' ? JSON.stringify(v) : v, 80)}`).join(' ');
  }

  function eventClass(type) {
    if (/failed|error|circuit|reject/.test(type)) return 'error';
    if (/gate/.test(type)) return 'gate';
    if (/memory|finished/.test(type)) return 'memory';
    return '';
  }

  function appendEvent(e) {
    if (e.type === 'stream.open') { $('streamPill').classList.add('live'); clog('stream connected', 'ok'); return; }
    if (e.type === 'chat.stream.start') {
      hideThinking();
      if (state.streamEl) state.streamEl.remove();
      state.streamEl = document.createElement('div');
      state.streamEl.className = 'msg assistant streaming';
      state.streamText = '';
      $('messages').appendChild(state.streamEl);
      $('messages').scrollTop = $('messages').scrollHeight;
      return;
    }
    if (e.type === 'chat.stream.delta') {
      if (!state.streamEl) {
        state.streamEl = document.createElement('div');
        state.streamEl.className = 'msg assistant streaming';
        state.streamText = '';
        $('messages').appendChild(state.streamEl);
      }
      state.streamText += e.delta || '';
      state.streamEl.innerHTML = renderMarkdown(state.streamText);
      $('messages').scrollTop = $('messages').scrollHeight;
      return;
    }
    if (e.type === 'chat.stream.cancel') {
      if (state.streamEl) { state.streamEl.remove(); state.streamEl = null; state.streamText = ''; }
      showThinking();
      return;
    }
    if (e.type === 'chat.stream.end') {
      if (state.streamEl) {
        const finalText = e.content || state.streamText;
        state.streamEl.innerHTML = renderMarkdown(finalText);
        state.streamEl.classList.remove('streaming');
        state.streamEl = null;
        state.streamText = '';
      }
      clog(`reply complete: ${short(e.content || '', 70)}`, 'ok');
      state.chatBusy = false;
      $('chatSend').disabled = false;
      return;
    }
    if (e.type === 'chat.message') {
      hideThinking();
      // Skip the echo of our own optimistic user message
      if (e.role === 'user' && e.content === state.lastSent) {
        state.lastSent = null;
        return;
      }
      if (state.streamEl) return; // already streaming — ignore legacy emit
      clog(`reply: ${short(e.content, 70)}`, 'ok');
      addMsg(e.role, e.content, '', e.role === 'assistant');
      state.chatBusy = false;
      $('chatSend').disabled = false;
      return;
    }
    if (e.type === 'chat.done') { hideThinking(); state.chatBusy = false; $('chatSend').disabled = false; clog('turn complete'); return; }
    if (e.type === 'chat.cleared') { $('messages').innerHTML = ''; state.chatBusy = false; $('chatSend').disabled = false; clog('chat cleared'); return; }

    state.events += 1;
    $('eventCount').textContent = state.events;
    const row = document.createElement('div');
    row.className = `event ${eventClass(e.type || '')}`;
    const ts = e.ts ? new Date(e.ts * 1000).toLocaleTimeString() : '--:--:--';
    row.innerHTML = `<time>${escapeHtml(ts)}</time><span class="kind">${escapeHtml(e.type)}</span><span class="detail">${escapeHtml(eventDetail(e))}</span>`;
    const feed = $('feed');
    feed.appendChild(row);
    while (feed.children.length > 300) feed.removeChild(feed.firstChild);
    feed.scrollTop = feed.scrollHeight;

    if (e.type === 'turn.started') {
      state.started = Date.now();
      state.runId = e.run_id || null;
      clog(`run started: ${e.run_id || '—'}`);
    }
    if (e.type === 'tool.called' && e.source === 'autonomy') {
      const el = addMsg('assistant', `\uf0ad ${e.tool}(${JSON.stringify(e.args)})`);
      el.classList.add('process-msg');
    }
    if (e.type === 'tool.result' && e.source === 'autonomy') {
      const el = addMsg('assistant', e.ok ? `\uf00c ${e.tool} done` : `\uf00d ${e.tool} failed`);
      el.classList.add('process-msg');
    }
    if (e.type === 'gate.evaluated') {
      clog(`gate ${e.gate}: ${e.passed ? 'pass' : 'FAIL'} — ${short(e.reason, 60)}`, e.passed ? 'ok' : 'err');
    }
    if (e.type === 'turn.finished') refresh();
  }

  function connectEvents() {
    if (state.source) state.source.close();
    const es = new EventSource(`/api/events`);
    state.source = es;
    es.onmessage = (msg) => { try { appendEvent(JSON.parse(msg.data)); } catch (_) {} };
    es.onerror = () => {
      $('streamPill').classList.remove('live');
      $('streamPill').textContent = 'retrying';
    };
    es.onopen = () => { $('streamPill').textContent = ' stream'; };
  }

  /* ---------- ledger ---------- */
  function renderLedger(rows) {
    const box = $('ledger');
    box.innerHTML = '';
    rows.slice(-80).forEach(r => {
      const row = document.createElement('div');
      row.className = 'ledger-row';
      row.innerHTML = `<b>${escapeHtml(r.actor)}</b> · ${escapeHtml(r.action)}<br><span>${escapeHtml(r.id)} · ${escapeHtml(r.ts)}</span>`;
      box.appendChild(row);
    });
    box.scrollTop = box.scrollHeight;
  }

  async function refresh() {
    try {
      const snap = await api('/api/snapshot');
      $('ledgerPill').textContent = `ledger ${snap.ledger.entries} · ${snap.ledger.chain}`;
      $('ledgerPill').classList.toggle('bad', snap.ledger.chain !== 'OK');
      $('modelPill').textContent = short(state.model || snap.mcp.catalog, 0) || 'model —';
      renderLedger(snap.history.filter(e => e.type === 'ledger.written').flatMap(e => e.rows || []));
    } catch (err) {
      if (String(err).includes('401')) $('tokenBar').classList.remove('hidden');
    }
  }

  /* ---------- wiring ---------- */
  $('chatSend').addEventListener('click', sendChat);
  $('chatInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });
  $('chatInput').addEventListener('input', (e) => autoGrow(e.target));
  $('chatClear').addEventListener('click', async () => {
    await api('/api/chat/clear', {method: 'POST'});
  });
  $('toolsSearch').addEventListener('input', renderTools);
  $('tierFilter').addEventListener('change', renderTools);
  $('toolsRefresh').addEventListener('click', () => loadTools(true));
  $('traceBtn').addEventListener('click', async () => {
    const id = state.runId || '';
    if (!id) { clog('no run to trace yet', 'err'); return; }
    const out = await api(`/api/trace?id=${encodeURIComponent(id)}`);
    renderLedger(out.rows || []);
  });
  $('tokenBtn').addEventListener('click', () => {
    state.token = $('token').value.trim();
    sessionStorage.setItem('pencak_token', state.token);
    $('tokenBar').classList.add('hidden');
    connectEvents(); loadTools(); refresh();
  });
  $('consoleToggle').addEventListener('click', () => {
    state.consoleOpen = !state.consoleOpen;
    $('consoleStrip').classList.toggle('open', state.consoleOpen);
    $('consoleToggle').textContent = state.consoleOpen ? 'console ▾' : 'console ▸';
    $('consoleToggle').setAttribute('aria-expanded', String(state.consoleOpen));
    clog(state.consoleOpen ? 'console opened' : 'console collapsed');
  });
  $('settingsToggle').addEventListener('click', async () => {
    const panel = $('settingsPanel');
    panel.classList.toggle('hidden');
    const open = !panel.classList.contains('hidden');
    $('settingsToggle').textContent = open ? 'settings ▴' : 'settings ▾';
    $('settingsToggle').setAttribute('aria-expanded', String(open));
    if (open) { await loadProviders(); $('providerBase').focus(); }
  });

  /* ---------- provider connect ---------- */
  function pStatus(text, cls) {
    const el = $('providerStatus');
    el.textContent = text;
    el.className = `provider-status ${cls}`;
  }

  function renderProviders(data) {
    const box = $('providerList');
    box.innerHTML = '';
    data.providers.forEach(p => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'provider-card' + (p.base && data.current.base === p.base ? ' selected' : '');
      const dotCls = p.status === 'online' ? 'online' : p.status === 'manual' ? 'manual' : 'offline';
      card.innerHTML = `<span class="dot ${dotCls}"></span>${escapeHtml(p.name)}${(p.models || []).length ? ` <span class="hint">(${p.models.length})</span>` : ''}`;
      card.addEventListener('click', () => {
        box.querySelectorAll('.provider-card').forEach(c => c.classList.remove('selected'));
        card.classList.add('selected');
        $('providerBase').value = p.base;
        const dl = $('modelOptions');
        dl.innerHTML = '';
        (p.models || []).forEach(m => {
          const opt = document.createElement('option');
          opt.value = m;
          dl.appendChild(opt);
        });
        if ((p.models || []).length) $('providerModel').value = p.models[0];
        pStatus('', '');
      });
      box.appendChild(card);
    });
  }

  async function loadProviders() {
    try {
      const data = await api('/api/providers');
      renderProviders(data);
      $('providerBase').value = data.current.base || $('providerBase').value;
      $('providerModel').value = data.current.model || $('providerModel').value;
    } catch (err) {
      pStatus(`provider scan failed: ${short(err.message, 60)}`, 'err');
    }
  }

  $('providerTest').addEventListener('click', async () => {
    const base = $('providerBase').value.trim();
    const model = $('providerModel').value.trim();
    const key = $('providerKey').value.trim();
    if (!base) { pStatus('endpoint required', 'err'); return; }
    pStatus('testing connection…', 'busy');
    try {
      const out = await api('/api/provider/test', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({base, model, key})
      });
      if (out.ok) { pStatus(`connected ✓ — replied: ${out.reply || '(empty)'}`, 'ok'); clog(`provider test ok: ${model || base}`, 'ok'); }
      else { pStatus(`failed: ${out.error}`, 'err'); clog(`provider test failed: ${out.error}`, 'err'); }
    } catch (err) {
      pStatus(`error: ${short(err.message, 70)}`, 'err');
    }
  });

  $('providerConnect').addEventListener('click', async () => {
    const base = $('providerBase').value.trim();
    const model = $('providerModel').value.trim();
    const key = $('providerKey').value.trim();
    if (!base || !model) { pStatus('endpoint and model required', 'err'); return; }
    pStatus('connecting…', 'busy');
    try {
      await api('/api/provider/switch', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({base, model, key})
      });
      state.model = model;
      $('modelHint').textContent = `${model} · ${base.replace(/^https?:\/\//, '')}`;
      $('modelPill').textContent = model;
      pStatus(`connected ✓ — now using ${model}`, 'ok');
      clog(`provider switched: ${model} @ ${base}`, 'ok');
    } catch (err) {
      pStatus(`error: ${short(err.message, 70)}`, 'err');
    }
  });

  /* ---------- pentest approvals ---------- */
  function renderApprovals(data) {
    const box = $('approvalsList');
    if (!box) return;
    box.innerHTML = '';
    const pending = data.pending || [];
    if (!pending.length) {
      const empty = document.createElement('div');
      empty.className = 'hint';
      empty.textContent = 'no held actions';
      box.appendChild(empty);
      return;
    }
    pending.forEach(r => {
      const row = document.createElement('div');
      row.className = 'approval-row';
      row.setAttribute('role', 'listitem');
      row.innerHTML =
        `<div class="approval-text"><div class="approval-action">${escapeHtml(r.action)}</div>` +
        `<div class="approval-meta">${escapeHtml(r.target || '—')} · ${escapeHtml(r.id)}</div></div>`;
      const ok = document.createElement('button');
      ok.className = 'mini'; ok.textContent = 'approve'; ok.title = 'approve this held action';
      const no = document.createElement('button');
      no.className = 'mini'; no.textContent = 'deny'; no.title = 'deny this held action';
      ok.addEventListener('click', () => decideApproval(r.id, true));
      no.addEventListener('click', () => decideApproval(r.id, false));
      row.appendChild(ok); row.appendChild(no);
      box.appendChild(row);
    });
  }

  async function loadApprovals() {
    try {
      const data = await api('/api/pentest/approvals');
      renderApprovals(data);
      if ((data.pending || []).length) clog(`${data.pending.length} held action(s) awaiting approval`);
    } catch (err) {
      const box = $('approvalsList');
      if (box) box.innerHTML = `<div class="hint">approvals unavailable: ${escapeHtml(short(err.message, 60))}</div>`;
    }
  }

  async function decideApproval(id, approved) {
    try {
      await api('/api/pentest/approvals/decide', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id, approved})
      });
      clog(`approval ${approved ? 'approved' : 'denied'}: ${id}`, 'ok');
    } catch (err) {
      clog(`approval failed: ${short(err.message, 60)}`, 'err');
    }
    loadApprovals();
  }

  const approvalsRefresh = $('approvalsRefresh');
  if (approvalsRefresh) approvalsRefresh.addEventListener('click', loadApprovals);

  /* ---------- pentest runs & schedules ---------- */
  function renderSchedules(schedules) {
    const box = $('pentestSchedules');
    if (!box) return;
    box.innerHTML = '';
    if (!schedules.length) {
      box.innerHTML = '<div class="hint">no schedules</div>';
      return;
    }
    schedules.forEach(s => {
      const row = document.createElement('div');
      row.className = 'approval-row';
      row.setAttribute('role', 'listitem');
      row.innerHTML =
        `<div class="approval-text"><div class="approval-action">${escapeHtml(s.target)}</div>` +
        `<div class="approval-meta">${escapeHtml(s.status)} · every ${escapeHtml(String(s.interval_seconds))}s` +
        ` · next in ${escapeHtml(String(s.next_in))}s · ticks ${escapeHtml(String(s.ticks))}` +
        (s.last_status ? ` · last ${escapeHtml(s.last_status)}` : '') + `</div></div>`;
      const toggle = document.createElement('button');
      toggle.className = 'mini';
      toggle.textContent = s.status === 'active' ? 'pause' : 'resume';
      toggle.addEventListener('click', () => scheduleAction(s.id, s.status === 'active' ? 'pause' : 'resume'));
      const del = document.createElement('button');
      del.className = 'mini';
      del.textContent = 'delete';
      del.addEventListener('click', () => scheduleAction(s.id, 'delete'));
      row.appendChild(toggle);
      row.appendChild(del);
      box.appendChild(row);
    });
  }

  function renderRuns(runs) {
    const box = $('pentestRuns');
    if (!box) return;
    box.innerHTML = '';
    if (!runs.length) {
      box.innerHTML = '<div class="hint">no runs</div>';
      return;
    }
    runs.forEach(r => {
      const row = document.createElement('div');
      row.className = 'approval-row';
      row.setAttribute('role', 'listitem');
      row.innerHTML =
        `<div class="approval-text"><div class="approval-action">${escapeHtml(r.target)} · ${escapeHtml(r.status || '')}</div>` +
        `<div class="approval-meta">${escapeHtml(String(r.id))} · rounds ${escapeHtml(String(r.rounds ?? 0))}` +
        ` · intents ${escapeHtml(String(r.intents_run ?? 0))}</div></div>`;
      box.appendChild(row);
    });
  }

  async function loadPentest() {
    try {
      const [sched, runs, ev] = await Promise.all([
        api('/api/pentest/schedules'), api('/api/pentest/runs'), api('/api/pentest/evidence')
      ]);
      renderSchedules(sched.schedules || []);
      renderRuns(runs.runs || []);
      const box = $('pentestEvidence');
      if (box) box.innerHTML = ev.ok
        ? `evidence chain OK · ${escapeHtml(String(ev.entries))} entries`
        : `evidence chain BROKEN at entry ${escapeHtml(String(ev.broken_at))}`;
    } catch (err) {
      if ($('pentestSchedules')) $('pentestSchedules').innerHTML = `<div class="hint">pentest unavailable: ${escapeHtml(short(err.message, 60))}</div>`;
      if ($('pentestRuns')) $('pentestRuns').innerHTML = '';
    }
  }

  async function scheduleAction(id, action) {
    try {
      await api('/api/pentest/schedules', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id, action})
      });
      clog(`schedule ${action}: ${id}`, 'ok');
    } catch (err) {
      clog(`schedule ${action} failed: ${short(err.message, 60)}`, 'err');
    }
    loadPentest();
  }

  const pentestRefresh = $('pentestRefresh');
  if (pentestRefresh) pentestRefresh.addEventListener('click', loadPentest);
  setInterval(() => {
    if (document.visibilityState === 'visible') loadPentest();
  }, 30000);

  /* ---------- collapsible panels ---------- */
  document.querySelectorAll('.collapse-toggle[data-target]').forEach(btn => {
    btn.addEventListener('click', () => {
      const body = document.getElementById(btn.dataset.target);
      const open = btn.getAttribute('aria-expanded') === 'true';
      btn.setAttribute('aria-expanded', String(!open));
      body.classList.toggle('hidden', open);
      const panel = btn.closest('.panel');
      if (panel) panel.classList.toggle('collapsed', open);
    });
  });

  /* ---------- theme toggle ---------- */
  function applyTheme(t) {
    document.documentElement.setAttribute('data-theme', t);
    $('themeToggle').textContent = t === 'light' ? '\uf186' : '\uf185';
    localStorage.setItem('pencak_theme', t);
  }
  $('themeToggle').addEventListener('click', () => {
    const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    applyTheme(next);
  });
  applyTheme(localStorage.getItem('pencak_theme') || 'dark');

  if (state.token) $('token').value = state.token;
  connectEvents();
  loadTools();
  loadApprovals();
  loadPentest();
  refresh();

  function renderSessions() {
    const box = $('sessionsList');
    box.innerHTML = '';
    state.sessions.forEach(s => {
      const row = document.createElement('div');
      row.className = 'session-row' + (s.id === state.activeSession ? ' active' : '');
      row.setAttribute('role', 'option');
      row.tabIndex = 0;
      row.setAttribute('aria-selected', String(s.id === state.activeSession));
      row.innerHTML = `<span class="session-title">${escapeHtml(s.title || 'New chat')}</span><button class="session-del" title="delete" aria-label="delete chat ${escapeHtml(s.title || 'New chat')}">×</button>`;
      row.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); row.click(); }
      });
      row.addEventListener('click', async (ev) => {
        if (ev.target.classList.contains('session-del')) return;
        const out = await api('/api/session/switch', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: s.id})});
        state.activeSession = s.id;
        $('messages').innerHTML = '';
        (out.history || []).forEach(m => addMsg(m.role, m.content, '', m.role === 'assistant'));
        renderSessions();
        clog(`switched to chat: ${s.title || s.id}`);
      });
      row.querySelector('.session-del').addEventListener('click', async () => {
        await api('/api/session/delete', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: s.id})});
        const out = await api('/api/sessions');
        state.sessions = out.sessions || [];
        state.activeSession = out.active;
        const chat = await api('/api/chat');
        $('messages').innerHTML = '';
        (chat.history || []).forEach(m => addMsg(m.role, m.content, '', m.role === 'assistant'));
        renderSessions();
        clog(`deleted chat: ${s.title || s.id}`);
      });
      box.appendChild(row);
    });
  }

  $('sessionNew').addEventListener('click', async () => {
    const out = await api('/api/session/new', {method: 'POST'});
    state.activeSession = out.active;
    $('messages').innerHTML = '';
    const sess = await api('/api/sessions');
    state.sessions = sess.sessions || [];
    renderSessions();
    clog('new chat started', 'ok');
  });

  (async () => {
    const chat = await api('/api/chat');
    state.activeSession = chat.active;
    (chat.history || []).forEach(m => addMsg(m.role, m.content, '', m.role === 'assistant'));
    const sess = await api('/api/sessions');
    state.sessions = sess.sessions || [];
    renderSessions();
  })();
})();
