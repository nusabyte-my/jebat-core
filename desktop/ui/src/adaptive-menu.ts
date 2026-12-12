/**
 * The composer's adaptive menu: slash commands, runtime skills, @mentions.
 *
 * One entry type for everything the menu can offer, one ranking function, so
 * the keyboard, the mouse and the palette all see the same list in the same
 * order. Pure and deterministic - no signals, no DOM - so it can be tested
 * without a webview.
 */

export type MenuKind = "command" | "skill" | "mention";

export interface MenuEntry {
  /** Stable DOM id fragment, also the `aria-activedescendant` suffix. */
  key: string;
  kind: MenuKind;
  /** What is shown in mono on the left (`/forge`, `@lekir`, `/jebat`). */
  label: string;
  /** The right-hand hint: what picking it does. */
  hint: string;
  /** Text written into the composer when picked (completion). */
  insert: string;
  /** Runs immediately instead of just completing the text. */
  run?: string;
  /** Skill entries write a prompt line instead of running a command. */
  skill?: boolean;
}

export interface SlashSource {
  cmd: string;
  hint: string;
}

export interface SkillSource {
  name: string;
  source: string;
}

export interface MentionSource {
  id: string;
  name: string;
  role: string;
}

/** Filtered lists stay short; an empty query is the browsable catalog. */
const MAX_COMMANDS = 8;
const MAX_COMMAND_CATALOG = 20;
const MAX_MENTIONS = 6;

/** Rank by where the query matches: prefix first, then word start, then inside. */
export function fuzzyScore(text: string, query: string): number {
  if (!query) return 1;
  const t = text.toLowerCase();
  const q = query.toLowerCase();
  if (t === q) return 100;
  if (t.startsWith(q)) return 80 - (t.length - q.length) * 0.1;
  const word = new RegExp(`(^|[\\s/._-])${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
  if (word.test(t)) return 60;
  if (t.includes(q)) return 40;
  // Subsequence match ("fge" -> "forge") so a half-remembered name still hits.
  let i = 0;
  for (const ch of t) if (ch === q[i]) i++;
  return i === q.length ? 20 : 0;
}

/**
 * The slash query: the draft starts with `/` and is still one token.
 * Returns null when the menu should stay closed.
 */
export function slashQuery(draft: string): string | null {
  if (!/^\/\S*$/.test(draft)) return null;
  return draft.slice(1).toLowerCase();
}

/** The mention query: an `@word` at the end of the draft. */
export function mentionQuery(draft: string): string | null {
  const m = draft.match(/(?:^|\s)@([\w-]*)$/);
  return m ? m[1].toLowerCase() : null;
}

/** Commands + skills for the current draft, best match first. */
export function slashEntries(
  commands: SlashSource[],
  skills: SkillSource[],
  query: string,
): MenuEntry[] {
  const all: MenuEntry[] = [
    ...commands.map((c) => ({
      key: `cmd-${c.cmd.slice(1)}`,
      kind: "command" as const,
      label: c.cmd,
      hint: c.hint,
      insert: `${c.cmd} `,
      run: c.cmd,
    })),
    ...skills.map((s) => ({
      key: `skill-${s.name}`,
      kind: "skill" as const,
      label: `/${s.name}`,
      hint: `skill · ${s.source}`,
      insert: `use the ${s.name} skill: `,
      skill: true,
    })),
  ];
  const limit = query ? MAX_COMMANDS : MAX_COMMAND_CATALOG;
  return all
    .map((e) => ({ e, score: fuzzyScore(e.label.slice(1), query) }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map((x) => x.e);
}

/** Crew members for the current `@` fragment, best match first. */
export function mentionEntries(crew: MentionSource[], query: string): MenuEntry[] {
  return crew
    .map((a) => ({ a, score: Math.max(fuzzyScore(a.id, query), fuzzyScore(a.name, query)) }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, MAX_MENTIONS)
    .map(({ a }) => ({
      key: `mention-${a.id}`,
      kind: "mention" as const,
      label: `@${a.id}`,
      hint: a.role,
      insert: `@${a.id} `,
    }));
}

/** One list for the menu: slash entries win while they exist, mentions after. */
export function menuEntries(
  draft: string,
  commands: SlashSource[],
  skills: SkillSource[],
  crew: MentionSource[],
): MenuEntry[] {
  const sq = slashQuery(draft);
  if (sq !== null) return slashEntries(commands, skills, sq);
  const mq = mentionQuery(draft);
  if (mq !== null) return mentionEntries(crew, mq);
  return [];
}

/**
 * What Tab / Enter on the highlighted entry does:
 * - complete: fill the composer (Tab, and Enter on a skill or mention)
 * - run:      execute the command now (Enter on a command)
 */
export function pickAction(entry: MenuEntry, completeOnly: boolean): "run" | "complete" {
  if (completeOnly) return "complete";
  return entry.kind === "command" ? "run" : "complete";
}

/** Clamp a keyboard cursor into the current list (it may have shrunk). */
export function clampCursor(cursor: number, length: number): number {
  if (length <= 0) return 0;
  return Math.max(0, Math.min(cursor, length - 1));
}
