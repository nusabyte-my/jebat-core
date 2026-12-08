# Status

Updated 2026-12-06.

## Done

| Area | What exists | Where |
|---|---|---|
| Brand | naming system, bronze palette, type, avatar states, voice | `brand/BRAND.md`, `brand/tokens.css` |
| Avatar | animated SVG master, 6 static states, PNG set (1024/2048) | `assets/avatar.svg`, `assets/avatar-states/` |
| App icon | SVG master, PNG ladder 16-1024, `.ico`, `.icns`, iconset | `assets/icon.svg`, `assets/icons/` |
| UI shell | Balai layout: rail, conversation, context panel (inbox/forge/memory/ledger) | `ui/` |
| Rust shell | Tauri 2: sidecar supervisor, JSON-RPC client, commands `runtime_status` / `models` / `tools` / `prompt` / `run_tool` | `src-tauri/` |
| RPC bridge | UI calls the shell via `@tauri-apps/api`, browser fallback mock | `ui/src/bridge.ts` |
| Forge panel | live `sandbox_check` + `sandbox_run` (Docker jail), output pane | `ui/src/App.tsx` |
| Inbox | the "needs you" queue: approvals, handshake asks, finished handoffs and failures, answered inline (approve/deny/always, accept/decline, dismiss) | `rpc.py`, `src-tauri/src/rpc.rs`, `ui/src/App.tsx` |
| Crew | add an agent from the rail (`+`: name + role, defaults L2), remove any agent inline (✕, confirm); removed built-ins are hidden and restored by re-adding the same name | `ui/src/App.tsx`, `ui/src/settings.ts` |
| Memory | entries carry #tags, tag chips filter the list, search covers text / tag / agent, persisted with a migration for untagged entries | `ui/src/App.tsx` |
| Routines | a per-agent schedule (15m / 1h / 6h / 24h + prompt) stored in settings; fires while the app is open and the runtime answers, results and failures land in the inbox, `run now` for an immediate fire | `ui/src/App.tsx`, `ui/src/settings.ts` |
| Voice input | `◉` in the composer dictates through the webview's SpeechRecognition (keeps text already typed, live interim transcripts, `■` to stop); the control only renders when the API exists | `ui/src/App.tsx` |
| "yes, show it" actually delivers | a short yes after a specialist asked whether to proceed goes straight back to that specialist (no orchestrator round trip), and every handoff now carries delivery rules: deliver, never ask; a page is ONE complete `html` fenced block rendered in the canvas. Verified: "yes , show in the canvas" after SEO's "Would you like me to format this into actual HTML?" produced an `html` artifact with the Car Workshop heading and button rendered | `ui/src/App.tsx` |
| Multi-specialist discussion | "discuss with seo and marketing" now produces `{"handoffs": [...]}`; the app runs each in order, so every later specialist sees the earlier answers and is told to say where it agrees or disagrees. Verified: sari then lekir, the second prompt contained the first's answer | `ui/src/App.tsx` |
| Canvas preview readable | the full-preview frame was dark with black default text; unstyled pages are now light, dark-on-light | `ui/src/styles.css` |
| Full end-to-end test with the real runtime | a harness (`~/.hermes/cache/scratch/jebat-harness.py` + `jebat-full-test.js`) runs the built UI headlessly with a stand-in for the Tauri bridge, against the real `jebat --mode rpc` and the live model. Run: "create a landing page for a car workshop in Kuala Lumpur, ask SEO first, then build". Result: handoff to Walinong Sari, her reply, JEBAT's continuation turn hands the build back, page delivered (18 KB, "JEBAT Auto Clinic - Your Trusted Car Workshop in Kuala Lumpur"), saved in her container, listed under "Files on their computers", and opened on the canvas by clicking it. No page errors. Cost $0.09, about 2 minutes | scratch harness |
| Fixes found by that test | (1) JEBAT's handoff directive arrived wrapped in a tool-call tag, so it was shown as chat text and no specialist was started: the directive reader now takes the first balanced object wherever it sits. (2) After a specialist finished, JEBAT only summarised, so a two-step request stopped half done: the closing turn now checks what is still owed, hands off at most twice more with self-contained tasks, and must say plainly when a specialist failed. (3) A specialist calling a `shell` tool got "unknown tool" and gave up: it is now told to use `agent_sandbox`, and the handoff prompt says there is no shell tool. (4) The demo conversation and its code were seeded into the real app: the real app now starts empty. (5) A failed tool call showed as PASS: "unknown tool" answers now count as failed. Not fixed: the model's first turn went straight to a build handoff in one run and to Sari in another; that is the model's judgement | `ui/src/App.tsx`, `jebatcore/jebat_cli_new/{jebat,agent}.py` |
| Second pass after the full test | (1) Pages preview at a desktop width and are scaled to fit the canvas, with a button to switch to actual width. (2) A specialist whose page is cut off is asked once for the missing remainder; a specialist that tried a tool which does not exist and gave up is pointed at its sandbox once. (3) JEBAT keeps the order Jack asks for and is told not to name a client's business after JEBAT. (4) The app folder is now a git repository (first commit e0907b8); the runtime fix is committed in jebatcore (293f3d9). Re-run of the full test: order kept (SEO first), failed call shown as FAIL, page titled "Best Car Workshop in Kuala Lumpur", file saved and opened on the canvas, no page errors. Not confirmed: in that run Sari's page was still cut off and JEBAT finished it, so the cut-off retry either did not fire or did not get a usable remainder | `ui/src/App.tsx`, `ui/src/styles.css` |
| Third run, with the calls logged | Clean run: SEO asked first; Sari tried a missing shell tool and gave up; the follow-up pointed her at her sandbox and her next call (agent_sandbox) passed and saved a keywords file; JEBAT handed the page build back; Sari delivered a complete page ending in </html> (11 KB, "Malaysian Auto Care"); JEBAT's closing summary matches what was made. Cost $0.09, about 1 minute, no page errors. The cut-off retry was correctly not needed in this run and so remains unproven. Still weak: on her own first turn Sari produced chatter instead of keywords; the small model needs the follow-up. The scaled preview applies to the canvas column's page view and its popup; it was not looked at in a screenshot | scratch harness (now logs each prompt kind) |
| Canvas follows the work | the right column now has four live sections above the code list: "Now" (who is working, on what, for how long, with a spinner), "Steps" (every tool call as a card), "From the specialists" (each finished reply, folded), "Files on their computers" (each specialist's `/workspace`; clicking a file brings it over and opens it on the canvas). Checked in a headless render with a seeded running handoff, a finished one and two tool calls: all four sections render with the expected rows | `ui/src/App.tsx` (`CanvasPanel`), `ui/src/styles.css` |
| Tool calls shown as they happen | each real call the agent makes is now a card in the chat: tool name, the command, how long it took, pass or fail, and its output behind an "output" fold. The runtime returns a `tool_log` with every call (desktop `prompt` passes it through unchanged). Verified live: `agent_sandbox` card with the shell command, 279 ms, and the folder listing as output | `jebatcore/jebat_cli_new/{jebat,rpc}.py`, `ui/src/{App,bridge,mock}.ts/.tsx`, `ui/src/styles.css` |
| Agents could not run tools from the desktop | root cause found while testing the above: from the desktop, tool calls never executed at all. The chat agent's call reader only understood JSON calls, while the model emits `<tool_call>name<arg_key>…</arg_key><arg_value>…</arg_value></tool_call>`; its reader also mis-split that shape, gluing the next argument onto the previous value; and its executor did not reach shared-registry tools such as `agent_sandbox`. All three fixed. Verified live: the model's sandbox call now parses with both arguments intact and runs (279 ms) | `jebatcore/jebat_cli_new/jebat.py` |
| Handshake card footer | icon instead of the word "handshake", no autonomy level, plain status word first ("working", "waiting for you", "done", "failed") with elapsed time, then a shimmering random line while work continues | `ui/src/{App.tsx,styles.css}`, `ui/src/mock.ts` |
| Delivered files live on the agent's computer | each specialist has its own container (`jebat-agent-<id>`). A handoff now tells the agent to do the work there with `agent_sandbox`, and after the reply the app itself writes the delivered page to `/workspace/page-<id>.html` in that container (base64-carried, so the page's quotes cannot break the writer) and appends the path to the reply. Verified: 15 KB page written to `jebat-agent-sari:/workspace/`, first bytes match. Live model, told to use the sandbox, used no tools and only replied with text, so the app-side save is what makes this reliable | `ui/src/App.tsx` |
| MCP paired | the status chip read `not paired` because `~/.jebat/desktop-mcp.json` never existed: pairing needs a key and the endpoint rejects a request without one. Paired against the remote the runtime already has configured (`https://mcp.jebat.online/mcp`, its `x-api-key`): handshake answered `jebat-mcp-server 8.5.2`, `tools/list` returned 161 tools, and the record was written owner-only (0600). The shell now also sends the key as `x-api-key` as well as a bearer token, so pairing from Settings works against that endpoint | `src-tauri/src/lib.rs` |
| Whole-page replies fit the budget | a handoff now asks the runtime for `max_tokens: 16000` (UI → Rust `prompt` → RPC → `agent.max_output_tokens`; default stays 4096), and the canvas also recovers a block the reply was cut off inside instead of showing nothing. Verified live: the same follow-up with the old 4k limit returned a 14 KB reply with no closing fence; with 16k it returned a complete 431-line page ending in a closing fence, which renders with its four sections | `jebatcore/jebat_cli_new/{agent,rpc}.py`, `src-tauri/src/lib.rs`, `ui/src/{App,bridge,canvas}.ts` |
| MCP chip placement | `mcp · …` moved from the first status row to the second, flush right under the context percentage. Verified by bounding boxes: mcp top below pct top, right edges equal, and `0%` is now the last item of its row | `ui/src/App.tsx`, `ui/src/styles.css` |
| `/model <id>` | switches JEBAT's model in place from the composer (`/model deepseek-v4-flash` → `jebat model → deepseek-v4-flash`, next prompt carries it); bare `/model` still opens providers | `ui/src/App.tsx` |
| Ledger filters | filter chips with live counts per event kind (approval, handshake, tool, prompt, mcp, system), so denials and auto-approvals are auditable instead of buried in the stream | `ui/src/App.tsx`, `ui/src/styles.css` |
| Working state in Settings | an agent's card shows a live dot while it is mid-run, driven by the same `runningAgents` the rail uses | `ui/src/Settings.tsx` |
| One gateway status | rail and Settings card share a single polled signal; stopping in Settings updates the rail immediately with no second poll | `ui/src/App.tsx`, `ui/src/Settings.tsx` |
| Esc closes what is on top | a single window handler closes the settings modal, then an open panel, then the canvas popup - and leaves typing alone (Esc in a field keeps the dialog open) | `ui/src/App.tsx` |
| Model suggestions | each agent's model input offers the runtime's configured models as a datalist, so picking one is a keystroke instead of recalling an id | `ui/src/Settings.tsx` |
| Telegram card is live | the gateway card in Settings reflects the real `telegram_status` (who it is running as, live dot) instead of only what this session started; stop clears it | `ui/src/Settings.tsx` |
| Real channels | the Channels rail follows the actual Telegram gateway (`telegram_status` polled every 15s: `@bot` + live dot, or `gateway off`); mock unread counts for WhatsApp/Discord/Email are gone, replaced by an honest "not wired" note | `src-tauri/src/lib.rs`, `ui/src/App.tsx`, `ui/src/bridge.ts` |
| Per-agent model | `AgentConfig.model` (migrated, blank = active provider), editable in each agent's settings card, and actually sent to the runtime: the Rust `prompt` command now forwards `model`, `max_iterations` and `plan_first` instead of silently dropping them | `ui/src/settings.ts`, `ui/src/Settings.tsx`, `src-tauri/src/lib.rs`, `ui/src/App.tsx` |
| Approvals, proven | inbox path verified in the browser preview via a mock-only `window.jebatPreview.approval()` seam (badge, item, `resolve_approval`, "always" auto-approve). Runtime side proved for real: a staged `terminal` call raised `approval_request` on the wire, the verdict released it, and the command ran | `ui/src/bridge.ts`, `jebatcore/jebat_cli_new/rpc.py` |
| Memory edit + decay | memories can be edited inline (`✎`, Enter/blur) or forgotten (`✕`); recall strength halves every ~45 days and drives ordering and the shown percentage, with the stored strength in the tooltip | `ui/src/App.tsx` |
| History dates | older chats show `Nov 30` instead of a meaningless clock time; the tooltip says the current chat is kept when one is opened | `ui/src/App.tsx` |
| Honest header | removed the invented `mission #1043` / `$0.38 / $1.00`; the meter is now real context pressure (`ctx 1.2K`, fill = tokens/200K, tooltip with exact count and calls) and the subtitle shows the live provider/model | `ui/src/App.tsx` |
| History search | filter over chat titles and message bodies, hit snippet in mono under the row, `n/total` count, `clear all`; unmatched queries say so | `ui/src/App.tsx` |
| Sent history | `↑` walks back through what you sent (last 50, de-duped, persisted in localStorage), `↓` returns to the live draft; typed text is never clobbered and the `/`/@ menus keep their arrows while open | `ui/src/App.tsx` |
| Durable ledger + inbox | ledger events and inbox outcomes are written to localStorage and reload with the app, so a finished handoff or failure survives a restart | `ui/src/App.tsx` |
| Agent creation from chat | the orchestrator prompt carries a `create_agent` contract; a reply containing that JSON creates a real crew agent (id slug, name, role, description, autonomy, skills) instead of just talking about it | `ui/src/App.tsx` |
| Composer commands | `/` menu (17 commands, filter + arrows + Enter) wired to real app actions: /new|/clear archive, /model opens providers, /memory|/inbox|/routines|/ledger|/forge open panels, /tools + /skills read the runtime, /status, /version, /plan, /yolo, /export, /voice; unknown commands get an error instead of reaching the model | `ui/src/App.tsx` |
| @mentions | typing `@` lists the crew (built-ins, custom, hidden removed); picking fills `@id`; `@agent task` bypasses the orchestrator and starts that agent's handshake directly, with the transcript and memory in its prompt | `ui/src/App.tsx` |
| Tool calls in replies | runtime-reported tool names render as tool cards under the agent message (shared by chat, handoffs, routines) | `ui/src/App.tsx` |
| Conversation continuity | every prompt carries the last 12 turns (1.2k chars each) as `[conversation so far]`, because the runtime's `prompt` is stateless - follow-ups no longer ask "what product?" about the page just built | `ui/src/App.tsx` |
| MCP version chip | the status bar's right edge shows `mcp · <server> v<version>` from the pairing file, tooltip carries endpoint/protocol/tool count, `mcp · not paired` otherwise | `ui/src/App.tsx`, `ui/src/version.ts`, `ui/src/bridge.ts` |
| End-to-end | Tauri window renders the Balai UI with live provider data from the runtime | verified under Xvfb, see below |
| Inference default + fallback | Settings → App has `default model` (what every agent without its own model uses) and `fallback model` (tried once when the primary inference call fails); both pick from the runtime's live provider catalog and a saved pick the runtime no longer lists stays visible. The runtime forwards `fallback` through both agent paths and the reply reports the model that actually answered. Default is `nvidia · nvidia/nemotron-3-ultra-550b-a55b` | `ui/src/{settings,Settings,App,bridge}.ts/.tsx`, `src-tauri/src/lib.rs`, `jebatcore/jebat_cli_new/{rpc,agent,jebat}.py` |
| Streaming replies | `prompt` accepts `stream: true` + `client_id`; text arrives as `prompt/delta` notifications (no id, no reply) while the prompt runs, and the final result stays authoritative. The shell forwards them as `prompt-delta` Tauri events, the UI grows a draft bubble batched per animation frame, routes deltas by client id (two prompts can stream at once), and never persists a half-written draft. `initialize` now advertises `streaming: true` | `jebatcore/jebat_cli_new/{rpc,agent,jebat}.py`, `src-tauri/src/{rpc,sidecar,lib}.rs`, `ui/src/{bridge,App,mock}.ts/.tsx`, `ui/src/styles.css` |

