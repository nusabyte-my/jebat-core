'use client';

import * as React from 'react';
import { useRouter } from 'next/navigation';
import { Search } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * The command palette: one keyboard door to everything (Cmd/Ctrl K).
 *
 * It is the app's spine, not decoration (Mobbin's command-first shell, Harness's
 * keyboard-first desktop): the routes and a few actions, fuzzy-filtered, arrow
 * keys to move, Enter to run, Escape to close.
 */

export interface PaletteItem {
  id: string;
  label: string;
  hint?: string;
  run: () => void;
}

/** Everything the palette shows and the keys that move it, as `usePalette` returns it. */
export interface PaletteState {
  open: boolean;
  setOpen: React.Dispatch<React.SetStateAction<boolean>>;
  query: string;
  setQuery: React.Dispatch<React.SetStateAction<string>>;
  active: number;
  filtered: PaletteItem[];
}

export const ROUTES: { label: string; href: string; hint: string }[] = [
  { label: 'Chat', href: '/dashboard/chat', hint: 'talk to an agent' },
  { label: 'Missions', href: '/dashboard/missions', hint: 'what is running' },
  { label: 'Memories', href: '/dashboard/memories', hint: 'what JEBAT remembers' },
  { label: 'Agents', href: '/dashboard/agents', hint: 'who is working' },
  { label: 'Analytics', href: '/dashboard/analytics', hint: 'how it is going' },
  { label: 'Channels', href: '/dashboard/channels', hint: 'where it listens' },
  { label: 'Settings', href: '/dashboard/settings', hint: 'how it is set up' },
];

/** Fuzzy: every character of [query] in order, consecutive ones scoring higher. */
export function matches(text: string, query: string): boolean {
  if (!query) return true;
  let pos = 0;
  for (const ch of query.toLowerCase()) {
    pos = text.toLowerCase().indexOf(ch, pos);
    if (pos < 0) return false;
    pos += 1;
  }
  return true;
}

export function usePalette(extra: Omit<PaletteItem, 'run'>[] = []): PaletteState {
  const router = useRouter();
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState('');
  const [active, setActive] = React.useState(0);

  const items: PaletteItem[] = React.useMemo(
    () => [
      ...ROUTES.map((r) => ({ id: r.href, label: r.label, hint: r.hint, run: () => router.push(r.href) })),
      ...extra.map((e) => ({ ...e, run: () => router.push(`/dashboard/${e.id}`) })),
    ],
    [router, extra]
  );

  const filtered = React.useMemo(
    () => items.filter((item) => matches(`${item.label} ${item.hint ?? ''}`, query)),
    [items, query]
  );

  React.useEffect(() => setActive(0), [query, open]);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((v) => !v);
        setQuery('');
        return;
      }
      if (!open) return;
      if (e.key === 'Escape') setOpen(false);
      else if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(i + 1, filtered.length - 1)); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
      else if (e.key === 'Enter') {
        const item = filtered[active];
        if (item) { setOpen(false); item.run(); }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, filtered, active]);

  return { open, setOpen, query, setQuery, active, filtered };
}

export function CommandPalette({
  palette,
}: {
  palette: PaletteState;
}) {
  const { open, setOpen, query, setQuery, active, filtered } = palette;
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-background/60 pt-[15vh] backdrop-blur-sm"
      onClick={() => setOpen(false)}
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
    >
      <div
        className="w-full max-w-lg overflow-hidden rounded-lg border border-border bg-popover shadow-xl animate-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-border px-3">
          <Search className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Go to…"
            aria-label="Filter commands"
            className="h-11 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          <kbd className="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">esc</kbd>
        </div>
        <ul className="max-h-80 overflow-y-auto p-1" role="listbox">
          {filtered.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground">nothing matches</li>
          )}
          {filtered.map((item, i) => (
            <li key={item.id}>
              <button
                role="option"
                aria-selected={i === active}
                onMouseEnter={() => {}}
                onClick={() => { setOpen(false); item.run(); }}
                className={cn(
                  'flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-sm',
                  i === active ? 'bg-primary text-primary-foreground' : 'text-foreground'
                )}
              >
                <span>{item.label}</span>
                {item.hint && (
                  <span className={cn('text-xs', i === active ? 'text-primary-foreground/80' : 'text-muted-foreground')}>
                    {item.hint}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
