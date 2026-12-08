import { NextResponse } from 'next/server';
import { execFile } from 'node:child_process';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

// Channels are the Perisai/Nexus engine's own store (~/.jebat/nexus): this
// route runs that engine rather than re-implementing it in TypeScript.
// execFile with an argv array, no shell.
const PYTHON = process.env.PYTHON_BIN ?? 'python';

const SCRIPT = `
import asyncio, json, sys
from jebat.features.nexus.perisai import PerisaiNexus, ChannelConfig

nexus = PerisaiNexus()
action = sys.argv[1]

if action == "list":
    print(json.dumps({"stats": nexus.get_stats(), "channels": nexus.list_channels()}))
elif action == "add":
    platform, channel_id, token = sys.argv[2], sys.argv[3], sys.argv[4]
    kwargs = {"bot_token": token} if platform in ("telegram", "discord", "slack") else {}
    cfg = ChannelConfig(channel_id=channel_id, platform=platform, enabled=True, **kwargs)
    nexus.add_channel(cfg)
    print(json.dumps({"ok": True, "channels": nexus.list_channels()}))
elif action == "remove":
    ok = nexus.remove_channel(sys.argv[2])
    print(json.dumps({"ok": ok, "channels": nexus.list_channels()}))
elif action == "health":
    print(json.dumps(asyncio.run(nexus.health_check())))
else:
    print(json.dumps({"error": f"unknown action {action}"}))
`;

function run(args: string[]): Promise<{ code: number; stdout: string; stderr: string }> {
  const { promise, resolve } = Promise.withResolvers<{ code: number; stdout: string; stderr: string }>();
  execFile(
    PYTHON,
    ['-c', SCRIPT, ...args],
    { timeout: 55_000, maxBuffer: 4 * 1024 * 1024, windowsHide: true },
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
      { error: stderr.trim().split('\n').slice(-3).join(' ') || `nexus exited ${code}` },
      { status: 502 },
    );
  }
  try {
    return NextResponse.json(JSON.parse(stdout));
  } catch {
    return NextResponse.json({ error: 'the nexus engine returned no JSON' }, { status: 502 });
  }
}

// GET /api/channels            -> stats + configured channels
// GET /api/channels?health=1   -> live health per configured channel
export async function GET(request: Request) {
  const health = new URL(request.url).searchParams.get('health');
  return answer(health ? ['health'] : ['list']);
}

// POST /api/channels { platform, channelId, token }  -> add (or replace) one
// POST /api/channels { remove: "<channel-id>" }      -> remove one
export async function POST(request: Request) {
  let body: { platform?: string; channelId?: string; token?: string; remove?: string };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'expected a JSON body' }, { status: 400 });
  }
  if (body.remove) return answer(['remove', String(body.remove)]);
  const platform = (body.platform ?? '').trim();
  const channelId = (body.channelId ?? '').trim();
  if (!platform || !channelId) {
    return NextResponse.json({ error: 'platform and channelId are required' }, { status: 400 });
  }
  return answer(['add', platform, channelId, (body.token ?? '').trim()]);
}
