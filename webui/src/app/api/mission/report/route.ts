import { NextResponse } from 'next/server';
import { runPython } from '@/lib/missions-server';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/** GET /api/mission/report?id=<mission-id> — deterministic Full report markdown. */
export async function GET(request: Request) {
  const id = new URL(request.url).searchParams.get('id') ?? '';
  if (!/^mission-[A-Za-z0-9_-]+$/.test(id)) {
    return NextResponse.json({ error: 'Unknown mission.' }, { status: 404 });
  }
  const result = await runPython(['report.py', id]);
  if (result.code !== 0) {
    return NextResponse.json(
      { error: (result.stderr || result.stdout).trim().split('\n').pop() || 'Report failed.' },
      { status: 422 },
    );
  }
  return NextResponse.json({ mission_id: id, markdown: result.stdout });
}
