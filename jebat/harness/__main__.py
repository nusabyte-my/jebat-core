"""CLI entrypoint: python -m jebat.harness <command>

The legacy `pencak` wrapper (`python -m pencak`) maps 1:1 to this module —
same commands, same flags, same workspace layout.
"""
import argparse
import json
import sys
from .engine import Engine
from .config import WORKSPACE


def main():
    p = argparse.ArgumentParser(prog="jebat.harness", description="JEBAT Pencak — the form behind every agent")
    p.add_argument("command", nargs="?", default="status", choices=["init", "run", "status", "verify", "trace", "stream", "mcp", "serve", "runs", "export", "fork"])
    p.add_argument("--task", help="mission for a run")
    p.add_argument("--root", default=str(WORKSPACE))
    p.add_argument("--iterations", type=int, default=3)
    p.add_argument("--confirmed", action="store_true", help="auto-confirm CONFIRM/DANGER MCP tools")
    p.add_argument("--id", help="evidence id (trace) or run id (export/fork)")
    p.add_argument("--dest", help="destination workspace for fork")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--host", default="127.0.0.1", help="serve bind host")
    p.add_argument("--port", type=int, default=8765, help="serve bind port")
    p.add_argument("--token", default=None, help="bearer token for HTTP API/SSE")
    a = p.parse_args()

    eng = Engine(root=a.root, auto_confirm=a.confirmed)

    if a.command == "init":
        print(f"workspace: {eng.root}")
        for d in ("state", "memory/L2", "reports", "doctrines"):
            print(f"  ok  {d}")
        print(f"mission: {eng.root / 'mission.md'}")
        print(f"criteria: {eng.root / 'eval_criteria.json'}")
    elif a.command == "run":
        out = eng.run(task=a.task, max_iterations=a.iterations)
        print(json.dumps(out, indent=2))
    elif a.command == "status":
        ok, idx = eng.ledger.verify()
        print(f"workspace : {eng.root}")
        print(f"mission   : {(eng.root / 'mission.md').read_text().splitlines()[0]}")
        print(f"gates     : {len(eng.criteria().get('gates', []))}")
        print(f"ledger    : {len(eng.ledger.tail(999))} entries, chain={'OK' if ok else 'BROKEN at ' + str(idx)}")
        from .usage import summarize
        u = summarize(eng.ledger.path)["totals"]
        unpriced = f", {u['unpriced_runs']} unpriced" if u["unpriced_runs"] else ""
        print(f"usage     : {u['runs']} runs, {u['tokens']} tokens, ${u['cost_usd']:.4f}{unpriced}")
        print(f"L1 memory : {len(eng.memory.read_l1())} bytes")
    elif a.command == "verify":
        ok, idx = eng.ledger.verify()
        print(f"chain {'OK' if ok else 'BROKEN at line ' + str(idx)}")
        sys.exit(0 if ok else 1)
    elif a.command == "trace":
        if not a.id:
            p.error("trace requires --id (use 'jebat harness status' then trace a run id)")
        rows = eng.ledger.trace(a.id)
        if not rows:
            print(f"no evidence found for id: {a.id}")
        print(json.dumps(rows, indent=2))
    elif a.command == "stream":
        q = eng.bus.subscribe()
        eng.bus.emit("stream.open", status="live")
        # Snapshot avoided: this drains live so a long run streams event by event.
        done = {}
        import threading
        def _run():
            done["result"] = eng.run(task=a.task, max_iterations=a.iterations)
        t = threading.Thread(target=_run, daemon=True)
        t.start()
        while t.is_alive() or not q.empty():
            try:
                e = q.get(timeout=0.2)
                print(json.dumps(e), flush=True)
                if e["type"] == "turn.finished":
                    break
            except Exception:
                continue
        t.join(timeout=1)
        eng.bus.unsubscribe(q)
    elif a.command == "mcp":
        tools = eng.mcp.tools()
        tiers = {}
        for t in tools:
            k = t.get("_meta", {}).get("jebat/safetyTier", "default")
            tiers[k] = tiers.get(k, 0) + 1
        print(f"jebat.online MCP: {len(tools)} tools, tiers={tiers}")
    elif a.command == "runs":
        from . import session_log
        runs = session_log.list_runs(eng.root)
        if not runs:
            print("no runs in the ledger yet")
        for r in runs:
            print(f"{r['run_id']}  {r['verdict'] or 'advisory':10s} {r['rows']:4d} rows  {r['domain']}")
    elif a.command == "export":
        from . import session_log
        if not a.id:
            p.error("export requires --id <run id> (see 'jebat harness runs')")
        print(session_log.export(eng.root, a.id))
    elif a.command == "fork":
        from . import session_log
        if not a.id or not a.dest:
            p.error("fork requires --id <run id> and --dest <workspace>")
        out = session_log.fork(eng.root, a.id, a.dest)
        print(json.dumps(out, indent=2))
        if out.get("chain_ok") is False:
            sys.exit(1)
    elif a.command == "serve":
        from .server import serve
        serve(host=a.host, port=a.port, root=a.root, token=a.token, auto_confirm=a.confirmed)


if __name__ == "__main__":
    main()
