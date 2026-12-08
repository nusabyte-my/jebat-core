import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

// Analytics from the product's own local stores, through its own code:
// the Agentix run registry, cost tracking and opt-in telemetry. Nothing is
// invented here: a store that has no data returns zeros and empties, and the
// page says so instead of drawing a number.
const PYTHON = process.env.PYTHON_BIN ?? 'python';

const SCRIPT = `
import json, collections
from pathlib import Path

out = {}

# ── the Agentix run registry (every llm run persists a folder) ──────────
from jebat_cli_new.agentix_llm import runs_dir

root = runs_dir()
runs = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
by_solution = collections.Counter()
by_provider = collections.Counter()
by_model = collections.Counter()
dates = collections.Counter()
tool_calls = 0
for d in runs:
    brief = d / "brief.json"
    if brief.exists():
        try:
            b = json.loads(brief.read_text())
            by_solution[str(b.get("solution", "?"))] += 1
            ts = str(b.get("ts", ""))
            if len(ts) >= 10:
                dates[ts[:10]] += 1
        except Exception:
            pass
    res = d / "result.json"
    if res.exists():
        try:
            r = json.loads(res.read_text())
            by_provider[str(r.get("provider", "?"))] += 1
            by_model[str(r.get("model", "?"))] += 1
            tool_calls += len(r.get("tool_calls") or [])
        except Exception:
            pass
out["runs"] = {
    "total": len(runs),
    "toolCalls": tool_calls,
    "bySolution": dict(by_solution.most_common(7)),
    "byProvider": dict(by_provider.most_common(8)),
    "byModel": dict(by_model.most_common(8)),
    "byDate": dict(sorted(dates.items())[-14:]),
}

# ── cost tracking (tokens and spend, when records exist) ────────────────
from jebat.features.cost_tracking.cost_tracking import get_daily_summary, get_weekly_summary
from dataclasses import asdict

out["cost"] = {"today": asdict(get_daily_summary()), "week": asdict(get_weekly_summary())}

# ── opt-in telemetry (local-first; empty until enabled) ──────────────────
from jebat.features.telemetry.telemetry import (
    get_feature_usage, get_performance_stats, get_session_stats, load_config,
)

cfg = load_config()
out["telemetry"] = {
    "enabled": bool(getattr(cfg, "enabled", False)),
    "featureUsage": get_feature_usage(7),
    "performance": get_performance_stats(7),
    "sessions": get_session_stats(7),
}

print(json.dumps(out))
`;

export async function GET() {
  const { promise, resolve } = Promise.withResolvers<{ code: number; stdout: string; stderr: string }>();
  execFile(
    PYTHON,
    ['-c', SCRIPT],
    { timeout: 55_000, maxBuffer: 8 * 1024 * 1024, windowsHide: true },
    (error, stdout, stderr) => {
      const code = typeof error?.code === 'number' ? error.code : error ? 1 : 0;
      resolve({ code, stdout: String(stdout ?? ''), stderr: String(stderr ?? '') });
    },
  );
  const { code, stdout, stderr } = await promise;
  if (code !== 0) {
    return NextResponse.json(
      { error: stderr.trim().split('\n').slice(-3).join(' ') || `analytics exited ${code}` },
      { status: 502 },
    );
  }
  try {
    return NextResponse.json(JSON.parse(stdout));
  } catch {
    return NextResponse.json({ error: 'the analytics collector returned no JSON' }, { status: 502 });
  }
}
