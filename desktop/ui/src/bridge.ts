/**
 * Bridge to the Rust shell.
 *
 * Inside the Tauri webview the commands are real
 * (`runtime_status`, `models`, `tools`, `prompt` in src-tauri/src/lib.rs).
 * In a plain browser (`npm run dev` without the shell) a mock keeps the UI
 * usable so layout work never depends on the runtime being up.
 */

export interface Provider {
  id: string;
  kind: string;
  model: string;
  active: boolean;
}

export interface ModelsPayload {
  active: string;
  providers: Provider[];
}

export interface PromptReply {
  text: string;
  provider?: string;
  model?: string;
  tokens?: number;
  latency_ms?: number;
  tools?: string[];
  /** One entry per tool call the agent really made, in order. */
  tool_log?: { tool: string; args: Record<string, unknown>; ms: number; ok: boolean; out?: string }[];
  /** The host stopped the prompt; `text` is whatever streamed before that. */
  cancelled?: boolean;
}

const isTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  if (!isTauri()) return mockInvoke<T>(cmd, args);
  const { invoke: raw } = await import("@tauri-apps/api/core");
  return raw<T>(cmd, args);
}

export interface SkillEntry {
  name: string;
  source: string;
}

export const runtimeStatus = () => invoke<boolean>("runtime_status");
export const models = () => invoke<ModelsPayload>("models");
export const tools = () => invoke<{ tools: string[] }>("tools");
export const skills = () => invoke<{ skills: SkillEntry[] }>("skills");

export interface McpServer {
  name: string;
  transport: string;
  enabled: boolean;
  where: string;
}
export interface McpSource {
  id: string;
  path: string | null;
}
export interface McpPayload {
  servers: McpServer[];
  sources: McpSource[];
  config: string;
  added?: string[];
  skipped?: string[];
  replaced?: string[];
}
export const mcp = (params?: Record<string, unknown>) =>
  invoke<McpPayload>("mcp", { params });

/** Compute plane: { action: status | create | run | put | get | preview | stop } */
export const sandbox = (params: Record<string, unknown>) =>
  invoke<Record<string, unknown>>("sandbox", { params });

/** Workbench: worktrees, orchestration, sessions and bots.
 *  method: "worktree" | "orchestrate" | "session" | "bot" */
export const workbench = (method: string, params: Record<string, unknown> = {}) =>
  invoke<Record<string, unknown>>("workbench", { method, params });
export const sendPrompt = (
  text: string,
  opts?: { provider?: string; model?: string; maxIterations?: number; planFirst?: boolean; maxTokens?: number; fallback?: { provider?: string; model: string }; stream?: boolean; clientId?: string; agent?: string; sessionId?: string },
) =>
  invoke<PromptReply>("prompt", {
    text,
    provider: opts?.provider || undefined,
    model: opts?.model || undefined,
    max_iterations: opts?.maxIterations,
    max_tokens: opts?.maxTokens,
    plan_first: opts?.planFirst,
    fallback: opts?.fallback,
    stream: opts?.stream,
    client_id: opts?.clientId,
    agent: opts?.agent,
    session_id: opts?.sessionId,
  });

export interface StreamDelta {
  /** Echo of the prompt's `clientId`, so concurrent prompts can be told apart. */
  client_id?: string;
  text: string;
}

/**
 * Live slices of an in-flight prompt's reply, emitted by the shell as
 * `prompt-delta`. Returns an unlisten function. Browser preview: no-op.
 */