## Verified

- `jebat --mode rpc` protocol round-trips (2026-12-06):

```
$ jebat --mode rpc --quiet
> {"id":1,"method":"initialize"}
< {"result":{"protocolVersion":"2024-11-05","serverInfo":{"name":"jebat-rpc","version":"8.5.2"}}}
> {"id":2,"method":"models"}
< {"result":{"active":"nvidia","providers":[...28 providers...]}}
> {"id":2,"method":"prompt","params":{"prompt":"Reply with exactly: JEBAT-RPC-OK"}}
< {"result":{"text":"JEBAT-RPC-OK","model":"poolside/laguna-xs-2.1","tokens":60,"latency_ms":1368}}
> {"id":2,"method":"tool","params":{"name":"sandbox_run","args":{"code":"print(6*7)","timeout":120}}}
< {"result":{"result":"SandboxResult(stdout='42\\n', exit_code=0, duration_ms=17940)"}}
```

- Runtime bug fixed while wiring the Forge: `jebat/tools/__init__.py` did
  `await tool.handler(...)` for every tool, but many handlers are sync
  (`check_docker_available`, `sandbox_exec_python`), so `sandbox_check` and
  `sandbox_run` failed over RPC with "object bool can't be used in 'await'
  expression". Now awaits only when the result is awaitable.

