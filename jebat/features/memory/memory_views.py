"""Read-only views shared by the harness /nv/ UI and the WebUI.

Every opener takes a plain workspace path (not a server object) so both HTTP
surfaces can call the same implementation. Each one returns
``{"available": False, "reason": ...}`` when a component is not installed,
instead of inventing zeros.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _workspace_root(workspace: str | Path | None) -> str:
    return str(Path(workspace or Path.cwd()).resolve())


def _learning_components(workspace: str | Path | None):
    """(AutoMimpi status, SelfLearn analysis, KB status) for this workspace."""
    try:
        from jebat.features.memory.automimpi import project_traces
        from jebat.tools.automimpi_tools import (_get_automimpi, _get_learning_advisor,
                                                _get_selflearn, _scope)
    except Exception:
        return None
    name, root = _scope(project_root=_workspace_root(workspace))
    engine = _get_automimpi()
    status = dict(engine.get_status(), project=name, project_root=root,
                  counter_scope="shared memory store")
    analysis = _get_selflearn().analyze(name, root)
    advisor = _get_learning_advisor(root)
    kb = advisor.kb.learning_status(advisor.project_root)
    status["project_traces"] = len(project_traces(engine.memory, name, root))
    return status, analysis, kb


def memory_status(workspace: str | Path | None = None) -> dict[str, Any]:
    """Dream counter, last consolidation, at-risk memories and KB record counts."""
    parts = _learning_components(workspace)
    if parts is None:
        return {"available": False, "reason": "memory features are not installed in this build"}
    status, analysis, kb = parts
    health = analysis.get("retention_health") or {}
    return {
        "available": True,
        "dream": {k: status.get(k) for k in
                  ("dream_count", "last_dream_at", "memory_count", "patterns", "generalizations")},
        "project": {"name": status["project"], "root": status["project_root"],
                    "traces": status["project_traces"]},
        "retention": {"avg_strength": health.get("avg_strength"),
                      "healthy_ratio": health.get("healthy_ratio"),
                      "at_risk": health.get("at_risk")},
        "velocity": analysis.get("learning_velocity") or {},
        "recommendations": analysis.get("recommendations") or [],
        "kb": {k: kb.get(k) for k in ("records_by_kind", "feedback_counts", "database")},
        "counter_scope": status.get("counter_scope"),
        "metric_basis": analysis.get("metric_basis"),
    }


def learning_records(workspace: str | Path | None = None, query: str = "", kind: str = "",
                     limit: int = 20) -> dict[str, Any]:
    """Persisted learning records (dreams, advice, session reports), newest first."""
    try:
        from jebat.features.wiki.wiki_rag import _get_store
        from jebat.tools.automimpi_tools import _scope
    except Exception:
        return {"available": False, "reason": "learning features are not installed in this build"}
    _, root = _scope(project_root=_workspace_root(workspace))
    try:
        out = _get_store().search_learning(root, query=query, kind=kind, limit=limit)
    except ValueError as exc:
        return {"available": True, "error": str(exc), "records": []}
    rows = []
    for r in out["records"]:
        rows.append({
            "record_id": r.get("record_id"), "kind": r.get("kind"), "title": r.get("title"),
            "content": (r.get("content") or "")[:600], "updated_at": r.get("updated_at"),
            "outcome": r.get("outcome"), "evidence_count": len(r.get("evidence_ids") or []),
        })
    return {"available": True, "project_root": out["project_root"], "records": rows,
            "count": out["count"], "query": query, "kind": kind, "trend": learning_trend(rows)}


def learning_trend(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Counts per UTC day and kind, oldest first, from the loaded rows only."""
    days: dict[str, dict[str, int]] = {}
    for r in rows:
        day = str(r.get("updated_at") or "")[:10]
        if not day:
            continue
        slot = days.setdefault(day, {})
        key = r.get("kind") or "?"
        slot[key] = slot.get(key, 0) + 1
    return [{"day": day, **counts} for day, counts in sorted(days.items())]


def selflearn_analysis(workspace: str | Path | None = None) -> dict[str, Any]:
    """The deterministic SelfLearn view on its own (no dream state involved)."""
    try:
        from jebat.tools.automimpi_tools import _get_selflearn, _scope
    except Exception:
        return {"available": False, "reason": "learning features are not installed in this build"}
    name, root = _scope(project_root=_workspace_root(workspace))
    return {"available": True, **_get_selflearn().analyze(name, root)}


def agentix_runs(limit: int = 20) -> dict[str, Any]:
    """Agentix run registry: newest runs with solution, task, provider and answer size."""
    try:
        from jebat_cli_new.agentix_llm import runs_dir
    except Exception:
        return {"available": False, "reason": "agentix is not installed in this build"}
    root = runs_dir()
    if not root.is_dir():
        return {"available": True, "root": str(root), "runs": [], "count": 0}
    runs = []
    for d in sorted(root.iterdir(), reverse=True):
        if len(runs) >= limit:
            break
        if not d.is_dir():
            continue
        brief: dict[str, Any] = {}
        try:
            brief = json.loads((d / "brief.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        answer = ""
        try:
            answer = str(json.loads((d / "result.json").read_text(encoding="utf-8")).get("answer") or "")
        except (OSError, json.JSONDecodeError):
            pass
        events = []
        try:
            events = (d / "events.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            pass
        runs.append({
            "run_id": brief.get("run_id") or d.name,
            "solution": brief.get("solution"), "task": brief.get("task"),
            "model": brief.get("model"), "provider": brief.get("provider"),
            "ts": brief.get("ts"), "tool_calls": len(events) - 1 if events else 0,
            "answer_preview": answer[:300], "answer_size": len(answer),
        })
    return {"available": True, "root": str(root), "runs": runs, "count": len(runs)}
