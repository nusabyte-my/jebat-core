# Harness (autonomous-ai/openharness) — research notes

Source: https://github.com/autonomous-ai/openharness.git, HEAD `d727978` (2026-12-05, "dial eval: holdout5…").
MIT License, Copyright (c) 2026 Autonomous, Inc. Cloned at `/tmp/openharness` (blob-filtered; the
full pack transfer kept dying on flaky connectivity, so files were read from the remote on demand).

## What it is

"Harness like a boss." A multi-agent command center that runs the labs' real coding agent CLIs
(Claude Code, Codex, Cursor, OpenCode, Devin, Amp, Copilot, Hermes, …) side by side in tmux
panes, across every linked machine, under each person's own login. It is not its own agent or
model. Native desktop app (Flutter, also a web build), mobile app, CLI/TUI, and a USB "device"
dial for glancing at progress, answering questions and speaking instructions.

## Repository shape

Monorepo, ~20k+ files (non-blob-filtered would be larger):

| component | files | stack |
|---|---|---|
| desktop | 8,475 | Flutter/Dart (also web target) |
| cli (daemon + CLI) | 6,305 | TypeScript (Node) |
| store | 2,634 | harness packages/tools |
| mobile | 994 | Flutter/Dart |
| devices | 833 | TypeScript |
| backend (relay) | 448 | TypeScript + Prisma |
| os | 372 | Harness OS tooling (Python/bash) |
| companions | 245 | |
| daemons | 113 | |
| device-app | 111 | Rust + Tauri |
| term | 7 | Rust (terminal hot path) |

Languages: TypeScript (cli, backend), Dart (desktop, mobile), Rust (term, device-app),
Python (os tooling), plus store packages.

## The architecture in one paragraph

One execution system, several interfaces. Work belongs to the machine running it; opening or
closing a view does not decide whether work runs. Each machine runs one daemon (`harnessd`) in
three layers: a **master** that only supervises, a **core** that owns sessions, and **services**
for everything else, each in its own process. The desktop/CLI/TUI reach the local daemon; the
phone, web and other machines come in through a relay terminated in the gateway service. Agents
live in tmux, outside the daemon's process group, so they keep running through every daemon
restart.

```
desktop · CLI · hooks ── unix socket + 127.0.0.1:18473 ──┐
phone · web · other machines ── relay (E2EE) ───────────┤
                                                       v
                                    harnessd (supervised by launchd/systemd, opt-in)
                                    ├── MASTER   supervise only: start/watch/restart, budgets,
                                    │            backoff, safe mode, updates, status file, logs
                                    ├── CORE     sessions only: agents, terminals, transcripts,
                                    │            turns, input, questions + the local API door
                                    └── SERVICES own processes: gateway/relay, devices, models,
                                                 search, viewers, edge host, orchestrator, …
                                                (agents run in tmux, outside all of it)
```

## The design doctrine

The rule everything follows: **"the process that keeps your agents reachable never fails
because of a feature."** Origin incident (2026-10-03): opening a pane read an 803 MB Codex
rollout whole into memory → 1.9 GB heap → daemon died at its 4 GB cap every ten seconds → every
pane on the machine dropped. That crash shaped the whole rebuild.

Protect the core (cli/AGENTS.md, docs/design/2026-11-12-core-audit.md):

1. **The core is a process, not a folder.** `architecture.spec.ts` walks everything
   `core/main.ts` imports; `architecture.coreFiles.txt` lists every file and the test fails on
   one more.
2. **Nothing in core depends on a service.** Every port call has a fallback; the core starts,
   serves and stops with zero services.
3. **Services never touch tmux, the registry, or a credential the core could hold.**
4. **An experiment never touches core.** "experimental feature should never touch core. it
   should be in its own sub component and process when we turn on" (anh Dee, 2026-11-13).
5. **Bounded work on hot paths**: attach streams from the end, history pages capped (~32 MiB),
   live tail chunked; a test fails the build on a whole-file transcript read.

