'use client';

/**
 * Mechanics Lab: two stat blocks, one seeded duel, and the numbers behind it.
 *
 * The duel is deterministic for a seed, so the same numbers always give the
 * same fight -- which is what makes it a lab instead of a slot machine:
 * change one stat, keep the seed, and the difference you see is the change
 * you made. DPS is shown beside the result so a win can be read as maths,
 * not luck.
 */

import * as React from 'react';
import { FlaskConical } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Stats = { hp: number; attack: number; defense: number };

type DuelResult = {
  duel: { winner: string; rounds: number; hp: Record<string, number>; seed: number; timedOut: boolean };
  dps: { player: number; enemy: number };
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

function StatFields({
  id,
  label,
  stats,
  onChange,
}: {
  id: string;
  label: string;
  stats: Stats;
  onChange: (next: Stats) => void;
}) {
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">{label}</p>
      <div className="grid grid-cols-3 gap-2">
        {(['hp', 'attack', 'defense'] as const).map((stat) => (
          <div key={stat} className="space-y-1">
            <Label htmlFor={`${id}-${stat}`}>{stat}</Label>
            <Input
              id={`${id}-${stat}`}
              type="number"
              value={stats[stat]}
              onChange={(e) => onChange({ ...stats, [stat]: Number(e.target.value) || 0 })}
            />
          </div>
        ))}
      </div>
    </div>
  );
}

export default function MechanicsLabPage() {
  const [player, setPlayer] = React.useState<Stats>({ hp: 60, attack: 40, defense: 0 });
  const [enemy, setEnemy] = React.useState<Stats>({ hp: 60, attack: 40, defense: 0 });
  const [seed, setSeed] = React.useState(1);
  const [result, setResult] = React.useState<DuelResult | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function fight() {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/duel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ player, enemy, seed }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'duel failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <FlaskConical className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Mechanics Lab</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">Two fighters, one seed</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <StatFields id="player" label="Player" stats={player} onChange={setPlayer} />
            <StatFields id="enemy" label="Enemy" stats={enemy} onChange={setEnemy} />
          </div>
          <div className="flex items-end gap-3">
            <div className="w-28 space-y-1">
              <Label htmlFor="duel-seed">Seed</Label>
              <Input
                id="duel-seed"
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value) || 0)}
              />
            </div>
            <Button onClick={fight} disabled={busy}>
              Fight
            </Button>
          </div>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {result && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">
                {result.duel.timedOut ? 'Timeout' : result.duel.winner === 'player' ? 'Player wins' : result.duel.winner === 'enemy' ? 'Enemy wins' : 'Draw'}
              </CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              <dl className="grid grid-cols-3 gap-2">
                <div>
                  <dt className="text-muted-foreground">Rounds</dt>
                  <dd>{result.duel.rounds}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Player HP</dt>
                  <dd>{result.duel.hp.player}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Enemy HP</dt>
                  <dd>{result.duel.hp.enemy}</dd>
                </div>
              </dl>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">Expected damage per hit</CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              <dl className="grid grid-cols-2 gap-2">
                <div>
                  <dt className="text-muted-foreground">Player DPS</dt>
                  <dd>{result.dps.player}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">Enemy DPS</dt>
                  <dd>{result.dps.enemy}</dd>
                </div>
              </dl>
              <p className="mt-2 text-xs text-muted-foreground">
                Same seed, same fight: change one stat and the difference is the change you made.
              </p>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
