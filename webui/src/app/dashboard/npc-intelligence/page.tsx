'use client';

/**
 * NPC Intelligence: one NPC, many turns, and the memory behind each decision.
 *
 * The forge makes a person in one shot; this workspace watches them live.
 * Each turn shows what the NPC decided, why the rules allowed it, and --
 * the important column -- which memories it recalled before deciding. The
 * world can be nudged (player near / away) to see the tree respond, and a
 * relationship can be recorded to watch the memory tier grow.
 */

import * as React from 'react';
import { Brain } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Memory = { tier: string; text: string; day: number };

type Turn = {
  day: number;
  action: string;
  source: string;
  decision: { action: string; path: string[]; allowed: boolean; reason: string };
  recalled: number;
  memories: Memory[];
  line: string;
  elapsed_ms: number;
};

type Npc = {
  id: string;
  name: string;
  persona: string;
  allowedActions: string[];
  memoryPolicy: { tiers: string[]; max_episodic: number };
  knowledgeScope: { forbidden: string[] };
  relationships: Record<string, string>;
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function NpcIntelligencePage() {
  const [prompt, setPrompt] = React.useState('a merchant with too many secrets');
  const [seed, setSeed] = React.useState(1);
  const [turns, setTurns] = React.useState(5);
  const [npc, setNpc] = React.useState<Npc | null>(null);
  const [transcript, setTranscript] = React.useState<Turn[]>([]);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function play() {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/npc/transcript`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, seed, turns }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setNpc(data.npc);
      setTranscript(data.turns);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'transcript failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Brain className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">NPC Intelligence</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">Who, and for how long?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="npc-prompt">Prompt</Label>
            <Input
              id="npc-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a guard who remembers every face"
            />
          </div>
          <div className="w-24 space-y-1">
            <Label htmlFor="npc-seed">Seed</Label>
            <Input
              id="npc-seed"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value) || 0)}
            />
          </div>
          <div className="w-24 space-y-1">
            <Label htmlFor="npc-turns">Turns</Label>
            <Input
              id="npc-turns"
              type="number"
              min={1}
              max={20}
              value={turns}
              onChange={(e) => setTurns(Number(e.target.value) || 1)}
            />
          </div>
          <Button onClick={play} disabled={busy || !prompt.trim()}>
            Play
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {npc && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">
              {npc.name} -- allowed: {npc.allowedActions.join(', ')}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-1 text-sm">
            <p className="text-muted-foreground">{npc.persona}</p>
            <p className="text-xs text-muted-foreground">
              Memory tiers: {npc.memoryPolicy.tiers.join(', ')} (max {npc.memoryPolicy.max_episodic}{' '}
              episodic) | never knows: {npc.knowledgeScope.forbidden.join(', ')}
            </p>
            {Object.keys(npc.relationships).length > 0 && (
              <p className="text-xs text-muted-foreground">
                Relationships: {Object.entries(npc.relationships).map(([k, v]) => `${k}: ${v}`).join(', ')}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {transcript.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">Transcript</CardTitle>
          </CardHeader>
          <CardContent>
            <ol className="space-y-2 text-sm">
              {transcript.map((turn) => (
                <li key={turn.day} className="rounded-md border p-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-muted-foreground">day {turn.day}</span>
                    <span className="font-medium">{turn.action}</span>
                    <span className="rounded bg-muted px-1.5 text-xs text-muted-foreground">
                      {turn.source}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {turn.decision.allowed ? 'allowed' : 'refused'} -- {turn.decision.reason}
                    </span>
                  </div>
                  {turn.memories.length > 0 && (
                    <ul className="mt-1 space-y-0.5">
                      {turn.memories.map((m, i) => (
                        <li key={i} className="text-xs text-muted-foreground">
                          <span className="rounded bg-muted px-1">{m.tier}</span> {m.text}
                        </li>
                      ))}
                    </ul>
                  )}
                  {turn.line && <p className="mt-1">{turn.line}</p>}
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
