'use client';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

import * as React from 'react';
import { useRouter } from 'next/navigation';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { useAuth } from '@/lib/auth-provider';
import { cn } from '@/lib/utils';
import { Swords, ScrollText, ShieldCheck, Activity, Play, Copy, Check } from 'lucide-react';

interface Scenario {
  id: string;
  title: string;
  detail: string;
  target_type: string;
  default_target: string;
  mode: string;
  visibility: string;
  expected: string[];
}

interface RunSummary {
  mission_id: string;
  scenario?: string;
  target?: string;
  authority?: string;
  status: string;
  expected: string[];
  hasTrajectory: boolean;
  sealed: boolean;
}

interface TrajectoryEvent {
  at?: string;
  phase?: string;
  actor?: string;
  action?: string;
  detail?: unknown;
}

interface MissionDetail {
  mission_id: string;
  brief: Record<string, unknown>;
  missionMd: string | null;
  trajectory: TrajectoryEvent[];
  mohor: string | null;
}

export default function MissionsPage() {
  const router = useRouter();
  const { isAuthenticated, isLoading } = useAuth();
  const [scenarios, setScenarios] = React.useState<Scenario[]>([]);
  const [runs, setRuns] = React.useState<RunSummary[]>([]);
  const [selected, setSelected] = React.useState<MissionDetail | null>(null);
  const [report, setReport] = React.useState<string | null>(null);
  const [evalStatus, setEvalStatus] = React.useState<{ ok: boolean; output: string } | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [copied, setCopied] = React.useState(false);

  const [scenarioId, setScenarioId] = React.useState('custom');
  const [path, setPath] = React.useState('');
  const [objective, setObjective] = React.useState('');
  const [recommended, setRecommended] = React.useState(true);
  const [targetType, setTargetType] = React.useState<'website' | 'github'>('website');
  const [target, setTarget] = React.useState('http://127.0.0.1:3100');
  const [authority, setAuthority] = React.useState<'owned' | 'explicit'>('owned');
  const [dryRun, setDryRun] = React.useState(false);

  React.useEffect(() => {
    // The store hydrates from localStorage after the first render: redirecting
    // before that bounces every logged-in visit to /login.
    if (!isLoading && !isAuthenticated) router.replace('/login');
  }, [isAuthenticated, isLoading, router]);

  const refresh = React.useCallback(async () => {
    try {
      const [sc, rn, ev] = await Promise.all([
        api.get<{ scenarios: Scenario[] }>('/api/scenarios'),
        api.get<{ missions: RunSummary[] }>('/api/missions'),
        api.get<{ ok: boolean; output: string }>('/api/eval'),
      ]);
      setScenarios(sc.scenarios);
      setRuns(rn.missions);
      setEvalStatus({ ok: ev.ok, output: ev.output });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load missions.');
    }
  }, []);

  React.useEffect(() => {
    void refresh();
  }, [refresh]);

  const openMission = React.useCallback(async (id: string, silent = false) => {
    if (!silent) {
      setBusy(true);
      setError('');
      setReport(null);
    }
    try {
      const detail = await api.get<MissionDetail>(`/api/mission?id=${encodeURIComponent(id)}`);
      setSelected(detail);
    } catch (err) {
      if (!silent) setError(err instanceof Error ? err.message : 'Failed to open mission.');
    } finally {
      if (!silent) setBusy(false);
    }
  }, []);

  const [digest, setDigest] = React.useState('');
  const [decision, setDecision] = React.useState<'approve' | 'narrow' | 'reject'>('approve');

  async function signSumpah() {
    if (!selected) return;
    setBusy(true);
    setError('');
    try {
      await api.post(`/api/mission/sumpah?id=${encodeURIComponent(selected.mission_id)}`, {
        scope_digest: digest.trim(),
        decision,
      });
      setDigest('');
      await openMission(selected.mission_id, true);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sumpah failed.');
    } finally {
      setBusy(false);
    }
  }

  React.useEffect(() => {
    if (!selected || selected.mohor) return;
    const timer = window.setInterval(() => {
      void openMission(selected.mission_id, true);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [selected?.mission_id, selected?.mohor, openMission]);

  async function contract() {
    setBusy(true);
    setError('');
    try {
      const body: Record<string, unknown> = {
        path,
        authority,
        dryRun,
        targetType,
        target,
      };
      if (scenarioId === 'custom') {
        body.mode = 'custom';
        body.recommended = recommended;
        if (objective.trim()) body.objective = objective.trim();
      } else {
        body.mode = 'scenario';
        body.scenario = scenarioId;
      }
      const res = await api.post<{ mission_id?: string; brief?: Record<string, unknown>; output?: string; error?: string }>(
        '/api/missions',
        body,
      );
      if (res.mission_id) await openMission(res.mission_id);
      else setReport(res.output ?? 'Dry run complete — nothing written.');
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Contract failed.');
    } finally {
      setBusy(false);
    }
  }

  async function loadReport() {
    if (!selected) return;
    try {
      const res = await api.get<{ markdown: string }>(`/api/mission/report?id=${encodeURIComponent(selected.mission_id)}`);
      setReport(res.markdown);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Report failed.');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold flex items-center gap-2">
            <Swords className="h-7 w-7" /> Missions
          </h1>
          <p className="text-muted-foreground">
            Intake first, mission after — contracts, trajectory, sumpah, Cap Mohor.
          </p>
        </div>
        {evalStatus && (
          <span className={cn('text-xs font-mono px-2 py-1 rounded border', evalStatus.ok ? 'text-green-700 border-green-300' : 'text-red-700 border-red-300')}>
            harness {evalStatus.ok ? 'PASS' : 'FAIL'}
          </span>
        )}
      </div>

      {error && (
        <Card className="border-red-300">
          <CardContent className="pt-4 text-sm text-red-700">{error}</CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ScrollText className="h-5 w-5" /> New mission
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Scenario</Label>
              <Select value={scenarioId} onValueChange={setScenarioId}>
                <SelectTrigger>
                  <SelectValue placeholder="Pick a scenario or go custom" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="custom">Custom (free objective)</SelectItem>
                  {scenarios.map((s) => (
                    <SelectItem key={s.id} value={s.id}>
                      {s.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Project path</Label>
              <Input placeholder="Leave empty for the workspace root" value={path} onChange={(e) => setPath(e.target.value)} />
            </div>
            {scenarioId === 'custom' && (
              <div className="space-y-2">
                <Label>Objective</Label>
                <Textarea
                  value={objective}
                  onChange={(e) => setObjective(e.target.value)}
                  placeholder="Or tick recommended below"
                  rows={3}
                />
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={recommended} onChange={(e) => setRecommended(e.target.checked)} />
                  Recommended best-practice loop
                </label>
              </div>
            )}
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label>Target type</Label>
                <Select value={targetType} onValueChange={(v) => setTargetType(v as 'website' | 'github')}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="website">Website</SelectItem>
                    <SelectItem value="github">GitHub</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label>Authority</Label>
                <Select value={authority} onValueChange={(v) => setAuthority(v as 'owned' | 'explicit')}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="owned">Owned</SelectItem>
                    <SelectItem value="explicit">Explicit scope</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="space-y-2">
              <Label>Target URL</Label>
              <Input value={target} onChange={(e) => setTarget(e.target.value)} />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
              Dry run (preview, write nothing)
            </label>
            <Button onClick={() => void contract()} disabled={busy} className="w-full">
              <Play className="h-4 w-4 mr-2" /> {dryRun ? 'Preview contract' : 'Contract mission'}
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Activity className="h-5 w-5" /> Runs ({runs.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 max-h-[520px] overflow-y-auto">
            {runs.length === 0 && <p className="text-sm text-muted-foreground">No missions yet — contract the first one.</p>}
            {runs.map((run) => (
              <button
                key={run.mission_id}
                type="button"
                onClick={() => void openMission(run.mission_id)}
                className={cn(
                  'w-full text-left rounded-lg border p-3 hover:border-foreground/40 transition-colors',
                  selected?.mission_id === run.mission_id && 'border-foreground',
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <code className="text-xs truncate">{run.mission_id}</code>
                  {run.sealed && <ShieldCheck className="h-4 w-4 text-green-700 flex-none" />}
                </div>
                <p className="text-xs text-muted-foreground truncate mt-1">
                  {[run.scenario, run.target, run.authority].filter(Boolean).join(' · ')}
                </p>
              </button>
            ))}
          </CardContent>
        </Card>
      </div>

      {selected && (
        <Card>
          <CardHeader>
            <CardTitle className="text-lg break-all">{selected.mission_id}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid sm:grid-cols-2 gap-2 text-sm">
              <div><span className="text-muted-foreground">Objective: </span>{String(selected.brief.objective ?? '')}</div>
              <div><span className="text-muted-foreground">Target: </span><code>{String(selected.brief.target ?? '')}</code></div>
              <div><span className="text-muted-foreground">Authority: </span>{String(selected.brief.authority ?? '')}</div>
              <div><span className="text-muted-foreground">Status: </span>{String(selected.brief.status ?? '')}</div>
            </div>
            {(selected.brief.expected as string[] | undefined)?.length ? (
              <div className="text-sm">
                <p className="font-medium mb-1">EXPECT</p>
                <ul className="list-disc pl-5 space-y-1">
                  {(selected.brief.expected as string[]).map((kind) => (
                    <li key={kind}><code>{kind}</code>: observed → repaired → validated</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <div>
              <p className="font-medium text-sm mb-1">Trajectory ({selected.trajectory.length} spans)</p>
              {selected.trajectory.length === 0 ? (
                <p className="text-sm text-muted-foreground">No spans yet — the run has not acted.</p>
              ) : (
                <div className="rounded-lg border overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-muted-foreground border-b">
                        <th className="p-2">Phase</th>
                        <th className="p-2">Actor</th>
                        <th className="p-2">Action</th>
                        <th className="p-2">At</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selected.trajectory.map((event, i) => (
                        <tr key={i} className="border-b last:border-0">
                          <td className="p-2 font-mono">{String(event.phase ?? '')}</td>
                          <td className="p-2 font-mono">{String(event.actor ?? '')}</td>
                          <td className="p-2 font-mono">{String(event.action ?? '')}</td>
                          <td className="p-2 font-mono whitespace-nowrap">{String(event.at ?? '').slice(11, 19)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div>
              <p className="font-medium text-sm mb-1">Sumpah — approvals</p>
              {((selected.brief.approvals as Array<Record<string, unknown>> | undefined) ?? []).length === 0 ? (
                <p className="text-sm text-muted-foreground mb-2">No sumpah recorded — tempa is locked until a scope digest is signed.</p>
              ) : (
                <ul className="text-sm space-y-1 mb-2">
                  {((selected.brief.approvals as Array<Record<string, unknown>>) ?? []).map((a, i) => (
                    <li key={i}>
                      <code className="text-xs">{String(a.scope_digest ?? '').slice(0, 12)}…</code>{' '}
                      {String(a.decision ?? '')} · {String(a.at ?? '').slice(0, 19).replace('T', ' ')}
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex flex-wrap gap-2 items-end">
                <div className="space-y-1">
                  <Label htmlFor="scope-digest">Scope digest (hex)</Label>
                  <Input id="scope-digest" placeholder="sha256…" value={digest} onChange={(e) => setDigest(e.target.value)} className="w-64 font-mono" />
                </div>
                <div className="space-y-1">
                  <Label>Decision</Label>
                  <Select value={decision} onValueChange={(v) => setDecision(v as 'approve' | 'narrow' | 'reject')}>
                    <SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="approve">Approve</SelectItem>
                      <SelectItem value="narrow">Narrow</SelectItem>
                      <SelectItem value="reject">Reject</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <Button onClick={() => void signSumpah()} disabled={busy || !digest.trim()}>
                  <ShieldCheck className="h-4 w-4 mr-2" /> Sign sumpah
                </Button>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => void loadReport()}>
                <ScrollText className="h-4 w-4 mr-2" /> Full report
              </Button>
              <Button
                variant="outline"
                onClick={() => {
                  void navigator.clipboard.writeText(JSON.stringify(selected.brief, null, 2));
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 2000);
                }}
              >
                {copied ? <Check className="h-4 w-4 mr-2" /> : <Copy className="h-4 w-4 mr-2" />}
                {copied ? 'Copied' : 'Copy brief'}
              </Button>
            </div>
            {selected.mohor ? (
              <div>
                <p className="font-medium text-sm mb-1 flex items-center gap-1">
                  <ShieldCheck className="h-4 w-4 text-green-700" /> Cap Mohor
                </p>
                <pre className="text-xs whitespace-pre-wrap rounded-lg border p-3 bg-muted/40">{selected.mohor}</pre>
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">Mohor not sealed yet — tempa requires angkat sumpah first.</p>
            )}
          </CardContent>
        </Card>
      )}

      {report && (
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Mission report</CardTitle>
          </CardHeader>
          <CardContent>
            <pre className="text-xs whitespace-pre-wrap rounded-lg border p-3 bg-muted/40 max-h-[480px] overflow-y-auto">{report}</pre>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
