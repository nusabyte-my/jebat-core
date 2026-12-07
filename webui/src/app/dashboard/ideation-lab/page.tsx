'use client';

/**
 * Ideation Lab: one prompt, several directions, and a way to keep one.
 *
 * Each idea card shows the four things that make it a direction rather than
 * a vibe: its genre, its hook, the mechanic it remixes, and its scope
 * budget. "Pick" hands the idea back to the compiler -- the idea is only a
 * proposal until it becomes a GameSpec.
 */

import * as React from 'react';
import { Lightbulb } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Idea = {
  title: string;
  genre: string;
  hook: string;
  mechanic: string;
  modifier: string;
  coreLoop: string;
  scope: string;
  tags: string[];
};

type Spec = { id: string; genre: string; title: string; coreLoop: string };

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function IdeationLabPage() {
  const [prompt, setPrompt] = React.useState('a cozy farming game with a dark secret');
  const [seed, setSeed] = React.useState(0);
  const [n, setN] = React.useState(3);
  const [list, setList] = React.useState<Idea[]>([]);
  const [picked, setPicked] = React.useState<Spec | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function generate(nextSeed = seed) {
    setBusy(true);
    setError('');
    setPicked(null);
    try {
      const res = await fetch(`${API}/api/v1/game/ideas`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, n, seed: nextSeed }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setList(data.ideas);
      setSeed(nextSeed);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'ideation failed');
    } finally {
      setBusy(false);
    }
  }

  async function pickIdea(idea: Idea) {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/compile`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: idea.coreLoop, genre: idea.genre }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setPicked(data.spec);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'pick failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Lightbulb className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Ideation Lab</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">What are we making?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="idea-prompt">Prompt</Label>
            <Input
              id="idea-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a cozy farming game with a dark secret"
            />
          </div>
          <div className="w-20 space-y-1">
            <Label htmlFor="idea-n">Ideas</Label>
            <Input
              id="idea-n"
              type="number"
              min={1}
              max={10}
              value={n}
              onChange={(e) => setN(Number(e.target.value) || 1)}
            />
          </div>
          <div className="w-24 space-y-1">
            <Label htmlFor="idea-seed">Seed</Label>
            <Input
              id="idea-seed"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value) || 0)}
            />
          </div>
          <Button variant="outline" onClick={() => generate(seed + 1)} disabled={busy}>
            Shuffle
          </Button>
          <Button onClick={() => generate()} disabled={busy || !prompt.trim()}>
            Generate
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {list.length > 0 && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {list.map((idea, i) => (
            <Card key={i} className="flex flex-col">
              <CardHeader>
                <CardTitle className="text-sm font-medium">{idea.title}</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-1 flex-col justify-between gap-3 text-sm">
                <div className="space-y-2">
                  <p className="text-muted-foreground">{idea.coreLoop}</p>
                  <dl className="space-y-1 text-xs">
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Hook</dt>
                      <dd>{idea.hook}</dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Remix</dt>
                      <dd>
                        {idea.mechanic} {idea.modifier}
                      </dd>
                    </div>
                    <div className="flex gap-2">
                      <dt className="text-muted-foreground">Scope</dt>
                      <dd>{idea.scope}</dd>
                    </div>
                  </dl>
                </div>
                <Button variant="outline" size="sm" onClick={() => pickIdea(idea)} disabled={busy}>
                  Pick
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {picked && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">Picked: {picked.title}</CardTitle>
          </CardHeader>
          <CardContent className="text-sm">
            <p className="text-muted-foreground">{picked.coreLoop}</p>
            <p className="mt-1 font-mono text-xs text-muted-foreground">
              {picked.id} -- {picked.genre}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