- Approvals, end-to-end in the app (2026-12-06): a `write_file` over an
  existing file asked `approval_request`; the inbox showed the card
  (badge 1), Approve delivered the verdict, and the runtime wrote the file and
  finished the prompt. Also fixed on the way:
  - `RpcClient.call` held the runtime mutex for the whole call, so
    `resolve_approval` could never deliver the verdict while a prompt was in
    flight (deadlock). The client is now `Arc<RpcClient>` with short locks.
  - the approval hook defers pipelined requests instead of dropping them.
  - `AgentMessage` objects crashed `_estimate_context_tokens` (`.get` on a
    dataclass) - now handles both dicts and objects.
  - the agent's `write_file` diff preview used raw `input()`; it now goes
    through `confirm_action` so RPC/desktop transports never read the
    protocol stream as an answer.

- Inbox (2026-12-06), verified in the browser build with Playwright against
  `vite preview`: a Lekir handshake at L1 landed as an ask (rail badge 1), the
  ask accepted from the inbox started the run (rail activity dot), completion
  arrived as a "finished" item, and dismiss returned the panel to its empty
  state. Approvals cannot be raised by the browser mock - that path still needs
  the Tauri shell, where the approve/deny/always buttons call the same
  `settleApproval` / `resolve_approval` the old panel used.
