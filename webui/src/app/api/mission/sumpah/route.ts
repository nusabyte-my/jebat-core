import { NextResponse } from 'next/server';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { RUNS_DIR, readMission } from '@/lib/missions-server';
export const dynamic = 'force-dynamic';

export const runtime = 'nodejs';

interface SumpahBody {
  scope_digest?: string;
  decision?: string;
  note?: string;
}

/** POST /api/mission/sumpah?id=<mission-id> — sign the sumpah for a mission. */
export async function POST(request: Request) {
  const id = new URL(request.url).searchParams.get('id') ?? '';
  if (!/^mission-[A-Za-z0-9_-]+$/.test(id)) {
    return NextResponse.json({ error: 'Unknown mission.' }, { status: 404 });
  }
  let body: SumpahBody;
  try {
    body = (await request.json()) as SumpahBody;
  } catch {
    return NextResponse.json({ error: 'Body must be JSON.' }, { status: 400 });
  }
  const digest = (body.scope_digest ?? '').trim();
  if (!/^[0-9a-fA-F]{16,128}$/.test(digest)) {
    return NextResponse.json(
      { error: 'scope_digest must be a hex fingerprint (16-128 chars).' },
      { status: 400 },
    );
  }
  if (!['approve', 'narrow', 'reject'].includes(body.decision ?? '')) {
    return NextResponse.json({ error: 'decision must be approve, narrow, or reject.' }, { status: 400 });
  }
  const detail = await readMission(id);
  if (!detail) {
    return NextResponse.json({ error: 'Unknown mission.' }, { status: 404 });
  }
  const brief = detail.brief as Record<string, unknown>;
  const approvals = Array.isArray(brief.approvals) ? [...(brief.approvals as unknown[])] : [];
  const entry = {
    scope_digest: digest.toLowerCase(),
    decision: body.decision as string,
    approver: 'webui',
    note: (body.note ?? '').slice(0, 280),
    at: new Date().toISOString(),
  };
  approvals.push(entry);
  brief.approvals = approvals;
  const dir = path.join(RUNS_DIR, id);
  await fs.writeFile(path.join(dir, 'brief.json'), JSON.stringify(brief, null, 2) + '\n', 'utf-8');
  await fs.writeFile(
    path.join(dir, 'sumpah.md'),
    `# Sumpah — ${id}\n\n`
      + `- Scope digest (SHA-256): \`${entry.scope_digest}\`\n`
      + `- Decision: ${entry.decision}\n- Approver: webui\n- At (UTC): ${entry.at}\n`
      + `- Note: ${entry.note || '—'}\n\nTempa starts only with decision=approve on this digest.\n`,
    'utf-8',
  );
  await fs.appendFile(
    path.join(dir, 'trajectory.jsonl'),
    JSON.stringify({
      mission_id: id,
      phase: 'sumpah',
      actor: 'harness',
      action: `sumpah:${entry.decision}`,
      detail: { scope_digest: entry.scope_digest },
      at: entry.at,
      duration_ms: null,
      harness_version: (brief.harness_version as string | undefined) ?? '2.0.0',
    }) + '\n',
    'utf-8',
  );
  return NextResponse.json({ mission_id: id, approval: entry });
}
