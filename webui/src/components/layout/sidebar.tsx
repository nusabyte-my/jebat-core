'use client';

// The sidebar, for every width.
//
// Desktop: a rail that collapses to icons (the collapse is a real button with
// aria-expanded, and every icon-only destination keeps its accessible name via
// title + sr-only text).
// Mobile: the rail is off-canvas; a compact top bar with a "Menu" trigger opens
// the same navigation as a sheet, closable with Escape or a backdrop tap, and
// focus returns to the trigger.

import * as React from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import * as Dialog from '@radix-ui/react-dialog';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  Database,
  Bot,
  MessageSquare,
  Settings,
  Server,
  BarChart3,
  ClipboardList,
  Gamepad2,
  UserRound,
  Globe,
  Swords,
  FlaskConical,
  Brain,
  Lightbulb,
  Package,
  Palette,
  ChevronLeft,
  ChevronRight,
  LogOut,
  Menu,
  X,
} from 'lucide-react';
import { useAuthStore } from '@/store/auth';

// Grouped by the work they belong to, in the order a person meets them
// (antislop: a flat list of sixteen identical rows is a scaffold, not a shell).
const navigation: ReadonlyArray<{
  group: string;
  items: ReadonlyArray<{ name: string; href: string; icon: typeof MessageSquare }>;
}> = [
  {
    group: 'Work',
    items: [
      { name: 'Chat', href: '/dashboard/chat', icon: MessageSquare },
      { name: 'Missions', href: '/dashboard/missions', icon: ClipboardList },
      { name: 'Agents', href: '/dashboard/agents', icon: Bot },
      { name: 'Memories', href: '/dashboard/memories', icon: Database },
    ],
  },
  {
    group: 'Operations',
    items: [
      { name: 'Analytics', href: '/dashboard/analytics', icon: BarChart3 },
      { name: 'Channels', href: '/dashboard/channels', icon: Server },
      { name: 'Settings', href: '/dashboard/settings', icon: Settings },
    ],
  },
];

// The Studio's nine pages, shown behind one disclosure (see NavBody) so the
// rail stays a map instead of a wall of rows.
const STUDIO_ITEMS: ReadonlyArray<{ name: string; href: string; icon: typeof MessageSquare }> = [
  { name: 'Game Studio', href: '/dashboard/game-studio', icon: Gamepad2 },
  { name: 'Forge', href: '/dashboard/forge', icon: UserRound },
  { name: 'World Builder', href: '/dashboard/world-builder', icon: Globe },
  { name: 'Arena', href: '/dashboard/arena', icon: Swords },
  { name: 'Mechanics Lab', href: '/dashboard/mechanics-lab', icon: FlaskConical },
  { name: 'NPC Intelligence', href: '/dashboard/npc-intelligence', icon: Brain },
  { name: 'Ideation Lab', href: '/dashboard/ideation-lab', icon: Lightbulb },
  { name: 'Build & Publish', href: '/dashboard/build-publish', icon: Package },
  { name: 'Art Studio', href: '/dashboard/art-studio', icon: Palette },
];
const STUDIO_HREFS = STUDIO_ITEMS.map((item) => item.href);

