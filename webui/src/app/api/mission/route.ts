import { NextResponse } from 'next/server';
import { readMission } from '@/lib/missions-server';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

/** GET /api/mission?id=<mission-id> — full brief, trajectory, Mohor state. */
export async function GET(request: Request) {
  const id = new URL(request.url).searchParams.get('id') ?? '';
  const detail = await readMission(id);
  if (!detail) {
    return NextResponse.json({ error: 'Unknown mission.' }, { status: 404 });
  }
  return NextResponse.json({ mission_id: id, ...detail });
}
