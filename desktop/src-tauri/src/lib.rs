pub mod rpc;
pub mod sidecar;
pub mod telegram;

use std::sync::atomic::{AtomicU16, Ordering};
use std::sync::Arc;
use std::time::Duration;

use tauri::{Emitter, Manager, State, WebviewUrl, WebviewWindowBuilder};
use tokio::sync::Mutex;


use rpc::RpcClient;


// The WebUI server's port while this app runs it: 0 means "not started by us".
static WEBUI_PORT: AtomicU16 = AtomicU16::new(0);
pub struct Runtime(pub Arc<Mutex<Option<Arc<RpcClient>>>>);

async fn client(runtime: &Runtime) -> Result<Arc<RpcClient>, String> {
    // Clone the client out and drop the lock before awaiting the RPC call:
    // a long call (prompt) must not block resolve_approval, which delivers
    // the verdict the runtime is waiting on.
    let guard = runtime.0.lock().await;
    guard.as_ref().cloned().ok_or_else(|| "runtime not started".to_string())
}

async fn call(
    runtime: &Runtime,
    method: &str,
    params: serde_json::Value,
    timeout: Duration,
) -> Result<serde_json::Value, String> {
    let client = client(runtime).await?;
    client.call(method, params, timeout).await.map_err(|e| e.to_string())
}

#[tauri::command]
async fn runtime_status(runtime: State<'_, Runtime>) -> Result<bool, String> {
    Ok(runtime.0.lock().await.is_some())
}

#[tauri::command]
async fn sandbox(
    runtime: State<'_, Runtime>,
    params: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let p = params.unwrap_or_else(|| serde_json::json!({}));
    call(&runtime, "sandbox", p, Duration::from_secs(180)).await
}

#[tauri::command]
async fn models(runtime: State<'_, Runtime>) -> Result<serde_json::Value, String> {
    call(&runtime, "models", serde_json::json!({}), Duration::from_secs(30)).await
}

#[tauri::command]
async fn tools(runtime: State<'_, Runtime>) -> Result<serde_json::Value, String> {
    call(&runtime, "tools", serde_json::json!({}), Duration::from_secs(30)).await
}

#[tauri::command]
async fn skills(runtime: State<'_, Runtime>) -> Result<serde_json::Value, String> {
    call(&runtime, "skills", serde_json::json!({}), Duration::from_secs(30)).await
}

#[tauri::command]
async fn mcp(
    runtime: State<'_, Runtime>,
    params: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let p = params.unwrap_or_else(|| serde_json::json!({}));
    call(&runtime, "mcp", p, Duration::from_secs(30)).await
}

/// Workbench surfaces (worktrees, orchestration, sessions, bots) over the
/// runtime's `session` / `worktree` / `orchestrate` / `bot` RPC methods.
#[tauri::command]
async fn workbench(
    runtime: State<'_, Runtime>,
    method: String,
    params: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let p = params.unwrap_or_else(|| serde_json::json!({}));
    let timeout = if method == "orchestrate" { Duration::from_secs(1800) } else { Duration::from_secs(120) };
    call(&runtime, &method, p, timeout).await
}

#[tauri::command]
async fn prompt(
    runtime: State<'_, Runtime>,
    text: String,
    provider: Option<String>,
    model: Option<String>,
    max_tokens: Option<u32>,
    max_iterations: Option<u32>,
    plan_first: Option<bool>,
    fallback: Option<serde_json::Value>,
    stream: Option<bool>,
    client_id: Option<String>,
    session_id: Option<String>,
) -> Result<serde_json::Value, String> {
    // The runtime's `prompt` honours these; dropping them silently made the
    // per-agent model picker and tool-hop/plan settings decorative.
    let mut params = serde_json::Map::new();
    params.insert("prompt".into(), serde_json::Value::String(text));
    if let Some(v) = provider.filter(|v| !v.trim().is_empty()) {
        params.insert("provider".into(), v.into());
    }
    if let Some(v) = max_tokens.filter(|v| *v > 0) {
        params.insert("max_tokens".into(), v.into());
    }
    if let Some(v) = model.filter(|v| !v.trim().is_empty()) {
        params.insert("model".into(), v.into());
    }
    if let Some(v) = max_iterations {
        params.insert("max_iterations".into(), v.into());
    }
    if let Some(v) = plan_first {
        params.insert("plan_first".into(), v.into());
    }
    if let Some(v) = fallback.filter(|v| !v.is_null()) {
        params.insert("fallback".into(), v);
    }
    // Names the shared session this turn belongs to, so it is resumable
    // from the CLI or another surface.
    if let Some(v) = session_id.filter(|v| !v.trim().is_empty()) {
        params.insert("session_id".into(), v.into());
    }
    // Without these the UI could never turn streaming on: the runtime streams
    // only when asked, and deltas are routed back by client id.
    if stream == Some(true) {
        params.insert("stream".into(), true.into());
    }
    if let Some(v) = client_id.filter(|v| !v.trim().is_empty()) {
        params.insert("client_id".into(), v.into());
    }
    call(
        &runtime,
        "prompt",
        serde_json::Value::Object(params),
        Duration::from_secs(600),
    )
    .await
}

