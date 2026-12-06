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
}

/** Split an agent reply into prose and fenced code blocks. */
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
  setArtifacts((prev) => prev.filter((a) => a.id !== id));
  if (activeId() === id) setActiveId(null);
}

export function clearArtifacts() {
  setArtifacts([]);
  setActiveId(null);
}
