import { NextResponse } from 'next/server';
import { readRegistry, runPython, readMission, SOL_ROOT } from '@/lib/missions-server';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

interface ContractBody {
  mode?: 'custom' | 'scenario';
  scenario?: string;
  path?: string;
  objective?: string;
  recommended?: boolean;
  targetType?: 'website' | 'github';
  target?: string;
  visibility?: 'public' | 'private' | 'unknown';
  tokenPresent?: boolean;
  authority?: 'owned' | 'explicit' | 'none';
  dryRun?: boolean;
}

export async function GET() {
  const registry = await readRegistry();
  const missions = [];
  for (const entry of registry.slice(0, 50)) {
    const detail = await readMission(entry.mission_id);
    missions.push({
      ...entry,
      status: (detail?.brief.status as string | undefined) ?? 'unknown',
      expected: (detail?.brief.expected as string[] | undefined) ?? [],
      hasTrajectory: (detail?.trajectory.length ?? 0) > 0,
      sealed: !!detail?.mohor,
    });
  }
  return NextResponse.json({ missions });
}

export async function POST(request: Request) {
  let body: ContractBody;
  try {
    body = (await request.json()) as ContractBody;
  } catch {
    return NextResponse.json({ error: 'Body must be JSON.' }, { status: 400 });
  }

  // Fail-closed harness: refuse new missions while the self-check fails.
  const health = await runPython(['eval.py'], 30_000);
  if (health.code !== 0) {
    return NextResponse.json(
      { error: 'Harness self-check is failing — fix runs before contracting new missions.', detail: health.stdout.slice(-2000) },
      { status: 422 },
    );
  }

  const args = ['intake.py', '--non-interactive'];
  if (body.mode === 'scenario') {
    args[0] = 'scenarios.py';
    if (!body.scenario) {
      return NextResponse.json({ error: 'scenario id is required in scenario mode.' }, { status: 400 });
    }
    args.push('--scenario', body.scenario);
  }
  // Intake requires a real directory: an empty field means the workspace root,
  // not a path of '' (which intake rejects with "not a directory").
  args.push('--path', body.path || process.env.PENDEKAR_ROOT || SOL_ROOT);
  if (body.recommended) args.push('--recommended');
  else if (body.objective) args.push('--objective', body.objective);
  if (body.targetType) args.push('--target-type', body.targetType);
  if (body.target) args.push('--target', body.target);
  if (body.visibility) args.push('--visibility', body.visibility);
  if (body.tokenPresent) args.push('--token-present');
  if (body.authority) args.push('--authority', body.authority);
  if (body.dryRun) args.push('--dry-run');

  const result = await runPython(args);
  if (result.code !== 0) {
    const reason = (result.stderr || result.stdout).trim().split('\n').pop() || 'Intake refused the mission.';
    return NextResponse.json({ error: reason.replace(/^INTAKE REJECTED:\s*/, ''), detail: result.stdout.slice(-2000) }, { status: 422 });
  }

  const match = result.stdout.match(/CONTRACTED:\s*(\S+)/);
  if (body.dryRun || !match) {
    return NextResponse.json({ dryRun: !!body.dryRun, output: result.stdout.slice(-4000) });
  }
  const missionId = match[1].split(/[\\/]/).pop() ?? '';
  const detail = await readMission(missionId);
  if (!detail) {
    return NextResponse.json({ error: 'Mission contracted but unreadable.', output: result.stdout.slice(-2000) }, { status: 500 });
  }
  return NextResponse.json({ mission_id: missionId, brief: detail.brief });
}