Measured (audit, 2026-11-12): core process 556 files / 98,437 lines, up 38% in five weeks from
332 / 71,244; 694 files with an experimental feature loaded; ~23% judged removable. After
deletions: 541 files / 92,057 lines. Runtime on a Mac: 14 processes, ~412 MiB core, only the
gateway holding an outside connection.

## The three layers

### Master (`cli/src/harnessd/`)

Pure supervisor: spawns and watches the core and services, memory budgets, restarts with
backoff, safe mode, update judgement and rollback, status file, log caps. Zero feature code,
opens no network connection, holds no sockets.

Supervisor constants (`supervisor.ts`): bind timeout 60 s, ready timeout 120 s, heartbeat 30 s,
stop grace 2.5 s, backoff 0.5 s→30 s resetting after 60 s up, heap limit 4 GiB with a clean
restart at 75%, RSS ceiling 6 GiB, update probation 30 s, 3 crashes in 5 min → safe mode,
hand-over grace 45 s.

`SupervisorStatus` (written atomically to the status file on every change, so `harness status`
works while the core crash-loops):

```ts
export type SupervisorState = 'idle' | 'starting' | 'listening' | 'running' | 'restarting' | 'stopping' | 'stopped'
export type ExitReason = 'crashed' | 'hung' | 'did-not-bind' | 'not-ready' | 'memory' | 'update' | 'stopped'

export interface SupervisorStatus {
  state: SupervisorState       // 'listening' = bound, still starting; 'running' = ready
  corePid: number | null
  restarts: number
  lastExit: string | null      // `signal SIGKILL` / `code 1`
  lastExitReason: ExitReason | null
  safeMode: string | null
  protocol: number             // HARNESSD_PROTOCOL = 7
  since: number                // wall clock ms
  masterVersion: string | null
  reexecs: number              // times the master replaced itself with a newer bundle
}
```

### Core (`cli/src/core/`)

Owns everything a session needs and nothing else: agents (registry, create/fork/restart/resume/
stop/close), terminals (tmux backend, discovery, streams, reboot restore), engines (hooks,
launch), transcripts (bounded attach/tail/pages), turns (working/idle, recaps), input (delivery
with confirmation), questions (waiting agent ↔ answer), and the local API. It binds its own
sockets on `127.0.0.1:18473` plus a unix socket, and it meets the outside least: it listens only
on this computer, and parses nothing someone other than the machine's owner can shape.

### Services (`cli/src/services/`)

One process per risk, not per feature. The declarative table (`harnessd/services.ts`) both
master and core read:

```ts
export interface ServiceSpec {
  name: string                    // process name: harnessd-<name>
  services: readonly string[]     // `harness __service <a>,<b>` names it runs
  heapLimitMiB: number
  rssLimitMiB: number
  onDemand?: boolean              // started only when the core asks (`harnessd:want`)
  askedSince?: number             // core protocol from which it may be asked
  hears?: Record<string, readonly HeldAgentLife[]>   // agent-life events held while down
  frameParts?: Record<string, { fields: readonly string[]; having?: readonly string[] }>
}
```

| process | services | heap/RSS MiB | notes |
|---|---|---|---|
| engine-claude / engine-codex / engine-others | each engine worker | 512/1024 | on demand |
| search | search | 1024/2048 | holds purges while down |
| viewers | viewers, store | 512/1024 | on demand since protocol 5 |
| edge | workspaces, usage, monitor, projects, handoff, recaps, windowNames, shell, connectors, sharedMachines, agentCleanup, messages, osDevice, goals, hachi, engineProbe, homeBridge | 384/768 | the light JS services share one host |
| gateway | gateway | 512/1024 | on demand since 4 |
| models | models | 512/1024 | on demand since 4 |
| devices | devices, wifi, machineAddons | 256/512 | on demand since 4 |
| agentBrowser | agentBrowser | 256/512 | on demand since 7 |
| orchestrator / memory / router / cloud / sharing | experiments | 128–256 | all on demand |

`HARNESSD_SERVICES` selects a subset (by service or by process) or `none` (everything inline,
debugging only). The updater runs outside the table: the master runs it, and the env var cannot
turn it off.