/// Stop the prompt the runtime is running; its reply comes back cancelled.
#[tauri::command]
async fn cancel_prompt(runtime: State<'_, Runtime>, client_id: Option<String>) -> Result<(), String> {
    let client = client(&runtime).await?;
    client
        .notify("prompt/cancel", serde_json::json!({ "client_id": client_id }))
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn run_tool(
    runtime: State<'_, Runtime>,
    name: String,
    args: serde_json::Value,
    approved: Option<bool>,
) -> Result<serde_json::Value, String> {
    let mut params = serde_json::json!({ "name": name, "args": args });
    if approved == Some(true) {
        params["approved"] = serde_json::json!(true);
    }
    call(&runtime, "tool", params, Duration::from_secs(300)).await
}

/// Answer a server-initiated approval request (the runtime is blocked on it).
#[tauri::command]
async fn resolve_approval(
    runtime: State<'_, Runtime>,
    id: String,
    approved: bool,
) -> Result<(), String> {
    let client = client(&runtime).await?;
    client
        .respond_approval(&id, approved)
        .await
        .map_err(|e| e.to_string())
}

/// Write an HTML preview to a temp file and hand it to the system browser.
/// The webview can't open blob: URLs externally, so the file is the bridge.
#[tauri::command]
async fn open_preview(html: String) -> Result<String, String> {
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let path = std::env::temp_dir().join(format!("jebat-preview-{stamp}.html"));
    std::fs::write(&path, html).map_err(|e| e.to_string())?;

    #[cfg(target_os = "windows")]
    let opener: (&str, Vec<&str>) = ("cmd", vec!["/C", "start", ""]);
    #[cfg(target_os = "macos")]
    let opener: (&str, Vec<&str>) = ("open", vec![]);
    #[cfg(all(unix, not(target_os = "macos")))]
    let opener: (&str, Vec<&str>) = ("xdg-open", vec![]);

    let mut cmd = std::process::Command::new(opener.0);
    cmd.args(opener.1);
    cmd.arg(&path);
    cmd.spawn()
        .map_err(|e| format!("could not open browser: {e}"))?;
    Ok(path.display().to_string())
}

/// Canonical path of an existing file - the shared gate for open and read.
fn resolve_file(path: &str) -> Result<std::path::PathBuf, String> {
    let p = std::fs::canonicalize(path).map_err(|e| format!("no such file {path}: {e}"))?;
    if !p.is_file() {
        return Err(format!("not a file: {path}"));
    }
    Ok(p)
}

const TEXT_CAP: u64 = 512 * 1024;

/// UTF-8 text of a file, capped so a huge log can never stall the webview.
fn read_text_capped(path: &str) -> Result<String, String> {
    let p = resolve_file(path)?;
    let meta = std::fs::metadata(&p).map_err(|e| e.to_string())?;
    if meta.len() > TEXT_CAP {
        return Err(format!("{path} is larger than 512 KiB"));
    }
    let bytes = std::fs::read(&p).map_err(|e| e.to_string())?;
    String::from_utf8(bytes).map_err(|_| format!("{path} is not utf-8 text"))
}

/// Hand a file the agent named to the system opener, so a path in a reply is
/// one click from being read. Refuses anything that is not an existing file.
#[tauri::command]
async fn open_path(path: String) -> Result<(), String> {
    let p = resolve_file(&path)?;
    #[cfg(target_os = "windows")]
    let opener: (&str, Vec<&str>) = ("cmd", vec!["/C", "start", ""]);
    #[cfg(target_os = "macos")]
    let opener: (&str, Vec<&str>) = ("open", vec![]);
    #[cfg(all(unix, not(target_os = "macos")))]
    let opener: (&str, Vec<&str>) = ("xdg-open", vec![]);

    let mut cmd = std::process::Command::new(opener.0);
    cmd.args(opener.1);
    cmd.arg(&p);
    cmd.spawn().map_err(|e| format!("could not open {path}: {e}"))?;
    Ok(())
}

/// Text of a local file, for showing what changed against a block.
#[tauri::command]
async fn read_text_file(path: String) -> Result<String, String> {
    read_text_capped(&path)
}

/// Read a local media file produced by an agent (sandbox, video_make) and
/// return it as a data URL so the webview can play it inline.
#[tauri::command]
async fn media_data_url(path: String) -> Result<String, String> {
    use base64::Engine;
    let bytes = std::fs::read(&path).map_err(|e| e.to_string())?;
    let mime = match std::path::Path::new(&path)
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase()
        .as_str()
    {
        "mp4" => "video/mp4",
        "webm" => "video/webm",
        "gif" => "image/gif",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "svg" => "image/svg+xml",
        "wav" => "audio/wav",
        "mp3" => "audio/mpeg",
        other => return Err(format!("unsupported media type: {other}")),
    };
    let b64 = base64::engine::general_purpose::STANDARD.encode(bytes);
    Ok(format!("data:{mime};base64,{b64}"))
}

/// The desktop's own version, shown in the title bar.
#[tauri::command]
fn app_version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

// ── MCP pairing ──────────────────────────────────────────────────────────
//
// Pair the desktop with a remote JEBAT MCP endpoint (jebat.online) over
// Streamable HTTP, so whatever Jack updates there reaches this app: the
// handshake gives us the server identity and version, tools/list gives us the
// tool catalog, and the catalog is written where the runtime already looks.

const MCP_DEFAULT_URL: &str = "https://jebat.online/mcp";

#[derive(serde::Serialize, serde::Deserialize, Clone, Default)]
struct McpPairing {
    url: String,
    token: Option<String>,
    paired_at: u64,
    server_name: String,
    server_version: String,
    protocol_version: String,
    tools: usize,
}

fn mcp_pairing_path() -> std::path::PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
    std::path::PathBuf::from(home).join(".jebat").join("desktop-mcp.json")
}

