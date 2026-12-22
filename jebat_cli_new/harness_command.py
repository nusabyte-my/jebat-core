"""`jebat harness` subcommand — the ultra-harness (Pencak) from the CLI.

Thin pass-through to jebat.harness.__main__: same verbs (init/run/status/
verify/trace/stream/mcp/serve), same flags. Kept separate from the shared
registry tools so long-running missions never block tool dispatch paths.
"""
from __future__ import annotations

import sys


USAGE = """usage: jebat harness [command] [flags]

commands:
  init      create the workspace (state/, memory/, reports/, doctrines/)
  run       execute the mission loop (plan -> dispatch -> gates -> ledger)
  status    workspace, mission, gates, ledger chain, memory
  verify    walk the evidence ledger hash chain
  trace     evidence lineage for one id (--id required)
  runs      list every run in the ledger with its verdict
  export    markdown transcript for one run (--id required)
  fork      copy a run's prefix into a new workspace (--id, --dest)
  stream    run a mission with the live event stream on stdout
  mcp       probe the jebat.online MCP tool plane (tools + safety tiers)
  serve     local HTTP control surface + SSE (127.0.0.1 by default)

flags:
  --task TEXT        mission for run/stream
  --root PATH        workspace root (default ~.nusabyte/pencak-workspace)
  --iterations N     max execute->gate cycles (default 3)
  --confirmed        auto-confirm CONFIRM/DANGEROUS MCP tools
  --id ID            evidence id for trace, run id for export/fork
  --dest PATH        destination workspace for fork
  --host/--port      serve bind address (default 127.0.0.1:8765)
  --token TOKEN      bearer token for the HTTP surface

env: JEBAT_HARNESS_WORKSPACE, JEBAT_HARNESS_MODEL, JEBAT_HARNESS_LLM_BASE,
     JEBAT_MCP_URL, JEBAT_API_KEY (legacy PENCAK_* names still honored)
"""


def run_harness_command(args: list[str]) -> int:
    if args and args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    # `jebat harness` with no verb prints status; same default as the module.
    sys.argv = ["jebat.harness"] + list(args)
    from jebat.harness.__main__ import main as harness_main

    try:
        harness_main()
    except SystemExit as exc:  # argparse and `verify` exit codes pass through
        code = exc.code
        return 0 if code in (None, True) else int(code or 0)
    return 0