### ServiceSupervisor (`harnessd/serviceSupervisor.ts`)

`ServiceState`: `off | starting | running | restarting | parked | stopping | stopped`;
`ServiceExitReason`: `crashed | hung | memory | stopped | restart`. Defaults: heartbeat 30 s,
stop grace 1.5 s, backoff 1 s→60 s, heap restart at 75%, 5 crashes in 10 min → parked, retried
after 30 min. Hung children are SIGKILLed after a grace (`ceil(timeout/3)`), memory restarts are
clean SIGTERMs and count like crashes so an over-budget service cannot spin, and only the
updater may report a staged update (its exit 75 means "restart now on the new build").

## The master ↔ core spawn protocol (`harnessd/protocol.ts`, `HARNESSD_PROTOCOL = 7`)

Node IPC, deliberately tiny. Messages are only ever added; unknown ones are ignored; each side
states its protocol so an old master can supervise a new core and vice versa.

core → master: `harnessd:bound {protocol, port}` (listening, start-up not done) ·
`harnessd:ready {safeMode?}` (serving; protocol 2) · `harnessd:heartbeat {rssBytes,
heapUsedBytes}` (proves the event loop turns) · `harnessd:want {service}` (start that process;
protocol 3+, devices/models/gateway before `bound` since 4, viewers 5, agent browser 7) ·
`harnessd:stop` (stop everything and stay stopped, protocol 6, Windows).

master → core: `harnessd:status {status}` · `harnessd:update {version}` (updater staged a
build: hand over) · `harnessd:shutdown` (leave, where no signal exists).

updater → master: `harnessd:staged {version?, ptyVersion?}`.

Contract constants: `CORE_EXIT_UPDATE = 75` (restart at once on the new bundle),
`CORE_EXIT_STOP = 78` (stop forever: machine removed), everything else including 0 = crash →
restart. Probe: `__harnessd-probe` must answer `harnessd-probe ok` within 15 s. Only lifecycle
crosses this pipe; every feature request goes through the local API.

## The re-exec machinery (`harnessd/reexec.ts`)

