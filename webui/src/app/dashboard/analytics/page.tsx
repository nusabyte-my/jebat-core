'use client';

// Analytics from what this workstation actually recorded: the Agentix run
// registry, cost tracking and opt-in telemetry, read through /api/analytics.
// A store with no data shows as zero and says why (antislop R-17, R-38) --
// there are no fallback numbers here.

import * as React from 'react';
import nextDynamic from 'next/dynamic';
import { Activity, Bot, Clock, Database, Users } from 'lucide-react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { MetricCard } from '@/components/charts';

const BarChartComponent = nextDynamic(() => import('@/components/charts').then((m) => m.BarChartComponent), { ssr: false });
const PieChartComponent = nextDynamic(() => import('@/components/charts').then((m) => m.PieChartComponent), { ssr: false });

const CHART_COLORS = [
  'hsl(var(--chart-1))',
  'hsl(var(--chart-2))',
  'hsl(var(--chart-3))',
  'hsl(var(--chart-4))',
  'hsl(var(--chart-5))',
  'hsl(var(--chart-6))',
];

interface CostSummary {
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  total_cost_usd: number;
  records_count: number;
}

interface Analytics {
  runs: {
    total: number;
    toolCalls: number;
    bySolution: Record<string, number>;
    byProvider: Record<string, number>;
    byModel: Record<string, number>;
    byDate: Record<string, number>;
  };
  cost: { today: CostSummary; week: CostSummary };
  telemetry: {
    enabled: boolean;
    featureUsage: Record<string, number>;
    performance: Record<string, { avg_ms?: number; success_rate?: number; count?: number }>;
    sessions: { total_sessions: number; models_used: Record<string, number>; providers_used: Record<string, number>; avg_duration_ms: number };
  };
}

function formatNumber(num: number): string {
  if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`;
  if (num >= 1000) return `${(num / 1000).toFixed(1)}K`;
  return String(num);
}

function formatDuration(ms: number | null | undefined): string {
  if (!ms) return '0ms';
  if (ms < 1000) return `${ms.toFixed(0)}ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
  return `${(ms / 60000).toFixed(1)}m`;
}

const toPairs = (record: Record<string, number>) =>
  Object.entries(record).map(([name, value]) => ({ name, value }));

