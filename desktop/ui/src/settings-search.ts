/**
 * Settings search + keyboard model.
 *
 * Every tab is a set of cards; searching should reach a card in any tab, not
 * just the visible one. The index is declared here (label + keywords per
 * card), so a card that is renamed is renamed in one place and the search
 * stays honest instead of drifting from the markup.
 *
 * Pure and deterministic - no signals, no DOM - so it is testable without a
 * webview.
 */

export type Tab = "agents" | "avatar" | "skills" | "app" | "plugins" | "providers";

export const TABS: Tab[] = ["agents", "avatar", "skills", "app", "plugins", "providers"];

export const TAB_LABEL: Record<Tab, string> = {
  agents: "Agents",
  avatar: "Avatar",
  skills: "Skills",
  app: "App",
  plugins: "MCP / Plugins",
  providers: "API / OAuth / BYOK",
};

export interface SettingsEntry {
  /** DOM id of the card, so a hit can be scrolled to and focused. */
  key: string;
  tab: Tab;
  label: string;
  /** Extra words a person would search for but that are not in the label. */
  keywords: string;
}

export const SETTINGS_INDEX: SettingsEntry[] = [
  { key: "new-agent", tab: "agents", label: "New agent", keywords: "create add wizard template crew specialist" },
  { key: "agents-roster", tab: "agents", label: "Agent roster", keywords: "crew autonomy model skills sandbox avatar name role" },
  { key: "avatar", tab: "avatar", label: "Avatar", keywords: "glyph image state size upload face" },
  { key: "skills", tab: "skills", label: "Skills", keywords: "runtime skill per agent toggle capability" },
  { key: "pairing", tab: "plugins", label: "Pair with jebat.online", keywords: "mcp server endpoint api key connect" },
  { key: "telegram", tab: "plugins", label: "Telegram gateway", keywords: "channel bot token allowlist phone message" },
  { key: "mcp-import", tab: "plugins", label: "Import MCP servers", keywords: "mcp sources omp claude opencode config" },
  { key: "mcp-servers", tab: "plugins", label: "Configured MCP servers", keywords: "mcp enabled transport stdio server list" },
  { key: "mcp-add", tab: "plugins", label: "Add MCP server", keywords: "mcp new server command url" },
  { key: "always-approved", tab: "app", label: "Auto-approved tools", keywords: "approval always allow permission trust" },
  { key: "inference", tab: "app", label: "Inference", keywords: "default model fallback provider" },
  { key: "density", tab: "app", label: "Density", keywords: "compact comfortable spacing layout" },
  { key: "approval-mode", tab: "app", label: "Approval mode", keywords: "ask yolo auto approve" },
  { key: "reset", tab: "app", label: "Reset all settings", keywords: "clear defaults wipe" },
  { key: "providers", tab: "providers", label: "Providers", keywords: "api key byok oauth local base url model paste reveal device flow" },
];

/** Rank by where the query matches: label prefix beats a keyword hit. */
export function searchSettings(query: string): SettingsEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return SETTINGS_INDEX.map((e) => {
    const label = e.label.toLowerCase();
    const hay = `${label} ${e.keywords} ${TAB_LABEL[e.tab].toLowerCase()}`;
    const score = label.startsWith(q) ? 4 : label.includes(q) ? 3 : hay.includes(q) ? 1 : 0;
    return { e, score };
  })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((x) => x.e);
}

/**
 * The tab strip's roving focus: Left/Right move, Home/End jump, and the
 * selection wraps so a held arrow key never dead-ends.
 */
export function stepTab(current: Tab, key: "ArrowLeft" | "ArrowRight" | "Home" | "End"): Tab {
  const i = TABS.indexOf(current);
  if (key === "Home") return TABS[0];
  if (key === "End") return TABS[TABS.length - 1];
  const delta = key === "ArrowRight" ? 1 : -1;
  return TABS[(i + delta + TABS.length) % TABS.length];
}