function NavBody({
  pathname,
  collapsed,
  onNavigate,
}: {
  pathname: string;
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  // The Studio group is a disclosure, not nine more rows: it opens by
  // default only when the current page lives inside it, and remembers
  // what you chose after that. Collapsed, it is a single icon.
  const inStudio = pathname.startsWith('/dashboard/') &&
    STUDIO_HREFS.some((href) => pathname === href || pathname.startsWith(href + '/'));
  const [studioOpen, setStudioOpen] = React.useState(inStudio);
  const [wasInStudio, setWasInStudio] = React.useState(inStudio);
  if (inStudio && !wasInStudio) {
    setWasInStudio(true);
    setStudioOpen(true);
  } else if (!inStudio && wasInStudio) {
    setWasInStudio(false);
  }
  const studioPanelId = 'studio-nav-panel';
  return (
    <nav className="flex-1 space-y-4 overflow-y-auto p-3" aria-label="Dashboard">
      {navigation.map((section) => (
        <div key={section.group}>
          {!collapsed && (
            <p className="px-3 pb-1 text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground/70">
              {section.group}
            </p>
          )}
          <div className="space-y-0.5">
            {section.items.map((item) => {
              const isActive =
                pathname === item.href || pathname.startsWith(item.href + '/');
              return (
                <Link
                  key={item.name}
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={isActive ? 'page' : undefined}
                  className={cn(
                    'relative flex min-h-[44px] items-center gap-3 rounded-md px-3 text-sm transition-colors',
                    isActive
                      ? 'bg-secondary font-medium text-foreground'
                      : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                    collapsed && 'justify-center px-0'
                  )}
                  title={collapsed ? item.name : undefined}
                >
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="absolute left-0 top-1/2 h-5 w-[2px] -translate-y-1/2 rounded-full bg-primary"
                    />
                  )}
                  <item.icon className="h-[18px] w-[18px] flex-shrink-0" aria-hidden="true" />
                  {collapsed ? <span className="sr-only">{item.name}</span> : <span>{item.name}</span>}
                </Link>
              );
            })}
          </div>
        </div>
      ))}
        {/* Studio: nine pages behind one disclosure */}
        <div>
          {!collapsed && (
            <p className="px-3 pb-1 text-[11px] font-medium uppercase tracking-[0.08em] text-muted-foreground/70">
              Studio
            </p>
          )}
          <button
            type="button"
            onClick={() => setStudioOpen((open) => !open)}
            aria-expanded={studioOpen}
            aria-controls={studioPanelId}
            className={cn(
              'relative flex min-h-[44px] w-full items-center gap-3 rounded-md px-3 text-sm text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground',
              inStudio && 'font-medium text-foreground',
              collapsed && 'justify-center px-0'
            )}
          >
            <Gamepad2 className="h-[18px] w-[18px] flex-shrink-0" aria-hidden="true" />
            {collapsed ? (
              <span className="sr-only">Studio</span>
            ) : (
              <>
                <span className="flex-1 text-left">Studio</span>
                <ChevronRight
                  aria-hidden="true"
                  className={cn('h-4 w-4 transition-transform', studioOpen && 'rotate-90')}
                />
              </>
            )}
          </button>
          <div
            id={studioPanelId}
            hidden={!studioOpen}
            className={cn('space-y-0.5', !collapsed && 'ml-3 border-l border-border pl-2')}
          >
            {STUDIO_ITEMS.map((item) => {
              const isActive =
                pathname === item.href || pathname.startsWith(item.href + '/');
              return (
                <Link
                  key={item.name}
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={isActive ? 'page' : undefined}
                  className={cn(
                    'relative flex min-h-[44px] items-center gap-3 rounded-md px-3 text-sm transition-colors',
                    isActive
                      ? 'bg-secondary font-medium text-foreground'
                      : 'text-muted-foreground hover:bg-secondary/60 hover:text-foreground',
                    collapsed && 'justify-center px-0'
                  )}
                  title={collapsed ? item.name : undefined}
                >
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="absolute left-0 top-1/2 h-5 w-[2px] -translate-y-1/2 rounded-full bg-primary"
                    />
                  )}
                  <item.icon className="h-[18px] w-[18px] flex-shrink-0" aria-hidden="true" />
                  {collapsed ? <span className="sr-only">{item.name}</span> : <span>{item.name}</span>}
                </Link>
              );
            })}
          </div>
        </div>

      <button
        type="button"
        onClick={() =>
          window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, ctrlKey: true }))
        }
        className={cn(
          'flex min-h-[44px] w-full items-center justify-between rounded-md border border-border px-3 text-xs text-muted-foreground hover:text-foreground',
          collapsed && 'justify-center'
        )}
        aria-label="Open the command palette"
      >
        {!collapsed && <span>Go to…</span>}
        {!collapsed && (
          <kbd className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd>
        )}
        {collapsed && <span aria-hidden="true">⌘</span>}
      </button>
    </nav>
  );
}

