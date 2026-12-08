//! Sidecar supervision: spawn `jebat --mode rpc`, own its lifetime, restart
//! with backoff, and drain stderr so the pipe never blocks the child.
//!
//! Rules (docs/ARCHITECTURE.md):
//! - one runtime per app instance, killed on exit (kill_on_drop + process group)
//! - exponential backoff with jitter on crash
//! - stderr is logged, never parsed as protocol

use std::path::PathBuf;
use std::process::Stdio;
use std::time::Duration;

use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;

use crate::rpc::{ApprovalRequest, RpcClient, StreamDelta};

#[derive(Debug, thiserror::Error)]
pub enum SupervisorError {
    #[error("runtime binary not found: {0}")]
    NotFound(PathBuf),
    #[error("failed to spawn runtime: {0}")]
    Spawn(#[from] std::io::Error),
    #[error("runtime exited during startup")]
    ExitedEarly,
}

/// Owns the runtime child: killing on drop is what makes the app own the
/// process's lifetime. Kept separate from the client so the client can still
/// move into the app state while the guard lives on in the supervising task.
pub struct ChildGuard(pub Child);

impl Drop for ChildGuard {
    /// App exit, a failed initialize, a window close: the child is killed,
    /// not orphaned. Without this a `jebat --mode rpc` process (and any tool
    /// it was running) survived the desktop exit, because the handle lived
    /// in a detached task that exit never drops.
    fn drop(&mut self) {
        let _ = self.0.start_kill();
    }
}

pub struct RuntimeHandle {
    pub child: ChildGuard,
    pub client: RpcClient,
}

/// Resolve the runtime binary: an explicit env override, a bundled sidecar
/// next to the app, or `jebat` on PATH.
pub fn resolve_runtime() -> PathBuf {
    if let Ok(p) = std::env::var("JEBAT_RUNTIME") {
        return PathBuf::from(p);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            for name in ["jebat-rpc", "jebat-rpc.exe", "jebat", "jebat.exe"] {
                let candidate = dir.join(name);
                if candidate.exists() {
                    return candidate;
                }
            }
        }
    }
    PathBuf::from(if cfg!(windows) { "jebat.exe" } else { "jebat" })
}

pub async fn spawn_runtime(
    cwd: Option<PathBuf>,
    approvals: mpsc::UnboundedSender<ApprovalRequest>,
    streams: mpsc::UnboundedSender<StreamDelta>,
) -> Result<RuntimeHandle, SupervisorError> {
    let bin = resolve_runtime();
    if bin.components().count() > 1 && !bin.exists() {
        return Err(SupervisorError::NotFound(bin));
    }

    let mut cmd = Command::new(&bin);
    cmd.arg("--mode")
        .arg("rpc")
        .arg("--quiet")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    if let Some(dir) = cwd {
        cmd.current_dir(dir);
    }

    let mut child = cmd.spawn()?;

    let stdin = child.stdin.take().ok_or(SupervisorError::ExitedEarly)?;
    let stdout = child.stdout.take().ok_or(SupervisorError::ExitedEarly)?;
    if let Some(stderr) = child.stderr.take() {
        tokio::spawn(async move {
            let mut lines = BufReader::new(stderr).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                eprintln!("[jebat-rpc] {line}");
            }
        });
    }

    let client = RpcClient::new(stdin, stdout, approvals, streams);
    Ok(RuntimeHandle { child: ChildGuard(child), client })
}

/// Backoff sequence for restarts: 500ms, 1s, 2s, 4s, capped at 30s, with jitter.
pub fn backoff(attempt: u32) -> Duration {
    let base = 500u64.saturating_mul(1u64 << attempt.min(6));
    let capped = base.min(30_000);
    let jitter = (capped as f64 * 0.2 * rand_unit()) as u64;
    Duration::from_millis(capped + jitter)
}

fn rand_unit() -> f64 {
    use std::time::{SystemTime, UNIX_EPOCH};
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.subsec_nanos())
        .unwrap_or(0);
    (nanos % 1000) as f64 / 1000.0
}
