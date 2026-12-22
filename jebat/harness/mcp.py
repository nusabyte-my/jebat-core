"""Bridge to jebat.online MCP. Tiers: 106 default / 31 confirm / 4 dangerous.

Every call passes the CEL boundary first (jebat.harness.policy): the
policy decides allow/confirm/deny from tool + tier + initiator before
any network I/O happens; a denied call never leaves the process.
"""
import json
import os
import urllib.request
from .config import MCP_URL
from .policy import Decision


class MCPBridge:
    def __init__(self, url=None, key=None, policy=None):
        self.url = url or MCP_URL
        self.key = key or os.environ.get("JEBAT_API_KEY") or self._read_key()
        self._id = 0
        self.policy = policy  # None = no boundary (legacy direct use); the
        # Engine and Warkah always construct one — this default is only a
        # compatibility path for tools that probe without a workspace.

    def set_policy(self, policy):
        self.policy = policy

    def gate(self, name, args, confirmed=False, initiator="person", run_id=""):
        """Run the CEL boundary for a tool. Returns (tier, decision)."""
        tools = self.tools()
        match = next((t for t in tools if t["name"] == name), None)
        if match is None:
            return None, Decision("deny", f"unknown MCP tool: {name}", initiator=initiator)
        tier = match.get("_meta", {}).get("jebat/safetyTier", "default")
        if self.policy is None:
            # Legacy tier contract when no boundary is installed.
            if tier == "dangerous" and not confirmed:
                return tier, Decision("deny", "DANGEROUS tool rejected — requires --confirmed",
                                      initiator=initiator)
            if tier == "confirm" and not confirmed:
                return tier, Decision("confirm", "CONFIRM tool — re-call with confirmed=True",
                                      initiator=initiator)
            return tier, Decision("allow", "tier contract only (no policy installed)",
                                  initiator=initiator)
        decision = self.policy.evaluate(name, args, tier=tier, initiator=initiator,
                                        run_id=run_id)
        if decision.action == "confirm" and confirmed:
            decision = Decision("allow", f"confirmed by {decision.initiator}",
                                decision.rule, decision.initiator)
        return tier, decision

    def _hold_for_approval(self, name, args, tier, decision):
        """Queue a held confirm-tier pentest call for a person to answer.

        The CLI/web/HTTP approval surfaces read the same queue, so a held call
        is visible after the fact instead of only in a transient error. An
        identical pending request is reused, never duplicated. Returns the
        approval id, or None when the queue is unavailable (a hold must never
        break the gate itself).
        """
        if not str(name).startswith("pentest_"):
            return None
        try:
            from jebat.features.pentest.approvals import ApprovalQueue, default_path

            target = ""
            if isinstance(args, dict):
                for key in ("target", "url", "domain", "host", "path"):
                    if args.get(key):
                        target = str(args[key])
                        break
            queue = ApprovalQueue(default_path())
            existing = queue.pending_for(name, target)
            if existing:
                return existing[0]["id"]
            return queue.request(name, target=target,
                                 detail={"args": args, "tier": tier,
                                         "reason": decision.reason})
        except Exception:  # noqa: BLE001 - holding is best-effort
            return None

    def _read_key(self):
        p = os.path.expanduser("~/.config/jebat/providers.env")
        if not os.path.exists(p):
            return ""
        for line in open(p):
            if "JEBAT_API_KEY" in line and '"' in line:
                return line.split('"')[1]
        return ""

    def _call(self, method, params):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode()
        req = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "x-api-key": self.key,
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode()
        # SSE lines: data: {...}
        for line in text.splitlines():
            if line.startswith("data:"):
                text = line[5:].strip()
                break
        return json.loads(text)

    def tools(self):
        res = self._call("tools/list", {})
        if "error" in res:
            raise RuntimeError(f"MCP tools/list error: {res['error']}")
        return res.get("result", {}).get("tools", [])

    def call_tool(self, name, args, confirmed=False, initiator="person", run_id=""):
        tier, decision = self.gate(name, args, confirmed=confirmed,
                                   initiator=initiator, run_id=run_id)
        if decision.action == "deny":
            return {"tier": tier, "error": decision.reason,
                    "policy": decision.as_dict()}
        if decision.action == "confirm":
            out = {"tier": tier, "error": decision.reason, "args": args,
                   "policy": decision.as_dict()}
            held = self._hold_for_approval(name, args, tier, decision)
            if held:
                out["approval_id"] = held
            return out
        res = self._call("tools/call", {"name": name, "arguments": args})
        if "error" in res:
            return {"tier": tier, "error": res["error"],
                    "policy": decision.as_dict()}
        return {"tier": tier, "result": res.get("result"),
                "policy": decision.as_dict()}
