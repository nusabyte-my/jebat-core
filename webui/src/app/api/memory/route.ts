import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

// The memory tools are the product's own surface (jebat/tools/memory_tools.py);
// this route runs them in the installed runtime instead of re-implementing
// storage in TypeScript. No shell: execFile with an argv array.
const PYTHON = process.env.PYTHON_BIN ?? 'python';

const SCRIPT = `
import asyncio, json, sys
import jebat.tools.memory_tools
from jebat.tools import TOOL_REGISTRY

async def main():
    action = sys.argv[1]
    if action == "stats":
        print(json.dumps(await TOOL_REGISTRY["memory_stats"].handler()))
        return
    if action == "search":
        result = await TOOL_REGISTRY["memory_search"].handler(query=sys.argv[2], limit=int(sys.argv[3]))
        print(json.dumps(result))
        return
    if action == "store":
        result = await TOOL_REGISTRY["memory_store"].handler(content=sys.argv[2], category=sys.argv[3])
        print(json.dumps(result))
        return
    print(json.dumps({"error": f"unknown action {action}"}))

asyncio.run(main())
`;

function run(args: string[], timeoutMs = 55_000): Promise<{ code: number; stdout: string; stderr: string }> {
  const { promise, resolve } = Promise.withResolvers<{ code: number; stdout: string; stderr: string }>();
  execFile(
    PYTHON,
    ['-c', SCRIPT, ...args],
    { timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024, windowsHide: true },
    (error, stdout, stderr) => {
      const code = typeof error?.code === 'number' ? error.code : error ? 1 : 0;
      resolve({ code, stdout: String(stdout ?? ''), stderr: String(stderr ?? '') });
    },
  );
  return promise;
}

async function answer(args: string[]) {
  const { code, stdout, stderr } = await run(args);
  if (code !== 0) {
    return NextResponse.json(
      { error: stderr.trim().split('\n').slice(-3).join(' ') || `memory tool exited ${code}` },
      { status: 502 },
    );
  }
  try {
    return NextResponse.json(JSON.parse(stdout));
  } catch {
    return NextResponse.json({ error: 'the memory tool returned no JSON' }, { status: 502 });
  }
}

// GET /api/memory                          -> stats
// GET /api/memory?q=keyword&limit=10        -> search
export async function GET(request: Request) {
  const url = new URL(request.url);
  const q = url.searchParams.get('q');
  const limit = Math.min(Math.max(Number(url.searchParams.get('limit')) || 10, 1), 20);
  return q ? answer(['search', q, String(limit)]) : answer(['stats']);
}

// POST /api/memory { content, category? }   -> store
export async function POST(request: Request) {
  let body: { content?: string; category?: string };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'expected a JSON body' }, { status: 400 });
  }
  const content = (body.content ?? '').trim();
  if (!content) return NextResponse.json({ error: 'content is required' }, { status: 400 });
  const category = body.category === 'user' ? 'user' : 'memory';
  return answer(['store', content, category]);
}