- Second cause, found on the live model (2026-12-06): with the delivery rules the model did deliver, but the runtime's 4096-token output limit cut the page mid-file, so the closing fence never arrived and the canvas regex matched nothing. Not reproducible with a mock reply. Needs a shell restart to take effect in the running app: `scripts/dev.sh` runs `cargo run` once and does not rebuild on Rust changes.
- Root cause of "where is the page?" (2026-12-06): the canvas only receives fenced code blocks from a reply, and the specialist replied with "Would you like me to format this into actual HTML?" twice instead of the file. Nothing was broken in rendering; the agent was never told to deliver. Fixed on both sides above and re-run with a scripted specialist.
- Four more (2026-12-06), verified with Playwright: stopping the gateway in Settings changed the rail from `@jebat_bot` to `gateway off` without waiting for the 15s poll; `/model deepseek-v4-flash` replied `jebat model → deepseek-v4-flash` and the following prompt carried `model: "deepseek-v4-flash"`; while a handoff to `lekir` was in flight its Settings card showed the working dot and `nadim`'s did not, and the dot cleared when the run finished; the Ledger's `handshake` filter showed one row all of kind `handshake`, and `all` showed handshake + prompt. Screenshot checked: chips in one row, no clipping.
- Keyboard + settings polish (2026-12-06), verified with Playwright: Esc closed an open Memory panel and the Settings modal, but left Settings open while focus was in a field; the model datalist listed all three configured models; the Telegram card showed `telegram gateway @jebat_bot` with stop enabled (from `telegram_status`, not session state) and `stopped` after stopping it.
- Runtime sync (2026-12-06): the desktop launches the installed runtime at `~/.local/jebat`, which was a stale copy with no `CONFIRM_HOOK`. A gated tool call therefore printed `JEBAT: [staged:write] ... Proceed? [y/N]:` straight onto the JSON-RPC stream and blocked until timeout - the approval could never reach the inbox. Synced `jebat.py`, `rpc.py`, `safety.py`, `tools.py` from the source repo (backups in `~/.local/jebat/backup-<date>`); afterwards the same call produced a proper `approval_request`, and `mcp`/`tools` RPC methods answer too (they were missing before).
- Approvals (2026-12-06), verified twice: UI - preview seam raised a gated action, Inbox badge showed `1`, the item rendered action/details, `always` invoked `resolve_approval {id, approved: true}` and a second identical action auto-approved without asking. Runtime - `approval-tool.py` against the live server: `[staged:write] first write command this session` arrived as `approval_request`, approving it returned `{"result": "made\n\n[exit 0]"}` and created the probe file.
- Per-agent model (2026-12-06), verified with Playwright: setting JEBAT's model to `poolside/test-model` made the next prompt carry `model: "poolside/test-model"` (plus `max_iterations: 8`, `plan_first: false`); a handoff to an agent with no model sent none, so it falls back to the active provider.
- Channels (2026-12-06), verified with Playwright: with `telegram_status` reporting `{running: true, who: "@jebat_bot"}` the rail showed `Telegram @jebat_bot` with a live dot and the "whatsapp · discord · email not wired" note; no `Discord` row exists any more.
- Memory edit + decay, history dates (2026-12-06), verified with Playwright: added `ship on fridays is banned #ops`, edited it to add `#rules`, then forgot it (row gone); an archived chat dated six days ago rendered `Nov 30 · 1 msg`.
- Honest header (2026-12-06), verified with Playwright: subtitle renders `Panglima · nvidia · poolside/laguna-xs-2.1` (no `#1043`), the meter read `ctx 1.2K` after a reply reporting 1234 tokens, and its title gave the exact `context 1234 of 200000 tokens · 1 call`.
- History search (2026-12-06), verified with Playwright: two archived chats gave `2/2`; `kittens` matched a chat whose *body* held the word (snippet `plan the kitten adoption page launch`), `invoices` matched by title, `zzz` produced `nothing matches “zzz”`, and `clear all` emptied the list back to the empty state.
- Sent history (2026-12-06), verified with Playwright: after "first/second message", `↑` recalled second → first → clamped, `↓` walked back to the empty draft; typed text stayed untouched on `↑`; the slash menu still owned the arrows; `/status` was recallable; the list survived a reload.
- Durable ledger + inbox (2026-12-06), verified with Playwright: one prompt + one `@lekir` handoff stored 3 ledger events and 1 inbox outcome, and both rendered after a reload. The same run caught a real bug: directive parsing scanned any JSON in a reply, so a model that echoed the prompt's `create_agent` example "created" an agent named `<display name>`. Parsing now accepts only a reply that is the JSON itself (fences allowed) - verified that a plain prose reply creates nothing and the real create flow still works.
- Agent creation from chat (2026-12-06): "create a new agent ... nadim" now ends with an actual agent. Verified in the built UI with a fake invoke (crew gains `Nadim`, settings persist with skills + description, survives reload, confirmation text instead of raw JSON) and against the live runtime: the exact composed prompt (`/tmp/orchestrator-prompt.txt`) returned a valid `{"create_agent": {...}}` payload from nvidia on the first turn - no "I'll create..." promise without a follow-through.
- Composer commands + mentions (2026-12-06), verified with Playwright against the built UI (fake Tauri invoke): `/` listed 17 commands, `/ro` filtered to `/routines` and Enter opened that panel; `/help`, `/tools` (4 tools), `/skills` (2), `/nope` (error) all answered in-thread; `/new` emptied the thread and archived it to History. `@` listed the four agents with unique ids, ArrowDown+Enter produced `@lekir `, and `@lekir audit the deploy logs` ran the handshake to `done` with the transcript in the handoff prompt (asserted `[conversation so far]` and the earlier turn). Tool cards rendered from `prompt` replies (`tools: [...]`).
- Conversation continuity (2026-12-06): the composer sends the transcript with each prompt. Verified twice - the built UI (fake Tauri invoke capturing `prompt` args) shows prompt 2 containing `[conversation so far]`, the earlier "create a kitten adoption page" turn, and the new ask exactly once; the live runtime (`jebat --mode rpc`, nvidia) answered "create a video to promote that" with a kitten-specific 60s video script instead of asking what the product was.
- MCP version chip (2026-12-06), verified with Playwright: the status bar ends with `mcp · jebat-mcp v8.5.2`, the tooltip reads `paired https://jebat.online/mcp · protocol 2025-06-18 · 134 tools`, and its right edge lands exactly on the row's right edge on the same baseline as the cost/percentage cluster. The browser mock now answers `app_version` and `mcp_pairing` so previews match the shell.
- Voice input (2026-12-06), verified with Playwright and an injected fake recognizer: dictation appended "the logs" to an existing draft ("say hi check the logs"), the button carried `is-live` while listening and cleared on end, and removing `SpeechRecognition`/`webkitSpeechRecognition` made the control disappear. The real API needs network speech on Chromium/WebView2; WebKitGTK (the Linux Tauri webview) does not implement it, so on Linux the button is simply absent - no fake fallback.
- Routines (2026-12-06), verified with Playwright: set Hang Lekir's prompt + 15m interval, toggled on (green card), `run now` produced a Hang Lekir message in the thread and a "finished" item in the inbox, and the schedule (enabled/every/prompt/lastRun) survived a reload. The automatic 30s tick is gated on the runtime being up, so the browser mock never fires it - that path still needs the Tauri shell.
- Crew management (2026-12-06), verified with Playwright: add "Tuah" -> row appears, survives reload; remove -> gone; remove built-in Lekiu -> hidden and persists; re-add "Hang Lekiu" restores the built-in id with its own autonomy (L1) and clears the hidden flag. Fixed on the way: `loadSettings` only merged default agent ids, so any agent created in the app vanished on reload.
- Memory tags + search verified the same way: `#ui`/`#infra` hashtags split out of the text, tag chips filter, search matches text/tag/agent, empty result shows a message, tags survive reload.
- Layout hardening (2026-12-06): the composer stays pinned at the bottom at any
  window size. `.thread` now has `min-height: 0` (a flex child otherwise refuses
  to shrink below its content, pushing the composer off-screen), the composer is
  `flex-shrink: 0`, `.balai` uses `100dvh`, and the Tauri window clamps itself to
  the monitor at startup (min size 720x480) instead of always opening 1440x900.
  At 1024x600 the composer is fully visible and the thread scrolls.
