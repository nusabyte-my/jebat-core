"""Bridge to jebat.online MCP. Tiers: 106 default / 31 confirm / 4 dangerous."""
import json
import os
import urllib.request
from .config import MCP_URL


class MCPBridge:
    def __init__(self, url=None, key=None):
        self.url = url or MCP_URL
        self.key = key or os.environ.get("JEBAT_API_KEY") or self._read_key()
        self._id = 0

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

    def call_tool(self, name, args, confirmed=False):
        tools = self.tools()
        match = next((t for t in tools if t["name"] == name), None)
        if match is None:
            return {"error": f"unknown MCP tool: {name}"}
        tier = match.get("_meta", {}).get("jebat/safetyTier", "default")
        if tier == "dangerous" and not confirmed:
            return {"error": "DANGEROUS tool rejected — requires --confirmed"}
        if tier == "confirm" and not confirmed:
            return {"error": "CONFIRM tool — re-call with confirmed=True", "tier": tier, "args": args}
        res = self._call("tools/call", {"name": name, "arguments": args})
        if "error" in res:
            return {"tier": tier, "error": res["error"]}
        return {"tier": tier, "result": res.get("result")}
