// JEBAT Traffic Capture (MV3 service worker).
// Attaches the DevTools Protocol to the active tab, records Network
// request/response pairs, and POSTs batches to the JEBAT harness:
//   POST <server>/api/pentest/traffic/ingest   Authorization: Bearer <token>
// The server redacts Authorization/Cookie before writing the log.
const BATCH_SIZE = 20;
const MAX_BODY = 64000;
const FLUSH_MS = 1000;

const state = {tabId: null, pending: new Map(), batch: [], timer: null, entries: 0};

async function config() {
  const cfg = await chrome.storage.local.get(["server", "token"]);
  return {
    server: String(cfg.server || "http://127.0.0.1:8765").replace(/\/+$/, ""),
    token: String(cfg.token || ""),
  };
}

async function flush() {
  if (!state.batch.length) return {sent: 0};
  const {server, token} = await config();
  const entries = state.batch.splice(0, state.batch.length);
  const headers = {"Content-Type": "application/json"};
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const res = await fetch(`${server}/api/pentest/traffic/ingest`, {
      method: "POST", headers, body: JSON.stringify({entries}),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return {sent: entries.length};
  } catch (err) {
    state.batch.unshift(...entries);          // retry on the next flush
    return {sent: 0, error: String(err)};
  }
}

async function start(tabId) {
  if (state.tabId !== null) await stop();
  try {
    await chrome.debugger.attach({tabId}, "1.3");
    await chrome.debugger.sendCommand({tabId}, "Network.enable");
  } catch (err) {
    return {ok: false, error: String(err)};
  }
  state.tabId = tabId;
  state.pending.clear();
  state.batch = [];
  state.timer = setInterval(flush, FLUSH_MS);
  return {ok: true, tabId};
}

async function stop() {
  if (state.timer) {
    clearInterval(state.timer);
    state.timer = null;
  }
  await flush();
  if (state.tabId !== null) {
    try {
      await chrome.debugger.detach({tabId: state.tabId});
    } catch (err) {
      // already detached
    }
  }
  state.tabId = null;
  state.pending.clear();
  return {ok: true, entries: state.entries};
}

chrome.debugger.onEvent.addListener((source, method, params) => {
  if (state.tabId === null || source.tabId !== state.tabId) return;
  if (method === "Network.requestWillBeSent") {
    state.pending.set(params.requestId, {
      method: params.request.method,
      url: params.request.url,
      request_headers: params.request.headers || {},
      request_body: params.request.postData || "",
    });
  } else if (method === "Network.responseReceived") {
    const entry = state.pending.get(params.requestId);
    if (entry) {
      entry.status = params.response.status;
      entry.response_headers = params.response.headers || {};
    }
  } else if (method === "Network.loadingFinished") {
    const entry = state.pending.get(params.requestId);
    if (!entry) return;
    state.pending.delete(params.requestId);
    const url = entry.url;
    if (!url || !/^https?:/i.test(url)) return;      // data:, blob:, chrome-extension: ...
    const tabId = state.tabId;
    chrome.debugger.sendCommand({tabId}, "Network.getResponseBody", {requestId: params.requestId})
      .then((res) => {
        if (res && res.base64Encoded) entry.response_body = "[binary body omitted]";
        else entry.response_body = String((res && res.body) || "").slice(0, MAX_BODY);
        state.batch.push(entry);
        state.entries += 1;
        if (state.batch.length >= BATCH_SIZE) flush();
      })
      .catch(() => {
        // The body can be gone (redirect, evicted); record headers only.
        state.batch.push(entry);
        state.entries += 1;
        if (state.batch.length >= BATCH_SIZE) flush();
      });
  }
});

chrome.debugger.onDetach.addListener((source) => {
  if (source.tabId === state.tabId) {
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
    state.tabId = null;
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "start") {
    start(msg.tabId).then(sendResponse);
    return true;
  }
  if (msg.type === "stop") {
    stop().then(sendResponse);
    return true;
  }
  if (msg.type === "status") {
    sendResponse({capturing: state.tabId !== null, tabId: state.tabId,
                   entries: state.entries, queued: state.batch.length});
    return true;
  }
});
