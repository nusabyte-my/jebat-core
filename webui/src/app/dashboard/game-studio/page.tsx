'use client';

/**
 * Game Studio: a prompt in, a validated GameSpec and its anti-slop audit
 * out, then a build on request.
 *
 * The layout follows the plan's studio UX skeleton without the dashboard
 * clutter: one prompt line, the spec on the left, the audit on the right,
 * and the build's playtest verdict underneath -- every number the API
 * returns is shown as returned, nothing is prettified into a score.
 */

import * as React from 'react';
import { Gamepad2, Play, ShieldCheck } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

type Finding = {
  rule: string;
  severity: 'hard' | 'soft';
  evidence: string;
  fix: string;
};

type Audit = {
  hardGate: boolean;
  hard: number;
  soft: number;
  findings: Finding[];
};

type Spec = {
  id: string;
  genre: string;
  engine: string;
  title: string;
  coreLoop: string;
  scenes: { id: string; name: string }[];
  objectives: { id: string; description: string; kind: string }[];
  acceptanceTests: { id: string; check: string; runner: string }[];
};

type CompileResult = { spec: Spec; digest: string; audit: Audit };

type Playtest = {
  ran: boolean;
  won: boolean;
  ticks: number;
  score: number;
  replayable: boolean;
  error: string;
};

type BuildResult = {
  specId: string;
  engine: string;
  digest: string;
  outDir: string;
  files: string[];
  playtest: Playtest;
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function GameStudioPage() {
  const [prompt, setPrompt] = React.useState('a hex strategy game defending a kampung');
  const [engine, setEngine] = React.useState('phaser');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [compiled, setCompiled] = React.useState<CompileResult | null>(null);
  const [built, setBuilt] = React.useState<BuildResult | null>(null);

  async function post<T>(path: string, body: unknown): Promise<T> {
    const res = await fetch(`${API}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
    }
    return data as T;
  }

  async function compile() {
    setBusy(true);
    setError('');
    setBuilt(null);
    try {
      setCompiled(await post<CompileResult>('/api/v1/game/compile', { prompt, engine }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'compile failed');
    } finally {
      setBusy(false);
    }
  }

  async function build() {
    setBusy(true);
    setError('');
    try {
      const outDir = `game-studio-builds/${(compiled?.spec.id ?? 'game')}-${Date.now()}`;
      setBuilt(await post<BuildResult>('/api/v1/game/build', { prompt, engine, out_dir: outDir }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'build failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Gamepad2 className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Game Studio</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">What is the game?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="prompt">Prompt</Label>
            <Input
              id="prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a jump platformer with coins"
            />
          </div>
          <div className="w-40 space-y-1">
            <Label>Engine</Label>
            <Select value={engine} onValueChange={setEngine}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="phaser">Phaser</SelectItem>
                <SelectItem value="godot">Godot</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <Button onClick={compile} disabled={busy || !prompt.trim()}>
            Compile
          </Button>
          <Button variant="outline" onClick={build} disabled={busy || !compiled}>
            <Play className="mr-1 h-4 w-4" />
            Build &amp; play
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {compiled && (
        <Tabs defaultValue="spec">
          <TabsList>
            <TabsTrigger value="spec">Spec</TabsTrigger>
            <TabsTrigger value="audit">
              Audit ({compiled.audit.hard} hard, {compiled.audit.soft} soft)
            </TabsTrigger>
            {built && <TabsTrigger value="playtest">Playtest</TabsTrigger>}
          </TabsList>

          <TabsContent value="spec" className="mt-4">
            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">
                  {compiled.spec.title} -- {compiled.spec.genre} on {compiled.spec.engine}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <p className="text-muted-foreground">{compiled.spec.coreLoop}</p>
                <dl className="grid grid-cols-1 gap-2 md:grid-cols-2">
                  <div>
                    <dt className="text-muted-foreground">Scenes</dt>
                    <dd>{compiled.spec.scenes.map((s) => s.name).join(', ')}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Objectives</dt>
                    <dd>{compiled.spec.objectives.map((o) => o.description).join('; ')}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Acceptance tests</dt>
                    <dd>{compiled.spec.acceptanceTests.map((t) => t.id).join(', ')}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Digest</dt>
                    <dd className="font-mono text-xs">{compiled.digest}</dd>
                  </div>
                </dl>
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="audit" className="mt-4">
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <CardTitle className="text-sm font-medium">Anti-slop audit</CardTitle>
                <span
                  className={
                    compiled.audit.hardGate
                      ? 'flex items-center gap-1 text-xs text-emerald-500'
                      : 'flex items-center gap-1 text-xs text-destructive'
                  }
                >
                  <ShieldCheck className="h-4 w-4" />
                  {compiled.audit.hardGate ? 'hard gate passed' : 'hard gate failed'}
                </span>
              </CardHeader>
              <CardContent>
                {compiled.audit.findings.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No findings.</p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {compiled.audit.findings.map((f, i) => (
                      <li key={i} className="rounded-md border p-2">
                        <div className="flex items-center gap-2">
                          <span
                            className={
                              f.severity === 'hard'
                                ? 'rounded bg-destructive/10 px-1.5 text-xs text-destructive'
                                : 'rounded bg-muted px-1.5 text-xs text-muted-foreground'
                            }
                          >
                            {f.severity}
                          </span>
                          <span className="font-medium">{f.rule}</span>
                        </div>
                        <p className="mt-1 text-muted-foreground">{f.evidence}</p>
                        <p className="mt-1">Fix: {f.fix}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          {built && (
            <TabsContent value="playtest" className="mt-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm font-medium">
                    {built.playtest.ran
                      ? built.playtest.won
                        ? 'Won headlessly'
                        : 'Ran, but did not win'
                      : 'Not played'}
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  <dl className="grid grid-cols-2 gap-2 md:grid-cols-4">
                    <div>
                      <dt className="text-muted-foreground">Ticks</dt>
                      <dd>{built.playtest.ticks}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">Score</dt>
                      <dd>{built.playtest.score}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">Replayable</dt>
                      <dd>{built.playtest.replayable ? 'yes' : 'no'}</dd>
                    </div>
                    <div>
                      <dt className="text-muted-foreground">Files</dt>
                      <dd>{built.files.length}</dd>
                    </div>
                  </dl>
                  {built.playtest.error && (
                    <p className="text-muted-foreground">{built.playtest.error}</p>
                  )}
                  <p className="font-mono text-xs text-muted-foreground">{built.outDir}</p>
                </CardContent>
              </Card>
            </TabsContent>
          )}
        </Tabs>
      )}
    </div>
  );
}
