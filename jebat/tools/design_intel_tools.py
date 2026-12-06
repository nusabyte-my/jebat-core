"""JEBAT design-intelligence MCP tools (the anti-slop plan's P0 set).

- design_antislop_check: run the deterministic AntiSlop rules over an HTML
  file or a URL's HTML, return the audit report contract (findings with
  selectors and evidence, a hard-gate verdict, no aesthetic score).
- design_memory: record, retrieve, supersede, export or delete a project's
  design decisions -- what was approved and what was rejected, with why.

Read/write are separate tools, as the plan requires: the check is read-only;
the memory tool writes only when asked, and never to production.
"""

from __future__ import annotations

from typing import Any, Dict

from jebat.tools import register_tool


@register_tool(
    "design_antislop_check",
    schema={
        "type": "object",
        "properties": {
            "html": {"type": "string", "description": "HTML to check"},
            "url": {"type": "string", "description": "Or fetch this URL's HTML (SSRF-guarded)"},
            "target": {"type": "string", "description": "A label for the report", "default": "page"},
            "exemptions": {"type": "string", "description": "rule=reason;rule=reason for documented exceptions", "default": ""},
        },
    },
    safety_tier="auto",
    timeout=30,
    description="Deterministic anti-slop audit of an HTML page: overflow, nested/repeated cards, type scale, off-grid spacing, motion, a11y (alt, labels, headings), placeholder copy -- each with a selector, evidence and a fix, a hard-gate verdict, and no aesthetic score.",
)
async def design_antislop_check(
    html: str = "",
    url: str = "",
    target: str = "page",
    exemptions: str = "",
) -> Dict[str, Any]:
    from jebat.features.design.antislop import audit, elements_from_html

    if not html and url:
        import httpx
        from jebat.features.security.outbound import get_validated, OutboundURLBlocked

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await get_validated(client, url)
        except OutboundURLBlocked as e:
            return {"status": "error", "error": f"Blocked unsafe URL: {e}"}
        except Exception as e:
            return {"status": "error", "error": f"Fetch failed: {type(e).__name__}: {e}"}
        html, target = resp.text, target if target != "page" else url
    if not html:
        return {"status": "error", "error": "give html or url"}

    parsed: dict[str, str] = {}
    for part in exemptions.split(";"):
        if "=" in part:
            rule, reason = part.split("=", 1)
            parsed[rule.strip()] = reason.strip()
    result = audit(elements_from_html(html), target=target, exemptions=parsed)
    return {"status": "ok", "report": result.report(), "markdown": result.markdown()}


@register_tool(
    "design_memory",
    schema={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["record", "retrieve", "supersede", "export", "delete"], "default": "retrieve"},
            "project": {"type": "string", "description": "Project scope (a repo path or a name)", "default": "."},
            "kind": {"type": "string", "description": "direction, token, component, reference, pattern or copy"},
            "subject": {"type": "string", "description": "What it is about (record)"},
            "decision": {"type": "string", "description": "What was decided (record)"},
            "rationale": {"type": "string", "description": "Why (record); kept for rejections"},
            "status": {"type": "string", "description": "approved or rejected (record); a filter on retrieve", "default": "approved"},
            "provenance": {"type": "string", "description": "A reference URL, a commit, the skill that proposed it"},
            "query": {"type": "string", "description": "Text filter on retrieve"},
            "id": {"type": "integer", "description": "The decision to supersede"},
        },
    },
    safety_tier="confirm",
    timeout=20,
    description="A project's design memory: record an approved or rejected decision (with why), retrieve them, supersede one, export, or delete a project's. Rejected decisions are never served as examples.",
)
async def design_memory(
    action: str = "retrieve",
    project: str = ".",
    kind: str = "",
    subject: str = "",
    decision: str = "",
    rationale: str = "",
    status: str = "approved",
    provenance: str = "",
    query: str = "",
    id: int = 0,
) -> Dict[str, Any]:
    from jebat.features.design.memory import Decision, DesignMemory

    memory = DesignMemory()
    try:
        if action == "record":
            if not subject or not decision:
                return {"status": "error", "error": "record needs subject and decision"}
            d = Decision(project=project, kind=kind or "direction", subject=subject,
                         decision=decision, rationale=rationale, status=status,
                         provenance=provenance)
            return {"status": "ok", "id": memory.record(d)}
        if action == "retrieve":
            return {"status": "ok",
                    "decisions": memory.retrieve(project, kind=kind, status=status if status != "any" else "", query=query)}
        if action == "supersede":
            return {"status": "ok" if memory.supersede(id, by=provenance) else "not_found", "id": id}
        if action == "export":
            return {"status": "ok", "decisions": memory.export(project if project != "." else "")}
        if action == "delete":
            return {"status": "ok", "deleted": memory.delete_project(project)}
        return {"status": "error", "error": f"unknown action {action!r}"}
    finally:
        memory.close()




@register_tool(
    "design_visual_qa",
    schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The page to check (http/https)"},
            "widths": {"type": "string", "description": "Comma-separated viewport widths", "default": "360,768,1024,1440"},
            "axe": {"type": "boolean", "description": "Also run the axe-core accessibility report", "default": True},
            "lighthouse": {"type": "boolean", "description": "Also run Lighthouse (slow)", "default": False},
        },
        "required": ["url"],
    },
    safety_tier="auto",
    timeout=600,
    description="Visual QA of a URL: Playwright screenshots at each width and the page geometry, then the anti-slop rules on the real layout (and optionally axe-core and Lighthouse). Each missing tool is reported plainly.",
)
async def design_visual_qa(url: str, widths: str = "360,768,1024,1440", axe: bool = True, lighthouse: bool = False) -> Dict[str, Any]:
    import asyncio

    from jebat.features.design.antislop import audit
    from jebat.features.design.qa import axe_report, capture, lighthouse_report, to_elements

    if not url.lower().startswith(("http://", "https://")):
        return {"status": "error", "error": "url must start with http:// or https://"}
    parsed = tuple(int(w) for w in widths.split(",") if w.strip().isdigit()) or (360, 768, 1024, 1440)

    # Playwright is sync API: keep it off the event loop.
    shot = await asyncio.to_thread(capture, url, parsed)
    answer: Dict[str, Any] = {
        "status": "ok",
        "url": url,
        "screenshots": {"ran": shot.ran, "files": shot.artifacts, "note": shot.note},
        "audits": {},
    }
    if shot.ran:
        for width, geometry in (shot.data or {}).items():
            viewport = tuple(geometry.get("viewport") or (int(width), 900))
            result = audit(to_elements(geometry), target=f"{url} @ {width}px", viewport=viewport)
            answer["audits"][width] = result.report()
    if axe:
        axe_out = await asyncio.to_thread(axe_report, url)
        answer["axe"] = {"ran": axe_out.ran, "violations": axe_out.data or [], "note": axe_out.note}
    if lighthouse:
        lh = await asyncio.to_thread(lighthouse_report, url)
        answer["lighthouse"] = {"ran": lh.ran, "scores": lh.data or {}, "note": lh.note, "artifacts": lh.artifacts}
    return answer


__all__ = ["design_antislop_check", "design_memory", "design_visual_qa"]
