import type { ToolCall } from "./mock";

/**
 * Turn the runtime's tool log into render-ready cards.
 *
 * A retried call arrives as two identical entries in a row; showing both
 * makes one action look like two. Consecutive duplicates collapse to the
 * first, so a silent retry never doubles the card count.
 */
export function toolCards(names: unknown, log?: unknown): ToolCall[] | undefined {
  if (Array.isArray(log) && log.length) {
    const rows = log.filter((entry, i) => {
      const e = (entry ?? {}) as { tool?: string; args?: Record<string, unknown> };
      const prev = (log[i - 1] ?? {}) as { tool?: string; args?: Record<string, unknown> };
      return i === 0 || e.tool !== prev.tool || JSON.stringify(e.args ?? {}) !== JSON.stringify(prev.args ?? {});
    });
    return rows.map((entry, i) => {
      const e = (entry ?? {}) as { tool?: string; args?: Record<string, unknown>; ms?: number; ok?: boolean; out?: string };
      const args = e.args ?? {};
      const command = [args.shell, args.cmd, args.command, args.code, args.path]
        .find((v) => typeof v === "string" && v.trim()) as string | undefined;
      return {
        id: `tc${Date.now()}${i}`,
        tool: String(e.tool ?? "tool"),
        arg: command ? command.trim().split("\n")[0].slice(0, 160) : JSON.stringify(args).slice(0, 160),
        verdict: e.ok === false ? "FAIL" : "PASS",
        sandbox: e.tool === "agent_sandbox" ? "docker" : "bwrap",
        ms: e.ms ?? 0,
        out: e.out,
      };
    });
  }
  if (!Array.isArray(names) || names.length === 0) return undefined;
  return names.map((n, i) => ({
    id: `tc${Date.now()}${i}`,
    tool: String(n),
    arg: "",
    verdict: "PASS",
    sandbox: "bwrap",
    ms: 0,
  }));
}
