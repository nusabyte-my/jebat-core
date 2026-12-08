# Architecture

Decision: **Tauri 2 shell + SolidJS UI + Python sidecar over JSON-RPC stdio.**

## Why Tauri 2

| | Tauri 2 | Electron |
|---|---|---|
| Bundle, same app | 7.3 MiB | 268.7 MiB |
| Idle RAM (macOS) | 59.5 MiB | 86 MiB |
| Startup | a wash | a wash |
| Ecosystem | growing | a decade of packages |

The Python sidecar dominates the final size either way (~150-250 MB), but
Tauri wins on memory, update payload, capability-based permissions, and it
does not ship Chromium. The Electron clone stays as a reference skeleton.

## Why the sidecar pattern

The agent runtime already speaks JSON-RPC 2.0 over stdio
(`jebat_cli_new/rpc.py`, protocol `2024-11-05`):

```
initialize  -> {protocolVersion, serverInfo, capabilities}
prompt      -> {prompt, provider?, model?, yolo?, plan?, stream?}
tool        -> {name, args}
models      -> configured providers and models
skills      -> available skills
tools       -> available tool names
shutdown    -> exit 0
```

Rewriting the runtime in Rust would be a multi-year detour with no
user-visible benefit. The desktop is a *client*.

## Process model

```
JEBAT Desktop (Tauri 2)
├── Rust core
│   ├── SidecarSupervisor  spawn, health, restart policy, orphan cleanup
│   ├── RpcClient          line-delimited JSON over stdin/stdout
│   ├── Keyring            OS secret storage
│   ├── ForgeHost          sandbox adapter selection per platform
│   └── Updater            signed update channel
├── Webview (SolidJS)
│   └── Balai UI: rail, conversation canvas, context panel, Forge panel
└── Sidecars
    ├── jebat --mode rpc          (always)
    └── jebat webui               (optional, dashboards)
```

Supervision rules: tokio process group, kill children on exit, exponential
backoff with jitter, single instance via lock file, stdout/stderr drained
line-by-line with backpressure.

## Data layout

```
Linux:   ~/.local/share/jebat-desktop/   (XDG_DATA_HOME)
macOS:   ~/Library/Application Support/my.nusabyte.jebat/
Windows: %APPDATA%\NusaByte\JEBAT\
  config.yaml      providers, agents, channels (no secrets)
  sessions/        conversation store
  memory/          Mimpi memory DB
  ledger/          hash-chained mission ledger
  boxes/           sandbox working dirs (ephemeral)
```

Secrets live in the OS keyring only.

## Security

- stdio only by default; no listening socket.
- If the webui sidecar binds a port: 127.0.0.1, ephemeral port, bearer token.
- Tauri capabilities deny by default; only the commands the UI needs.
- Channel gateway tokens also in the keyring.
- Signed installers, notarized macOS builds, updater signature check.