An update used to replace the core but not the master. Now, **in the gap before a core starts**
(no core, services stopped and reaped), a master whose code is not the bundle on disk replaces
itself with `process.execve` **in place, keeping its pid** (launchd/systemd, the pid file,
`harness stop` and the desktop app's owner check all follow the pid).

Because exec gives up the old master as a fallback, two things stand in for it:

- **Probe first**: the bundle's own master must load and build itself from the would-be-resumed
  state (`__harnessd-probe`). A bundle too old answers "Unknown command" and is never started as
  a probe (which could have started a second daemon). A failed probe fails the update → rollback.
- **Marker** (`harnessd-reexec.json`, `{pid, from, to, at, handover?}`): written before the exec,
  removed once the new master's first core is up. A master that finds a marker left by a dead
  process knows the exec never came up and restores the previous bundle (`recoverFailedReexec`;
  the version is remembered so the updater does not stage it again).

`REEXEC_LIMIT = 3` consecutive re-executions without a core coming up and the master keeps its
code. `HARNESSD_RESUME` carries the `ResumeState` across as JSON, every field validated on
decode. `sha256File` hashes through one shared 64 KiB buffer, measured at 75.3 MiB (Linux) /
76.6 MiB (macOS) resident versus 88–111 MiB with per-call buffers.

Windows has no exec: a **handover** between two real processes instead. A hard link from a
process-own temp file decides who becomes master (a rename races: 931 of 2000 on Windows 11;
never with a hard link). The replacement claims the pid file only after taking the handover; the
outgoing master leaves only on a proven successor and stays unless the handover is proven taken
back or impossible. Invariant: **never two masters**; a machine with no master is restarted by
`harness start --if-down`. Cutoff 60 s + 20 s margin, stop budget 2 s, poll 250 ms.

## The boundary contract (`core/api.ts`, 2,366 lines)

Two halves: **`CoreApi`** (what a service may ask of the core) and **`CorePorts`** (what the core
asks of services). Members are added per real call, never a generic `call(name, args)`.

`CoreApi` groups: `terminals` (literal-argv open, describe, visitStatus, read-only watch) ·
`agents` (all/live/byAgent/resolve/advertised/cloud, sync, runtimeModels, runtimeProfile,
setRuntime, fork, create, dsh, activityText, activity, summaries, closeStarted, lastActivity,
follow, ofPane) · `turns` (send, stop, recent, asks, deliver with a delivery id, cancelDelivery) ·
`questions` · `transcripts` (databaseHistory, lastTurn) · `conversations` (handoff reads) ·
`account` · `clients` (frame senders) · `wifi` · `cloud` · `machine` · `usage` · `count`.

Authority is enforced inside `createCoreApi`, not in the services: a service may only send frame
types from fixed allowlists (`DEVICE_WINDOW_FRAMES`, `VIEWER_UP_TYPES`, `TURN_CARD_TYPES`, …) and
anything else is refused and logged.

`CorePorts` is 18 optional ports (`usage, store, search, viewers, models, workspaces, messages,
devices, wifi, monitor, connectors, orchestrator, sharing, recaps, agentCleanup, cloud,
sharedMachines, agentBrowser`), each `| null`, each call with a fallback (`FAIL`, `later(FAIL)`,
or a `*_OFF` constant). `emptyPorts()` gives all null.

## The gateway / E2EE (`cli/src/gateway/`)

Everything between this machine and a remote client: the backend link, the E2EE sessions and
keys, the terminals' P2P channels, the Wi-Fi device's direct links. **The core never sees a key**:
remote frames reach it already opened with the role their session proved; core's frames leave
sealed. Rules enforced (default-deny): which frames only the backend may send, a client frame
acted on only if it opens under that connection's session, replies to the requester alone and
sealed, and a content-bearing reply that cannot be sealed is a bare `E2EE_REQUIRED`.

- `upstream.ts` — the dial-out socket to the backend `/api/adapter-ws`, and nothing else:
  idempotent connect, jittered backoff 1 s→30 s, ws ping 20 s / 60 s deadline, 15 s app ping,
  bounded queue (2,000), SSO token as the first WS subprotocol, `up`/`down` envelopes.
- `gatewayProcess.ts` — runs the gateway in its own process (`harness __service gateway`);
  does nothing until a core takes its link and says `start`; core going away stops it.
- `lane.ts` — sessions for the fleet lane to the owner's other machines. It keeps every group
  epoch a session ever held: an unknown epoch means the far process restarted (a replay under a
  new key), while a known one is a late frame from an old process and must not discard the new
  session. Per-machine group counters are shared across sessions so a relay cannot force a
  renewal and replay old cards.
- `sharedTrust.ts` — cross-account machine sharing: pins (machines shared *with* this account)
  and keys (machines shared *with*, trusted as guest). Marked `shared`, kept out of the trust
  group, and only what sharing gave is taken back.

Crypto: X25519 sessions, Ed25519 pinned identities, ChaCha20-Poly1305, CPace pairing, a trust
group, implemented over `@noble/ciphers|curves|hashes`. The relay forwards ciphertext it cannot
read; the gateway holds every key. It is a separate process because network, crypto and pure-JS
WebRTC are the attack surface: a crash, hang, leak or hostile frame costs remote clients and
nothing else.

## The E2EE libraries (`cli/src/lib/e2ee/`)

26 files plus 17 spec files: `core.ts`, `passwordPake.ts`, `trustGroup.ts`, `manager.ts`,
`relayClient.ts`, `machinePeers.ts`, `store.ts`, `groupSyncer.ts`, `accountTrust.ts`,
`replayWindow.ts`, `terminalSeal.ts`, `tabSession.ts`, `applicationFrames.ts`,
`connectorVault.ts`, `deviceAck.ts`, `deviceDisplay.ts`, `deviceHistory.ts`, `deviceLog.ts`,
`deviceLogStore.ts`, `deviceLogSyncer.ts` (with committed vectors for the device files).

### `core.ts` — the byte-pinned crypto twin

"EVERY COPY OF THIS FILE MUST BE BYTE-IDENTICAL (CLI, browser client)", held by a drift-guard
test. The scheme:

- **identity**: Ed25519, signs ephemerals and the pairing proof-of-possession; pinned once.
- **pairing**: CPace-style PAKE over ristretto255, 6-char code, one online guess only, no offline
  attack. Not wire-compatible with the IETF CPace draft; interop is guaranteed by the identical
  twin plus committed self-vectors.
- **per connection**: X25519 ephemeral DH → HKDF → pairwise keys (c2s/s2c).
- **group key**: random 32 bytes per adapter process, with an epoch id, sealing 1→many events once.
- **AEAD**: ChaCha20-Poly1305, per-frame counter nonce, AAD binds frame type and session.
- `lvCat` length-prefixes every field of a signed transcript so boundaries cannot be moved;
  everything uses portable APIs (Buffer or atob/btoa, TextEncoder/Decoder).

### `passwordPake.ts` — the persistent remote password

A parallel PAKE for machine↔machine links with a distinct DSI (`e2e-cpace-ristretto255-pw-v1`)
and context from the live pairing flow, so a transcript of one can never be spliced into the
other and their lockout regimes never mix. The human password is scrypt-stretched (N=2^17, r=8,
p=1, ~0.5–1 s, ~128 MB), salted per machineId; the disposable 30-bit pairing code is not
stretched. The doc forbids lowering the cost for tests: the test timeout moves instead.

### `manager.ts` — the adapter side

Holds the always-on group key (`wrapUp`), the single-slot live pairing machine (`e2e_pair_intent`
→ `harness pair <code>` → CPace → pin; TTL 60 s, round 15 s, rate 3 per 5 min), the separate
multi-slot remote-password PAKE (max 2 in flight, round 30 s, no local arm step), and the session
table: a signed `e2e_hello` (X25519 ephemeral + Ed25519 signature over machineId) opens pairwise
keys, each direction with its own `ReplayWindow` and its own derived terminal keys. Caps: 64
sessions; a bounded "session gone" echo (1 s, 256 remembered) for made-up connections; an unknown
hello waits at most 4 s for the device key log to vouch for it. `SEALED_FOR_WEB` adds
`commander_question` and `hachi_goal_done` to the sealed set without touching the pinned file.

### `relayClient.ts` — the client role run by the daemon

When a local app talks to a linked remote machine, the daemon plays the client: hello/welcome
handshake, then seals and opens frames. `handleWelcome` verifies the adapter's signature
against the pinned peer key, derives session keys and opens the counter-0 welcome (AAD
`e2e-welcome`) carrying the group key, epoch and negotiated feature versions. Group broadcasts
are opened per epoch against a highest-counter map that persists across sessions
(`groupSeen`, 16 epochs kept): without it a restarted session replayed an old broadcast as news.
Anything unauthenticated or stale is dropped, never forwarded.

### `store.ts` and `machinePeers.ts` — the trust persistence

`store.ts` keeps three 0600 files under `e2e/`: `identity.json` (the root of trust; losing it
forces every browser to re-pair; minted exactly once even under a login/daemon race, never
replaced when unreadable, never minted by a read-only command), `paired.json` (pinned clients
with role, machineId, kind, shared/sharedWith) and `remotePassword.json` (the stretched verifier
plus its own lockout regime: 30-min window, 5 failures, exponential 5 min→24 h).

`machinePeers.ts` is the third trust relation, "this machine trusts machine X", pinned only over
the remote password, never the live code. Deliberately never cached: `harness link connect` is a
short-lived process, and the daemon must see a pin at once. `machinePeers-gone.json` (cap 256)
keeps backend-deleted machines from being pinned or dialed again; a mark that could not be
written holds in memory for the process. Every trust file is read fresh, written atomically and
whole, and fails closed: an unreadable file pins nobody, and a mutation never starts from one.

### `trustGroup.ts` and `groupSyncer.ts` — the account mesh

The trust group is every machine and viewer app of one account that linked directly or
transitively. Deliberately simple by product decision: two devices that share a session exchange
their whole roster and take what an authenticated peer sends as-is (no signed introductions,
no confirmation), so compromising any member lets it add keys the group trusts; the backend
still cannot, since rosters cross only sealed sessions. Removal is a tombstone beating any entry
it is not older than; relinking stamps a newer entry that beats the tombstone. Caps: 256 members
and tombstones, 24 h clock skew. A self-description is stamped `SELF_STAMP = 1` so a removed
device cannot sync its way back in.

`groupSyncer.ts` runs the exchange as one sealed `group_sync` RPC per member (20 s timeout,
10-min periodic round, retry 30 s → 60 s → 4 min, a generation counter so an account switch
never merges an old exchange) and projects the roster into the two gating stores
(`machinePeers.json` for dialing, `paired.json` for being dialed). Shared-account machines are
excluded entirely; a removed member's live sessions are dropped with its pin; removal is applied
locally even when the roster cannot be written.

### `deviceLog.ts` and friends — the hash-chained key log

The account's append-only list of the identity keys its devices hold, so signing in is enough for
an account's machines to reach each other. An `add` is signed by the key it adds, a `remove` by a
key active at that point; the backend stores and serves the log but cannot forge an entry. What
it could still do (add a device of its own) is made visible rather than prevented: every device
announces an untrusted key ("New device: X") and devices gossip the log head over their sealed
sessions. Pure, no I/O; signatures cover a length-prefixed binary encoding, never JSON (whose
canonical form drifts between TS and Dart); ported to Dart (desktop, mobile) and to the backend,
all held to committed vectors.

`deviceLogSyncer.ts` keeps this machine in step with the log and turns it into trust: `register`
(its own key joins once per sign-in), `refresh` (verify every new entry from the last verified head;
a backend that rewrote or rolled back the log FREEZES it until a rebaseline, while removals still
apply), gossip (the head rides every `group_sync`, so a behind device is handed what it is missing),
`announce` ("New device: X", `pending` until seen, decided from the log alone), and shared "It's
mine" acknowledgements so a device is confirmed once, on any device. A sign-in switch starts or
restores another account's log only when the sign-in epoch changed, the backend's account differs,
and it is that account or under 10 minutes old; otherwise it freezes. Local unpairs, pre-log
tombstones and post-fork suspensions each outrank the log, and the baseline list keeps
already-existing keys from ever reading as news.

`accountTrust.ts` keeps trust per account: on a switch, `group.json`, `group-blocked.json` and
`machinePeers.json` are renamed whole into `e2e/accounts/<acct>/` and `paired.json` is split, with
Wi-Fi device pairings staying live (the device belongs to the computer, not the account) and
`identity.json` never touched. Every step is a rename or a write-before-cut, so a crash leaves a
key in both places, never in neither; an unreadable `paired.json` throws and is never written
over. The documented limit: no journal, so a switch that dies mid-way and is re-run stashes what
was already restored under the account it leaves.

### `replayWindow.ts` and `terminalSeal.ts`

`ReplayWindow` is a bounded 4,096-entry anti-replay window shared by P2P terminal frames and
WebSocket frames (one key domain, two transports that interleave out of order, so "highest wins"
would drop authentic frames). A counter that jumps far ahead clears the set instead of looping
over a hostile numeric gap.

`terminalSeal.ts` seals binary terminal frames under an HKDF-derived key of their own
(`harness-terminal-binary-v3`) so binary nonces never collide with JSON control-frame nonces; the
header (magic, version, kind, flags, counter) is the AAD and the ciphertext length is checked
against the frame kind's maximum. It lives in `lib` so the core never loads a cipher.

30 days of client compatibility on both sides of every move (new core under an older master and
the reverse); versioned spawn protocol; additive frames only; migration + rollback stated for
data on disk. Every PR: red-then-green test at the layer where the behaviour lives, core
file/line counts before and after, numbers on hot paths, local checks receipt, independent
review. One task, one PR, with its evidence.

## What is worth borrowing for our own harness work

- The **core-as-process** measurement: a test that walks the import closure and fails when one
  more file enters the core's process. Filenames are not the boundary.
- **ready ≠ bound**: separate "listening" from "start-up done", with a start-up deadline.
- **Exit-code contract**: 75 update, 78 permanent stop, everything else (even 0) crash.
- **Agents live outside the daemon** (tmux), so the daemon can restart freely; the only stop
  is a fast one.
- **Every OS fact is injected** and a throw is "not known", never yes or no.
- **Probe → marker → exec → verify → rollback** for self-updates, with a loop limit.
- **One decision file** made with the primitive whose race behaviour was measured, not assumed.
- **Bounded reads everywhere** on hot paths, enforced by a test that fails the build.
- Services declare their capabilities; the boundary enforces authority, not the service.
- Experiments can be deleted without a change in the core ("build each as if it will be shut
  down").

## How to read the clone

The shallow clone is at `/tmp/openharness` (blob-filtered: `git cat-file -p HEAD:<path>` fetches
a file from the remote on demand, so reads need network; `git ls-tree` works offline). Key
entry points: `README.md`, `AGENTS.md`, `cli/AGENTS.md`, `cli/src/core/AGENTS.md`,
`docs/design/2026-10-03-harnessd.md`, `docs/design/2026-11-12-core-audit.md`,
`docs/design/2026-11-15-core-plan.md`, `cli/src/harnessd/` (master, protocol, services,
supervisors, reexec), `cli/src/core/api.ts`, `cli/src/gateway/`.

## The JEBAT rebuild this research fed (2026-12-06)

What was done in `jebatcore` after reading the above, and the shape it left:

### One REPL (merged)

`jebat/repl/` is now the only REPL: the merge of the old simple loop and the agentic
`jebat/features/repl` (deleted). It keeps the agent loop (AgentLoop tool-calling, safety modes,
presets) and the shell around it (slash commands, a pluggable handler, a session that survives
restarts).

- `repl_loop.py`: `ReplLoop` owns state and one loop (`run` / `run_async`); `dispatch` sends
  `/command` to the registry and anything else to the agent handler, then persists both sides.
- `ui.py`: one print path (Rich when installed, plain otherwise) and the `@command` registry.
- `commands.py`: 19 slash commands as small registered functions (quit, help, history, tool,
  tools, save, status, model, provider, preset, mode, safety, reset, context, sessions, resume,
  shell, ephemeral, sys) -- no if/elif chain.
- `repl_session.py` wraps the single `jebat.session.SessionManager` (the duplicate in
  `features/session` is no longer opened by the REPL), extended with `get_session`,
  `message_count`, `total_tokens`, `update_title`, `clear_history`.
- `jebat/cli/commands/repl_cmd.py` and the two call sites in `jebat_cli.py` now use it.

### One MCP package (merged)

`jebat/mcp/` is the only MCP package (`jebat/features/mcp` and `jebat/mcp_registry` deleted):
`server.py` (the canonical registry-backed server with the 8 dev tools folded in as `dev_*`),
`client.py`, `transport.py`, `prompts.py`, `resources.py`, `protocol.py`, `skill_registry.py`,
`skills_adapter.py`. Transport stayed our own (stdio + stateless Streamable HTTP `/mcp`). Every
importer, the `jebat-mcp` launcher and the tests were rewritten to `jebat.mcp.*`.

### Tests

`tests/repl/test_repl_merged.py` and `tests/mcp/test_unified_mcp.py` added. The full suite went
from 8 failures to **550 passed, 5 skipped**: numpy installed into the venv (declared but
missing), the agentix specialist catalog regenerated (a build artifact), the deploy script's
fake `ssh` made executable, a leaked global `httpx.AsyncClient` patch fixed with
`monkeypatch.setattr`, and a shared temp workspace made per-test in `test_penyerang`.
