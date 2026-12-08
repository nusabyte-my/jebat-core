# Feature plan - streaming output

Status: phase 1 implemented and verified at the protocol level (2026-12-07).
Steps 1-3 of this plan are done: the runtime emits `prompt/delta`, the shell
forwards them as `prompt-delta` events, and the UI grows a draft bubble routed
by client id. Still open: step 4 (cancel/stop), per-segment deltas, the canvas
mid-stream view, and a screenshot-level check of the bubble.

## Why this one

`prompt` today runs the whole agent turn and returns one JSON blob: the UI
shows a pending bubble for the full minute a page build takes, and the canvas
only updates when the very last token has arrived. That is the largest
remaining gap between this app and the agents it is meant to beat, and the
cheapest to close because the provider layer already streams:

- `jebat_cli_new/provider_openai.py` has `complete_stream(request, on_token)`
  (SSE parsing, `data:` chunks, `[DONE]`), and nothing calls it.
- `initialize` advertises `"streaming": false` (`rpc.py`), which is honest
  today and becomes false the day this lands.
- The Rust reader loop (`src-tauri/src/rpc.rs`) already parses every line as
  JSON and special-cases server-initiated requests; a notification is one
  more branch, not a new transport.
- The agent's 16k output budget (whole pages) is exactly where waiting in
  silence hurts most.

## What the user gets

1. JEBAT's reply appears token by token in the chat bubble, with a caret, and
   the bubble settles into the authoritative final text.
2. Tool cards still appear as they complete (they already come from the final
   result; no change needed).
3. A stop button while a prompt is streaming.
4. Canvas previews update while a page is still being written (phase 2).

## Protocol design

Add a server-initiated **notification** (no `id`, no reply expected):

```json
{"jsonrpc": "2.0", "method": "prompt/delta", "params": {"text": "..."}}
```

- `prompt` gains an optional `stream: true` param. Without it, behavior is
  byte-for-byte what it is today (no notifications, one result).
- The final `prompt` response remains the source of truth: `{text, provider,
  model, tokens, latency_ms, tools, tool_log}`. The UI **replaces** the
  streamed text with it on completion, which makes a dropped or duplicated
  delta harmless.
- `initialize` advertises `"streaming": true` once the runtime can emit
  deltas.

Phase 2 (not in the first cut) adds `params.segment` (`answer` / `tool` /
`handoff`) so the UI can route deltas to the right bubble when several
prompts run at once (handoffs), plus `prompt/cancel`.

## Steps

### 1. Runtime: thread `on_token`

- `jebat_cli_new/rpc.py`
  - `prompt()`: read `stream = bool(params.get("stream"))`. When true, build
    `on_token = lambda text: _emit({"jsonrpc": "2.0", "method": "prompt/delta", "params": {"text": text}})`
    and pass it to `agent.step(...)`.
  - Add a `_notify(method, params)` helper next to `_result` / `_error`.
  - `initialize`: `"streaming": True`.
- `jebat_cli_new/agent.py`
  - `step(..., on_token=None)` and the LLM call site (the `impl.complete(req)`
    branch) forward it: if the provider implements `complete_stream`, call
    `impl.complete_stream(req, on_token=on_token)`, else `impl.complete(req)`.
  - The tool loop keeps working: each iteration may stream its text; tool calls
    are still collected from the final completion.
- `jebat_cli_new/providers.py`
  - Base `Provider.complete_stream(request, on_token=None)` default that
    ignores `on_token` and returns `complete(request)` so every provider keeps
    working unchanged.

### 2. Rust shell: notifications become Tauri events

- `src-tauri/src/rpc.rs`
  - The reader loop currently drops any message without an `id` except
    `approval_request`. Add a `mpsc::UnboundedSender<StreamDelta>` handed to
    `RpcClient::new`; route `method == "prompt/delta"` into it.
  - `StreamDelta { text: String }` (serde `Deserialize`).
- `src-tauri/src/lib.rs`
  - Spawn a forwarder task: `for delta in rx { app.emit("prompt-delta", delta)?; }`
    (tauri `Emitter`). Manage the sender in app state.

### 3. UI: live bubble

- `ui/src/bridge.ts`
  - `onPromptDelta(cb: (text: string) => void): Promise<() => void>` - `listen("prompt-delta")`
    under Tauri, no-op in the browser mock (add a `window.jebatPreview.delta(text)`
    seam so the preview can be exercised, same pattern as `approval()`).
- `ui/src/App.tsx`
  - When a prompt is sent with streaming on, create the assistant message with
    empty text and `streaming: true`; append deltas (batched per animation
    frame or ~50 ms so markdown is not re-parsed per token); on the final
    result replace the text with the authoritative one and clear the flag.
  - Auto-scroll stays pinned to the bottom while the user has not scrolled up.
- `ui/src/styles.css`
  - caret on `.msg.is-streaming`, reuse the existing pending shimmer for the
    "thinking" phase before the first token.

### 4. Stop

- `prompt/cancel` notification: sets a `threading.Event` on the agent; the
  token callback and the step loop check it and raise `PromptCancelled`,
  which `rpc.prompt` turns into a normal result with `"cancelled": true`.
- UI: `■` replaces the send button while streaming.

### 5. Tests

- Python: a fake provider that yields tokens - assert the exact notification
  lines precede the result, and that `stream:false` emits none.
- Rust: `cargo test` in `src-tauri` - feed the reader loop a `prompt/delta`
  line, assert it arrives on the channel, and that an `approval_request` still
  routes to approvals.
- UI: Playwright against `vite preview` with a fake invoke/listen harness -
  send, deltas arrive, bubble grows, final text replaces, stop button shown.
- Live: a script that runs `jebat --mode rpc` with `stream: true` against the
  active provider and prints each notification, proving real SSE through the
  real runtime (the same standard as the earlier full end-to-end test).

## Risks and decisions

| Risk | Decision |
|---|---|
| Delta text duplicated or dropped | Final result replaces the bubble text; deltas are display only. |
| Several prompts at once (handoffs) | Phase 1 appends to the most recent streaming bubble; phase 2 adds `segment`/ids. |
| Model text that later becomes a tool call | Phase 1 streams all text, final result wins; phase 2 segments. |
| Non-SSE providers (Ollama, etc.) | Base fallback returns the full completion; UI just gets no deltas first. |
| Blocking `urllib` read vs cancel | Cancel is checked between chunks; worst case one chunk of latency. |

## Out of scope

Tool-call argument streaming, plan-step streaming, canvas diffing, reconnect
and resume of a broken stream, multi-client fan-out.
