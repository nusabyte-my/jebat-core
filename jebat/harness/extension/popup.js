const $ = (id) => document.getElementById(id);

async function activeTab() {
  const tabs = await chrome.tabs.query({active: true, currentWindow: true});
  return tabs[0];
}

async function refresh() {
  const cfg = await chrome.storage.local.get(["server", "token"]);
  if (cfg.server) $("server").value = cfg.server;
  if (cfg.token) $("token").value = cfg.token;
  try {
    const status = await chrome.runtime.sendMessage({type: "status"});
    $("status").textContent = status && status.capturing
      ? `capturing tab ${status.tabId} · ${status.entries} entries · ${status.queued} queued`
      : "idle";
  } catch (err) {
    $("status").textContent = `status error: ${err}`;
  }
}

async function saveConfig() {
  await chrome.storage.local.set({server: $("server").value.trim(), token: $("token").value.trim()});
}

$("save").addEventListener("click", async () => {
  await saveConfig();
  $("status").textContent = "saved";
});

$("start").addEventListener("click", async () => {
  await saveConfig();
  const tab = await activeTab();
  const out = await chrome.runtime.sendMessage({type: "start", tabId: tab.id});
  $("status").textContent = out && out.ok ? `capturing tab ${tab.id}` : `error: ${out && out.error}`;
});

$("stop").addEventListener("click", async () => {
  const out = await chrome.runtime.sendMessage({type: "stop"});
  $("status").textContent = `stopped · ${out.entries || 0} entries`;
});

refresh();
