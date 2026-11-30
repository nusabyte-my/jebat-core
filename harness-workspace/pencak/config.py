"""Paths and runtime configuration for Pencak."""
import os
from pathlib import Path

WORKSPACE = Path(os.environ.get("PENCAK_WORKSPACE", Path.home() / "nusabyte" / "pencak-workspace"))
MODEL = os.environ.get("PENCAK_MODEL", "qwen35heresy:latest")
LLM_BASE = os.environ.get("PENCAK_LLM_BASE", "http://127.0.0.1:8082/v1")
MCP_URL = os.environ.get("JEBAT_MCP_URL", "https://mcp.jebat.online/mcp")


def ensure_workspace(root=None):
    root = Path(root or WORKSPACE)
    for d in ("state", "memory/L2", "reports", "doctrines"):
        (root / d).mkdir(parents=True, exist_ok=True)
    if not (root / "mission.md").exists():
        (root / "mission.md").write_text(
            "# Mission\n\nDescribe the objective here. One mission per workspace.\n"
        )
    if not (root / "eval_criteria.json").exists():
        (root / "eval_criteria.json").write_text(
            '{\n  "gates": [],\n  "max_retries": 2,\n  "circuit_breaker": 3\n}\n'
        )
    return root
