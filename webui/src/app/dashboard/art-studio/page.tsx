'use client';

/**
 * Art Studio: a style bible and a sprite sheet for one game.
 *
 * The bible is measured, not vibed -- every palette pair carries its WCAG
 * contrast ratio and whether it passes AA. The sprite sheet is the SVG the
 * API returned, rendered inline: one silhouette per entity kind, so the
 * shapes can be judged in grey before any colour is argued about.
 */

import * as React from 'react';
import { Palette } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Contrast = { a: string; b: string; ratio: number; passesAA: boolean; passesAA18: boolean };

type Bible = {
  direction: string;
  palette: string[];
  contrast: Contrast[];
  typography: string[];
  dos: string[];
  donts: string[];
};

type Art = { specDigest: string; bible: Bible; spriteSheet: string };

type Sprites = {
  specDigest: string;
  render: 'procedural' | 'diffusion';
  sprites?: Record<string, string>;
  images?: Record<string, string>;
  checkpoint?: string;
};

type ImageStatus = { available: boolean; host: string; error?: string };

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function ArtStudioPage() {
  const [prompt, setPrompt] = React.useState('a jump platformer with coins');
  const [art, setArt] = React.useState<Art | null>(null);
  const [sprites, setSprites] = React.useState<Sprites | null>(null);
  const [status, setStatus] = React.useState<ImageStatus | null>(null);
  // "diffusion" asks the server for a generated concept image instead of the drawn sheet.
  const [render, setRender] = React.useState<'procedural' | 'diffusion'>('procedural');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function generate() {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/art`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setArt(data);
      const [spriteRes, statusRes] = await Promise.all([
        fetch(`${API}/api/v1/game/sprites`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prompt, render }),
        }),
        fetch(`${API}/api/v1/game/image-status`),
      ]);
      if (spriteRes.ok) setSprites(await spriteRes.json());
      if (statusRes.ok) setStatus(await statusRes.json());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'art failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Palette className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Art Studio</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">Which game&apos;s look?</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row md:items-end">
          <div className="flex-1 space-y-1">
            <Label htmlFor="art-prompt">Prompt</Label>
            <Input
              id="art-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a jump platformer with coins"
            />
          </div>
          <Button
            variant={render === 'diffusion' ? 'default' : 'outline'}
            onClick={() => setRender(render === 'diffusion' ? 'procedural' : 'diffusion')}
            title={status?.available ? 'Render with the local SD model' : 'No ComfyUI server: procedural only'}
          >
            {render === 'diffusion' ? 'Diffusion' : 'Procedural'}
          </Button>
          <Button onClick={generate} disabled={busy || !prompt.trim()}>
            Generate
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {art && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">Style bible</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <p className="text-muted-foreground">{art.bible.direction}</p>
              <div className="flex items-center gap-1">
                {art.bible.palette.map((color) => (
                  <span
                    key={color}
                    title={color}
                    className="inline-block h-8 w-14 rounded border"
                    style={{ background: color }}
                  />
                ))}
              </div>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b text-left text-muted-foreground">
                    <th className="py-1 pr-2 font-medium">Pair</th>
                    <th className="py-1 pr-2 font-medium">Ratio</th>
                    <th className="py-1 font-medium">AA</th>
                  </tr>
                </thead>
                <tbody>
                  {art.bible.contrast.map((c, i) => (
                    <tr key={i} className="border-b last:border-0">
                      <td className="py-1 pr-2">
                        <span className="mr-1 inline-block h-3 w-3 rounded-sm align-middle" style={{ background: c.a }} />
                        <span className="mr-1 inline-block h-3 w-3 rounded-sm align-middle" style={{ background: c.b }} />
                        <span className="font-mono">
                          {c.a}/{c.b}
                        </span>
                      </td>
                      <td className="py-1 pr-2 font-mono">{c.ratio}</td>
                      <td className={c.passesAA ? 'py-1 text-emerald-500' : 'py-1 text-destructive'}>
                        {c.passesAA ? 'pass' : c.passesAA18 ? 'large only' : 'fail'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div>
                <p className="text-muted-foreground">Typography</p>
                <ul className="list-disc pl-4">
                  {art.bible.typography.map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
              </div>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                <div>
                  <p className="text-muted-foreground">Do</p>
                  <ul className="list-disc pl-4">
                    {art.bible.dos.map((d) => (
                      <li key={d}>{d}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="text-muted-foreground">Don&apos;t</p>
                  <ul className="list-disc pl-4">
                    {art.bible.donts.map((d) => (
                      <li key={d}>{d}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">Sprite sheet</CardTitle>
            </CardHeader>
            <CardContent>
              <div
                className="overflow-x-auto rounded-md border bg-muted/40 p-3"
                dangerouslySetInnerHTML={{ __html: art.spriteSheet }}
              />
              <p className="mt-2 text-xs text-muted-foreground">
                One silhouette per entity kind, in the spec&apos;s palette. Judge the shapes in grey
                first -- colour is the last argument, not the first.
              </p>
              {sprites && (
                <div className="mt-3 space-y-2">
                  <p className="text-sm font-medium">Sprite PNGs</p>
                  <div className="flex flex-wrap items-end gap-3">
                    {Object.entries(sprites.sprites ?? {}).map(([kind, b64]) => (
                      <figure key={kind} className="space-y-1">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={`data:image/png;base64,${b64}`}
                          alt={`${kind} sprite`}
                          width={64}
                          height={64}
                          className="rounded border bg-muted/40 p-1 [image-rendering:pixelated]"
                        />
                        <figcaption className="text-center font-mono text-xs text-muted-foreground">
                          {kind}
                        </figcaption>
                      </figure>
                    ))}
                    {Object.entries(sprites.images ?? {}).map(([kind, b64]) => (
                      <figure key={kind} className="space-y-1">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={`data:image/png;base64,${b64}`}
                          alt={`${kind} concept image`}
                          width={192}
                          height={192}
                          className="rounded border bg-muted/40 p-1"
                        />
                        <figcaption className="text-center font-mono text-xs text-muted-foreground">
                          {kind} -- {sprites.checkpoint ?? 'diffusion'}
                        </figcaption>
                      </figure>
                    ))}
                  </div>
                  {status && (
                    <p className="text-xs text-muted-foreground">
                      {status.available
                        ? `ComfyUI reachable at ${status.host}`
                        : `No image model: ${status.error ?? 'ComfyUI unreachable'} -- these sprites are drawn procedurally`}
                    </p>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
