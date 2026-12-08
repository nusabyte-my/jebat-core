"""JEBAT Harness — the ultra-harness (Pencak), merged into jebat-core.

Seven jurus roles (least privilege), hash-chained evidence ledger,
three-layer memory, machine-verifiable gates, ONE event bus.

Two-process split:
- jebat.online MCP is the tool plane (tier-gated bridge in mcp.py).
- Local OpenAI-compatible endpoints are the inference plane (llm.py).

The harness tools live in jebat/tools/harness_tools.py and register into the
shared TOOL_REGISTRY, so the CLI agent, the REPL and the MCP server all
expose them. `python -m jebat.harness` == the legacy `pencak` entrypoint.
"""
__version__ = "1.0.0"
