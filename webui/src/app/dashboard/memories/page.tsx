'use client';

// The memory browser, wired to the real memory tools through /api/memory.
// No sample rows: what you see is what is stored, and every control does
// something or is not there (antislop R-26, R-38).

import * as React from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Database, Search, Plus, Download } from 'lucide-react';

interface MemoryHit {
  memory_id?: string;
  id?: string;
  content: string;
  layer?: string;
  score?: number;
  heat?: number;
  timestamp?: string;
}

interface Stats {
  total_memories?: number;
  by_layer?: Record<string, number>;
  enhanced_memory?: { total_traces?: number; patterns_extracted?: number };
}

type Status = 'loading' | 'ready' | 'error';

const LAYERS = ['all', 'user', 'memory'];

export default function MemoriesPage() {
  const [query, setQuery] = React.useState('');
  const [category, setCategory] = React.useState('all');
  const [stats, setStats] = React.useState<Stats | null>(null);
  const [hits, setHits] = React.useState<MemoryHit[] | null>(null);
  const [status, setStatus] = React.useState<Status>('loading');
  const [error, setError] = React.useState('');
  const [draft, setDraft] = React.useState('');
  const [adding, setAdding] = React.useState(false);
  const [notice, setNotice] = React.useState('');

  const loadStats = React.useCallback(async () => {
    setStatus('loading');
    try {
      const res = await fetch('/api/memory');
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setStats(body);
      setStatus('ready');
      setError('');
    } catch (e) {
      setStatus('error');
      setError(e instanceof Error ? e.message : 'could not reach the memory tools');
    }
  }, []);

  React.useEffect(() => {
    void loadStats();
  }, [loadStats]);

  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) {
      setHits(null);
      return;
    }
    setStatus('loading');
    try {
      const res = await fetch(`/api/memory?q=${encodeURIComponent(q)}&limit=10`);
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      const results: MemoryHit[] = body.results ?? [];
      setHits(
        category === 'all'
          ? results
          : results.filter((m) => !m.layer || m.layer.toLowerCase().includes(category)),
      );
      setStatus('ready');
      setError('');
    } catch (e) {
      setStatus('error');
      setError(e instanceof Error ? e.message : 'search failed');
    }
  };

  const addMemory = async () => {
    const content = draft.trim();
    if (!content) return;
    setAdding(true);
    try {
      const res = await fetch('/api/memory', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content, category: category === 'user' ? 'user' : 'memory' }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setNotice(`stored ${body.memory_id ?? 'ok'} in ${body.layer ?? 'memory'}`);
      setDraft('');
      await loadStats();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'could not store');
    } finally {
      setAdding(false);
    }
  };

  const exportJson = () => {
    const data = { stats, hits: hits ?? [] };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'jebat-memories.json';
    a.click();
    URL.revokeObjectURL(url);
  };

  const total = stats?.total_memories ?? 0;
  const traces = stats?.enhanced_memory?.total_traces ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold">Memories</h1>
          <p className="text-muted-foreground">
            {status === 'ready'
              ? `${total} in layers · ${traces} enhanced traces · ${stats?.enhanced_memory?.patterns_extracted ?? 0} patterns`
              : 'Browse and manage stored memories'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" className="gap-2" onClick={exportJson} disabled={status !== 'ready'}>
            <Download className="h-4 w-4" aria-hidden="true" />
            Export
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Search memories</CardTitle>
          <form onSubmit={search} className="flex items-center gap-2">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
              <Input
                placeholder="Search memories..."
                aria-label="Search memories"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="w-64 pl-10"
              />
            </div>
            <select
              aria-label="Filter by category"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-lg border border-input bg-background px-3 py-2 text-sm"
            >
              {LAYERS.map((layer) => (
                <option key={layer} value={layer}>
                  {layer === 'all' ? 'All layers' : layer}
                </option>
              ))}
            </select>
          </form>
        </CardHeader>
        <CardContent>
          {status === 'loading' && (
            <p className="py-8 text-center text-sm text-muted-foreground">Reading the memory store…</p>
          )}
          {status === 'error' && (
            <div className="py-8 text-center text-sm">
              <p className="text-destructive">{error}</p>
              <p className="mt-2 text-muted-foreground">
                Is the JEBAT runtime installed? Set <code>PYTHON_BIN</code> to its python if it is not on PATH.
              </p>
              <Button variant="outline" className="mt-4" onClick={() => void loadStats()}>
                Retry
              </Button>
            </div>
          )}
          {status === 'ready' && hits === null && total === 0 && (
            <div className="py-10 text-center">
              <Database className="mx-auto mb-3 h-8 w-8 text-muted-foreground" aria-hidden="true" />
              <p className="text-sm font-medium">No memories yet.</p>
              <p className="mt-1 text-sm text-muted-foreground">
                Store one below, or let an agent run -- durable facts are kept automatically.
              </p>
            </div>
          )}
          {status === 'ready' && hits === null && total > 0 && (
            <p className="py-8 text-center text-sm text-muted-foreground">
              {total} memories stored. Search above to read them.
            </p>
          )}
          {status === 'ready' && hits !== null && (
            <div className="space-y-4">
              {hits.length === 0 && (
                <p className="py-6 text-center text-sm text-muted-foreground">
                  Nothing matched that search. Try a shorter keyword.
                </p>
              )}
              {hits.map((mem, i) => (
                <div
                  key={mem.memory_id ?? mem.id ?? i}
                  className="flex items-start gap-4 rounded-lg border p-4 transition-colors hover:bg-muted/50"
                >
                  <div className="min-w-0 flex-1">
                    <div className="mb-1 flex items-center gap-2">
                      {mem.layer && <span className="text-sm font-medium text-muted-foreground">{mem.layer}</span>}
                      {typeof mem.heat === 'number' && (
                        <span className="rounded bg-muted px-2 py-0.5 text-xs">{Math.round(mem.heat * 100)}%</span>
                      )}
                    </div>
                    <p className="text-sm text-foreground">{mem.content}</p>
                    {mem.timestamp && (
                      <p className="mt-2 text-xs text-muted-foreground">{mem.timestamp}</p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Add a memory</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <Textarea
            placeholder="A durable fact: a preference, a convention, where something lives…"
            aria-label="Memory content"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={3}
          />
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-muted-foreground">{notice}</p>
            <Button onClick={() => void addMemory()} disabled={adding || !draft.trim()}>
              <Plus className="mr-2 h-4 w-4" aria-hidden="true" />
              {adding ? 'Storing…' : 'Add Memory'}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
