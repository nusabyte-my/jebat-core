'use client';

/**
 * Playtest Arena: one game, many seeds, every run played.
 *
 * The grid is the point -- a table of seeds with won / ticks / score /
 * replayable per row, so a bad seed reads at a glance instead of hiding
 * behind one lucky playthrough. Seeding is the only control: the same
 * seed always plays the same run, so a row is reproducible by its number.
 */

import * as React from 'react';
import { Swords } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Row = {
  seed: number;
  digest: string;
  ran: boolean;
  won: boolean;
  ticks: number;
  score: number;
  replayable: boolean;
  error: string;
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function ArenaPage() {
  const [prompt, setPrompt] = React.useState('a jump platformer with coins');
  const [seeds, setSeeds] = React.useState('1, 2, 3, 4, 5, 6');
  const [rows, setRows] = React.useState<Row[]>([]);
  const [summary, setSummary] = React.useState<{ won: number; played: number } | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function play() {
    setBusy(true);
    setError('');
    try {
      const parsed = seeds
        .split(',')
        .map((s) => Number(s.trim()))
        .filter((n) => Number.isInteger(n) && n >= 0);
      const res = await fetch(`${API}/api/v1/game/arena`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, seeds: parsed }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setRows(data.rows);
      setSummary({ won: data.won, played: data.played });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'arena failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Swords className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Playtest Arena</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">What should we play?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="arena-prompt">Prompt</Label>
            <Input
              id="arena-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a jump platformer with coins"
            />
          </div>
          <div className="w-64 space-y-1">
            <Label htmlFor="arena-seeds">Seeds</Label>
            <Input
              id="arena-seeds"
              value={seeds}
              onChange={(e) => setSeeds(e.target.value)}
              placeholder="1, 2, 3"
            />
          </div>
          <Button onClick={play} disabled={busy || !prompt.trim()}>
            Play all
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {summary && (
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-sm font-medium">
              {summary.won} of {summary.played} seeds won
            </CardTitle>
          </CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-muted-foreground">
                  <th className="py-1 pr-3 font-medium">Seed</th>
                  <th className="py-1 pr-3 font-medium">Won</th>
                  <th className="py-1 pr-3 font-medium">Ticks</th>
                  <th className="py-1 pr-3 font-medium">Score</th>
                  <th className="py-1 pr-3 font-medium">Replayable</th>
                  <th className="py-1 font-medium">Digest</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.seed} className="border-b last:border-0">
                    <td className="py-1 pr-3 font-mono">{row.seed}</td>
                    <td className="py-1 pr-3">
                      <span
                        className={
                          row.won ? 'text-emerald-500' : row.ran ? 'text-destructive' : 'text-muted-foreground'
                        }
                      >
                        {row.won ? 'won' : row.ran ? 'lost' : 'not played'}
                      </span>
                    </td>
                    <td className="py-1 pr-3">{row.ran ? row.ticks : '--'}</td>
                    <td className="py-1 pr-3">{row.ran ? row.score : '--'}</td>
                    <td className="py-1 pr-3">{row.ran ? (row.replayable ? 'yes' : 'no') : '--'}</td>
                    <td className="py-1 font-mono text-xs text-muted-foreground">{row.digest}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.some((r) => r.error) && (
              <ul className="mt-2 space-y-1 text-xs text-muted-foreground">
                {rows
                  .filter((r) => r.error)
                  .map((r) => (
                    <li key={r.seed}>
                      seed {r.seed}: {r.error}
                    </li>
                  ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