function Account({ collapsed }: { collapsed: boolean }) {
  const { isAuthenticated, logout, user } = useAuthStore();
  return (
    <div className="border-t p-3">
      {!collapsed && isAuthenticated && user && (
        <div className="mb-3 flex items-center gap-3 rounded-md bg-muted p-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary">
            <span className="text-xs font-medium text-primary-foreground">
              {user.username?.[0]?.toUpperCase() || 'U'}
            </span>
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{user.username}</p>
            <p className="truncate text-xs text-muted-foreground">{user.email}</p>
          </div>
        </div>
      )}
      <Button
        variant="ghost"
        className={cn('min-h-[44px] w-full justify-start', collapsed && 'justify-center')}
        onClick={logout}
      >
        <LogOut className="mr-2 h-4 w-4" aria-hidden="true" />
        {!collapsed && <span>Sign Out</span>}
      </Button>
      {!collapsed && (
        <p className="mt-2 text-center text-[10px] text-muted-foreground" title="JEBAT runtime version">
          JEBAT v{process.env.NEXT_PUBLIC_JEBAT_VERSION ?? '9.0.0'}
        </p>
      )}
    </div>
  );
}


// The rail's collapsed state, shared with the layout: the content's left
// offset must follow the rail's width, or collapsing it reclaims nothing.
const RailContext = React.createContext<{ collapsed: boolean; setCollapsed: (v: boolean) => void }>({
  collapsed: false,
  setCollapsed: () => {},
});

export function useRail() {
  return React.useContext(RailContext);
}

export function RailProvider({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = React.useState(false);
  const value = React.useMemo(() => ({ collapsed, setCollapsed }), [collapsed]);
  return <RailContext.Provider value={value}>{children}</RailContext.Provider>;
}
export function Sidebar() {
  const pathname = usePathname();
  const { collapsed, setCollapsed } = useRail();
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const closeRef = React.useRef<HTMLButtonElement>(null);

  return (
    <>
      {/* mobile top bar: the trigger that brings the rail back */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b bg-background/95 px-4 backdrop-blur lg:hidden">
        <Link href="/dashboard" className="flex items-center gap-2">
          <span aria-hidden="true" className="text-primary">◆</span>
          <span className="font-display text-base font-semibold tracking-tight">JEBAT</span>
        </Link>
        <Dialog.Root open={mobileOpen} onOpenChange={setMobileOpen}>
          <Dialog.Trigger asChild>
            <Button variant="ghost" size="sm" aria-label="Menu">
              <Menu className="mr-1 h-4 w-4" aria-hidden="true" />
              Menu
            </Button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-black/60 lg:hidden" />
            <Dialog.Content
              className="fixed inset-y-0 left-0 z-50 flex w-[min(18rem,85vw)] flex-col border-r bg-card lg:hidden"
              onOpenAutoFocus={(e) => {
                e.preventDefault();
                closeRef.current?.focus();
              }}
            >
              <Dialog.Title className="sr-only">Navigation</Dialog.Title>
              <Dialog.Description className="sr-only">
                Every dashboard page, grouped by the work it belongs to.
              </Dialog.Description>
              <div className="flex h-14 items-center justify-between border-b px-4">
                <span className="font-display text-base font-semibold tracking-tight">JEBAT</span>
                <Dialog.Close asChild>
                  <Button ref={closeRef} variant="ghost" size="icon" aria-label="Close navigation">
                    <X className="h-4 w-4" aria-hidden="true" />
                  </Button>
                </Dialog.Close>
              </div>
              <NavBody pathname={pathname} collapsed={false} onNavigate={() => setMobileOpen(false)} />
              <Account collapsed={false} />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </header>

      {/* desktop rail */}
      <aside
        className={cn(
          'fixed left-0 top-0 z-40 hidden h-screen flex-col border-r bg-card transition-[width] duration-200 lg:flex',
          collapsed ? 'w-16' : 'w-64'
        )}
      >
        <div className="flex h-14 items-center justify-between border-b px-3">
          {!collapsed && (
            <Link href="/dashboard" className="flex items-center gap-2">
              <span aria-hidden="true" className="text-primary">◆</span>
              <span className="font-display text-base font-semibold tracking-tight">JEBAT</span>
            </Link>
          )}
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setCollapsed(!collapsed)}
            aria-expanded={!collapsed}
            aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            className="h-8 w-8"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            )}
          </Button>
        </div>
        <NavBody pathname={pathname} collapsed={collapsed} />
        <Account collapsed={collapsed} />
      </aside>
    </>
  );
}