fn read_pairing() -> Option<McpPairing> {
    let raw = std::fs::read_to_string(mcp_pairing_path()).ok()?;
    serde_json::from_str(&raw).ok()
}

fn write_pairing(p: &McpPairing) -> Result<(), String> {
    let path = mcp_pairing_path();
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    // The record holds the key: create it owner-only from the first byte
    // (write-then-chmod leaves a window where it is world-readable), and
    // guard the unix API -- std::os::unix does not exist on Windows.
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let file = options.open(&path).map_err(|e| e.to_string())?;
    serde_json::to_writer_pretty(file, p).map_err(|e| e.to_string())?;
    Ok(())
}

/// One JSON-RPC round trip; returns the session id and the parsed payload.
async fn mcp_rpc(
    client: &reqwest::Client,
    url: &str,
    token: Option<&str>,
    session: Option<&str>,
    body: serde_json::Value,
) -> Result<(Option<String>, Option<serde_json::Value>), String> {
    let mut req = client
        .post(url)
        .header("content-type", "application/json")
        .header("accept", "application/json, text/event-stream")
        .json(&body);
    // The key goes out as a bearer token and as x-api-key: jebat.online's
    // endpoint accepts one, the configured remote the other, and sending
    // both costs nothing.
    if let Some(t) = token {
        if !t.is_empty() {
            req = req.bearer_auth(t).header("x-api-key", t);
        }
    }
    if let Some(s) = session {
        req = req.header("mcp-session-id", s);
    }
    let res = req.send().await.map_err(|e| e.to_string())?;
    let status = res.status();
    let sid = res
        .headers()
        .get("mcp-session-id")
        .and_then(|v| v.to_str().ok())
        .map(|s| s.to_string());
    let ctype = res
        .headers()
        .get("content-type")
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .to_string();
    let text = res.text().await.map_err(|e| e.to_string())?;
    if !status.is_success() {
        let snippet: String = text.chars().take(200).collect();
        return Err(format!("{} {} - {}", status.as_u16(), url, snippet.trim()));
    }
    if text.trim().is_empty() {
        return Ok((sid, None));
    }
    let payload = if ctype.contains("text/event-stream") {
        let events: Vec<&str> = text
            .lines()
            .filter_map(|l| l.strip_prefix("data:").map(str::trim))
            .collect();
        let parsed = events
            .iter()
            .filter_map(|d| serde_json::from_str::<serde_json::Value>(d).ok())
            .find(|v| v.get("result").is_some() || v.get("error").is_some());
        if parsed.is_none() && !events.is_empty() {
            // Every SSE event was unparseable: name the real cause instead of
            // letting the caller report a missing initialize result.
            let sample: String = events.join(" | ").chars().take(200).collect();
            return Err(format!("unparseable SSE from {url}: {sample}"));
        }
        parsed
    } else {
        serde_json::from_str::<serde_json::Value>(&text).ok()
    };
    if let Some(err) = payload.as_ref().and_then(|p| p.get("error")) {
        return Err(err.to_string());
    }
    Ok((sid, payload))
}