export default function AnalyticsDashboard() {
  const [data, setData] = React.useState<Analytics | null>(null);
  const [error, setError] = React.useState('');
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/analytics');
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? `HTTP ${res.status}`);
      setData(body);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'could not read the analytics stores');
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="h-12 w-12 animate-spin rounded-full border-b-2 border-primary" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="mx-auto max-w-md py-24 text-center">
        <p className="text-sm text-destructive">{error || 'no data'}</p>
        <p className="mt-2 text-sm text-muted-foreground">
          Is the JEBAT runtime installed? Set <code>PYTHON_BIN</code> to its python if it is not on PATH.
        </p>
        <Button variant="outline" className="mt-4" onClick={() => void load()}>
          Retry
        </Button>
      </div>
    );
  }

  const { runs, cost, telemetry } = data;
  const weekTokens = cost.week.total_tokens;
  const weekSpend = cost.week.total_cost_usd;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Analytics</h1>
          <p className="text-muted-foreground">
            From this workstation's own records: runs, tokens and opt-in telemetry.
          </p>
        </div>
        <Button variant="outline" onClick={() => void load()}>
          Refresh
        </Button>
      </div>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-5">
        <MetricCard title="Recorded runs" value={formatNumber(runs.total)} icon={<Activity className="h-5 w-5" />} />
        <MetricCard title="Tool calls" value={formatNumber(runs.toolCalls)} icon={<Bot className="h-5 w-5" />} />
        <MetricCard title="Tokens this week" value={formatNumber(weekTokens)} icon={<Database className="h-5 w-5" />} />
        <MetricCard title="Spend this week" value={`$${weekSpend.toFixed(2)}`} icon={<Clock className="h-5 w-5" />} />
        <MetricCard
          title="Telemetry sessions"
          value={formatNumber(telemetry.sessions.total_sessions)}
          icon={<Users className="h-5 w-5" />}
        />
      </div>

      <Tabs defaultValue="runs" className="space-y-4">
        <TabsList className="grid w-full grid-cols-3">
          <TabsTrigger value="runs">Runs</TabsTrigger>
          <TabsTrigger value="cost">Tokens &amp; Cost</TabsTrigger>
          <TabsTrigger value="telemetry">Telemetry</TabsTrigger>
        </TabsList>

        <TabsContent value="runs" className="space-y-6">
          {runs.total === 0 ? (
            <EmptyState
              title="No runs recorded yet."
              body="Run an agent (jebat agentix run …), then refresh: every llm run persists its brief, messages and result."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              <BarChartComponent
                title="Runs by solution"
                subtitle={`${runs.total} recorded runs`}
                data={toPairs(runs.bySolution)}
                bars={[{ dataKey: 'value', name: 'Runs', color: CHART_COLORS[0] }]}
                xAxisKey="name"
                layout="horizontal"
                height={300}
              />
              <PieChartComponent
                title="Runs by provider"
                subtitle="Which backend served the runs"
                data={toPairs(runs.byProvider)}
                height={300}
              />
              <BarChartComponent
                title="Runs by day"
                subtitle="The last fourteen recorded days"
                data={toPairs(runs.byDate)}
                bars={[{ dataKey: 'value', name: 'Runs', color: CHART_COLORS[1] }]}
                xAxisKey="name"
                layout="horizontal"
                height={300}
              />
              <PieChartComponent
                title="Runs by model"
                subtitle="Which model the runs used"
                data={toPairs(runs.byModel)}
                height={300}
              />
            </div>
          )}
        </TabsContent>

        <TabsContent value="cost" className="space-y-6">
          {cost.week.records_count === 0 ? (
            <EmptyState
              title="No token records yet."
              body="Costs are recorded per model call. Once an agent runs against a provider, the daily and weekly totals appear here."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-3">
              <Card>
                <CardHeader><CardTitle className="text-sm font-medium text-muted-foreground">Today</CardTitle></CardHeader>
                <CardContent>
                  <div className="text-3xl font-bold">${cost.today.total_cost_usd.toFixed(2)}</div>
                  <p className="text-xs text-muted-foreground">
                    {formatNumber(cost.today.total_tokens)} tokens · {cost.today.records_count} records
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardHeader><CardTitle className="text-sm font-medium text-muted-foreground">This week</CardTitle></CardHeader>
                <CardContent>
                  <div className="text-3xl font-bold">${cost.week.total_cost_usd.toFixed(2)}</div>
                  <p className="text-xs text-muted-foreground">
                    {formatNumber(cost.week.total_tokens)} tokens · {cost.week.records_count} records
                  </p>
                </CardContent>
              </Card>
              <Card>
                <CardHeader><CardTitle className="text-sm font-medium text-muted-foreground">Input / output</CardTitle></CardHeader>
                <CardContent>
                  <div className="text-3xl font-bold">
                    {formatNumber(cost.week.total_input_tokens)}/{formatNumber(cost.week.total_output_tokens)}
                  </div>
                  <p className="text-xs text-muted-foreground">Prompt tokens / completion tokens</p>
                </CardContent>
              </Card>
            </div>
          )}
        </TabsContent>

        <TabsContent value="telemetry" className="space-y-6">
          {!telemetry.enabled ? (
            <EmptyState
              title="Telemetry is off."
              body="It is opt-in and local-first: jebat telemetry enable turns it on, and the events stay in ~/.jebat/telemetry until you export them. Nothing is sent anywhere by this page."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              <BarChartComponent
                title="Feature usage"
                subtitle="The last seven days"
                data={toPairs(telemetry.featureUsage)}
                bars={[{ dataKey: 'value', name: 'Uses', color: CHART_COLORS[2] }]}
                xAxisKey="name"
                layout="horizontal"
                height={300}
              />
              <Card>
                <CardHeader><CardTitle>Performance</CardTitle></CardHeader>
                <CardContent className="space-y-3">
                  {Object.entries(telemetry.performance).length === 0 && (
                    <p className="text-sm text-muted-foreground">No performance events recorded.</p>
                  )}
                  {Object.entries(telemetry.performance).map(([name, p]) => (
                    <div key={name} className="flex items-center justify-between text-sm">
                      <span className="font-mono">{name}</span>
                      <span className="text-muted-foreground">
                        {formatDuration(p.avg_ms)} · {((p.success_rate ?? 0) * 100).toFixed(0)}% · {p.count ?? 0} calls
                      </span>
                    </div>
                  ))}
                </CardContent>
              </Card>
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}

function EmptyState({ title, body }: { title: string; body: string }) {
  return (
    <div className="mx-auto max-w-lg py-16 text-center">
      <p className="text-sm font-medium">{title}</p>
      <p className="mt-2 text-sm text-muted-foreground">{body}</p>
    </div>
  );
}
