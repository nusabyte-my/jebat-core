import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

// Settings read and write the product's own config (~/.jebat/config.yaml via
// jebat.config.load_config / save_config) and list the configured providers
// from the CLI's provider store. No secret ever leaves: provider entries are
// reduced to id, name, model, api_base and whether a key is present.
// execFile with an argv array, no shell.
const PYTHON = process.env.PYTHON_BIN ?? 'python';

const READ = `
import json
from jebat.config import load_config

d = load_config().to_dict()
model = d.get("model") or {}
out = {
    "model": {k: model.get(k) for k in ("provider", "model", "temperature", "max_tokens", "num_ctx")},
    "roles": d.get("roles") or {},
    "mcpServers": sorted((d.get("mcp") or {}).keys()),
    "agent": {k: (d.get("agent") or {}).get(k) for k in ("name", "model")},
}
from pathlib import Path
providers = []
p = Path.home() / ".jebat" / "jebat-cli-providers.json"
if p.exists():
    for pid, entry in json.loads(p.read_text()).items():
        if not isinstance(entry, dict) or pid == "active":
            continue
        providers.append({
            "id": pid,
            "name": entry.get("name") or pid,
            "model": entry.get("model") or "",
            "apiBase": entry.get("api_base") or "",
            "hasKey": bool(entry.get("api_key") or entry.get("auth_ref") or entry.get("auth_method") == "env"),
        })
out["providers"] = sorted(providers, key=lambda x: x["id"])
print(json.dumps(out))
`;

const WRITE = `
import json, sys
from jebat.config import load_config, save_config

changes = json.loads(sys.argv[1])
cfg = load_config()
for dotted, value in changes.items():
    cfg.set(dotted, value)
errors = cfg.validate()
# The config carries sections the schema does not know yet (roles, agent,
# mcp...). Refuse only when one of the keys we are changing is itself invalid.
mine = [e for e in errors if any(k in e for k in changes)]
if mine:
    print(json.dumps({"error": "; ".join(mine[:5])}))
    sys.exit(2)
save_config(cfg)
model = (cfg.to_dict().get("model") or {})
print(json.dumps({"ok": True, "model": {k: model.get(k) for k in ("provider", "model", "temperature", "max_tokens")}}))
`;

function run(args: string[]): Promise<{ code: number; stdout: string; stderr: string }> {
  const { promise, resolve } = Promise.withResolvers<{ code: number; stdout: string; stderr: string }>();
  execFile(
    PYTHON,
    args,
    { timeout: 55_000, maxBuffer: 4 * 1024 * 1024, windowsHide: true },
    (error, stdout, stderr) => {
      const code = typeof error?.code === 'number' ? error.code : error ? 1 : 0;
      resolve({ code, stdout: String(stdout ?? ''), stderr: String(stderr ?? '') });
    },
  );
  return promise;
}

async function reply(result: { code: number; stdout: string; stderr: string }) {
  const parsed = (() => {
    try {
      return JSON.parse(result.stdout);
    } catch {
      return null;
    }
  })();
  if (parsed?.error) return NextResponse.json(parsed, { status: 400 });
  if (result.code !== 0 || parsed === null) {
    return NextResponse.json(
      { error: result.stderr.trim().split('\n').slice(-3).join(' ') || `settings exited ${result.code}` },
      { status: 502 },
    );
  }
  return NextResponse.json(parsed);
}

// GET /api/settings -> the effective model, roles, MCP servers and providers
export async function GET() {
  return reply(await run(['-c', READ]));
}

// POST /api/settings { "model.temperature": 0.3, "model.provider": "ollama" }
// Only dotted keys from the editable set are accepted.
const EDITABLE_PREFIXES = ['model.', 'roles.'];

export async function POST(request: Request) {
  let body: Record<string, unknown>;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'expected a JSON body' }, { status: 400 });
  }
  const changes = Object.fromEntries(
    Object.entries(body).filter(([k]) => EDITABLE_PREFIXES.some((prefix) => k.startsWith(prefix))),
  );
  if (Object.keys(changes).length === 0) {
    return NextResponse.json({ error: 'no editable keys (model.* or roles.*)' }, { status: 400 });
  }
  return reply(await run(['-c', WRITE, JSON.stringify(changes)]));
}