#[tauri::command]
async fn mcp_pair(url: String, token: Option<String>) -> Result<serde_json::Value, String> {
    let url = if url.trim().is_empty() { MCP_DEFAULT_URL.to_string() } else { url.trim().to_string() };
    let client = reqwest::Client::builder()
        .user_agent("jebat-desktop")
        .timeout(std::time::Duration::from_secs(30))
        .build()
        .map_err(|e| e.to_string())?;

    let init = serde_json::json!({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": { "name": "jebat-desktop", "version": env!("CARGO_PKG_VERSION") }
        }
    });
    let (sid, resp) = mcp_rpc(&client, &url, token.as_deref(), None, init).await?;
    let result = resp
        .as_ref()
        .and_then(|r| r.get("result"))
        .ok_or("the endpoint answered without an initialize result - is this an MCP server?")?;
    let server_name = result
        .pointer("/serverInfo/name")
        .and_then(|v| v.as_str())
        .unwrap_or("jebat-mcp")
        .to_string();
    let server_version = result
        .pointer("/serverInfo/version")
        .and_then(|v| v.as_str())
        .unwrap_or("0")
        .to_string();
    let protocol_version = result
        .get("protocolVersion")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();

    // notifications/initialized has no id and expects an empty 202.
    let _ = mcp_rpc(
        &client,
        &url,
        token.as_deref(),
        sid.as_deref(),
        serde_json::json!({ "jsonrpc": "2.0", "method": "notifications/initialized" }),
    )
    .await;

    let (_, tools_resp) = mcp_rpc(
        &client,
        &url,
        token.as_deref(),
        sid.as_deref(),
        serde_json::json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/list" }),
    )
    .await?;
    let tools = tools_resp
        .as_ref()
        .and_then(|r| r.get("result"))
        .and_then(|r| r.get("tools"))
        .cloned()
        .unwrap_or_else(|| serde_json::json!([]));

    // Keep the runtime's view of the catalog in sync with jebat.online.
    let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
    let catalog_path = std::path::PathBuf::from(&home)
        .join(".jebat")
        .join("pencak")
        .join("mcp-tools.json");
    if let Some(dir) = catalog_path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let catalog = serde_json::json!({
        "url": url,
        "fetched_at": now_millis(),
        "result": { "tools": tools }
    });
    std::fs::write(&catalog_path, serde_json::to_string_pretty(&catalog).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;

    let count = tools.as_array().map(|a| a.len()).unwrap_or(0);
    let pairing = McpPairing {
        url: url.clone(),
        token,
        paired_at: now_millis(),
        server_name: server_name.clone(),
        server_version: server_version.clone(),
        protocol_version,
        tools: count,
    };
    write_pairing(&pairing)?;
    Ok(serde_json::json!({
        "url": url,
        "server": server_name,
        "version": server_version,
        "tools": count,
    }))
}

#[tauri::command]
fn mcp_pairing() -> Option<McpPairing> {
    read_pairing()
}

