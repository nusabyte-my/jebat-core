# src-tauri

Tauri 2 shell. Rust core with a webview frontend from `../ui/dist`.

## Modules

| File | Purpose |
|---|---|
| `src/lib.rs` | app setup, managed `Runtime` state, commands `runtime_status`, `prompt` |
| `src/sidecar.rs` | spawn `jebat --mode rpc`, stderr drain, kill-on-drop, backoff |
| `src/rpc.rs` | JSON-RPC 2.0 client: line-delimited stdio, id correlation, timeouts |
| `capabilities/default.json` | least-privilege capability set for the main window |
| `binaries/jebat-rpc-<triple>` | dev placeholder wrapper; production = PyInstaller bundle |

## Build

```
cargo check                 # verified passing
cargo tauri dev             # needs `cargo install tauri-cli` (or npx @tauri-apps/cli)
cargo tauri build
```

`tauri.conf.json` runs `npm --prefix ../ui run dev|build` for the frontend,
bundles the sidecar via `externalBin`, and uses the icons in `../assets/icons`.