export const onPromptDelta = async (cb: (d: StreamDelta) => void): Promise<() => void> => {
  if (!isTauri()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  const unlisten = await listen<StreamDelta>("prompt-delta", (e) => cb(e.payload));
  return unlisten;
};

/** Stop the prompt the runtime is running; its reply comes back cancelled. */
export const cancelPrompt = (clientId?: string) =>
  invoke<null>("cancel_prompt", { clientId: clientId || undefined });
export const openPreview = (html: string) => invoke<string>("open_preview", { html });
/** Open a local file with the system opener - one click from a path in a reply. */
export const openPath = (path: string) => invoke<void>("open_path", { path });
/** Read a local text file (capped at 512 KiB by the shell). */
export const readTextFile = (path: string) => invoke<string>("read_text_file", { path });
/** Inline media produced by an agent (video_make, sandbox): path -> data URL. */
export const mediaDataUrl = (path: string) => invoke<string>("media_data_url", { path });
export const appVersion = () => invoke<string>("app_version");

export interface McpPairing {
  url: string;
  token?: string | null;
  paired_at: number;
  server_name: string;
  server_version: string;
  protocol_version: string;
  tools: number;
}

/** The remote MCP endpoint this desktop is paired with, if any. */
export const mcpPairing = () => invoke<McpPairing | null>("mcp_pairing");
/** Handshake with a remote MCP server and pull its tool catalog. */
export const mcpPair = (url: string, token?: string) =>
  invoke<{ url: string; server: string; version: string; tools: number }>("mcp_pair", {
    url,
    token: token || null,
  });
export const mcpUnpair = () => invoke<void>("mcp_unpair");

/** Start the Telegram gateway: messages from allowed chats reach JEBAT. */
export const telegramStart = (token: string, allowlist: string[]) =>
  invoke<{ username?: string; first_name?: string }>("telegram_start", { token, allowlist });
export const telegramStop = () => invoke<void>("telegram_stop");
export const telegramStatus = () =>
  invoke<{ running: boolean; who: string | null }>("telegram_status");

/** Open the full WebUI dashboard as a second window (starts its server if needed). */
export const openWebui = (port = 8787) =>
  invoke<{ url: string; started: boolean }>("open_webui", { port });
export const runTool = (name: string, args: Record<string, unknown> = {}, approved = false) =>
  invoke<{ result: string }>("run_tool", { name, args, approved });
export const resolveApproval = (id: string, approved: boolean) =>
  invoke<void>("resolve_approval", { id, approved });

export interface ApprovalEvent {
  id: string;
  action: string;
  details: string;
  /** The agent that asked, when the caller named one. */
  agent?: string;
}

const previewApprovalSubs: ((req: ApprovalEvent) => void)[] = [];

/* Browser preview only: `window.jebatPreview.approval({...})` raises a gated
 * action so the inbox/approve path can be exercised without the Rust shell. */
if (typeof window !== "undefined" && !isTauri()) {
  (window as unknown as { jebatPreview?: unknown }).jebatPreview = {
    approval: (req: ApprovalEvent) => previewApprovalSubs.forEach((cb) => cb(req)),
  };
}

/** Subscribe to runtime approval requests. Returns an unlisten function. */
export async function onApprovalRequest(cb: (req: ApprovalEvent) => void): Promise<() => void> {
  if (!isTauri()) {
    // Browser preview: let the mock (and only the mock) raise a gated action so
    // the inbox path stays exercisable without the Rust shell.
    previewApprovalSubs.push(cb);
    return () => {
      const i = previewApprovalSubs.indexOf(cb);
      if (i >= 0) previewApprovalSubs.splice(i, 1);
    };
  }
  const { listen } = await import("@tauri-apps/api/event");
  const unlisten = await listen<ApprovalEvent>("approval-request", (e) => cb(e.payload));
  return unlisten;
}

/* ---------- browser-only mock ---------- */

const mockProviders: ModelsPayload = {
  active: "nvidia",
  providers: [
    { id: "nvidia", kind: "openai-compat", model: "nvidia/nemotron-3-ultra-550b-a55b", active: true },
    { id: "ollama-local", kind: "ollama", model: "qwen35heresy:latest", active: false },
    { id: "agentrouter", kind: "openai-compat", model: "deepseek-v4-flash", active: false },
  ],
};

async function mockInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const log = (window as unknown as { __MOCK_CALLS__?: unknown[] }).__MOCK_CALLS__;
  log?.push({ cmd, args });
  switch (cmd) {
    case "resolve_approval":
      return null as T;
    case "runtime_status":
      return false as T;
    case "app_version":
      return "0.1.0" as T;
    case "mcp_pairing":
      // Preview shows the paired state; a real shell reads ~/.jebat/desktop-mcp.json.
      return {
        url: "https://jebat.online/mcp",
        token: null,
        paired_at: 0,
        server_name: "jebat-mcp",
        server_version: "8.5.2",
        protocol_version: "2025-06-18",
        tools: 134,
      } as T;
    case "telegram_status":
      // Browser preview has no gateway; the rail renders the stopped state.
      return { running: false, who: null } as T;
    case "telegram_start":
      return { username: "jebat_preview" } as T;
    case "telegram_stop":
      return null as T;
    case "models":
      return mockProviders as T;
    case "tools":
      return { tools: ["read_file", "search_files", "terminal", "apply_patch"] } as T;
    case "skills":
      return {
        skills: [
          { name: "jebat", source: "builtin" },
          { name: "humm1ngb1rd-core", source: "builtin" },
        ],
      } as T;
    case "mcp":
      return {
        servers: [
          { name: "blender", transport: "stdio", enabled: true, where: "uvx blender-mcp" },
          { name: "scrapling", transport: "stdio", enabled: false, where: "uvx scrapling-mcp" },
        ],
        sources: [
          { id: "omp", path: "~/.omp/agent/mcp.json" },
          { id: "opencode", path: null },
          { id: "claude", path: "~/.claude.json" },
        ],
        config: "~/.jebat/config.yaml",
      } as T;
    case "workbench": {
      // Browser preview: canned records so every tab renders real rows.
      const method = String(args?.method ?? "");
      const params = (args?.params ?? {}) as Record<string, unknown>;
      const now = Date.now() / 1000;
      if (method === "worktree") {
        if (params.action === "list") {
          return {
            worktrees: [
              { id: "20261212-021500-a1b2c3", path: ".jebat/worktrees/20261212-021500-a1b2c3", branch: "jebat/20261212-021500-a1b2c3", task: "fix the parser", state: "active", agent: { status: "idle" } },
              { id: "20261212-020130-d4e5f6", path: ".jebat/worktrees/20261212-020130-d4e5f6", branch: "jebat/20261212-020130-d4e5f6", task: "write migration tests", state: "merged", agent: { status: "done" } },
            ],
          } as T;
        }
        if (params.action === "create") {
          return { id: "20261212-new", path: ".jebat/worktrees/new", branch: "jebat/new", task: String(params.task ?? ""), state: "active" } as T;
        }
        return { ok: true } as T;
      }
      if (method === "orchestrate") {
        if (params.action === "plan") {
          await new Promise<void>((r) => setTimeout(r, 500));
          return { tasks: ["slice 1: audit the parser entry points", "slice 2: write the failing tests", "slice 3: patch the error paths"] } as T;
        }
        if (params.action === "run") {
          await new Promise<void>((r) => setTimeout(r, 1200));
          return {
            run_id: "20261212-021500-mock",
            status: "completed",
            workers: [
              { index: 0, task: "slice 1", status: "completed", diff_stat: " 2 files changed, 14 insertions(+)", answer: "audited the parser entry points" },
              { index: 1, task: "slice 2", status: "completed", diff_stat: " 1 file changed, 40 insertions(+)", answer: "wrote 6 failing tests" },
              { index: 2, task: "slice 3", status: "completed", diff_stat: " 1 file changed, 9 insertions(+)", answer: "patched the error paths" },
            ],
          } as T;
        }
        return { runs: [] } as T;
      }
      if (method === "session") {
        if (params.action === "list") {
          return {
            sessions: [
              { id: "6b1b6e3b77a049e4", title: "write a parser for me", surface: "cli", updated_at: now - 300 },
              { id: "c2d9f4a1e8b7a310", title: "audit the nginx vhost", surface: "desktop", updated_at: now - 3600 },
            ],
          } as T;
        }
        return { ok: true } as T;
      }
      if (method === "bot") {
        if (params.action === "list") {
          return {
            bots: [
              { slug: "review-bot", name: "Review Bot", schedule: { every: "15m" }, triggers: [{ source: "slack", event: "app_mention" }], memory_bytes: 1536 },
              { slug: "ops-bot", name: "Ops Bot", schedule: null, triggers: [{ source: "linear", event: "issue_created" }, { source: "github", event: "check_failed" }], memory_bytes: 4096 },
            ],
          } as T;
        }
        if (params.action === "run_due" || params.action === "work") {
          await new Promise<void>((r) => setTimeout(r, 700));
          return { outcomes: [{ slug: String(params.slug ?? "review-bot"), status: "completed", answer: "checked the queue: nothing needs you", elapsed: 0.7 }] } as T;
        }
        return { ok: true } as T;
      }
      return {} as T;
    }
    case "run_tool": {
      await new Promise((r) => setTimeout(r, 400));
      const name = String(args?.name ?? "");
      return { result: `mock ${name}: launch the Tauri shell for real tool execution` } as T;
    }
    case "prompt": {
      const text = String(args?.text ?? "");
      await new Promise((r) => setTimeout(r, 650));
      const reply = (t: string): T =>
        ({ text: t, provider: "mock", model: "mock", tokens: 0, latency_ms: 650, tools: [] }) as T;
      // Deterministic orchestration loop so the handshake is testable in the
      // browser preview: orchestrator hands off, target answers, summary closes.
      if (text.includes("[orchestration summary]")) {
        return reply("Lekir finished the landing page - the HTML is in your Canvas tab, ready to open or pop out.");
      }
      if (text.includes("[handoff]")) {
        return reply(
          "```html\n<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\" />\n<title>Nusabyte - Ship faster</title>\n<style>\nbody{margin:0;font-family:system-ui,sans-serif;background:#0d0d0d;color:#f2efe9}\n.hero{min-height:100vh;display:grid;place-items:center;text-align:center;background:radial-gradient(circle at 30% 20%,#2a1d0e,#0d0d0d 60%)}\nh1{font-size:56px;margin:0 0 12px;letter-spacing:-1px}\np{color:#b9b3a8;max-width:520px;margin:0 auto 28px}\na{display:inline-block;padding:12px 22px;border-radius:8px;background:#c96f2f;color:#fff;text-decoration:none;font-weight:600}\n</style>\n</head>\n<body>\n<section class=\"hero\">\n<div>\n<h1>Ship faster with Nusabyte</h1>\n<p>One command line, every agent, zero friction. Build, test and deploy without leaving your terminal.</p>\n<a href=\"#start\">Get started</a>\n</div>\n</section>\n</body>\n</html>\n```",
        );
      }
      if (text.includes("[orchestration]")) {
        if (/landing page/i.test(text)) {
          return reply('{"handoff": {"to": "lekir", "task": "Build a simple HTML landing page"}}');
        }
        return reply(`mock orchestrator (browser preview): you said "${text}". Launch the Tauri shell for the real JEBAT runtime.`);
      }
      return reply(`mock runtime (browser preview): you said "${text}". Launch the Tauri shell for the real JEBAT runtime.`);
    }
    default:
      throw new Error(`unknown command: ${cmd}`);
  }
}
