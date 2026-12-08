import { execFile } from 'node:child_process';
import { promises as fs } from 'node:fs';
import path from 'node:path';

export const SOL_ROOT =
  process.env.PENDEKAR_ROOT ??
  path.resolve(process.cwd(), '..', 'solutions', 'pendekar-mission');

export const RUNS_DIR = path.join(SOL_ROOT, 'workspace', 'runs');

const PYTHON = process.env.PYTHON_BIN ?? 'python';

export interface RunResult {
  code: number;
  stdout: string;
  stderr: string;
}

export function runPython(args: string[], timeoutMs = 55_000): Promise<RunResult> {
  const { promise, resolve } = Promise.withResolvers<RunResult>();
  execFile(
    PYTHON,
    args,
    { cwd: SOL_ROOT, timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024, windowsHide: true },
    (error, stdout, stderr) => {
      const code =
        typeof error?.code === 'number'
          ? error.code
          : error
            ? 1
            : 0;
      resolve({ code, stdout: String(stdout ?? ''), stderr: String(stderr ?? '') });
    },
  );
  return promise;
}
export interface RegistryEntry {
  mission_id: string;
  ts?: string;
  scenario?: string;
  target?: string;
  authority?: string;
}

export async function readRegistry(): Promise<RegistryEntry[]> {
  try {
    const text = await fs.readFile(path.join(RUNS_DIR, 'registry.jsonl'), 'utf-8');
    return text
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        try {
          return JSON.parse(line) as RegistryEntry;
        } catch {
          return null;
        }
      })
      .filter((entry): entry is RegistryEntry => entry !== null && !!entry.mission_id)
      .reverse();
  } catch {
    return [];
  }
}

export interface MissionDetail {
  brief: Record<string, unknown>;
  missionMd: string | null;
  trajectory: Record<string, unknown>[];
  mohor: string | null;
}

export async function readMission(id: string): Promise<MissionDetail | null> {
  if (!/^mission-[A-Za-z0-9_-]+$/.test(id)) return null;
  const dir = path.join(RUNS_DIR, id);
  try {
    const brief = JSON.parse(await fs.readFile(path.join(dir, 'brief.json'), 'utf-8'));
    const missionMd = await fs.readFile(path.join(dir, 'mission.md'), 'utf-8').catch(() => null);
    const mohor = await fs.readFile(path.join(dir, 'cap-mohor.md'), 'utf-8').catch(() => null);
    let trajectory: Record<string, unknown>[] = [];
    try {
      const raw = await fs.readFile(path.join(dir, 'trajectory.jsonl'), 'utf-8');
      trajectory = raw
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => {
          try {
            return JSON.parse(line) as Record<string, unknown>;
          } catch {
            return null;
          }
        })
        .filter((entry): entry is Record<string, unknown> => entry !== null);
    } catch {
      trajectory = [];
    }
    return { brief, missionMd, trajectory, mohor };
  } catch {
    return null;
  }
}
