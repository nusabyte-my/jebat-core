//! JSON-RPC 2.0 client for the JEBAT runtime sidecar.
//!
//! The runtime speaks newline-delimited JSON-RPC over stdio
//! (`jebat_cli_new/rpc.py`, protocol 2024-11-05): one JSON object per line in,
//! one per line out. This client owns the pipe ends and correlates responses
//! with pending requests by id.

use std::collections::HashMap;
use std::sync::atomic::{AtomicI64, Ordering};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, BufWriter};
use tokio::process::{ChildStdin, ChildStdout};
use tokio::sync::{mpsc, oneshot, Mutex};

#[derive(Debug, Serialize)]
pub struct Request<'a, P: Serialize> {
    pub jsonrpc: &'static str,
    pub id: i64,
    pub method: &'a str,
    pub params: P,
}

#[derive(Debug, Deserialize)]
pub struct Response {
    pub id: Option<i64>,
    pub result: Option<serde_json::Value>,
    pub error: Option<RpcError>,
}

#[derive(Debug, Deserialize)]
pub struct RpcError {
    pub code: i64,
    pub message: String,
}

#[derive(Debug, thiserror::Error)]
pub enum RpcErrorKind {
    #[error("io: {0}")]
    Io(#[from] std::io::Error),
    #[error("serialization: {0}")]
    Serde(#[from] serde_json::Error),
    #[error("rpc error {code}: {message}")]
    Remote { code: i64, message: String },
    #[error("sidecar closed the connection")]
    Closed,
    #[error("no response within {0:?}")]
    Timeout(std::time::Duration),
    #[error("too many requests in flight ({0})")]
    TooMany(u64),
}

type Pending = Arc<Mutex<HashMap<i64, oneshot::Sender<Result<serde_json::Value, RpcError>>>>>;

/// A server-initiated approval request (the runtime is blocked until answered).
#[derive(Debug, Clone, Serialize)]
pub struct ApprovalRequest {
    pub id: String,
    pub action: String,
    pub details: String,
}

/// A streamed slice of an in-flight prompt's reply (`prompt/delta`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StreamDelta {
    #[serde(default)]
    pub client_id: String,
    pub text: String,
}

/// In-flight request cap: `pending` is keyed by caller and grows with every
/// unanswered call, so a wedged runtime must not grow it without bound.
const MAX_PENDING: u64 = 64;

pub struct RpcClient {
    tx: Arc<Mutex<BufWriter<ChildStdin>>>,
    pending: Pending,
    next_id: AtomicI64,
}

impl RpcClient {
    /// Spawn the reader loop over the sidecar's stdout and return the client.
    ///
    /// `approvals` receives every server-initiated `approval_request`; answer
    /// one with [`RpcClient::respond_approval`] or the runtime stays blocked.
    pub fn new(
        stdin: ChildStdin,
        stdout: ChildStdout,
        approvals: mpsc::UnboundedSender<ApprovalRequest>,
        streams: mpsc::UnboundedSender<StreamDelta>,
    ) -> Self {
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));
        let pending_reader = Arc::clone(&pending);

