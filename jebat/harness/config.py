"""Paths and runtime configuration for the JEBAT harness (Pencak).

Env compatibility: the legacy PENCAK_* names keep working; the canonical
names are JEBAT_HARNESS_* for the local planes and JEBAT_MCP_URL /
JEBAT_API_KEY for the jebat.online MCP tool plane.
"""
import os
from pathlib import Path

WORKSPACE = Path(
    os.environ.get("JEBAT_HARNESS_WORKSPACE")
    or os.environ.get("PENCAK_WORKSPACE")
    or str(Path.home() / "nusabyte" / "pencak-workspace")
)
MODEL = (
    os.environ.get("JEBAT_HARNESS_MODEL")
    or os.environ.get("PENCAK_MODEL")
    or "qwen35heresy:latest"
)
LLM_BASE = (
    os.environ.get("JEBAT_HARNESS_LLM_BASE")
    or os.environ.get("PENCAK_LLM_BASE")
    or "http://127.0.0.1:8082/v1"
)
MCP_URL = (
    os.environ.get("JEBAT_MCP_URL")
    or os.environ.get("PENCAK_MCP_URL")
    or "https://mcp.jebat.online/mcp"
)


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
