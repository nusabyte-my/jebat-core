'use client';

/**
 * Build & Publish: a built project becomes a release archive.
 *
 * Point it at a project directory, give it a version, and it audits the
 * assets' licenses, writes the notes, and packs the project plus its spec
 * (so it can be remixed) into a zip whose hash you can check. The findings
 * are shown as findings -- a missing license is a warning, never hidden.
 */

import * as React from 'react';
import { Package } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

type Finding = { rule: string; severity: string; evidence: string; fix: string };

type Release = {
  name: string;
  version: string;
  archive: string;
  archiveSha256: string;
  notes: string;
  findings: Finding[];
  manifest: { files: { name: string; sha256: string; bytes: number }[] };
};

// Relative by default: the Next server rewrites /api/* to the JEBAT API
// (next.config.js), so the studio works from any device that reaches the WebUI.
const API = process.env.NEXT_PUBLIC_API_URL ?? '';

export default function BuildPublishPage() {
  const [prompt, setPrompt] = React.useState('a jump platformer with coins');
  const [projectDir, setProjectDir] = React.useState('game-studio-builds/my-game');
  const [outDir, setOutDir] = React.useState('game-studio-builds/releases');
  const [version, setVersion] = React.useState('0.1.0');
  const [release, setRelease] = React.useState<Release | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function exportRelease() {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/api/v1/game/release`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, project_dir: projectDir, out_dir: outDir, version }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'request failed');
      }
      setRelease(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'release failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Package className="h-5 w-5" />
        <h1 className="text-xl font-semibold tracking-tight">Build &amp; Publish</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium">Which build, and as what version?</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="rel-prompt">The game&apos;s prompt</Label>
            <Input
              id="rel-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="a jump platformer with coins"
            />
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="rel-project">Project directory</Label>
              <Input id="rel-project" value={projectDir} onChange={(e) => setProjectDir(e.target.value)} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="rel-out">Output directory</Label>
              <Input id="rel-out" value={outDir} onChange={(e) => setOutDir(e.target.value)} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="rel-version">Version</Label>
              <Input id="rel-version" value={version} onChange={(e) => setVersion(e.target.value)} />
            </div>
          </div>
          <Button onClick={exportRelease} disabled={busy || !prompt.trim() || !projectDir.trim()}>
            Export release
          </Button>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {release && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm font-medium">
                {release.name} {release.version}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <p className="break-all font-mono text-xs">{release.archive}</p>
              <p className="break-all font-mono text-xs text-muted-foreground">
                sha256 {release.archiveSha256}
              </p>
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b text-left text-muted-foreground">
                    <th className="py-1 pr-2 font-medium">File</th>
                    <th className="py-1 pr-2 font-medium">Bytes</th>
                    <th className="py-1 font-medium">sha256</th>
                  </tr>
                </thead>
                <tbody>
                  {release.manifest.files.map((f) => (
                    <tr key={f.name} className="border-b last:border-0">
                      <td className="py-1 pr-2 font-mono">{f.name}</td>
                      <td className="py-1 pr-2">{f.bytes}</td>
                      <td className="py-1 font-mono text-muted-foreground">{f.sha256.slice(0, 12)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>

          <div className="space-y-4">
            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">Audit</CardTitle>
              </CardHeader>
              <CardContent>
                {release.findings.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No findings.</p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {release.findings.map((f, i) => (
                      <li key={i} className="rounded-md border p-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-muted px-1.5 text-xs text-muted-foreground">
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

            <Card>
              <CardHeader>
                <CardTitle className="text-sm font-medium">Release notes</CardTitle>
              </CardHeader>
              <CardContent>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md border bg-muted/40 p-3 text-xs">
                  {release.notes}
                </pre>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
