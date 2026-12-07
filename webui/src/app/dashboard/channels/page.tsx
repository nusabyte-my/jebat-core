'use client';

// Channels, wired to the Perisai/Nexus engine through /api/channels.
// The page lists what is configured in ~/.jebat/nexus, lets you add or
// remove one, and checks health on demand. No sample channels: an empty
// store shows an empty state that says how to fill it (antislop R-38).

import * as React from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { CheckCircle, Hash, Loader2, MessageSquare, Server, Smartphone, Trash2, XCircle } from 'lucide-react';

interface Channel {
  channel_id: string;
  platform: string;
  enabled: boolean;
  has_token: boolean;
}

interface Stats {
  total_channels: number;
  active_channels: number;
  platforms: Record<string, number>;
  total_messages: number;
}

const PLATFORMS = ['telegram', 'discord', 'slack', 'signal', 'matrix', 'whatsapp'] as const;

const PLATFORM_META: Record<string, { name: string; icon: typeof MessageSquare; hint: string }> = {
  telegram: { name: 'Telegram', icon: MessageSquare, hint: 'Bot token from @BotFather' },
  discord: { name: 'Discord', icon: Hash, hint: 'Bot token or webhook URL' },
  slack: { name: 'Slack', icon: Hash, hint: 'Bot token or webhook URL' },
  signal: { name: 'Signal', icon: Smartphone, hint: 'Signal bridge endpoint' },
  matrix: { name: 'Matrix', icon: Server, hint: 'Homeserver + access token' },
  whatsapp: { name: 'WhatsApp', icon: Smartphone, hint: 'Business API token' },
};

type Health = Record<string, { platform: string; healthy: boolean; error?: string }>;

export default function ChannelsPage() {
  const [channels, setChannels] = React.useState<Channel[] | null>(null);
  const [stats, setStats] = React.useState<Stats | null>(null);
  const [health, setHealth] = React.useState<Health | null>(null);
  const [status, setStatus] = React.useState<'loading' | 'ready' | 'error'>('loading');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);

  const [platform, setPlatform] = React.useState<string>('telegram');
  const [channelId, setChannelId] = React.useState('');
  const [token, setToken] = React.useState('');
  const [notice, setNotice] = React.useState('');

  const load = React.useCallback(async () => {
    setStatus('loading');
    try {
      const res = await fetch('/api/channels');
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setChannels(body.channels ?? []);
      setStats(body.stats ?? null);
      setError('');
      setStatus('ready');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'could not reach the nexus engine');
      setStatus('error');
    }
  }, []);

  React.useEffect(() => {
    void load();
  }, [load]);

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!channelId.trim()) return;
    setBusy(true);
    setNotice('');
    try {
      const res = await fetch('/api/channels', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ platform, channelId: channelId.trim(), token: token.trim() }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setChannels(body.channels ?? []);
      setChannelId('');
      setToken('');
      setNotice(`${platform} channel saved`);
      await load();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'could not save the channel');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    setBusy(true);
    try {
      const res = await fetch('/api/channels', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ remove: id }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setChannels(body.channels ?? []);
      setHealth((h) => (h ? Object.fromEntries(Object.entries(h).filter(([k]) => k !== id)) : h));
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'could not remove the channel');
    } finally {
      setBusy(false);
    }
  };

  const checkHealth = async () => {
    setBusy(true);
    try {
      const res = await fetch('/api/channels?health=1');
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setHealth(body);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'health check failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold">Channels</h1>
          <p className="text-muted-foreground">
            {status === 'ready' && stats
              ? `${stats.total_channels} configured · ${stats.active_channels} enabled · ${stats.total_messages} messages logged`
              : 'Configure messaging channel integrations'}
          </p>
        </div>
        {channels !== null && channels.length > 0 && (
          <Button variant="outline" onClick={() => void checkHealth()} disabled={busy}>
            {busy ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Server className="mr-2 h-4 w-4" />}
            Check health
          </Button>
        )}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Add a channel</CardTitle>
          <CardDescription>
            Saved to <code>~/.jebat/nexus/channels.json</code> by the Nexus engine. The token stays on this machine.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={add} className="grid gap-4 sm:grid-cols-[160px_1fr_1fr_auto] sm:items-end">
            <div className="space-y-2">
              <Label htmlFor="platform">Platform</Label>
              <select
                id="platform"
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}
                className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm"
              >
                {PLATFORMS.map((p) => (
                  <option key={p} value={p}>{PLATFORM_META[p].name}</option>
                ))}
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="channel-id">Channel ID</Label>
              <Input id="channel-id" placeholder="ops-telegram" value={channelId} onChange={(e) => setChannelId(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="token">Token</Label>
              <Input id="token" type="password" placeholder={PLATFORM_META[platform]?.hint ?? 'Bot token'} value={token} onChange={(e) => setToken(e.target.value)} />
            </div>
            <Button type="submit" disabled={busy || !channelId.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}
            </Button>
          </form>
          {notice && <p className="mt-3 text-xs text-muted-foreground">{notice}</p>}
        </CardContent>
      </Card>

      {status === 'loading' && (
        <p className="py-8 text-center text-sm text-muted-foreground">Reading the nexus store…</p>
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
      {status === 'ready' && channels !== null && channels.length === 0 && (
        <div className="py-10 text-center">
          <Server className="mx-auto mb-3 h-8 w-8 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium">No channels configured.</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Add one above (or with <code>jebat nexus add …</code>) and it appears here.
          </p>
        </div>
      )}
      {status === 'ready' && channels !== null && channels.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {channels.map((channel) => {
            const meta = PLATFORM_META[channel.platform] ?? { name: channel.platform, icon: Server, hint: '' };
            const Icon = meta.icon;
            const h = health?.[channel.channel_id];
            return (
              <Card key={channel.channel_id}>
                <CardHeader>
                  <div className="flex items-center gap-3">
                    <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-secondary">
                      <Icon className="h-6 w-6" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                      <CardTitle className="truncate">{channel.channel_id}</CardTitle>
                      <CardDescription>{meta.name}</CardDescription>
                    </div>
                  </div>
                  <span className="flex items-center gap-1 text-sm">
                    {channel.enabled ? (
                      <><CheckCircle className="h-4 w-4 text-[hsl(var(--ok))]" aria-hidden="true" /> enabled</>
                    ) : (
                      <><XCircle className="h-4 w-4 text-muted-foreground" aria-hidden="true" /> disabled</>
                    )}
                  </span>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="text-xs text-muted-foreground">
                    credential: {channel.has_token ? 'stored' : 'not set'}
                    {h && <> · health: {h.healthy ? 'healthy' : h.error ?? 'unhealthy'}</>}
                  </div>
                  <Button variant="outline" className="w-full" onClick={() => void remove(channel.channel_id)} disabled={busy}>
                    <Trash2 className="mr-2 h-4 w-4" aria-hidden="true" />
                    Remove
                  </Button>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
