"""Studio + Cyber WebUI endpoints — the same tool registry the CLI quick menus use.

Kept out of ``webui_server.py`` so the menu pages have one small surface to
reuse. All handlers are async and delegate to the shared tool bridge; a
pentest tool's confirm gate is handled by the bridge's approval queue, and
``GET /cyber/pending`` exposes that queue.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

studio_router = APIRouter(tags=["studio-cyber"])

_GAME_TOOLS = {
    "game_build",
    "game_spec",
    "game_character",
    "game_npc",
    "game_balance",
    "game_design_audit",
    "game_playtest",
}
_PENTEST_TOOLS = {
    "pentest_scan",
    "pentest_orchestrate",
    "pentest_subdomain_enum",
    "pentest_dns_recon",
    "pentest_header_check",
    "pentest_ssl_check",
    "pentest_cve_search",
    "pentest_secrets",
    "pentest_sbom_vulns",
    "pentest_shodan",
    "pentest_breach_check",
}


class StudioBuildRequest(BaseModel):
    prompt: str
    out_dir: str = "game-out"
    engine: str = "phaser"


class ToolCallRequest(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


def _web_confirm_hook(action: str, details: str = "") -> bool:
    """Non-interactive confirmation for the web: record and deny, never block."""
    try:
        from jebat.features.pentest.approvals import ApprovalQueue, default_path

        q = ApprovalQueue(default_path())
        q.request(action, target="", detail={"details": details, "source": "webui"})
    except Exception:  # noqa: BLE001 -- the denial is what matters
        pass
    return False


def _run_shared(tool: str, args: dict[str, Any], *, yolo: bool = True) -> str:
    """Run one shared tool in a loop-free worker thread; never raises.

    The bridge uses ``anyio.run`` internally, which requires no loop to be
    running in the calling thread — so this must run in a fresh OS thread,
    not via ``asyncio.to_thread`` (which keeps the loop running there).
    """
    import threading

    box: dict[str, str] = {}

    def work() -> None:
        try:
            from jebat_cli_new import safety as _safety
            from jebat_cli_new.tool_bridge import execute_shared_tool

            previous = _safety.CONFIRM_HOOK
            _safety.CONFIRM_HOOK = _web_confirm_hook
            try:
                box["result"] = execute_shared_tool(tool, args, yolo=yolo)
            finally:
                _safety.CONFIRM_HOOK = previous
        except Exception as exc:  # noqa: BLE001 -- the menu must not 500 on a tool error
            box["result"] = f"{type(exc).__name__}: {exc}"

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join()
    return box.get("result", "tool thread produced no result")


@studio_router.post("/webui/api/studio/build")
async def studio_build(req: StudioBuildRequest):
    payload = {
        "prompt": req.prompt,
        "out_dir": req.out_dir,
        "engine": req.engine,
    }
    result = _run_shared("game_build", payload, yolo=True)
    return {"ok": True, "result": result}


@studio_router.post("/webui/api/studio/tool")
async def studio_tool(req: ToolCallRequest):
    if req.tool not in _GAME_TOOLS:
        return {"ok": False, "error": f"unknown studio tool: {req.tool}"}
    result = _run_shared(req.tool, req.args, yolo=True)
    return {"ok": True, "tool": req.tool, "result": result}


@studio_router.post("/webui/api/cyber/tool")
async def cyber_tool(req: ToolCallRequest):
    if req.tool not in _PENTEST_TOOLS:
        return {"ok": False, "error": f"unknown cyber tool: {req.tool}"}
    # Confirm-gated tools must never block on stdin inside a web worker:
    # route the gate to the approval inbox instead (the tool call is held and
    # the operator approves it on the Approvals page or via `jebat cyber pend`).
    result = _run_shared(req.tool, req.args, yolo=False)
    if "cancelled" in result.lower():
        return {
            "ok": True,
            "tool": req.tool,
            "held": True,
            "result": result,
            "note": "approval required — see the Approvals page or the pending queue",
        }
    return {"ok": True, "tool": req.tool, "result": result}


@studio_router.get("/webui/api/cyber/pending")
async def cyber_pending():
    try:
        from jebat.features.pentest.approvals import ApprovalQueue, default_path

        rows = ApprovalQueue(default_path()).pending()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "pending": []}
    return {"ok": True, "pending": rows}
