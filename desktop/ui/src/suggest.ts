/**
 * Next-step chips for the composer, derived from the latest exchange.
 *
 * Pure and deterministic: no model call, no state. The component hands in the
 * last reply and what the exchange was about; this picks chips that name the
 * actual subject instead of three generic verbs.
 */

/** An odd number of fences means a reply was cut off mid-block. */
export const unclosedFence = (text: string) => (text.match(/```/g)?.length ?? 0) % 2 === 1;

/**
 * Topic-shaped next steps. The subject picks one group; first match wins, so
 * order by how much the words narrow the work.
 */
const TOPIC_CHIPS: [RegExp, string[]][] = [
  [
    /\b(vulnerab\w*|exploit\w*|cve-\d|cvss|open ports?|port ?scan|exposure|pentest|attack surface)/i,
    ["rank findings by exploitability", "remediation plan for the top one", "which finding is reachable first?"],
  ],
  [
    /\b(seo|serp|keywords?|backlinks?|meta (description|tags?)|rankings?|crawl)/i,
    ["draft metadata for the weakest page", "what do we fix first?", "plan the next five pages"],
  ],
  [
    /\b(traceback|stack trace|exception|segfault|failing test|regression|bug)\b/i,
    ["fix the root cause, not the symptom", "add a regression test", "explain what broke"],
  ],
  [
    /\b(benchmark|latency|throughput|tokens?|cost|p9\d)\b/i,
    ["profile the slowest step", "show the cost per run", "cut the three biggest costs"],
  ],
  [
    /\b(report|findings|summary|evidence|appendix)\b/i,
    ["tighten the executive summary", "add an evidence table", "merge into one markdown file"],
  ],
  [
    /\b(component|function|module|refactor|typescript|python|endpoint)\b/i,
    ["review this for edge cases", "add tests for failure paths", "refactor the longest function"],
  ],
];

export interface SuggestionInput {
  /** The last reply's text (empty for a handoff card). */
  text: string;
  /** The handoff task, when the last message is a handshake card. */
  task?: string;
  /** The user message that started the exchange. */
  prior?: string;
  /** Whether the last reply carried tool cards. */
  tools?: boolean;
  /** Handshake status, so a done/errored handoff offers a recap. */
  handshakeStatus?: string;
}

export function suggestChips(input: SuggestionInput): string[] {
  const text = input.text.trim();
  // A running handoff has nothing to suggest from yet.
  const hs = input.handshakeStatus;
  if (hs === "working" || hs === "accepted") return [];
  const seed = [text, input.task ?? "", input.prior ?? ""].join("\n");
  const out: string[] = [];
  if (unclosedFence(text)) out.push("continue exactly where you stopped, no commentary");
  if (/\berror:/i.test(text)) out.push("retry");
  // The subject decides the rest, so the chips stop being generic.
  const topic = TOPIC_CHIPS.find(([re]) => re.test(seed));
  if (topic) out.push(...topic[1]);
  // The one file the exchange kept naming is the obvious next subject.
  const file = seed.match(/\b[\w./-]+\.(md|markdown|py|ts|tsx|js|json|ya?ml|csv|txt|png|svg)\b/i)?.[0];
  if (file) out.push(`open ${file.split("/").pop()} and walk me through it`);
  if (/```/.test(text)) out.push("preview this in the canvas");
  if (input.tools) out.push("explain the last tool run");
  if (hs === "done" || hs === "error") out.push("summarize what changed");
  // A reply that ends on a question is waiting for a decision.
  if (/\?\s*$/.test(text)) out.push("yes - go ahead with that");
  // Keep the row the same size: fill any gap, but keep what the subject earned.
  for (const g of ["go deeper", "make it shorter", "what else could we try"]) {
    if (out.length >= 3) break;
    if (!out.includes(g)) out.push(g);
  }
  return [...new Set(out)].slice(0, 3);
}
