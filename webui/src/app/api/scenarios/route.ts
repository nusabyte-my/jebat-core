import { NextResponse } from 'next/server';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { SOL_ROOT } from '@/lib/missions-server';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

interface ScenarioPlugin {
  id: string;
  title: string;
  detail: string;
  target_type: string;
  default_target: string;
  mode: string;
  visibility: string;
  expected: string[];
}

const REQUIRED = ['id', 'title', 'detail', 'target_type', 'mode', 'visibility', 'expected'];

export async function GET() {
  try {
    const dir = path.join(SOL_ROOT, 'scenarios');
    const files = (await fs.readdir(dir)).filter((f) => f.endsWith('.json')).sort();
    const scenarios: ScenarioPlugin[] = [];
    for (const file of files) {
      try {
        const data = JSON.parse(await fs.readFile(path.join(dir, file), 'utf-8'));
        if (REQUIRED.every((k) => k in data) && Array.isArray(data.expected)) {
          scenarios.push(data as ScenarioPlugin);
        }
      } catch {
        // Skip unreadable plugins; eval.py reports harness health.
      }
    }
    return NextResponse.json({ scenarios });
  } catch (error) {
    return NextResponse.json(
      { error: `Scenario plugins unavailable: ${error instanceof Error ? error.message : 'unknown'}` },
      { status: 500 },
    );
  }
}