- Chat ergonomics: the composer is focused on mount, after every send, and when
  clicking non-control areas; new messages auto-scroll the thread to the bottom.
- Streaming (2026-12-07), verified live: `jebat --mode rpc` with `stream: true`
  emitted `prompt/delta` notifications ("1\n2\n", then "3\n4\n5") before the
  id:2 result carrying the full text `1\n2\n3\n4\n5`; the installed runtime at
  `~/.local/jebat` streamed `"streamed"` the same way. UI compiles
  (`tsc --noEmit`, `vite build`) and `cargo build`/`cargo test` pass. Not looked
  at: the streaming bubble in a screenshot - the browser tool refuses
  localhost and this repo has no UI test runner.
- Inference fallback (2026-12-07), verified live over JSON-RPC:
  `model: "definitely-not-a-model"` alone -> `ProviderError: HTTPError 404`;
  the same prompt with `fallback: {provider: "nvidia", model:
  "nvidia/nemotron-3.5-super-vl-120b-a12b"}` -> `{"text":"OK","model":
  "private/nvidia/nemotron-3.5-super-120b-a12b"}`. Unit checks on the agent
  loop: cross-provider fallback answers, same-provider fallback answers, no
  fallback keeps the plain error, fallback == primary is not retried. The
  installed runtime was synced (backup `~/.local/jebat/backup-fallback-*`).

