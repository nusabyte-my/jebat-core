/**
 * Crew rail model: how the agent list is searched, grouped and filtered.
 *
 * Pure and deterministic - no signals, no DOM - so the ordering is testable
 * without a webview. The rail keeps the reactive part; this decides.
 */

export interface RailAgent {
  id: string;
  name: string;
  role: string;
  state: string;
  autonomy?: string;
  trusted?: boolean;
  running?: boolean;
}

export type RailFilter = "all" | "working" | "trusted";

export const FILTER_LABEL: Record<RailFilter, string> = {
  all: "all",
  working: "working",
  trusted: "trusted",
};

const FILTERS: RailFilter[] = ["all", "working", "trusted"];

/** The filter after ← / →, wrapping. */
export function stepFilter(current: RailFilter, delta: 1 | -1): RailFilter {
  const i = FILTERS.indexOf(current);
  return FILTERS[(i + delta + FILTERS.length) % FILTERS.length];
}

function matches(a: RailAgent, filter: RailFilter): boolean {
  if (filter === "working") return a.running === true;
  if (filter === "trusted") return a.trusted === true;
  return true;
}

/** Rank by where the query hits: name prefix > name > role/id. */
function score(a: RailAgent, query: string): number {
  const q = query.toLowerCase();
  const name = a.name.toLowerCase();
  if (name.startsWith(q)) return 3;
  if (name.includes(q)) return 2;
  if (`${a.role} ${a.id}`.toLowerCase().includes(q)) return 1;
  return 0;
}

/**
 * Filtered, searched, ordered: working agents first (they are what the rail
 * is for right now), then a stable order by name - so a dot never jumps
 * around the list while a search is open.
 */
export function railAgents(list: RailAgent[], filter: RailFilter, query: string): RailAgent[] {
  const q = query.trim();
  return list
    .filter((a) => matches(a, filter))
    .map((a) => ({ a, s: q ? score(a, q) : 1 }))
    .filter((x) => x.s > 0)
    .sort((x, y) => {
      if (!!y.a.running !== !!x.a.running) return y.a.running ? 1 : -1;
      if (x.s !== y.s) return y.s - x.s;
      return x.a.name.localeCompare(y.a.name);
    })
    .map((x) => x.a);
}

/** One-line summary under a section title: counts that match the list. */
export function railSummary(list: RailAgent[]): string {
  const working = list.filter((a) => a.running).length;
  return working ? `${list.length} agents · ${working} working` : `${list.length} agents`;
}
