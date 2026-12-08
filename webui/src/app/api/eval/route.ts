import { NextResponse } from 'next/server';
import { runPython } from '@/lib/missions-server';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function GET() {
  const result = await runPython(['eval.py'], 30_000);
  return NextResponse.json({
    ok: result.code === 0,
    output: (result.stdout || result.stderr).slice(-4000),
  });
}
