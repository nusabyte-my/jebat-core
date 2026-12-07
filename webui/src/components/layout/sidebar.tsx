'use client';

import * as React from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  LayoutDashboard,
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
} from 'lucide-react';
import { useAuthStore } from '@/store/auth';

const navigation = [
  { name: 'Chat', href: '/dashboard/chat', icon: MessageSquare },
  { name: 'Missions', href: '/dashboard/missions', icon: ClipboardList },
  { name: 'Game Studio', href: '/dashboard/game-studio', icon: Gamepad2 },
  { name: 'Forge', href: '/dashboard/forge', icon: UserRound },
  { name: 'World Builder', href: '/dashboard/world-builder', icon: Globe },
  { name: 'Arena', href: '/dashboard/arena', icon: Swords },
  { name: 'Mechanics Lab', href: '/dashboard/mechanics-lab', icon: FlaskConical },
  { name: 'NPC Intelligence', href: '/dashboard/npc-intelligence', icon: Brain },
  { name: 'Ideation Lab', href: '/dashboard/ideation-lab', icon: Lightbulb },
  { name: 'Build & Publish', href: '/dashboard/build-publish', icon: Package },
  { name: 'Art Studio', href: '/dashboard/art-studio', icon: Palette },
  { name: 'Memories', href: '/dashboard/memories', icon: Database },
  { name: 'Agents', href: '/dashboard/agents', icon: Bot },
  { name: 'Analytics', href: '/dashboard/analytics', icon: BarChart3 },
  { name: 'Channels', href: '/dashboard/channels', icon: Server },
  { name: 'Settings', href: '/dashboard/settings', icon: Settings },
];

export function Sidebar() {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = React.useState(false);
  const { isAuthenticated, logout, user } = useAuthStore();

  return (
    <aside
      className={cn(
        'fixed left-0 top-0 z-40 h-screen border-r border-border bg-card transition-all duration-300 flex flex-col',
        collapsed ? 'w-16' : 'w-64'
      )}
    >
      <div className="flex h-16 items-center justify-between border-b px-4">
        {!collapsed && (
          <Link href="/chat" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-md border border-border text-primary">
              {/* the keris diamond: the mark-only glyph (BRAND_ASSETS.md) */}
              <span aria-hidden="true">◆</span>
            </span>
            <span className="font-display text-lg font-semibold tracking-tight">JEBAT</span>
          </Link>
        )}
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setCollapsed(!collapsed)}
          className="h-8 w-8"
        >
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
        </Button>
      </div>

      <nav className="flex-1 overflow-y-auto p-4 space-y-1">
        {navigation.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(item.href + '/');
          return (
            <Link
              key={item.name}
              href={item.href}
              className={cn(
                'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-primary text-primary-foreground'
                  : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                collapsed && 'justify-center'
              )}
              title={collapsed ? item.name : undefined}
            >
              <item.icon className="h-5 w-5 flex-shrink-0" />
              {!collapsed && <span>{item.name}</span>}
            </Link>
          );
        })}

        <button
          type="button"
          onClick={() => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true, ctrlKey: true }))}
          className={cn(
            'mt-2 flex w-full items-center justify-between rounded-md border border-border px-3 py-1.5 text-xs text-muted-foreground hover:text-foreground',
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

      <div className="border-t p-4">
        {!collapsed && isAuthenticated && user && (
          <div className="flex items-center gap-3 p-2 bg-muted rounded-lg mb-4">
            <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center">
              <span className="text-primary-foreground text-xs font-medium">
                {user.username?.[0]?.toUpperCase() || 'U'}
              </span>
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium truncate">{user.username}</p>
              <p className="text-xs text-muted-foreground truncate">{user.email}</p>
            </div>
          </div>
        )}
        <Button
          variant="ghost"
          className={cn('w-full justify-start', collapsed && 'justify-center')}
          onClick={logout}
        >
          <LogOut className="h-4 w-4 mr-2" />
          {!collapsed && <span>Sign Out</span>}
        </Button>
      </div>
    </aside>
  );
}