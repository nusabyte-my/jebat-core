# JEBAT Desktop - Sandbox Design (TukangBesi)

Research date: 2026-12. Sources: gVisor docs, Firecracker specs, Sandlock
(arXiv 2605.26298), Northflank / Cosmonic / Spheron 2026 sandbox guides.

## Threat model

An agent's tool calls may be wrong or adversarial. Sources of badness:

1. Prompt injection from web content, files, email, channel messages.
2. Malicious or buggy generated code.
3. Supply-chain dependencies pulled during a build.
4. Data exfiltration via network or channel tools.
5. Sandbox escape to the host.

The desktop app runs on the user's real machine with real credentials.
The sandbox must assume the agent can be fully hijacked.

## Isolation ladder (weakest to strongest)

| Boundary | Examples | Startup | Host kernel exposure |
|---|---|---|---|
| Process jail | bubblewrap + seccomp + Landlock | ~30ms (bwrap), ~6ms (Landlock-only) | shared kernel |
| Container | Docker / runc | ~300ms | shared kernel |
| User-space kernel | gVisor (Sentry) | ~200ms | ~60-70 allowlisted syscalls |
| microVM | Firecracker, Kata, microsandbox | ~100-185ms | hardware boundary, own kernel |

## What JEBAT already has

Real code in `jebatcore`:

- `jebat/features/sandbox/sandbox.py` - Docker isolation for `code_exec`
  (network off by default, memory/CPU limits, timeout, auto-destroy).
- `jebat/harness/bot_box.py` - bubblewrap: own PID + net namespace
  (loopback only), private HOME, env allowlist, host sign-in masking.
- `jebat/harness/compute.py` - ComputePlane with `sandbox_create`,
  `command_run`, `file_edit`, `preview_create`; backends `local` (bwrap) and
  `ssh` (BYO VPS); E2B/Datona adapters planned.

That covers roughly 60% of the desktop sandbox matrix.

## Desktop matrix

| Platform | Default jail | Upgrade path |
|---|---|---|
| Linux | bwrap + seccomp + Landlock | Docker if present -> microVM adapter |
| macOS | Seatbelt (`sandbox-exec`) | Virtualization.framework VM |
| Windows | AppContainer + Job Objects + restricted token | WSL2 -> microVM adapter |

## Rules (non-negotiable)

- One box per mission, destroyed after. No shared long-lived boxes.
- Workspace is copy-on-write; host filesystem read-only inside.
- Private /tmp, private HOME.
- Deny-by-default egress; per-mission allowlist (hosts, ports, methods).
- No long-lived secrets inside. Short-lived, scoped tokens only.
- Resource caps: CPU, memory, PIDs, wall clock.
- Every command recorded into the hash-chained ledger.
- Preview servers forwarded to the embedded browser, not exposed.

## UI - the Forge panel

- Active boxes with mission id, lease, age, resource use.
- Egress log (allowed / blocked).
- File diff of the workspace.
- Kill switch per box and global.
- Every tool card in chat carries a sandbox badge (jail type).

## API sketch

```python
box = Forge.create(mission_id, cpus=2, memory_mb=1024, egress=["pypi.org:443"])
box.run("npm test")
box.edit("src/app.ts", patch)
url = box.preview(3000)
box.kill()
```

Backends implement the same four methods:
`create / run / edit / preview`, plus `kill`.
