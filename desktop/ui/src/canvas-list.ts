/**
 * Canvas list model: what the canvas column shows and in what order.
 *
 * Pure and deterministic (no signals, no DOM) so the ordering can be tested
 * without a webview. The panel keeps the reactive part; this decides.
 */

export interface CanvasItem {
  id: string;
  lang: string;
  code: string;
  agentId: string;
  ts: number;
}

export type CanvasFilter = "all" | "page" | "code" | "data";

const PAGE_LANGS: Record<string, true> = {
  html: true, htm: true, svg: true, xml: true, md: true, markdown: true,
};
const DATA_LANGS: Record<string, true> = {
  json: true, yaml: true, yml: true, csv: true, tsv: true, toml: true, sql: true, txt: true,
};

/** Which filter bucket a language falls in: page, code, or data. */
export function langKind(lang: string): Exclude<CanvasFilter, "all"> {
  const l = lang.toLowerCase();
  if (PAGE_LANGS[l]) return "page";
  if (DATA_LANGS[l]) return "data";
  return "code";
}

export const FILTER_LABEL: Record<CanvasFilter, string> = {
  all: "all",
  page: "pages",
  code: "code",
  data: "data",
};

/** Newest first, filtered, capped - the order the list renders in. */
export function canvasList(items: CanvasItem[], filter: CanvasFilter = "all", limit = 50): CanvasItem[] {
  return [...items]
    .sort((a, b) => b.ts - a.ts)
    .filter((a) => filter === "all" || langKind(a.lang) === filter)
    .slice(0, limit);
}

/** One line that names an artifact in the list: first non-empty line, trimmed. */
export function artifactLabel(code: string, max = 48): string {
  const line = code.split("\n").find((l) => l.trim().length > 0) ?? "";
  const clean = line.trim().replace(/^#+\s*/, "");
  return clean.length > max ? `${clean.slice(0, max - 1)}…` : clean;
}

/** The filter after ← / →, wrapping, so arrow keys never dead-end. */
export function stepFilter(current: CanvasFilter, delta: 1 | -1): CanvasFilter {
  const all: CanvasFilter[] = ["all", "page", "code", "data"];
  const i = all.indexOf(current);
  return all[(i + delta + all.length) % all.length];
}