- `ui`: `vite build` + `tsc --noEmit` pass (23.5 kB JS, 11.2 kB CSS, gzip ~9.5 / 2.9).
- `src-tauri`: `cargo check` and `cargo build` pass; the app window renders the UI
  with "runtime connected · nvidia · poolside/laguna-xs-2.1" from live RPC data.

## Run

```
scripts/dev.sh                      # vite + the Tauri shell, one command
```

Or manually:

```
cd ui && npm install && npm run dev  # terminal 1
cd src-tauri && cargo run           # terminal 2
```

A raw `cargo build` binary is a dev build and loads `http://localhost:5173`,
so the vite dev server must be running first, otherwise the window shows
"Could not connect to localhost: Connection refused". `scripts/dev.sh` starts
vite, waits for it, runs the shell, and kills vite on exit (verified under
Xvfb: window renders with "runtime connected · nvidia · poolside/laguna-xs-2.1").

## Next

1. Prompt round-trip through the app UI (protocol proven from the CLI; the UI
   composer calls the same `prompt` command).
2. Streaming phase 2: per-segment deltas (answer / tool / handoff), a
   cancel/stop button, and canvas preview mid-stream.
3. Forge panel against a real sandbox lease.
4. Packaging: PyInstaller sidecar + tauri bundle per OS.
