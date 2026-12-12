/**
 * Canvas artifacts: code blocks that agent replies produce, kept so they can
 * be previewed in the side panel or popped out into a full-screen view.
 */

import { createSignal } from "solid-js";

export interface Artifact {
  id: string;
  lang: string;
  code: string;
  agentId: string;
  ts: number;
}

const [artifacts, setArtifacts] = createSignal<Artifact[]>([]);
const [activeId, setActiveId] = createSignal<string | null>(null);
const [popup, setPopup] = createSignal(false);

export { artifacts, activeId, popup, setActiveId, setPopup };

export const activeArtifact = (): Artifact | undefined => {
  const list = artifacts();
  return list.find((a) => a.id === activeId()) ?? list[list.length - 1];
};

let seq = 0;

export interface CodeBlock {
  lang: string;
  code: string;
  /** Where this block came from, when the reply said so - enables the diff. */
  file?: string;
}

/** Line diff (LCS) between a file on disk and a block: what an edit changed. */
export function lineDiff(before: string, after: string): { sign: "+" | "-" | " "; text: string }[] {
  const a = before === "" ? [] : before.split("\n");
  const b = after === "" ? [] : after.split("\n");
  // Cap the table: a giant file would otherwise allocate a huge matrix.
  if (a.length * b.length > 1_000_000) {
    return [
      ...a.map((text) => ({ sign: "-" as const, text })),
      ...b.map((text) => ({ sign: "+" as const, text })),
    ];
  }
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { sign: "+" | "-" | " "; text: string }[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) out.push({ sign: " ", text: a[i++] }), j++;
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ sign: "-", text: a[i++] });
    else out.push({ sign: "+", text: b[j++] });
  }
  while (i < a.length) out.push({ sign: "-", text: a[i++] });
  while (j < b.length) out.push({ sign: "+", text: b[j++] });
  return out;
}

/** Split an agent reply into prose and fenced code blocks. */
/** A tool call a model wrote as raw JSON instead of a fenced block:
 *  {"agent_id": "lekir", "command": "mkdir -p … && cat > f << 'EOF' …"} */
type ShellCall = { command: string; agent?: string };

/** Pull balanced JSON objects with a `command` out of plain text. */
function scanShellCalls(text: string): { rest: string; calls: ShellCall[] } {
  const calls: ShellCall[] = [];
  let rest = "";
  let i = 0;
  while (i < text.length) {
    const start = text.indexOf("{", i);
    if (start === -1) {
      rest += text.slice(i);
      break;
    }
    rest += text.slice(i, start);
    // Walk to the matching brace, string-aware, so braces inside strings survive.
    let depth = 0;
    let inStr = false;
    let esc = false;
    let end = -1;
    for (let j = start; j < text.length; j++) {
      const c = text[j];
      if (inStr) {
        if (esc) esc = false;
        else if (c === "\\") esc = true;
        else if (c === '"') inStr = false;
      } else if (c === '"') inStr = true;
      else if (c === "{") depth++;
      else if (c === "}" && --depth === 0) {
        end = j + 1;
        break;
      }
    }
    if (end === -1) {
      rest += text.slice(start);
      break;
    }
    const span = text.slice(start, end);
    let call: ShellCall | null = null;
    try {
      const o = JSON.parse(span) as Record<string, unknown>;
      if (o && typeof o.command === "string" && o.command.trim()) {
        call = { command: o.command, agent: typeof o.agent_id === "string" ? o.agent_id : undefined };
      }
    } catch {
      /* not JSON - keep it as prose */
    }
    if (call) calls.push(call);
    else rest += span;
    i = end;
  }
  return { rest, calls };
}