#[tauri::command]
fn mcp_unpair() -> Result<(), String> {
    let path = mcp_pairing_path();
    if path.exists() {
        std::fs::remove_file(path).map_err(|e| e.to_string())?;
    }
    Ok(())
}

// ── Telegram gateway ─────────────────────────────────────────────────────

struct TelegramGate {
    stop: std::sync::Arc<std::sync::atomic::AtomicBool>,
    /// Ends the poller's long-poll at once; telegram_stop flips it.
    shutdown: std::sync::Mutex<tokio::sync::watch::Sender<bool>>,
    /// Bot handle while the gateway is running; None means stopped.
    who: std::sync::Mutex<Option<String>>,
}

impl Default for TelegramGate {
    fn default() -> Self {
        let (shutdown, _) = tokio::sync::watch::channel(false);
        Self {
            stop: std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false)),
            shutdown: std::sync::Mutex::new(shutdown),
            who: std::sync::Mutex::new(None),
        }
    }
}

#[tauri::command]
async fn telegram_start(
    runtime: State<'_, Runtime>,
    gate: State<'_, TelegramGate>,
    token: String,
    allowlist: Vec<String>,
) -> Result<serde_json::Value, String> {
    let me = telegram::probe(&token).await?;
    let rpc = client(&runtime).await?;
    gate.stop.store(false, std::sync::atomic::Ordering::Relaxed);
    // A fresh receiver per start, and a false reset, so a stop from the
    // previous session never ends this one's poll.
    let shutdown = gate
        .shutdown
        .lock()
        .map(|tx| {
            let _ = tx.send(false);
            tx.subscribe()
        })
        .map_err(|_| "telegram gate poisoned".to_string())?;
    if let Ok(mut who) = gate.who.lock() {
        *who = me
            .get("username")
            .and_then(|u| u.as_str())
            .map(|u| format!("@{u}"))
            .or_else(|| me.get("first_name").and_then(|n| n.as_str()).map(String::from));
    }
    telegram::spawn(token, allowlist, rpc, gate.stop.clone(), shutdown);
    Ok(me)
}

#[tauri::command]
fn telegram_stop(gate: State<'_, TelegramGate>) -> () {
    gate.stop.store(true, std::sync::atomic::Ordering::Relaxed);
    if let Ok(tx) = gate.shutdown.lock() {
        let _ = tx.send(true);
    }
    if let Ok(mut who) = gate.who.lock() {
        *who = None;
    }
}

#[tauri::command]
fn telegram_status(gate: State<'_, TelegramGate>) -> serde_json::Value {
    let running = !gate.stop.load(std::sync::atomic::Ordering::Relaxed)
        && gate.who.lock().map(|w| w.is_some()).unwrap_or(false);
    let who = gate.who.lock().ok().and_then(|w| w.clone());
    serde_json::json!({ "running": running, "who": who })
}

/// Open (or focus) the WebUI window: the full dashboard, as a second window.
///
/// The WebUI server (FastAPI, port 8787 by default) is started here when it is
/// not already answering, so one click gives the desktop both the agent
/// workspace and the WebUI. If the server is already running (for example
/// `jebat webui` was started separately) this only opens the window.
#[tauri::command]
async fn open_webui(app: tauri::AppHandle, port: u16) -> Result<serde_json::Value, String> {
    let base = format!("http://127.0.0.1:{port}/webui/");

    if app.get_webview_window("webui").is_none() {
        // Start the WebUI server only if nothing answers on the port.
        let running = tauri::async_runtime::spawn_blocking(move || {
            std::net::TcpStream::connect_timeout(
                &format!("127.0.0.1:{port}").parse().expect("a valid socket address"),
                std::time::Duration::from_millis(300),
            )
            .is_ok()
        })
        .await
        .unwrap_or(false);

        if !running {
            let python = std::env::var("JEBAT_PYTHON").unwrap_or_else(|_| "python3".to_string());
            let child = tokio::process::Command::new(python)
                .args(["-m", "jebat.services.webui.launch", "--host", "127.0.0.1", "--port", &port.to_string()])
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null())
                .kill_on_drop(false)
                .spawn()
                .map_err(|e| format!("could not start the WebUI server: {e}"))?;
            WEBUI_PORT.store(port, Ordering::Relaxed);
            // Keep the child: dropping it would leave it orphaned but unkillable on exit.
            std::mem::forget(child);
            // Give uvicorn a moment to bind before the window navigates.
            tokio::time::sleep(Duration::from_millis(1500)).await;
        }

        WebviewWindowBuilder::new(&app, "webui", WebviewUrl::External(
            base.parse().map_err(|e| format!("bad WebUI url: {e}"))?,
        ))
        .title("JEBAT WebUI")
        .inner_size(1440.0, 900.0)
        .min_inner_size(720.0, 480.0)
        .build()
        .map_err(|e| format!("could not open the WebUI window: {e}"))?;
    } else if let Some(win) = app.get_webview_window("webui") {
        let _ = win.set_focus();
    }
    Ok(serde_json::json!({ "url": base, "started": WEBUI_PORT.load(Ordering::Relaxed) == port }))
}

