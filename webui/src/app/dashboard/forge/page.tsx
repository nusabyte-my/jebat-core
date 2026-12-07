'use client';

/**
 * Character & NPC Forge: a prompt in, a seeded character and NPC out, then
 * the NPC's first decisions played against a sample world.
 *
 * Everything is deterministic for a prompt and seed, so the seed is a
 * first-class control: the same seed always forges the same person, and
 * changing it is how you browse variations. Nothing here calls a model --
 * the forge is the seeded generator, and the stats it shows are the
 * generator's real numbers.
 */

import * as React from 'react';
import { Dices, UserRound } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

type Character = {
  id: string;
  archetype: string;
  silhouette: string;
  palette: string[];
  outfit: string;
  rig: string;
  animations: string[];
  stats: Record<string, number>;
  skills: string[];
  faction: string;
  voice: string;
};

type TreeNode = {
  id: string;
  kind: string;
  value: string;
  children: TreeNode[];
};

type Npc = {
  id: string;
  name: string;
  persona: string;
  goals: string[];
  schedule: string[];
  knowledgeScope: { factions: string[]; topics: string[]; forbidden: string[] };
  memoryPolicy: { tiers: string[]; expiry_days: Record<string, number>; max_episodic: number };
  allowedActions: string[];
  behaviourTree: TreeNode[];
};

type Event = {
  npc: string;
  action: string;
  source: string;
  decision: { action: string; path: string[]; allowed: boolean; reason: string };
  recalled: number;
  line: string;
  elapsed_ms: number;
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

function Tree({ node, depth }: { node: TreeNode; depth: number }) {
  return (
    <div style={{ marginLeft: depth * 12 }} className="font-mono text-xs">
      <span className="text-muted-foreground">{node.kind}</span> {node.id}
      {node.value ? `: ${node.value}` : ''}
      {node.children.map((child) => (
        <Tree key={child.id} node={child} depth={depth + 1} />
      ))}
    </div>
  );
}

export default function ForgePage() {
  const [prompt, setPrompt] = React.useState('a merchant with too many secrets');
  const [seed, setSeed] = React.useState(0);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [character, setCharacter] = React.useState<Character | null>(null);
  const [npc, setNpc] = React.useState<Npc | null>(null);
  const [events, setEvents] = React.useState<Event[]>([]);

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

  async function forge() {
    setBusy(true);
    setError('');
    try {
      const [c, n] = await Promise.all([
        post<{ character: Character }>('/api/v1/game/character', { prompt, seed }),
        post<{ npc: Npc; events: Event[] }>('/api/v1/game/npc', { prompt, seed, ticks: 4 }),
      ]);
      setCharacter(c.character);
      setNpc(n.npc);
      setEvents(n.events);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'forge failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <UserRound className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Character &amp; NPC Forge</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">Who are they?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="forge-prompt">Prompt</Label>
            <Input
              id="forge-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a wise mentor who guards the old library"
            />
          </div>
          <div className="w-28 space-y-1">
            <Label htmlFor="forge-seed">Seed</Label>
            <Input
              id="forge-seed"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value) || 0)}
            />
          </div>
          <Button variant="outline" onClick={() => setSeed((s) => s + 1)} disabled={busy}>
            <Dices className="mr-1 h-4 w-4" />
            Reroll
          </Button>
          <Button onClick={forge} disabled={busy || !prompt.trim()}>
            Forge
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {(character || npc) && (
        <Tabs defaultValue="character">
          <TabsList>
            <TabsTrigger value="character">Character</TabsTrigger>
            <TabsTrigger value="npc">NPC</TabsTrigger>
            <TabsTrigger value="runtime">Runtime ({events.length})</TabsTrigger>
          </TabsList>

          <TabsContent value="character" className="mt-4">
            {character && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm font-medium">
                    {character.id} -- {character.archetype} of the {character.faction}
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <p className="text-muted-foreground">{character.silhouette}</p>
                  <div className="flex items-center gap-1">
                    {character.palette.map((color) => (
                      <span
                        key={color}
                        title={color}
                        className="inline-block h-6 w-10 rounded border"
                        style={{ background: color }}
                      />
                    ))}
                    <span className="ml-2 font-mono text-xs text-muted-foreground">
                      {character.palette.join(' ')}
                    </span>
                  </div>
                  <dl className="grid grid-cols-2 gap-2 md:grid-cols-4">
                    {Object.entries(character.stats).map(([stat, value]) => (
                      <div key={stat}>
                        <dt className="text-muted-foreground">{stat}</dt>
                        <dd>
                          {value}
                          <span className="ml-1 inline-block h-1.5 rounded bg-primary" style={{ width: `${value}%` }} />
                        </dd>
                      </div>
                    ))}
                  </dl>
                  <p>
                    <span className="text-muted-foreground">Skills:</span> {character.skills.join(', ')}
                  </p>
                  <p>
                    <span className="text-muted-foreground">Animations:</span>{' '}
                    {character.animations.join(', ')} | <span className="text-muted-foreground">Voice:</span>{' '}
                    {character.voice} | <span className="text-muted-foreground">Rig:</span> {character.rig}
                  </p>
                  <p>
                    <span className="text-muted-foreground">Outfit:</span> {character.outfit}
                  </p>
                </CardContent>
              </Card>
            )}
          </TabsContent>

          <TabsContent value="npc" className="mt-4">
            {npc && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm font-medium">{npc.name}</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <p className="text-muted-foreground">{npc.persona}</p>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div>
                      <p className="text-muted-foreground">Allowed actions</p>
                      <p>{npc.allowedActions.join(', ')}</p>
                    </div>
                    <div>
                      <p className="text-muted-foreground">Memory tiers</p>
                      <p>
                        {npc.memoryPolicy.tiers.join(', ')} (max {npc.memoryPolicy.max_episodic} episodic)
                      </p>
                    </div>
                    <div>
                      <p className="text-muted-foreground">Knows</p>
                      <p>{npc.knowledgeScope.topics.join(', ')}</p>
                    </div>
                    <div>
                      <p className="text-muted-foreground">Never knows</p>
                      <p>{npc.knowledgeScope.forbidden.join(', ')}</p>
                    </div>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Schedule</p>
                    <p>{npc.schedule.join(' | ')}</p>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Behaviour tree</p>
                    <div className="rounded-md border p-2">
                      {npc.behaviourTree.map((root) => (
                        <Tree key={root.id} node={root} depth={0} />
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>
            )}
          </TabsContent>

          <TabsContent value="runtime" className="mt-4">
            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">First decisions</CardTitle>
              </CardHeader>
              <CardContent>
                <ol className="space-y-2 text-sm">
                  {events.map((event, i) => (
                    <li key={i} className="rounded-md border p-2">
                      <div className="flex items-center gap-2">
                        <span className="font-medium">{event.action}</span>
                        <span className="rounded bg-muted px-1.5 text-xs text-muted-foreground">
                          {event.source}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {event.decision.allowed ? 'allowed' : 'refused'} -- {event.decision.reason}
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        path: {event.decision.path.join(' > ')} | recalled: {event.recalled} |{' '}
                        {event.elapsed_ms} ms
                      </p>
                      {event.line && <p className="mt-1">{event.line}</p>}
                    </li>
                  ))}
                </ol>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