const HEREDOC = /cat\s*>\s*('?)([^\s'"]+)\1\s*<<-?\s*'?([A-Za-z_]\w*)'?\r?\n([\s\S]*?)\r?\n\3(\r?\n|$)/;
const LANG_BY_EXT: Record<string, string> = {
  html: "html", htm: "html", svg: "svg", css: "css", js: "js", mjs: "js", jsx: "jsx",
  ts: "ts", tsx: "tsx", json: "json", md: "md", py: "py", sh: "bash", bash: "bash",
  yml: "yaml", yaml: "yaml", toml: "toml", rs: "rust", go: "go", java: "java",
  c: "c", h: "h", cpp: "cpp", sql: "sql", txt: "text",
};
const fileLang = (path: string) => LANG_BY_EXT[path.split(".").pop()?.toLowerCase() ?? ""] ?? "text";

/** Every fenced block in a reply, plus any block the reply was cut off inside. */
function extractBlocks(text: string): { prose: string; blocks: CodeBlock[]; truncated: boolean } {
  const re = /```([\w+-]*)\r?\n([\s\S]*?)```/g;
  const blocks: CodeBlock[] = [];
  let match: RegExpExecArray | null;
  let consumed = 0;
  while ((match = re.exec(text))) {
    consumed = re.lastIndex;
    const code = match[2].replace(/\s+$/, "");
    if (code.trim().length < 8) continue;
    blocks.push({ lang: (match[1] || "text").toLowerCase(), code });
  }
  // An opening fence with no closing fence: the reply hit its output limit
  // mid-file. Keep what exists rather than showing nothing in the canvas.
  const rest = text.slice(consumed);
  const open = /```([\w+-]*)[ \t]*\r?\n([\s\S]+)$/.exec(rest);
  let truncated = false;
  let prose = text.slice(0, consumed) + (open ? rest.slice(0, open.index) : rest);
  if (open && open[2].trim().length >= 8) {
    truncated = true;
    blocks.push({ lang: (open[1] || "text").toLowerCase(), code: open[2].replace(/\s+$/, "") });
    prose += "\n\n(the reply hit its length limit; the last file is cut off)\n";
  }
  prose = prose.replace(/\n{3,}/g, "\n\n").trim();
  // A tool call written as raw JSON becomes structure: the shell command, and
  // the file it writes as its own block (an HTML page then previews on the
  // canvas instead of showing as escape-sequence soup).
  const scanned = scanShellCalls(prose);
  prose = scanned.rest.replace(/\n{3,}/g, "\n\n").trim();
  for (const call of scanned.calls) {
    const hd = HEREDOC.exec(call.command);
    if (!hd) {
      blocks.push({ lang: "bash", code: call.command });
      continue;
    }
    const [, , path, delim, body] = hd;
    const lines = body.split("\n").length;
    blocks.push({
      lang: "bash",
      code: call.command.replace(hd[0], `cat > ${path} << '${delim}'\n# ${lines} lines - the file is below\n${delim}\n`),
    });
    blocks.push({ lang: fileLang(path), code: body, file: path });
  }
  return { prose, blocks, truncated };
}

export function splitReply(text: string): { prose: string; blocks: CodeBlock[] } {
  const { prose, blocks } = extractBlocks(text);
  return { prose, blocks };
}

/** Publish one code block as a canvas artifact and focus it. */
export function pushBlock(block: CodeBlock, agentId: string): Artifact {
  const art: Artifact = { id: `art-${++seq}`, lang: block.lang, code: block.code, agentId, ts: Date.now() };
  setArtifacts((prev) => [...prev, art]);
  setActiveId(art.id);
  return art;
}

/** Extract fenced code blocks from an agent reply and publish them. */
export function pushArtifacts(text: string, agentId: string): number {
  const added: Artifact[] = extractBlocks(text).blocks.map(
    (b) => ({ id: `art-${++seq}`, lang: b.lang, code: b.code, agentId, ts: Date.now() }),
  );
  if (added.length) {
    setArtifacts((prev) => [...prev, ...added]);
    setActiveId(added[added.length - 1].id);
  }
  return added.length;
}

export function removeArtifact(id: string) {
  const wasActive = activeId() === id;
  setArtifacts((prev) => prev.filter((a) => a.id !== id));
  // Removing what was open falls back to the newest remaining artifact
  // instead of leaving the preview empty while the list still has items.
  if (wasActive) {
    const rest = artifacts();
    setActiveId(rest.length ? rest[rest.length - 1].id : null);
  }
}

export function clearArtifacts() {
  setArtifacts([]);
  setActiveId(null);
}