fn now_millis() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(Runtime(Arc::new(Mutex::new(None))))
        .manage(TelegramGate::default())
        .invoke_handler(tauri::generate_handler![
            runtime_status,
            models,
            tools,
            skills,
            mcp,
            workbench,
            sandbox,
            prompt,
            cancel_prompt,
            run_tool,
            resolve_approval,
            open_preview,
            media_data_url,
            open_path,
            read_text_file,
            app_version,
            mcp_pair,
            mcp_pairing,
            mcp_unpair,
            telegram_start,
            telegram_stop,
            telegram_status,
            open_webui
        ])
        .setup(|app| {
            // Never open larger than the screen: on small displays the
            // composer used to fall off the bottom edge.
            if let Some(win) = app.get_webview_window("main") {
                if let Ok(Some(monitor)) = win.current_monitor() {
                    let scale = monitor.scale_factor();
                    let w = (monitor.size().width as f64 / scale).min(1440.0);
                    let h = (monitor.size().height as f64 / scale).min(900.0);
                    let _ = win.set_size(tauri::LogicalSize::new(w, h));
                    let _ = win.center();
                }
            }
            let handle = app.handle().clone();
            let (approval_tx, mut approval_rx) =
                tokio::sync::mpsc::unbounded_channel::<rpc::ApprovalRequest>();
            // Forward runtime approval requests to the UI as events.
            let event_handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                while let Some(req) = approval_rx.recv().await {
                    let _ = event_handle.emit("approval-request", req);
                }
            });
            let (stream_tx, mut stream_rx) =
                tokio::sync::mpsc::unbounded_channel::<rpc::StreamDelta>();
            // Forward streamed reply slices to the UI as `prompt-delta` events.
            let stream_handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                while let Some(delta) = stream_rx.recv().await {
                    let _ = stream_handle.emit("prompt-delta", delta);
                }
            });
            tauri::async_runtime::spawn(async move {
                match sidecar::spawn_runtime(None, approval_tx, stream_tx).await {
                    Ok(mut rt) => {
                        if let Err(e) = rt.client.initialize().await {
                            eprintln!("[jebat] initialize failed: {e}");
                            return;
                        }
                        let state: State<'_, Runtime> = handle.state();
                        *state.0.lock().await = Some(Arc::new(rt.client));
                        // Keep the child alive for the app lifetime; the
                        // guard kills it when this task is dropped at exit.
                        let _ = rt.child.0.wait().await;
                    }
                    Err(e) => eprintln!("[jebat] runtime unavailable: {e}"),
                }
            });
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running JEBAT");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(name: &str, body: &[u8]) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("jebat-lib-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join(name);
        std::fs::write(&p, body).unwrap();
        p
    }

    #[test]
    fn reads_text_and_rejects_the_rest() {
        let ok = temp("ok.txt", b"hello\nworld");
        assert_eq!(read_text_capped(ok.to_str().unwrap()).unwrap(), "hello\nworld");

        let bad = temp("bad.bin", &[0xff, 0xfe, 0x00]);
        assert!(read_text_capped(bad.to_str().unwrap()).is_err(), "non-utf8 must fail");

        assert!(read_text_capped("/definitely/not/here.txt").is_err(), "missing must fail");
        assert!(
            read_text_capped(std::env::temp_dir().to_str().unwrap()).is_err(),
            "a directory is not a file"
        );

        let big = temp("big.txt", &vec![b'a'; (TEXT_CAP + 1) as usize]);
        assert!(read_text_capped(big.to_str().unwrap()).is_err(), "over the cap must fail");
    }
}
