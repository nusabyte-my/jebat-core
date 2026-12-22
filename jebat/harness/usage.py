"""Bendahara's account book: token usage and cost per run, from the ledger.

The evidence ledger is the single source of truth for what a run spent. Two
row shapes carry usage:

- role rows (``Panglima``/``Pawang``/... action ``execute``/``plan``) whose
  ``metadata.usage`` holds ``{prompt_tokens, completion_tokens, model}``;
- the one ``Bendahara`` ``run.verdict`` row per run, whose metadata carries
  the run totals (``tokens``, ``prompt_tokens``, ``completion_tokens``,
  ``cost_usd``, ``usage_unpriced``).

Cost comes from the shared pricing table in cost_tracking; a model that is
not priced contributes 0 USD and is counted in ``usage_unpriced`` so a zero
is never mistaken for "free".
"""
from __future__ import annotations

from pathlib import Path

from jebat.features.cost_tracking.cost_tracking import PRICING_TABLE


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> tuple[float, bool]:
    """(usd, priced). Unpriced models return (0.0, False) - unknown, not free."""
    pricing = PRICING_TABLE.get(model)
    if not pricing:
        return 0.0, False
    usd = (prompt_tokens / 1_000_000) * pricing["input"] + (
        completion_tokens / 1_000_000
    ) * pricing["output"]
    return usd, True


def _records(ledger_path: Path) -> list[dict]:
    if not Path(ledger_path).exists():
        return []
    import json

    out = []
    for line in Path(ledger_path).read_text().splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def usage_by_run(ledger_path: Path) -> dict[str, dict]:
    """run_id -> {tokens, prompt_tokens, completion_tokens, cost_usd,
    usage_unpriced, models, verdict}. Verdict rows win; role rows fill runs
    that never reached a verdict (crash, cancel)."""
    runs: dict[str, dict] = {}
    for rec in _records(ledger_path):
        meta = rec.get("metadata") or {}
        run_id = meta.get("run_id")
        if not run_id:
            continue
        entry = runs.setdefault(run_id, {
            "tokens": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "cost_usd": 0.0, "usage_unpriced": False, "models": [], "verdict": "",
            "backfilled": False,
        })
        if rec.get("action") == "run.usage" and meta.get("usage_backfill"):
            # Appended backfill: fills a gap, never overrides real usage.
            if not entry["tokens"]:
                entry["tokens"] = int(meta.get("tokens") or 0)
                entry["backfilled"] = True
                entry["usage_unpriced"] = True  # the model was never recorded
            continue
        if rec.get("action") == "run.verdict":
            entry["tokens"] = int(meta.get("tokens") or 0)
            entry["prompt_tokens"] = int(meta.get("prompt_tokens") or 0)
            entry["completion_tokens"] = int(meta.get("completion_tokens") or 0)
            entry["cost_usd"] = float(meta.get("cost_usd") or 0.0)
            entry["usage_unpriced"] = bool(meta.get("usage_unpriced"))
            entry["verdict"] = str(meta.get("verdict") or "")
            continue
        usage = meta.get("usage")
        if not isinstance(usage, dict):
            continue
        p = int(usage.get("prompt_tokens") or 0)
        c = int(usage.get("completion_tokens") or 0)
        model = str(usage.get("model") or "")
        usd, priced = estimate_cost(model, p, c)
        entry["tokens"] += p + c
        entry["prompt_tokens"] += p
        entry["completion_tokens"] += c
        entry["cost_usd"] += usd
        entry["usage_unpriced"] = entry["usage_unpriced"] or not priced
        if model and model not in entry["models"]:
            entry["models"].append(model)
    # Verdict rows are authoritative for runs that have one.
    for rec in _records(ledger_path):
        meta = rec.get("metadata") or {}
        if rec.get("action") == "run.verdict" and meta.get("run_id") in runs:
            entry = runs[meta["run_id"]]
            real = int(meta.get("tokens") or 0)
            if real:
                entry["tokens"] = real
                entry["backfilled"] = False
                entry["usage_unpriced"] = bool(meta.get("usage_unpriced", entry["usage_unpriced"]))
            entry["cost_usd"] = float(meta.get("cost_usd") or entry["cost_usd"])
            entry["verdict"] = str(meta.get("verdict") or entry["verdict"])
    return runs


def backfill_from_reports(ledger_path: Path, reports_dir: Path) -> int:
    """Price pre-accounting runs by APPENDING rows, never rewriting the ledger.

    Runs recorded before usage metadata existed have a ``run.verdict`` row
    with no token count, and their report file states ``Tokens: N``.
    Rewriting old rows would break the hash chain (append-only by design),
    so each missing run gets a new ``Bendahara`` ``run.usage`` row carrying
    ``metadata.usage_backfill = True``. usage_by_run() folds those into the
    run and prefers real usage over them. Returns the number of runs filled.
    """
    from .ledger import Ledger

    reports_dir = Path(reports_dir)
    if not reports_dir.is_dir() or not Path(ledger_path).exists():
        return 0
    tokens_by_run: dict[str, int] = {}
    for report in reports_dir.glob("*.md"):
        for line in report.read_text(errors="replace").splitlines():
            if line.strip().startswith("Tokens:"):
                try:
                    tokens_by_run[report.stem] = int(line.split(":", 1)[1].split()[0])
                except (ValueError, IndexError):
                    pass
                break
    if not tokens_by_run:
        return 0
    have: set[str] = set()
    for line in Path(ledger_path).read_text().splitlines():
        if not line.strip():
            continue
        import json
        rec = json.loads(line)
        meta = rec.get("metadata") or {}
        if meta.get("run_id") in tokens_by_run and (
                meta.get("tokens") or (meta.get("usage_backfill") and rec.get("action") == "run.usage")):
            have.add(meta["run_id"])
    missing = [rid for rid in tokens_by_run if rid not in have]
    if not missing:
        return 0
    ledger = Ledger(Path(ledger_path).parent.parent)
    for rid in missing:
        ledger.record("Bendahara", "run.usage", {"run_id": rid},
                      {"tokens": tokens_by_run[rid]},
                      None, {"run_id": rid, "tokens": tokens_by_run[rid],
                             "usage_backfill": True,
                             "source": "report Tokens line; cost unknown (model not recorded)"})
    return len(missing)


def summarize(ledger_path: Path, last: int = 20) -> dict:
    """Totals plus the most recent runs, newest last."""
    runs = usage_by_run(ledger_path)
    recent = list(runs.items())[-max(1, int(last)):]
    total = {
        "runs": len(runs),
        "tokens": sum(r["tokens"] for r in runs.values()),
        "cost_usd": round(sum(r["cost_usd"] for r in runs.values()), 6),
        "unpriced_runs": sum(1 for r in runs.values() if r["usage_unpriced"]),
    }
    return {
        "totals": total,
        "recent": [
            {"run_id": rid, "verdict": r["verdict"], "tokens": r["tokens"],
             "cost_usd": round(r["cost_usd"], 6), "models": r["models"],
             "unpriced": r["usage_unpriced"], "backfilled": r["backfilled"]}
            for rid, r in recent
        ],
    }
