'use client';

/**
 * World Builder: a seed in, a world out.
 *
 * The map is the API's own ASCII render, shown in a monospace block -- the
 * honest picture of the data (one biome per tile) rather than a drawing
 * that pretends to more. The seed is the only control that matters: the
 * same seed always builds the same world, so browsing is rerolling.
 */

import * as React from 'react';
import { Dices, Globe } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Region = {
  id: string;
  name: string;
  center: [number, number];
  biome: string;
  faction: string;
  spawnRule: string;
};

type World = {
  seed: number;
  width: number;
  height: number;
  regions: Region[];
  navigation: { biome: string; modes: string[]; cost: number }[];
  factions: string[];
  spawnRules: string[];
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function WorldBuilderPage() {
  const [seed, setSeed] = React.useState(7);
  const [prompt, setPrompt] = React.useState('a swamp kingdom at the edge of the sea');
  const [world, setWorld] = React.useState<World | null>(null);
  const [map, setMap] = React.useState('');
  const [digest, setDigest] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function build(nextSeed = seed) {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/world`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ seed: nextSeed, prompt }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setWorld(data.world);
      setMap(data.map);
      setDigest(data.digest);
      setSeed(nextSeed);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'build failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Globe className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">World Builder</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">What kind of world?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="world-prompt">Theme</Label>
            <Input
              id="world-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a swamp kingdom at the edge of the sea"
            />
          </div>
          <div className="w-28 space-y-1">
            <Label htmlFor="world-seed">Seed</Label>
            <Input
              id="world-seed"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value) || 0)}
            />
          </div>
          <Button variant="outline" onClick={() => build(seed + 1)} disabled={busy}>
            <Dices className="mr-1 h-4 w-4" />
            Reroll
          </Button>
          <Button onClick={() => build()} disabled={busy}>
            Build
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {world && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <Card className="xl:col-span-2">
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-sm font-medium">
                {world.width}x{world.height} -- seed {world.seed}
              </CardTitle>
              <span className="font-mono text-xs text-muted-foreground">{digest}</span>
            </CardHeader>
            <CardContent>
              <pre className="overflow-x-auto rounded-md border bg-muted/40 p-3 text-xs leading-4">
                {map}
              </pre>
              <p className="mt-2 text-xs text-muted-foreground">
                Each tile is its nearest region&apos;s biome; a number marks a region&apos;s center, ! an event.
              </p>
            </CardContent>
          </Card>

          <div className="space-y-4">
            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">Regions</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-2 text-sm">
                  {world.regions.map((region, i) => (
                    <li key={region.id} className="rounded-md border p-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-muted-foreground">{i + 1}</span>
                        <span className="font-medium">{region.name}</span>
                        <span className="rounded bg-muted px-1.5 text-xs">{region.biome}</span>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {region.faction} -- {region.spawnRule} at ({region.center[0]}, {region.center[1]})
                      </p>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">Navigation</CardTitle>
              </CardHeader>
              <CardContent>
                <dl className="grid grid-cols-2 gap-2 text-sm">
                  {world.navigation.map((rule) => (
                    <div key={rule.biome}>
                      <dt className="text-muted-foreground">{rule.biome}</dt>
                      <dd>
                        {rule.modes.join('/')} -- cost {rule.cost}
                      </dd>
                    </div>
                  ))}
                </dl>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
