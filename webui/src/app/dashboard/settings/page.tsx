'use client';

// Settings, wired to the real config: the model the CLI uses, per-role
// model overrides, the configured providers (keys never leave the machine)
// and the MCP servers this workspace knows. Saved through /api/settings into
// ~/.jebat/config.yaml with jebat.config's own loader and saver.
// The identity tabs (profile, notifications, security) are gone: they edited
// a browser store, not anything the product has.

import * as React from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { KeyRound, Loader2, Save, Server, SlidersHorizontal } from 'lucide-react';

interface Provider {
  id: string;
  name: string;
  model: string;
  apiBase: string;
  hasKey: boolean;
}

interface Settings {
  model: { provider?: string; model?: string; temperature?: number; max_tokens?: number; num_ctx?: number };
  roles: Record<string, string>;
  mcpServers: string[];
  agent: { name?: string; model?: string };
  providers: Provider[];
}

export default function SettingsPage() {
  const [data, setData] = React.useState<Settings | null>(null);
  const [status, setStatus] = React.useState<'loading' | 'ready' | 'error'>('loading');
  const [error, setError] = React.useState('');
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState('');

  // editable drafts
  const [provider, setProvider] = React.useState('');
  const [model, setModel] = React.useState('');
  const [temperature, setTemperature] = React.useState('');
  const [maxTokens, setMaxTokens] = React.useState('');

  const load = React.useCallback(async () => {
    setStatus('loading');
    try {
      const res = await fetch('/api/settings');
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setData(body);
      setProvider(body.model?.provider ?? '');
      setModel(body.model?.model ?? '');
      setTemperature(String(body.model?.temperature ?? ''));
      setMaxTokens(String(body.model?.max_tokens ?? ''));
      setStatus('ready');
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'could not read the config');
      setStatus('error');
    }
  }, []);

  React.useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    setSaving(true);
    setNotice('');
    try {
      const changes: Record<string, string | number> = {};
      if (provider) changes['model.provider'] = provider;
      if (model) changes['model.model'] = model;
      if (temperature !== '' && !Number.isNaN(Number(temperature))) changes['model.temperature'] = Number(temperature);
      if (maxTokens !== '' && !Number.isNaN(Number(maxTokens))) changes['model.max_tokens'] = Number(maxTokens);
      const res = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(changes),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setNotice('saved to ~/.jebat/config.yaml');
      await load();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'could not save');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Settings</h1>
        <p className="text-muted-foreground">
          {status === 'ready' && data
            ? `${data.model?.provider ?? '?'}/${data.model?.model ?? '?'} · ${data.providers.length} providers · ${data.mcpServers.length} MCP servers`
            : 'The model, the providers and the MCP servers'}
        </p>
      </div>

      {status === 'loading' && (
        <p className="py-8 text-center text-sm text-muted-foreground">Reading the config…</p>
      )}
      {status === 'error' && (
        <div className="py-8 text-center text-sm">
          <p className="text-destructive">{error}</p>
          <p className="mt-2 text-muted-foreground">
            Is the JEBAT runtime installed? Set <code>PYTHON_BIN</code> to its python if it is not on PATH.
          </p>
          <Button variant="outline" className="mt-4" onClick={() => void load()}>Retry</Button>
        </div>
      )}

      {status === 'ready' && data && (
        <Tabs defaultValue="model" className="space-y-4">
          <TabsList>
            <TabsTrigger value="model">
              <SlidersHorizontal className="mr-2 h-4 w-4" aria-hidden="true" />
              Model
            </TabsTrigger>
            <TabsTrigger value="providers">
              <KeyRound className="mr-2 h-4 w-4" aria-hidden="true" />
              Providers
            </TabsTrigger>
            <TabsTrigger value="mcp">
              <Server className="mr-2 h-4 w-4" aria-hidden="true" />
              MCP servers
            </TabsTrigger>
          </TabsList>

          <TabsContent value="model" className="space-y-4">
            <Card>
              <CardHeader>
                <CardTitle>Active model</CardTitle>
                <CardDescription>
                  What the CLI uses by default. Written to <code>~/.jebat/config.yaml</code>.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="provider">Provider</Label>
                    <Input id="provider" list="provider-ids" value={provider} onChange={(e) => setProvider(e.target.value)} />
                    <datalist id="provider-ids">
                      {data.providers.map((p) => (
                        <option key={p.id} value={p.id}>{p.name}</option>
                      ))}
                    </datalist>
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="model">Model</Label>
                    <Input id="model" value={model} onChange={(e) => setModel(e.target.value)} />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="temperature">Temperature (0–2)</Label>
                    <Input id="temperature" type="number" min="0" max="2" step="0.1" value={temperature} onChange={(e) => setTemperature(e.target.value)} />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="max-tokens">Max tokens</Label>
                    <Input id="max-tokens" type="number" min="1" step="1" value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} />
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <Button onClick={() => void save()} disabled={saving}>
                    {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Save className="mr-2 h-4 w-4" />}
                    Save
                  </Button>
                  <p className="text-xs text-muted-foreground">{notice}</p>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Role overrides</CardTitle>
                <CardDescription>When a role has its own model, it wins over the default.</CardDescription>
              </CardHeader>
              <CardContent>
                {Object.keys(data.roles).length === 0 ? (
                  <p className="text-sm text-muted-foreground">No role overrides: every role uses the active model.</p>
                ) : (
                  <div className="space-y-2">
                    {Object.entries(data.roles).map(([role, value]) => (
                      <div key={role} className="flex items-center justify-between text-sm">
                        <span className="font-mono">{role}</span>
                        <span className="text-muted-foreground">{String(value)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="providers" className="space-y-4">
            <Card>
              <CardHeader>
                <CardTitle>Configured providers ({data.providers.length})</CardTitle>
                <CardDescription>
                  From <code>~/.jebat/jebat-cli-providers.json</code>. Keys are never shown here; this lists only what is
                  configured. Add or rotate one in the CLI with <code>/provider add</code> or <code>/apikey</code>.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.providers.map((p) => (
                  <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3 text-sm">
                    <div className="min-w-0">
                      <p className="font-medium">{p.name}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        {p.id}{p.model ? ` · ${p.model}` : ''}{p.apiBase ? ` · ${p.apiBase}` : ''}
                      </p>
                    </div>
                    <span className="text-xs text-muted-foreground">{p.hasKey ? 'key configured' : 'no key'}</span>
                  </div>
                ))}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="mcp" className="space-y-4">
            <Card>
              <CardHeader>
                <CardTitle>MCP servers ({data.mcpServers.length})</CardTitle>
                <CardDescription>
                  Servers this workspace knows from its config. From the CLI: <code>jebat mcp pair</code> to connect an
                  IDE, <code>jebat mcp serve</code> to serve.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="flex flex-wrap gap-2">
                  {data.mcpServers.map((name) => (
                    <code key={name} className="rounded border px-2 py-1 text-xs">{name}</code>
                  ))}
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