        tokio::spawn(async move {
            let mut lines = BufReader::new(stdout).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                let Ok(value) = serde_json::from_str::<serde_json::Value>(&line) else {
                    continue;
                };
                // Server-initiated notification: streamed reply text for a
                // prompt in flight. Not a response - no id to correlate.
                if value.get("method").and_then(|m| m.as_str()) == Some("prompt/delta") {
                    let params = value.get("params").cloned().unwrap_or_default();
                    let text = params
                        .get("text")
                        .and_then(|t| t.as_str())
                        .unwrap_or_default()
                        .to_string();
                    if !text.is_empty() {
                        let _ = streams.send(StreamDelta {
                            client_id: params
                                .get("client_id")
                                .and_then(|c| c.as_str())
                                .unwrap_or_default()
                                .to_string(),
                            text,
                        });
                    }
                    continue;
                }
                // Server-initiated request: a string id plus a method.
                if value.get("method").and_then(|m| m.as_str()) == Some("approval_request") {
                    let params = value.get("params").cloned().unwrap_or_default();
                    let _ = approvals.send(ApprovalRequest {
                        id: value
                            .get("id")
                            .map(|i| i.as_str().unwrap_or_default().to_string())
                            .unwrap_or_default(),
                        action: params
                            .get("action")
                            .and_then(|a| a.as_str())
                            .unwrap_or_default()
                            .to_string(),
                        details: params
                            .get("details")
                            .and_then(|d| d.as_str())
                            .unwrap_or_default()
                            .to_string(),
                    });
                    continue;
                }
                let Ok(resp) = serde_json::from_value::<Response>(value) else {
                    continue;
                };
                let Some(id) = resp.id else { continue };
                let Some(tx) = pending_reader.lock().await.remove(&id) else {
                    continue;
                };
                let outcome = match (resp.result, resp.error) {
                    (_, Some(err)) => Err(err),
                    (Some(result), None) => Ok(result),
                    (None, None) => Ok(serde_json::Value::Null),
                };
                let _ = tx.send(outcome);
            }
            // Sidecar exited: fail every pending call.
            for (_, tx) in pending_reader.lock().await.drain() {
                let _ = tx.send(Err(RpcError {
                    code: -1,
                    message: "sidecar closed".into(),
                }));
            }
        });

        Self {
            tx: Arc::new(Mutex::new(BufWriter::new(stdin))),
            pending,
            next_id: AtomicI64::new(1),
        }
    }

    /// Answer a server-initiated approval request by id.
    pub async fn respond_approval(&self, id: &str, approved: bool) -> Result<(), RpcErrorKind> {
        let payload = serde_json::json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": { "approved": approved },
        });
        let mut line = serde_json::to_vec(&payload)?;
        line.push(b'\n');
        let mut tx = self.tx.lock().await;
        tx.write_all(&line).await?;
        tx.flush().await?;
        Ok(())
    }

    /// Send a notification (no id, no reply expected), e.g. `prompt/cancel`.
    pub async fn notify(&self, method: &str, params: serde_json::Value) -> Result<(), RpcErrorKind> {
        let payload = serde_json::json!({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        });
        let mut line = serde_json::to_vec(&payload)?;
        line.push(b'\n');
        let mut tx = self.tx.lock().await;
        tx.write_all(&line).await?;
        tx.flush().await?;
        Ok(())
    }

    pub async fn call<P: Serialize>(
        &self,
        method: &str,
        params: P,
        timeout: std::time::Duration,
    ) -> Result<serde_json::Value, RpcErrorKind> {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = oneshot::channel();
        {
            let mut pending = self.pending.lock().await;
            if pending.len() as u64 >= MAX_PENDING {
                return Err(RpcErrorKind::TooMany(MAX_PENDING));
            }
            pending.insert(id, tx);
        }

        let req = Request {
            jsonrpc: "2.0",
            id,
            method,
            params,
        };
        let mut line = serde_json::to_vec(&req)?;
        line.push(b'\n');
        {
            let mut tx = self.tx.lock().await;
            tx.write_all(&line).await?;
            tx.flush().await?;
        }

        match tokio::time::timeout(timeout, rx).await {
            Ok(Ok(Ok(value))) => Ok(value),
            Ok(Ok(Err(err))) => Err(RpcErrorKind::Remote {
                code: err.code,
                message: err.message,
            }),
            Ok(Err(_)) => Err(RpcErrorKind::Closed),
            Err(_) => {
                self.pending.lock().await.remove(&id);
                Err(RpcErrorKind::Timeout(timeout))
            }
        }
    }

    pub async fn initialize(&self) -> Result<serde_json::Value, RpcErrorKind> {
        self.call(
            "initialize",
            serde_json::json!({
                "protocolVersion": "2024-11-05",
                "clientInfo": {"name": "jebat-desktop", "version": env!("CARGO_PKG_VERSION")}
            }),
            std::time::Duration::from_secs(30),
        )
        .await
    }

    pub async fn prompt(&self, prompt: &str) -> Result<serde_json::Value, RpcErrorKind> {
        self.call(
            "prompt",
            serde_json::json!({ "prompt": prompt }),
            std::time::Duration::from_secs(600),
        )
        .await
    }

    pub async fn shutdown(&self) -> Result<serde_json::Value, RpcErrorKind> {
        self.call(
            "shutdown",
            serde_json::json!({}),
            std::time::Duration::from_secs(5),
        )
        .await
    }
}
