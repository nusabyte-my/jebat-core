import { For, Show, createEffect, createSignal, onCleanup, onMount } from "solid-js";
import { Avatar } from "./Avatar";
import type { Agent, AgentState, Handshake, Message, ToolCall } from "./mock";
import { agents, ledger } from "./mock";
import { pairingInfo, versionLine, refreshVersion } from "./version";
import {
  models,
  type Provider,
  onApprovalRequest,
  onPromptDelta,
  cancelPrompt,
  mediaDataUrl,
  openWebui,
  openPreview,
  openPath,
  readTextFile,
  resolveApproval,
  runTool,
  runtimeStatus,
  sandbox,
  sendPrompt,
  skills,
  telegramStatus,
  telegramStop,
  tools,
  type PromptReply,
} from "./bridge";
import { SettingsModal, type Tab } from "./Settings";
import Workbench from "./Workbench";
import {
  FILTER_LABEL as RAIL_FILTER_LABEL,
  railAgents,
  railSummary,
  stepFilter as stepRailFilter,
  type RailFilter,
} from "./rail-model";
import { suggestChips, unclosedFence } from "./suggest";
import {
  clampCursor,
  menuEntries,
  pickAction,
  type MenuEntry,
} from "./adaptive-menu";
import { toolCards } from "./cards";
import {
  addAgent,
  loadAlwaysApproved,
  removeAgent,
  saveAlwaysApproved,
  setAgent,
  setApp,
  settings,
  type AgentRoutine,
} from "./settings";
import {
  activeArtifact,
  artifacts,
  clearArtifacts,
  popup,
  pushArtifacts,
  lineDiff,
  pushBlock,
  removeArtifact,
  setActiveId,
  setPopup,
  splitReply,
  type Artifact,
  type CodeBlock,
} from "./canvas";
import {
  artifactLabel,
  canvasList,
  FILTER_LABEL,
  langKind,
  stepFilter,
  type CanvasFilter,
} from "./canvas-list";

/* ---------- approval queue ----------
 * The runtime blocks mid-tool until answered, so the queue holds the
 * server-initiated request id and settles it over RPC.
 */

type ApprovalRequest = {
  id: string;
  tool: string;
  details: string;
  /** Which agent asked - the runtime echoes the id the prompt was sent with. */
  agent?: string;
};

const [approvals, setApprovals] = createSignal<ApprovalRequest[]>([]);

/* Overlay panels live in the left rail; the right side is canvas only. */
type OverlayPanel = "inbox" | "routines" | "forge" | "memory" | "ledger" | "workbench";
const [overlayPanel, setOverlayPanel] = createSignal<OverlayPanel | null>(null);
/* Narrow windows hide the canvas column; this toggle slides it back over the chat. */
const [canvasOpen, setCanvasOpen] = createSignal(false);
const PANELS: { id: OverlayPanel; label: string; icon: string }[] = [
  { id: "inbox", label: "Inbox", icon: "◉" },
  { id: "routines", label: "Routines", icon: "↻" },
  { id: "forge", label: "Forge", icon: "⚒" },
  { id: "memory", label: "Memory", icon: "◈" },
  { id: "ledger", label: "Ledger", icon: "⛓" },
  { id: "workbench", label: "Workbench", icon: "⌂" },
];

/* ---------- activity + usage, shared with the bottom status bar ---------- */

interface Activity {
  label: string;
  agent: string;
  started: number;
  done?: number;
  ok?: boolean;
}
const [activity, setActivity] = createSignal<Activity | null>(null);
const [usage, setUsage] = createSignal({ tokens: 0, calls: 0, ms: 0 });

const startActivity = (label: string, agent: string) =>
  setActivity({ label, agent, started: Date.now() });

const finishActivity = (ok: boolean) =>
  setActivity((a) => (a ? { ...a, done: Date.now(), ok } : a));

const recordUsage = (tokens: number, ms: number) =>
  setUsage((u) => ({ tokens: u.tokens + tokens, calls: u.calls + 1, ms: u.ms + ms }));

const CONTEXT_WINDOW = 200_000;
const COST_PER_MTOKEN = 3; // blended in/out rate, USD per 1M tokens

/* ---------- memory: what JEBAT carries between messages and restarts ---------- */

interface MemoryEntry {
  id: string;
  text: string;
  strength: number;
  agent: string;
  at: number;
  tags: string[];
}

const MEMORY_KEY = "jebat.memory.v1";

/** Seeded once, when there is no stored memory yet - never re-added after. */
const SEED_MEMORY: MemoryEntry[] = [
  { id: "seed-name", text: "The person you work for is Jack.", strength: 1, agent: "jebat", at: 0, tags: ["identity"] },
];

function loadMemories(): MemoryEntry[] {
  try {
    const raw = localStorage.getItem(MEMORY_KEY);
    if (!raw) return SEED_MEMORY;
    // Entries written before tags existed get an empty list, not undefined.
    return (JSON.parse(raw) as MemoryEntry[]).map((m) => ({ ...m, tags: m.tags ?? [] }));
  } catch {
    return SEED_MEMORY;
  }
}

const [memories, setMemories] = createSignal<MemoryEntry[]>(loadMemories());

createEffect(() => {
  try {
    localStorage.setItem(MEMORY_KEY, JSON.stringify(memories()));
  } catch {
    /* storage full or unavailable - memory stays in-session */
  }
});

/** Tags ride on the text as #hashtags and are stored separately. */
function splitTags(text: string): { text: string; tags: string[] } {
  const tags = [...text.matchAll(/#([\w-]+)/g)].map((m) => m[1].toLowerCase());
  return { text: text.replace(/#[\w-]+/g, "").replace(/\s+/g, " ").trim(), tags: [...new Set(tags)] };
}

function remember(text: string, agent = "jebat", strength = 0.6) {
  const { text: body, tags } = splitTags(text);
  const t = body.trim().slice(0, 400);
  if (!t) return;
  setMemories((ms) => {
    const existing = ms.find((m) => m.text === t);
    if (existing) {
      if (!tags.length) return ms;
      return ms.map((m) =>
        m.id === existing.id ? { ...m, tags: [...new Set([...m.tags, ...tags])] } : m,
      );
    }
    const entry: MemoryEntry = {
      id: `m${Date.now()}${Math.random().toString(36).slice(2, 6)}`,
      text: t,
      strength,
      agent,
      at: Date.now(),
      tags,
    };
    return [entry, ...ms].slice(0, 200);
  });
}

function forget(id: string) {
  setMemories((ms) => ms.filter((m) => m.id !== id));
}

function editMemory(id: string, text: string) {
  const { text: body, tags } = splitTags(text);
  const t = body.trim().slice(0, 400);
  if (!t) return;
  setMemories((ms) =>
    ms.map((m) =>
      m.id === id ? { ...m, text: t, tags: [...new Set([...m.tags, ...tags])] } : m,
    ),
  );
}

/** Recall fades with age: strength halves every ~45 days, so stale notes sink. */
const MEMORY_HALF_LIFE_DAYS = 45;
function memoryStrength(m: MemoryEntry): number {
  if (!m.at) return m.strength; // seeded entries are timeless
  const days = Math.max(0, (Date.now() - m.at) / 86_400_000);
  return m.strength * Math.pow(0.5, days / MEMORY_HALF_LIFE_DAYS);
}

/* Words that follow "i am" without being a name. */
const NOT_A_NAME = new Set([
  "tired", "bored", "back", "here", "not", "going", "looking", "trying", "sorry",
  "ready", "done", "confused", "stuck", "curious", "happy", "sad", "angry",
  "hungry", "sleepy", "busy", "free", "new", "still", "just", "also", "really",
  "so", "very", "thinking", "working", "testing", "debugging", "building",
  "asking", "wondering", "sure", "fine", "good", "ok", "okay", "lost", "late",
  "the", "a", "an", "owner", "machine", "human", "person", "never", "always",
  "your", "his", "her", "their", "you", "we", "they", "it", "this", "that",
]);

/** Pull identity facts out of what Jack says: names, handles, corrections. */
function captureIdentity(text: string) {
  const t = text.trim();
  // "not jack" / "i am never jack" retracts an earlier fact.
  const neg = t.match(/\b(?:not|never)\s+([a-z][\w-]*)/i);
  const bad = neg?.[1]?.toLowerCase();
  if (bad) setMemories((ms) => ms.filter((m) => !m.text.toLowerCase().includes(bad)));
  const named = t.match(/\b(?:my name is|call me)\s+([a-z][\w.-]*)/i);
  const intro = t.match(/\bi(?:'m| am)\s+([a-z][\w-]*)/i);
  const raw = (named?.[1] ?? intro?.[1])?.trim();
  if (raw && !NOT_A_NAME.has(raw.toLowerCase())) {
    if (bad) remember(`The person you work for is ${raw}`, "jebat", 1);
    else remember(`Jack also goes by "${raw}"`, "jebat", 0.95);
  }
  const rememberMatch = t.match(/\bremember\b[:\s]*(.+)/i);
  if (rememberMatch) remember(rememberMatch[1].trim(), "jebat", 0.9);
}

/* Injected at the top of every prompt so the model answers with context,
 * not as a stranger hearing the question for the first time. */
function memoryPreamble(limit = 8): string {
  const top = [...memories()]
    .sort((a, b) => memoryStrength(b) - memoryStrength(a) || b.at - a.at)
    .slice(0, limit);
  if (!top.length) return "";
  return [
    "[memory] What you remember about Jack and your work together:",
    ...top.map((m) => `- ${m.text}`),
  ].join("\n");
}

function settleApproval(id: string, approved: boolean, always = false) {
  const item = approvals().find((a) => a.id === id);
  if (!item) return;
  if (always) {
    // A standing grant is a different promise than one approval: say so first.
    if (!window.confirm(`Always allow ${item.tool}? Tool approvals for it stop asking.`)) return;
    saveAlwaysApproved([...new Set([...loadAlwaysApproved(), item.tool])]);
  }
  setApprovals((prev) => prev.filter((a) => a.id !== id));
  appendEvent("approval", `${approved ? "approved" : "denied"} · ${item.tool}`);
  void resolveApproval(id, approved);
}

/* ---------- ledger: what actually happened, not a mock ---------- */

interface LedgerEvent {
  id: string;
  at: number;
  kind: "prompt" | "tool" | "handshake" | "approval" | "mcp" | "system";
  text: string;
  agent?: string;
}

const EVENTS_KEY = "jebat.events.v1";

function loadEvents(): LedgerEvent[] {
  try {
    const raw = localStorage.getItem(EVENTS_KEY);
    return raw ? (JSON.parse(raw) as LedgerEvent[]).slice(0, 300) : [];
  } catch {
    return [];
  }
}

const [events, setEvents] = createSignal<LedgerEvent[]>(loadEvents());
/** Agents with a handshake in flight right now (rail status dots). */
const [runningAgents, setRunningAgents] = createSignal<string[]>([]);

function appendEvent(kind: LedgerEvent["kind"], text: string, agent?: string) {
  const e: LedgerEvent = {
    id: `e${Date.now()}${Math.random().toString(36).slice(2, 5)}`,
    at: Date.now(),
    kind,
    text: text.slice(0, 240),
    agent,
  };
  setEvents((prev) => [e, ...prev].slice(0, 300));
  try {
    localStorage.setItem(EVENTS_KEY, JSON.stringify(events()));
  } catch {
    /* storage unavailable - ledger stays in-session */
  }
}

async function listenForApprovals() {
  await onApprovalRequest((req) => {
    // A specialist's own computer is a sealed container (no network, capped
    // memory and CPU), so work inside it never needs to interrupt Jack.
    if (loadAlwaysApproved().includes(req.action) || req.action === "agent_sandbox" || settings.app.approvalMode === "yolo") {
      appendEvent("approval", `auto-approved · ${req.action}`);
      void resolveApproval(req.id, true);
      return;
    }
    appendEvent("approval", `asked · ${req.action}`);
    setApprovals((prev) => [...prev, { id: req.id, tool: req.action, details: req.details, agent: req.agent }]);
  });
}

/* ---------- inbox: everything that needs Jack in one queue ----------
 * One "needs you" list: approvals blocking the runtime, handshake asks,
 * finished handoffs and failures. Everything else is noise here.
 */

type InboxItem = {
  id: string;
  kind: "approval" | "handshake" | "done" | "error";
  title: string;
  detail?: string;
  agent?: string;
  at: number;
  approvalId?: string;
  handshakeId?: string;
};

const INBOX_LABEL: Record<InboxItem["kind"], string> = {
  approval: "approval",
  handshake: "handshake",
  done: "finished",
  error: "failed",
};

const OUTCOMES_KEY = "jebat.inbox.v1";

function loadOutcomes(): InboxItem[] {
  try {
    const raw = localStorage.getItem(OUTCOMES_KEY);
    return raw ? (JSON.parse(raw) as InboxItem[]).slice(0, 40) : [];
  } catch {
    return [];
  }
}

const [outcomes, setOutcomes] = createSignal<InboxItem[]>(loadOutcomes());

function pushOutcome(kind: "done" | "error", title: string, detail: string, agent?: string) {
  const item: InboxItem = {
    id: `i${Date.now()}${Math.random().toString(36).slice(2, 5)}`,
    kind,
    title,
    detail: detail.slice(0, 300),
    agent,
    at: Date.now(),
  };
  setOutcomes((prev) => [item, ...prev].slice(0, 40));
}

createEffect(() => {
  try {
    localStorage.setItem(OUTCOMES_KEY, JSON.stringify(outcomes()));
  } catch {
    /* storage unavailable - outcomes stay in-session */
  }
});

function dismissOutcome(id: string) {
  setOutcomes((prev) => prev.filter((o) => o.id !== id));
}

function pendingHandshakes() {
  return thread().flatMap((m) =>
    m.handshake && m.handshake.status === "pending" ? [{ id: m.id, h: m.handshake }] : [],
  );
}

function inboxItems(): InboxItem[] {
  const asks: InboxItem[] = approvals().map((a) => ({
    id: `ap-${a.id}`,
    kind: "approval",
    title: a.tool,
    detail: a.details.slice(0, 200),
    agent: a.agent ? agentLabel(a.agent) : undefined,
    at: Date.now(),
    approvalId: a.id,
  }));
  const shakes: InboxItem[] = pendingHandshakes().map(({ id, h }) => ({
    id: `hs-${id}`,
    kind: "handshake",
    title: `${agentLabel(h.from)} → ${agentLabel(h.to)}`,
    detail: h.task,
    agent: agentLabel(h.to),
    at: Date.now(),
    handshakeId: id,
  }));
  return [...asks, ...shakes, ...outcomes()];
}

const needsYou = () => approvals().length + pendingHandshakes().length;

/* The crew as the rail shows it: built-ins minus the hidden ones, plus any
 * agents created in Settings or from the rail's + button. */
function crew(): { agent: Agent; builtin: boolean }[] {
  const builtins = agents
    .filter((a) => !settings.hiddenAgents.includes(a.id))
    .map((agent) => ({ agent, builtin: true }));
  const custom = settings.customAgents.flatMap((c) => {
    const cfg = settings.agents[c.id];
    if (!cfg) return [];
    const agent: Agent = {
      id: c.id,
      name: cfg.name,
      role: cfg.role,
      model: c.model,
      state: cfg.avatarState,
    };
    return [{ agent, builtin: false }];
  });
  return [...builtins, ...custom];
}

/* One gateway status shared by the rail and the Settings card, polled once. */
type TgStatus = { running: boolean; who: string | null };
const [tg, setTg] = createSignal<TgStatus>({ running: false, who: null });
const [telegramBusy, setTelegramBusy] = createSignal(false);
/** Stopping needs nothing else; starting needs a token, so it opens Settings. */
async function stopTelegram() {
  if (telegramBusy()) return;
  setTelegramBusy(true);
  try {
    await telegramStop();
    setTg({ running: false, who: null });
  } finally {
    setTelegramBusy(false);
  }
}
let tgTimer: number | undefined;
function startTelegramPolling() {
  if (tgTimer !== undefined) return;
  const tick = async () => {
    try {
      setTg(await telegramStatus());
    } catch {
      setTg({ running: false, who: null });
    }
  };
  void tick();
  tgTimer = window.setInterval(tick, 15_000);
}

function Rail(props: {
  models: Provider[];
  activeModel: string;
  modelValue: string;
  modelOptions: { value: string; label: string }[];
  onModelChange: (model: string) => void;
  runtimeUp: boolean;
  onSettings: () => void;
  onAgentSettings: (id: string) => void;
  width: number;
  onWidth: (w: number) => void;
  onCommit: (w: number) => void;
}) {
  let nav: HTMLElement | undefined;
  const [adding, setAdding] = createSignal(false);
  const [name, setName] = createSignal("");
  const [role, setRole] = createSignal("");
  const [railQuery, setRailQuery] = createSignal("");
  const [railFilter, setRailFilter] = createSignal<RailFilter>("all");
  /* The rail's shared agent shape: roster + live state, one list for search,
     filtering and the summary line. */
  const railList = () =>
    railAgents(
      crew().map(({ agent: a }) => ({
        id: a.id,
        name: settings.agents[a.id]?.name ?? a.name,
        role: settings.agents[a.id]?.role ?? a.role,
        state: settings.agents[a.id]?.avatarState ?? a.state,
        autonomy: settings.agents[a.id]?.autonomy,
        trusted: settings.agents[a.id]?.trusted,
        running: runningAgents().includes(a.id),
      })),
      railFilter(),
      railQuery(),
    );
  const collapsed = (id: string) => settings.app.railCollapsed.includes(id);
  const toggleSection = (id: string) =>
    setApp(
      "railCollapsed",
      collapsed(id)
        ? settings.app.railCollapsed.filter((x) => x !== id)
        : [...settings.app.railCollapsed, id],
    );

  const create = () => {
    const n = name().trim();
    if (!n) return;
    // Re-adding a removed built-in restores it under its own id.
    const restored = agents.find(
      (a) => (settings.agents[a.id]?.name ?? a.name).toLowerCase() === n.toLowerCase(),
    );
    if (restored) {
      const cfg = settings.agents[restored.id];
      addAgent(
        restored.id,
        { ...cfg, name: n, role: role().trim() || cfg.role },
        "default",
        true,
      );
      appendEvent("system", `agent restored · ${n}`, n);
      setName("");
      setRole("");
      setAdding(false);
      return;
    }
    const base = n.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "agent";
    const taken = (id: string) => !!settings.agents[id];
    let id = base.slice(0, 24);
    for (let i = 2; taken(id); i++) id = `${base.slice(0, 22)}-${i}`;
    addAgent(
      id,
      {
        name: n,
        role: role().trim() || "Specialist",
        description: "",
        model: "",
        autonomy: "L2",
        avatarState: "idle",
        avatarSize: 28,
        skills: [],
        sandbox: { enabled: true, image: "python:3.11-slim", network: false, memory: "512m", cpus: 1, snapshot: true },
        maxIterations: 8,
        planFirst: false,
        routine: { enabled: false, every: 60, prompt: "", lastRun: 0 },
      },
      "default",
      false,
    );
    appendEvent("system", `agent added · ${n}`, n);
    setName("");
    setRole("");
    setAdding(false);
  };

  const remove = (a: Agent, builtin: boolean) => {
    const label = settings.agents[a.id]?.name ?? a.name;
    if (!window.confirm(`Remove ${label} from the crew?`)) return;
    removeAgent(a.id, builtin);
    appendEvent("system", `agent removed · ${label}`, label);
  };

  return (
    <nav class="rail" aria-label="Workspace" ref={nav}>
      <ResizeHandle
        class="rail-resize"
        label="Resize sidebar"
        min={200}
        max={420}
        reset={260}
        width={props.width}
        widthAt={(x) => x - (nav?.getBoundingClientRect().left ?? 0)}
        onWidth={props.onWidth}
        onCommit={props.onCommit}
      />
      <div class="rail-section">
        <div class="rail-head">
          <button
            class={`rail-fold ${collapsed("agents") ? "is-folded" : ""}`}
            aria-expanded={!collapsed("agents")}
            title={collapsed("agents") ? "show agents" : "hide agents"}
            onClick={() => toggleSection("agents")}
          >
            ▾
          </button>
          <span class="rail-label">Agents</span>
          <span class="rail-head-sum">{railSummary(crew().map(({ agent: a }) => ({ id: a.id, name: a.name, role: a.role, state: a.state, running: runningAgents().includes(a.id) })))}</span>
          <button
            class={`rail-add ${adding() ? "is-open" : ""}`}
            title={adding() ? "cancel" : "add an agent"}
            aria-expanded={adding()}
            onClick={() => setAdding((v) => !v)}
          >
            {adding() ? "×" : "+"}
          </button>
        </div>
        <Show when={!collapsed("agents")}>
        <div class="rail-tools">
          <input
            class="rail-search"
            type="search"
            value={railQuery()}
            placeholder="find an agent…"
            aria-label="find an agent"
            onInput={(e) => setRailQuery(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                setRailQuery("");
              }
            }}
          />
          <div
            class="rail-filters"
            role="tablist"
            aria-label="filter agents"
            onKeyDown={(e) => {
              if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
              e.preventDefault();
              setRailFilter(stepRailFilter(railFilter(), e.key === "ArrowRight" ? 1 : -1));
            }}
          >
            <For each={["all", "working", "trusted"] as RailFilter[]}>
              {(f) => (
                <button
                  role="tab"
                  aria-selected={railFilter() === f}
                  tabindex={railFilter() === f ? 0 : -1}
                  class={`rail-filter ${railFilter() === f ? "is-active" : ""}`}
                  onClick={() => setRailFilter(f)}
                >
                  {RAIL_FILTER_LABEL[f]}
                </button>
              )}
            </For>
          </div>
        </div>
        <Show when={adding()}>
          <div class="rail-new">
            <input
              value={name()}
              placeholder="name"
              aria-label="new agent name"
              onInput={(e) => setName(e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") create();
                if (e.key === "Escape") setAdding(false);
              }}
            />
            <input
              value={role()}
              placeholder="role · e.g. Fullstack"
              aria-label="new agent role"
              onInput={(e) => setRole(e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") create();
                if (e.key === "Escape") setAdding(false);
              }}
            />
            <div class="rail-new-actions">
              <button class="btn btn-primary" disabled={!name().trim()} onClick={create}>
                add
              </button>
              <button class="btn btn-quiet" onClick={() => setAdding(false)}>cancel</button>
            </div>
          </div>
        </Show>
        <Show when={railList().length === 0}>
          <p class="muted small rail-empty">
            no agent matches{railQuery() ? ` “${railQuery()}”` : ""} under {RAIL_FILTER_LABEL[railFilter()]}.
          </p>
        </Show>
        <For each={railList()}>
          {(shown) => {
            const a = crew().find(({ agent }) => agent.id === shown.id)!.agent;
            const builtin = crew().find(({ agent }) => agent.id === shown.id)!.builtin;
            const cfg = () => settings.agents[a.id];
            return (
              <div class="rail-row">
                <button class={`rail-item ${a.id === "jebat" ? "is-active" : ""}`}>
                  <Avatar
                    state={cfg()?.avatarState ?? a.state}
                    size={cfg()?.avatarSize ?? 28}
                    src={cfg()?.avatarData}
                  />
                  <span class="rail-text">
                    <span class="rail-name">{cfg()?.name ?? a.name}</span>
                    <span class="rail-sub">{cfg()?.role ?? a.role}</span>
                  </span>
                  <Show when={runningAgents().includes(a.id)}>
                    <span class="rail-dot" title="working on a handoff" />
                  </Show>
                  <Show when={cfg()?.autonomy}>
                    <span class="autonomy-badge">{cfg()?.autonomy}</span>
                  </Show>
                  <Show when={cfg()?.trusted}>
                    <span
                      class="trust-badge"
                      role="button"
                      tabindex="0"
                      title="trusted - handoffs run without asking; click to ask again"
                      onClick={() => setAgent(a.id, { trusted: false })}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") setAgent(a.id, { trusted: false });
                      }}
                    >
                      trust
                    </span>
                  </Show>
                </button>
                <button
                  class="rail-gear"
                  title={`Settings for ${cfg()?.name ?? a.name}`}
                  aria-label={`Settings for ${cfg()?.name ?? a.name}`}
                  onClick={() => props.onAgentSettings(a.id)}
                >
                  ⚙
                </button>
                <button
                  class="rail-remove"
                  title={`Remove ${cfg()?.name ?? a.name}`}
                  aria-label={`Remove ${cfg()?.name ?? a.name}`}
                  onClick={() => remove(a, builtin)}
                >
                  ✕
                </button>
              </div>
            );
          }}
        </For>
        </Show>
      </div>
      <div class="keris-rule">
        <button
          class={`rail-fold ${collapsed("channels") ? "is-folded" : ""}`}
          aria-expanded={!collapsed("channels")}
          onClick={() => toggleSection("channels")}
        >
          ▾
        </button>
        Channels
      </div>
      <div class="rail-section">
        <Show when={!collapsed("channels")}>
        <button
          class="rail-item"
          title={
            tg().running
              ? `telegram gateway running${tg().who ? ` as ${tg().who}` : ""}`
              : "telegram gateway stopped - start it in Settings"
          }
          onClick={props.onSettings}
        >
          <span class="chan chan-telegram" aria-hidden="true" />
          <span class="rail-text">
            <span class="rail-name">Telegram</span>
            <span class="rail-sub">{tg().running ? tg().who ?? "gateway on" : "gateway off"}</span>
          </span>
          <span class={`dot ${tg().running ? "dot-live" : ""}`} />
        </button>
        <p class="muted small rail-note">whatsapp · discord · email not wired</p>
        </Show>
      </div>
      <div class="rail-section">
        <div class="rail-head">
          <button
            class={`rail-fold ${collapsed("panels") ? "is-folded" : ""}`}
            aria-expanded={!collapsed("panels")}
            onClick={() => toggleSection("panels")}
          >
            ▾
          </button>
          <span class="rail-label">Panels</span>
        </div>
        <Show when={!collapsed("panels")}>
        <For each={PANELS}>
          {(p) => (
            <button
              class={`rail-item ${overlayPanel() === p.id ? "is-active" : ""}`}
              onClick={() => setOverlayPanel(overlayPanel() === p.id ? null : p.id)}
            >
              <span class="rail-icon" aria-hidden="true">{p.icon}</span>
              <span class="rail-text">
                <span class="rail-name">{p.label}</span>
              </span>
              <Show when={p.id === "inbox" && needsYou() > 0}>
                <span class="badge">{needsYou()}</span>
              </Show>
            </button>
          )}
        </For>
        <button
          class="rail-item"
          onClick={() => void openWebui()}
          title="Open the full WebUI dashboard in its own window"
        >
          <span class="rail-icon" aria-hidden="true">▦</span>
          <span class="rail-text">
            <span class="rail-name">WebUI</span>
            <span class="rail-sub">the full dashboard</span>
          </span>
        </button>
        </Show>
      </div>
      <div class={`rail-foot ${props.runtimeUp ? "" : "is-off"}`}>
        <span class={`dot ${props.runtimeUp ? "dot-live" : "dot-warn"}`} />
        <span class="rail-sub">{props.runtimeUp ? "runtime connected" : "runtime offline"}</span>
        <label class="rail-model-picker">
          <span class="rail-label">Model</span>
          <select
            aria-label="Select model"
            onChange={(e) => props.onModelChange(e.currentTarget.value)}
            disabled={!props.runtimeUp || !props.modelOptions.length}
          >
            <option value="" selected={!props.modelValue}>Runtime default{props.models.find((m) => m.active) ? ` · ${props.models.find((m) => m.active)!.model}` : ""}</option>
            <For each={props.modelOptions}>{(model) => <option value={model.value} selected={model.value === props.modelValue}>{model.label}</option>}</For>
          </select>
        </label>
        <button class="btn btn-quiet rail-settings" title="Settings" aria-label="Settings" onClick={props.onSettings}>
          ⚙
        </button>
      </div>
    </nav>
  );
}

/** Send a block to the canvas; on narrow windows bring the canvas into view too. */
function sendToCanvas(b: CodeBlock, agentId: string) {
  pushBlock(b, agentId);
  if (window.matchMedia("(max-width: 1100px)").matches) setCanvasOpen(true);
}

/** One real tool call -> a card: what ran, how long, whether it worked, its output. */
function ToolCard(props: { tool: NonNullable<Message["tools"]>[number]; agentId: string }) {
  const t = props.tool;
  // Tool arguments and output are model text too: a JSON command envelope
  // becomes structured blocks (shell + the file it writes), an HTML payload
  // gets its preview instead of a wall of escape sequences.
  const out = () => (t.out ? splitReply(t.out) : { prose: "", blocks: [] });
  const arg = () => splitReply(t.arg ?? "");
  // One line of the argument in the head - the full thing lives in the blocks below.
  const argLine = () => arg().prose.split("\n")[0]?.trim() ?? "";
  return (
    <div class={`tool-card verdict-${t.verdict.toLowerCase()}`}>
      <code class="tool-name">{t.tool}</code>
      <Show when={argLine()}>
        <span class="tool-arg" title={t.arg}>
          {argLine().length > 120 ? `${argLine().slice(0, 120)}…` : argLine()}
        </span>
      </Show>
      <span class="tool-meta">
        <span class={`sandbox-badge sandbox-${t.sandbox}`}>{t.sandbox}</span>
        <span class="tool-ms">
          {t.verdict === "GATED" ? "awaiting approval" : t.ms >= 1000 ? `${(t.ms / 1000).toFixed(1)}s` : `${t.ms}ms`}
        </span>
        <span class="verdict">{t.verdict}</span>
      </span>
      <For each={arg().blocks}>
        {(b) => (
          <CodeBlockView
            block={b}
            agentId={props.agentId}
            onCanvas={() => {
              sendToCanvas(b, props.agentId);
            }}
          />
        )}
      </For>
      <Show when={t.out}>
        {(raw) => (
          <details class="tool-out" open={out().blocks.length > 0}>
            <summary>output</summary>
            <Show when={out().prose}>
              <pre>{out().prose}</pre>
            </Show>
            <For each={out().blocks}>
              {(b) => (
                <CodeBlockView
                  block={b}
                  agentId={props.agentId}
                  onCanvas={() => {
                    sendToCanvas(b, props.agentId);
                  }}
                />
              )}
            </For>
            <Show when={!out().prose && !out().blocks.length}>
              <pre>{raw()}</pre>
            </Show>
          </details>
        )}
      </Show>
    </div>
  );
}

/* ---------- prose with live paths ---------- */

/** Path-looking tokens: at least one slash and a file extension (optionally :line). */
const PATH_RE = /(?:[~\w.@+-]*\/)+[\w.@+-]+\.[a-z0-9]{1,6}(?::\d+)?/gi;

/** Plain prose, except paths: those become chips that open the file. */
function Prose(props: { text: string }) {
  const pieces = () => {
    const out: { text: string; path?: string }[] = [];
    let last = 0;
    for (const m of props.text.matchAll(PATH_RE)) {
      const at = m.index ?? 0;
      // A URL is not a file, even when it ends in .html.
      const isUrl = props.text.slice(Math.max(0, at - 3), at).endsWith("://");
      if (at > last) out.push({ text: props.text.slice(last, at) });
      out.push(isUrl ? { text: m[0] } : { text: m[0], path: m[0] });
      last = at + m[0].length;
    }
    if (last < props.text.length) out.push({ text: props.text.slice(last) });
    return out;
  };
  const open = (p: string) => {
    const file = p.replace(/:\d+$/, "");
    openPath(file).catch(() => void navigator.clipboard.writeText(file));
  };
  return (
    <p class="msg-prose">
      <For each={pieces()}>
        {(piece) =>
          piece.path ? (
            <button class="path-chip" title={`open ${piece.path}`} onClick={() => open(piece.path!)}>
              {piece.text}
            </button>
          ) : (
            piece.text
          )
        }
      </For>
    </p>
  );
}



/** UTF-8 text as base64, safe for characters outside Latin-1. */
function toBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

/** Long or many-file tasks plan before acting - the toggle can only add to this, never undo it. */
const wantsPlan = (text: string) =>
  text.length > 240 || (text.match(/[\w./-]+\.[a-z0-9]{1,6}\b/gi)?.length ?? 0) > 2;


type SlashEntry = { cmd: string; hint: string; skill?: boolean };
const SLASH_COMMANDS: SlashEntry[] = [
  { cmd: "/help", hint: "all commands" },
  { cmd: "/new", hint: "archive this chat and start empty" },
  { cmd: "/clear", hint: "same as /new" },
  { cmd: "/model", hint: "switch model (/model <id>) or open providers" },
  { cmd: "/memory", hint: "memory panel" },
  { cmd: "/inbox", hint: "what needs you" },
  { cmd: "/routines", hint: "scheduled tasks" },
  { cmd: "/ledger", hint: "event log" },
  { cmd: "/forge", hint: "run code in a sandbox" },
  { cmd: "/vm", hint: "sandbox lease: /vm · new · ssh <host> · run · stop" },
  { cmd: "/tools", hint: "list runtime tools" },
  { cmd: "/skills", hint: "list bundled skills" },
  { cmd: "/status", hint: "model, usage, crew" },
  { cmd: "/version", hint: "desktop and mcp version" },
  { cmd: "/plan", hint: "toggle plan-first" },
  { cmd: "/yolo", hint: "toggle automatic approvals" },
  { cmd: "/export", hint: "copy the chat as markdown" },
  { cmd: "/voice", hint: "dictate into the composer" },
];

function isMarkup(lang: string, code: string) {
  return ["html", "svg", "xml", "htm"].includes(lang) || /^\s*</.test(code);
}

const VIDEO_LANGS = new Set(["video", "mp4", "webm", "movie"]);
const isVideo = (lang: string, code: string) =>
  VIDEO_LANGS.has(lang.toLowerCase()) ||
  /^(https?:\/\/|data:video\/)\S+\.(mp4|webm)(\?.*)?$/i.test(code.trim());

/** Plays an agent-made video: URL / data URL directly, local path via the shell. */
function VideoPlayer(props: { src: string }) {
  const [url, setUrl] = createSignal<string | null>(
    /^(https?:\/\/|data:video\/)/.test(props.src) ? props.src : null,
  );
  const [err, setErr] = createSignal<string | null>(null);
  onMount(async () => {
    if (url()) return;
    try {
      setUrl(await mediaDataUrl(props.src.trim()));
    } catch (e) {
      setErr(String(e));
    }
  });
  return (
    <Show
      when={url()}
      fallback={<pre class="codeblock-code">{err() ?? `loading ${props.src}…`}</pre>}
    >
      <video class="codeblock-frame" src={url()!} controls playsinline />
    </Show>
  );
}

/** Copy-to-clipboard with a short confirmation; used by code blocks and replies. */
function CopyButton(props: { text: string; label?: string; class?: string }) {
  const [copied, setCopied] = createSignal(false);
  let timer: number | undefined;
  onCleanup(() => window.clearTimeout(timer));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(props.text);
      setCopied(true);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setCopied(false), 1400);
    } catch {
      /* clipboard unavailable - nothing to show */
    }
  };
  return (
    <button class={props.class ?? "codeblock-tab"} title="copy" onClick={() => void copy()}>
      {copied() ? "copied ✓" : props.label ?? "copy"}
    </button>
  );
}

const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window;

/** Read a reply aloud; a second click stops it. */
const speak = (text: string) => {
  if (!canSpeak()) return;
  const synth = window.speechSynthesis;
  if (synth.speaking) {
    synth.cancel();
    return;
  }
  synth.speak(new SpeechSynthesisUtterance(text.slice(0, 4000)));
};

const hasMarkup = (code: string) => /<(!doctype|html|head|body|svg|style)\b/i.test(code);

function CodeBlockView(props: { block: CodeBlock; agentId: string; onCanvas: () => void }) {
  const video = () => isVideo(props.block.lang, props.block.code);
  const [view, setView] = createSignal<"preview" | "code" | "diff">(
    video() || isMarkup(props.block.lang, props.block.code) ? "preview" : "code",
  );
  const [zoom, setZoom] = createSignal(false);
  const [fileText, setFileText] = createSignal<string | null>(null);
  const openDiff = async () => {
    if (fileText() === null && props.block.file) {
      try {
        setFileText(await readTextFile(props.block.file));
      } catch {
        setFileText("");
      }
    }
    setView("diff");
  };
  const diffLines = () => lineDiff(fileText() ?? "", props.block.code).slice(0, 400);
  // Any block that can render - markup, a video, or code that embeds a document
  // (a JSON payload around an HTML page) - offers the html view too.
  const previewable = () => video() || isMarkup(props.block.lang, props.block.code) || hasMarkup(props.block.code);
  const srcdoc = () => {
    if (props.block.lang === "svg")
      return `<!doctype html><html><body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#0d0d0d">${props.block.code}</body></html>`;
    if (isMarkup(props.block.lang, props.block.code)) return props.block.code;
    // Wrapper code: preview the document inside it, not the shell around it.
    const m = props.block.code.match(/<(!doctype|html|head|body|svg|style)\b/i);
    return m?.index !== undefined ? props.block.code.slice(m.index) : props.block.code;
  };
  /** Download the block as a file - the language becomes the extension. */
  const saveBlock = () => {
    const ext = props.block.lang === "bash" ? "sh" : props.block.lang === "text" ? "txt" : props.block.lang;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([props.block.code], { type: "text/plain" }));
    a.download = `jebat-block.${ext}`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  /** Real browser tab: the shell writes a temp file and opens the system
   *  browser; the plain-browser preview falls back to a blob URL. */
  const openInBrowser = async () => {
    try {
      await openPreview(srcdoc());
    } catch {
      const url = URL.createObjectURL(new Blob([srcdoc()], { type: "text/html" }));
      window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    }
  };
  return (
    <>
      <div class="codeblock">
        <div class="codeblock-bar">
          <span class="sandbox-badge sandbox-bwrap">{props.block.lang}</span>
          <Show when={previewable()}>
            <button class={`codeblock-tab ${view() === "preview" ? "is-active" : ""}`} onClick={() => setView("preview")}>
              preview
            </button>
          </Show>
          <button class={`codeblock-tab ${view() === "code" ? "is-active" : ""}`} onClick={() => setView("code")}>
            code
          </button>
          <Show when={props.block.file}>
            <button class={`codeblock-tab ${view() === "diff" ? "is-active" : ""}`} title={`against ${props.block.file}`} onClick={() => void openDiff()}>
              diff
            </button>
          </Show>
          <Show when={previewable()}>
            <button class="codeblock-tab" onClick={() => setZoom(true)}>
              popup
            </button>
            <button class="codeblock-tab" onClick={openInBrowser}>
              open ↗
            </button>
          </Show>
          <button class="codeblock-tab codeblock-canvas" onClick={props.onCanvas}>
            canvas ↗
          </button>
          <button class="codeblock-tab" title="download this block as a file" onClick={saveBlock}>
            save
          </button>
          <CopyButton text={props.block.code} />
        </div>
        <Show
          when={view() === "diff"}
          fallback={
            <Show
              when={view() === "preview" && previewable()}
              fallback={<pre class="codeblock-code">{props.block.code}</pre>}
            >
              <Show
                when={video()}
                fallback={
                  <iframe
                    class="codeblock-frame"
                    sandbox="allow-scripts"
                    title="inline preview"
                    srcdoc={srcdoc()}
                  />
                }
              >
                <VideoPlayer src={props.block.code} />
              </Show>
            </Show>
          }
        >
          <Show when={fileText()} fallback={<p class="muted small">could not read {props.block.file}</p>}>
            <pre class="codeblock-code">
              <For each={diffLines()}>
                {(l) => (
                  <span class={`diff-line ${l.sign === "+" ? "diff-add" : l.sign === "-" ? "diff-del" : ""}`}>
                    {l.sign} {l.text}{"\n"}
                  </span>
                )}
              </For>
            </pre>
          </Show>
        </Show>
      </div>
      <Show when={zoom()}>
        <div class="canvas-popup" onClick={(e) => { if (e.target === e.currentTarget) setZoom(false); }}>
          <div class="canvas-popup-card">
            <header class="modal-head">
              <h2>Preview · {props.block.lang}</h2>
              <button class="btn btn-quiet" onClick={() => setZoom(false)}>close ✕</button>
            </header>
            <iframe class="canvas-frame is-tall" sandbox="allow-scripts" title="full preview" srcdoc={srcdoc()} />
          </div>
        </div>
      </Show>
    </>
  );
}

/* ---------- tool calls in reply text ----------
 * The model can emit tool calls as XML markup instead of native calls; the
 * runtime executes them, but the raw markup used to leak into the bubble.
 * Split them out and render each as a card - sandbox calls become a live
 * terminal bound to that agent's VM.
 */

export interface TextToolCall {
  name: string;
  args: Record<string, string>;
}

export function parseToolCalls(text: string): { prose: string; calls: TextToolCall[] } {
  const calls: TextToolCall[] = [];
  const prose = text.replace(/<tool_call>\s*([\s\S]*?)<\/tool_call>/g, (_all, body: string) => {
    const nameMatch = body.match(/^\s*([A-Za-z0-9_]+)/);
    if (!nameMatch) return _all;
    const name = nameMatch[1];
    const args: Record<string, string> = {};
    const argRe = /<arg_key>\s*([\s\S]*?)\s*<\/arg_key>\s*<arg_value>\s*([\s\S]*?)\s*<\/arg_value>/g;
    let m: RegExpExecArray | null;
    while ((m = argRe.exec(body))) args[m[1]] = m[2];
    calls.push({ name, args });
    return "";
  });
  return { prose: prose.replace(/\n{3,}/g, "\n\n").trim(), calls };
}

function SandboxTerminal(props: { agentId: string; seed?: string }) {
  interface Line { kind: "cmd" | "out" | "err" | "meta"; text: string }
  const [lines, setLines] = createSignal<Line[]>([
    { kind: "meta", text: `sandbox jebat-agent-${props.agentId} · type a command, Enter to run` },
  ]);
  const [cmd, setCmd] = createSignal(props.seed ?? "");
  const [busy, setBusy] = createSignal(false);
  const [history, setHistory] = createSignal<string[]>([]);
  const [histIdx, setHistIdx] = createSignal(-1);
  let outEl: HTMLDivElement | undefined;

  const scroll = () => queueMicrotask(() => outEl?.scrollTo({ top: outEl.scrollHeight }));

  const run = async () => {
    const text = cmd().trim();
    if (!text || busy()) return;
    setBusy(true);
    setHistory((h) => [...h, text]);
    setHistIdx(-1);
    setCmd("");
    setLines((l) => [...l, { kind: "cmd", text }]);
    scroll();
    try {
      const sb = settings.agents[props.agentId]?.sandbox;
      const res = await runTool("agent_sandbox", {
        agent_id: props.agentId,
        shell: text,
        image: sb?.image,
        network: sb?.network,
        memory: sb?.memory,
        cpu: sb?.cpus,
        timeout: 60,
      });
      const out = String(res.result);
      setLines((l) => [...l, out.startsWith("exit ") ? { kind: "err", text: out } : { kind: "out", text: out }]);
    } catch (err) {
      setLines((l) => [...l, { kind: "err", text: `error: ${String(err)}` }]);
    } finally {
      setBusy(false);
      scroll();
    }
  };

  const recall = (dir: -1 | 1) => {
    const h = history();
    if (!h.length) return;
    const next = histIdx() === -1 ? (dir === -1 ? h.length - 1 : -1) : Math.min(h.length - 1, Math.max(0, histIdx() + dir));
    setHistIdx(next);
    setCmd(next >= 0 ? h[next] : "");
  };

  return (
    <div class="sandbox-term">
      <div class="sandbox-term-bar">
        <span class="dot dot-live" />
        <code>agent@{`jebat-agent-${props.agentId}`}</code>
        <span class="muted small">docker vm · {settings.agents[props.agentId]?.sandbox?.image ?? "python:3.11-slim"}</span>
        <button class="btn btn-quiet sandbox-term-clear" onClick={() => setLines([{ kind: "meta", text: "cleared" }])}>clear</button>
      </div>
      <div class="sandbox-term-out" ref={outEl}>
        <For each={lines()}>
          {(l) => (
            <Show when={l.kind !== "meta"} fallback={<div class="term-meta">{l.text}</div>}>
              <div class={`term-line term-${l.kind}`}>
                <Show when={l.kind === "cmd"}>
                  <span class="term-prompt">$</span>
                </Show>
                <pre>{l.text}</pre>
              </div>
            </Show>
          )}
        </For>
      </div>
      <div class="sandbox-term-input">
        <span class="term-prompt">$</span>
        <input
          value={cmd()}
          spellcheck={false}
          disabled={busy()}
          placeholder={busy() ? "running…" : "shell command in this agent's vm"}
          onInput={(e) => setCmd(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void run();
            if (e.key === "ArrowUp") { e.preventDefault(); recall(-1); }
            if (e.key === "ArrowDown") { e.preventDefault(); recall(1); }
          }}
        />
        <button class="btn btn-primary" disabled={busy()} onClick={() => void run()}>{busy() ? "…" : "run"}</button>
      </div>
    </div>
  );
}

function ToolCallCard(props: { call: TextToolCall; agentId: string }) {
  const entries = () => Object.entries(props.call.args);
  const sandboxAgent = () => (props.call.name === "agent_sandbox" ? props.call.args.agent_id ?? props.agentId : null);
  return (
    <>
      <div class="tool-card">
        <code class="tool-name">{props.call.name}</code>
        <span class="tool-arg">
          <For each={entries()}>{(e) => <span class="tool-kv">{e[0]}={e[1].length > 60 ? `${e[1].slice(0, 60)}…` : e[1]}</span>}</For>
        </span>
        <span class="tool-meta"><span class="sandbox-badge sandbox-bwrap">runtime</span></span>
      </div>
      <Show when={sandboxAgent()}>
        {(id) => <SandboxTerminal agentId={id()} seed={props.call.args.shell ?? (props.call.args.code ? "python - <<'EOF'\n" : undefined)} />}
      </Show>
    </>
  );
}

const STREAM_ERROR = /\[Stream Error: ([^\]]+)\]/;

function MessageBody(props: { m: Message; onCanvas: (block: CodeBlock) => void; onRetry?: () => void }) {
  // A dead stream is not prose: split the marker out of the answer and show it
  // as an error strip with the recovery action, keeping whatever arrived.
  const streamError = () => (props.m.role === "agent" ? props.m.text.match(STREAM_ERROR)?.[1] : undefined);
  const bodyText = () =>
    streamError() ? props.m.text.replace(/\n?\[Stream Error: [^\]]+\]/, "").trim() : props.m.text;
  const parts = () => splitReply(bodyText());
  const parsed = () => parseToolCalls(parts().prose);
  return (
    <>
      <Show when={parsed().prose}>
        <Prose text={parsed().prose} />
      </Show>
      <For each={parsed().calls}>
        {(c) => <ToolCallCard call={c} agentId={props.m.agentId} />}
      </For>
      <Show when={props.m.tools?.length}>
        <div class="tools">
          {/* Long runs: everything but the newest calls folds away, so the
              thread shows what just ran without burying the reply. */}
          <Show when={(props.m.tools?.length ?? 0) > 4}>
            <details class="tools-group">
              <summary>{props.m.tools!.length - 2} earlier calls</summary>
              <For each={props.m.tools!.slice(0, -2)}>{(t) => <ToolCard tool={t} agentId={props.m.agentId} />}</For>
            </details>
          </Show>
          <For each={(props.m.tools ?? []).slice((props.m.tools?.length ?? 0) > 4 ? -2 : 0)}>
            {(t) => <ToolCard tool={t} agentId={props.m.agentId} />}
          </For>
        </div>
      </Show>
      <For each={parts().blocks}>
        {(b) => (
          <CodeBlockView block={b} agentId={props.m.agentId} onCanvas={() => props.onCanvas(b)} />
        )}
      </For>
      <Show when={streamError()}>
        {(err) => (
          <div class="stream-error" role="alert">
            <span class="stream-error-ico" aria-hidden="true">⚠</span>
            <span class="stream-error-text">stream stopped · {err()}</span>
            <Show when={props.onRetry}>
              <button class="btn btn-primary stream-error-retry" onClick={() => props.onRetry!()}>
                Retry
              </button>
            </Show>
          </div>
        )}
      </Show>
    </>
  );
}

const initialThread: Message[] = [
  {
    id: "m1",
    agentId: "jebat",
    role: "user",
    text: "find how voucher redemption payments are recorded, then fix the refund path",
  },
  {
    id: "m2",
    agentId: "jebat",
    role: "agent",
    text: "grepped the payments and vouchers services. redemption is written in payments.service.ts, and the refund adjustment restores balance through VouchersService.restore(). patching the refund path now.\n```ts\nexport async function refund(orderId: string, amount: number) {\n  const order = await payments.find(orderId);\n  const voucher = await vouchers.forOrder(orderId);\n  if (voucher) await vouchers.restore(voucher.id, amount);\n  return payments.reverse(order.id, amount);\n}\n```",
    tools: [
      { id: "t1", tool: "grep", arg: "voucher redeem", verdict: "PASS", sandbox: "bwrap", ms: 41 },
      { id: "t2", tool: "read_file", arg: "apps/api/src/payments/payments.service.ts", verdict: "PASS", sandbox: "bwrap", ms: 12 },
      { id: "t3", tool: "apply_patch", arg: "payments.service.ts", verdict: "GATED", sandbox: "bwrap", ms: 0 },
    ],
  },
];

/* ---------- orchestration ----------
 * JEBAT is the orchestrator: it decides whether a task belongs to another
 * agent. A handoff runs a handshake - request, acceptance governed by the
 * target's autonomy level, the target does the work, and the result returns
 * to the orchestrator for a summary. Nothing is routed by hand.
 */

const agentById = (id: string) => agents.find((a) => a.id === id);

const agentLabel = (id: string) => settings.agents[id]?.name ?? agentById(id)?.name ?? id;

function resolveAgent(raw: string): Agent | undefined {
  const q = raw.trim().toLowerCase();
  const known = agents.find(
    (a) =>
      !settings.hiddenAgents.includes(a.id) &&
      (a.id === q ||
      a.name.toLowerCase() === q ||
      (settings.agents[a.id]?.name ?? "").toLowerCase() === q ||
      a.role.toLowerCase() === q ||
      (settings.agents[a.id]?.role ?? "").toLowerCase() === q),
  );
  if (known) return known;
  // Agents created through the guided setup live only in settings.
  const custom = settings.customAgents.find(
    (c) =>
      c.id === q ||
      (settings.agents[c.id]?.name ?? "").toLowerCase() === q ||
      (settings.agents[c.id]?.role ?? "").toLowerCase() === q,
  );
  if (!custom) return undefined;
  const cfg = settings.agents[custom.id];
  return {
    id: custom.id,
    name: cfg?.name ?? custom.id,
    role: cfg?.role ?? "agent",
    model: custom.model,
    state: cfg?.avatarState ?? "idle",
  } as Agent;
}

/** Pull a `{"handoff": {"to": ..., "task": ...}}` directive out of a reply. */
/**
 * A directive reply must BE the JSON (code fences allowed). Scanning a reply
 * for any object also matched the prompt's own examples when a model echoed
 * them - that once "created" an agent literally named <display name>.
 */
function directiveJson(text: string): Record<string, unknown> | null {
  // The model sometimes wraps the directive in a tool-call tag or a code
  // fence, or writes a sentence first. Take the first balanced object that
  // holds a directive, wherever it sits.
  const cleaned = text.replace(/[\u27ea\u27eb]/g, "").replace(/```(?:json)?/gi, "");
  const start = cleaned.search(/\{\s*"(handoffs?|create_agent)"/);
  if (start < 0) return null;
  let depth = 0;
  let inStr = false;
  let esc = false;
  for (let i = start; i < cleaned.length; i++) {
    const ch = cleaned[i];
    if (inStr) {
      if (esc) esc = false;
      else if (ch === "\\") esc = true;
      else if (ch === '"') inStr = false;
      continue;
    }
    if (ch === '"') inStr = true;
    else if (ch === "{") depth++;
    else if (ch === "}" && --depth === 0) {
      try {
        const v = JSON.parse(cleaned.slice(start, i + 1));
        return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
      } catch {
        return null;
      }
    }
  }
  return null;
}
/** The reply with its JSON directive cut out: prose only, never raw code. */
function withoutDirective(text: string): string {
  const cleaned = text.replace(/[\u27ea\u27eb]/g, "");
  const start = cleaned.search(/\{\s*"(handoffs?|create_agent)"/);
  if (start < 0) return cleaned.replace(/```(?:json)?\s*```/g, "").trim();
  let depth = 0;
  let inStr = false;
  let esc = false;
  let end = -1;
  for (let i = start; i < cleaned.length; i++) {
    const ch = cleaned[i];
    if (inStr) {
      if (esc) esc = false;
      else if (ch === "\\") esc = true;
      else if (ch === '"') inStr = false;
      continue;
    }
    if (ch === '"') inStr = true;
    else if (ch === "{") depth++;
    else if (ch === "}" && --depth === 0) {
      end = i + 1;
      break;
    }
  }
  const rest = end > 0 ? `${cleaned.slice(0, start)}${cleaned.slice(end)}` : cleaned;
  return rest.replace(/```(?:json)?\s*```/g, "").replace(/\n{3,}/g, "\n\n").trim();
}

const DELIVERY_RULES = [
  "Delivery rules:",
  "- Work for a client keeps the client's identity: never name a client's business, page or product after JEBAT, an agent, or Nusabyte. Use a name that fits the client's trade and city, unless Jack gave one.",
  "- Jack wants the result, never a question. Never end with 'would you like me to' - do the work and deliver.",
  "- If the conversation's latest message is a yes / go ahead / show it / do it, in reply to something you proposed, produce that thing now, complete.",
  "- Anything visual - a web page, landing page, sales page, component, email - must be delivered as ONE complete self-contained file: a single ```html fenced block with CSS and JS inline. It is rendered in Jack's canvas and can be opened in a browser. Markdown outlines of a page are not a page.",
  "- Put the file in a fenced code block; do not describe it instead.",
  "- Keep it to one page of roughly 300-400 lines so it fits the reply budget; a reply cut off mid-file delivers nothing.",
].join("\n");

/** A short yes to a specialist's own question goes straight back to that specialist. */
function isConfirmation(text: string): boolean {
  const t = text.trim().toLowerCase();
  if (t.length > 60) return false;
  return /^(yes|yep|yeah|yup|sure|ok(ay)?|go ahead|do it|please do|go for it|show( it| them)?( in (the )?canvas)?|sounds good)\b/.test(t);
}

function followUpTarget(text: string): Agent | undefined {
  if (!isConfirmation(text)) return undefined;
  const prior = thread().slice(0, -1);
  for (let i = prior.length - 1; i >= 0; i--) {
    const m = prior[i];
    if (m.role === "user") break;
    if (m.role !== "agent" || m.agentId === "jebat" || !m.text.trim()) continue;
    const asked = /\?\s*$/.test(m.text.trim()) || /would you like|want me to|shall i|let me know if/i.test(m.text);
    return asked ? resolveAgent(m.agentId) : undefined;
  }
  return undefined;
}

function parseHandoffs(text: string): { to: string; task: string }[] | null {
  const many = directiveJson(text)?.handoffs;
  if (!Array.isArray(many)) return null;
  return many
    .map((h) => (h && typeof h === "object" ? h as { to?: unknown; task?: unknown } : null))
    .filter((h): h is { to: string; task: string } => !!h && typeof h.to === "string" && typeof h.task === "string")
    .map((h) => ({ to: h.to, task: h.task }));
}

function parseHandoff(text: string): { to: string; task: string } | null {
  const h = directiveJson(text)?.handoff as
    | { to?: unknown; agent?: unknown; task?: unknown }
    | undefined;
  if (!h || typeof h.task !== "string") return null;
  const to = typeof h.to === "string" ? h.to : typeof h.agent === "string" ? h.agent : "";
  return to ? { to, task: h.task } : null;
}

/* The runtime's `prompt` is stateless: without the transcript the model answers
 * every turn as a stranger ("what product?" after it just built the page).
 * Last few turns, capped, are prepended so a session stays one conversation. */
function transcript(messages: Message[], limit = 12, perMsg = 1200): string {
  return messages
    .filter((m) => !m.handshake && m.text.trim())
    .slice(-limit)
    .map((m) => `${m.role === "user" ? "Jack" : agentLabel(m.agentId)}: ${m.text.slice(0, perMsg)}`)
    .join("\n");
}

/** Pull a `{"create_agent": {...}}` directive out of a reply. */
function parseCreateAgent(text: string): {
  id?: string;
  name: string;
  role?: string;
  description?: string;
  autonomy?: "L0" | "L1" | "L2" | "L3" | "L4";
  skills?: string[];
} | null {
  const c = directiveJson(text)?.create_agent as Record<string, unknown> | undefined;
  if (!c || typeof c.name !== "string" || !c.name.trim()) return null;
  const level = typeof c.autonomy === "string" ? c.autonomy.toUpperCase() : "";
  return {
    id: typeof c.id === "string" ? c.id : undefined,
    name: c.name.trim(),
    role: typeof c.role === "string" ? c.role : undefined,
    description:
      typeof c.description === "string"
        ? c.description
        : typeof c.specialization === "string"
          ? c.specialization
          : undefined,
    autonomy: ["L0", "L1", "L2", "L3", "L4"].includes(level)
      ? (level as "L0" | "L1" | "L2" | "L3" | "L4")
      : undefined,
    skills: Array.isArray(c.skills)
      ? c.skills.filter((s): s is string => typeof s === "string")
      : undefined,
  };
}

const slugify = (s: string) =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 24) || "agent";

function orchestratorPrompt(text: string, prior: Message[] = []): string {
  const roster = agents
    .filter((a) => a.id !== "jebat" && !settings.hiddenAgents.includes(a.id))
    .map((a) => {
      const cfg = settings.agents[a.id];
      const desc = cfg?.description ? `: ${cfg.description}` : "";
      return `- ${a.id} · ${cfg?.name ?? a.name} · ${cfg?.role ?? a.role}${desc}`;
    })
    .concat(
      settings.customAgents.map((c) => {
        const cfg = settings.agents[c.id];
        const desc = cfg?.description ? `: ${cfg.description}` : "";
        return `- ${c.id} · ${cfg?.name ?? c.id} · ${cfg?.role ?? "agent"}${desc}`;
      }),
    )
    .join("\n");
  return [
    memoryPreamble(),
    "[orchestration] You are JEBAT, the orchestrator of a small agent crew.",
    DELIVERY_RULES,
    "When Jack asks for things in an order (ask someone first, then build), keep that order: hand off the first step alone and wait for its reply before starting the next.",
    "Available agents:",
    roster,
    "",
    prior.length ? "[conversation so far]" : "",
    prior.length ? transcript(prior) : "",
    prior.length ? "[end of conversation so far]" : "",
    "",
    "How to decide - this matters, default to doing it yourself:",
    "- ANSWER YOURSELF for anything you can settle in one reply: greetings, small talk, personal questions (use what you remember), explanations, opinions, writing, quick code, math, anything conversational. 'what is my name?' is YOUR question to answer - you know it from memory, so answer it directly.",
    "- DELEGATE only when the work truly needs a specialist: their own sandbox and language runtime, their tools, a long multi-step build, a deep audit of a real target, or a task that would flood your context.",
    "- Never delegate on keyword overlap alone. A question that merely mentions 'SEO' or 'security' is still a question. If you can answer, answer.",
    "If you are unsure, do it yourself first; hand off only if you are actually blocked.",
    "- If Jack names several specialists ('discuss with SEO and marketing', 'have X and Y review this'), use ALL of them - one handoff each - so the answers can be compared. Run them one after another; each later specialist sees the earlier answers.",
    "- If Jack's message is a short yes / go ahead / show it, in reply to a question a specialist just asked, hand the work back to that SAME specialist with an instruction to deliver in full now.",
    "",
    "Conversation rules:",
    "- This is one continuous conversation. Never re-introduce yourself or greet again mid-chat - no 'Hello! I'm JEBAT' after the first message.",
    "- Keep replies short and plain. No emoji, no flattery, no 'Nice to meet you'.",
    "- If Jack corrects a fact about himself, accept it silently: drop the old fact and use the new one from then on.",
    "",
    'Only when you decide to delegate, reply with ONLY this JSON and nothing else: {"handoff": {"to": "<agent id>", "task": "<self-contained task with all context the agent needs>"}}',
    'For several specialists, reply with ONLY this JSON instead: {"handoffs": [{"to": "<agent id>", "task": "<self-contained task>"}, {"to": "<agent id>", "task": "<self-contained task>"}]}',
    "Agents are created by the app, not by prose. When Jack asks you to create an agent - or confirms a proposal - reply with ONLY this JSON and nothing else:",
    '{"create_agent": {"id": "<kebab-case id>", "name": "<display name>", "role": "<short role>", "description": "<what they specialise in>", "autonomy": "L2", "skills": ["skill", "skill"]}}',
    "Never claim an agent exists until you emit that JSON: the app performs the creation and Jack sees it in the crew rail.",
    "Otherwise answer normally, as yourself.",
    "",
    `Jack: ${text}`,
  ].filter(Boolean).join("\n");
}

function HandshakeCard(props: { h: Handshake; onAccept: () => void; onAlways: () => void; onDecline: () => void; onStop: () => void }) {
  const cfg = () => settings.agents[props.h.to];
  const role = () => cfg()?.role ?? agentById(props.h.to)?.role ?? "";
  // While the specialist works, the footer shows a rotating line of crew
  // banter instead of a status word: same information, less noise.
  const busy = () => props.h.status === "working" || props.h.status === "accepted";
  /** Long silence on the stream: the provider is retrying, say so instead of hanging. */
  const stalled = () => busy() && now() - (props.h.liveAt ?? props.h.since ?? now()) > 20_000;
  const [now, setNow] = createSignal(Date.now());
  onMount(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    if (typeof t === "object" && "unref" in t) (t as unknown as { unref: () => void }).unref();
  });
  const elapsed = () => {
    if (!props.h.since) return "";
    const secs = Math.max(0, Math.floor(((props.h.doneAt ?? (busy() ? now() : props.h.since)) - props.h.since) / 1000));
    return secs >= 60 ? `${Math.floor(secs / 60)}m${secs % 60}s` : `${secs}s`;
  };
  const [quip, setQuip] = createSignal(WORK_QUIPS[Math.floor(Math.random() * WORK_QUIPS.length)]);
  onMount(() => {
    const t = setInterval(() => {
      if (!busy()) return;
      setQuip((q) => {
        let next = q;
        while (next === q) next = WORK_QUIPS[Math.floor(Math.random() * WORK_QUIPS.length)];
        return next;
      });
    }, 4200);
    if (typeof t === "object" && "unref" in t) (t as unknown as { unref: () => void }).unref();
  });
  return (
    <div class={`handshake is-${props.h.status}`}>
      <div class="hs-head">
        <span class="hs-from">{agentLabel(props.h.from)}</span>
        <span class="hs-arrow">⇄</span>
        <span class="hs-to">{agentLabel(props.h.to)}</span>
        <span class="hs-role">{role()}</span>
        <span class="hs-status">
          {props.h.status}
          <Show when={!stalled() && elapsed()}>
            <span class="hs-status-time"> · {elapsed()}</span>
          </Show>
          <Show when={stalled()}>
            <span class="hs-status-time"> · retrying…</span>
          </Show>
        </span>
      </div>
      <p class="hs-task" title={props.h.task}>
        {props.h.task}
      </p>
      <Show when={props.h.live}>
        <pre class="hs-live" aria-label="live output">{props.h.live!.slice(-800)}</pre>
      </Show>
      <Show when={busy() || props.h.note || props.h.status === "pending"}>
        <div class="hs-foot">
          <Show when={busy()}>
            <span class="hs-shimmer small">{quip()}</span>
          </Show>
          <Show when={props.h.note}>
            <span class="muted small">{props.h.note}</span>
          </Show>
          <Show when={props.h.status === "pending"}>
            <span class="hs-actions">
              <button class="btn" onClick={props.onDecline}>
                Decline
              </button>
              <button
                class="btn"
                title={`trust ${agentLabel(props.h.to)} — accept this and every later handoff without asking`}
                onClick={props.onAlways}
              >
                Always allow
              </button>
              <button class="btn btn-primary" onClick={props.onAccept}>
                Accept
              </button>
            </span>
          </Show>
        </div>
      </Show>
    </div>
  );
}

/* Shown one at a time, at random, while a specialist is working. */
const WORK_QUIPS = [
  "measuring twice, cutting once",
  "the keywords are in the oven",
  "negotiating with the layout gods",
  "giving the headline a second opinion",
  "loading... politely",
  "checking the fine print nobody reads",
  "brewing ideas, not coffee",
  "still cheaper than a rebrand",
  "convincing the CSS to cooperate",
  "asking the robots nicely",
  "sharpening the call to action",
  "one more pass, promise",
  "putting the pain back in pain point",
  "the draft is warming up",
  "counting conversions before they hatch",
  "no bugs were harmed. yet.",
  "testing the button. someone has to.",
  "almost brave enough to publish",
];

const THREAD_KEY = "jebat.thread.v1";
const TABS_KEY = "jebat.tabs.v1";
const ACTIVE_TAB_KEY = "jebat.tab.active.v1";
const HISTORY_KEY = "jebat.history.v1";

function loadThread(): Message[] {
  try {
    const raw = localStorage.getItem(THREAD_KEY);
    // The sample conversation is for the browser preview only; the real app
  // starts with an empty chat rather than someone else's refund refactor.
  if (raw === null) return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window ? [] : initialThread;
    // A job still marked working after a restart is stale: nothing is running
    // yet. Age guards it, so a live job during a dev hot-reload is left alone.
    const STALE_MS = 5 * 60_000;
    return (JSON.parse(raw) as Message[]).map((m) =>
      m.handshake?.status === "working" && Date.now() - (m.handshake.since ?? 0) > STALE_MS
        ? { ...m, handshake: { ...m.handshake, status: "error", note: m.handshake.note ?? "stale · app restarted" } }
        : m,
    );
  } catch {
    return initialThread;
  }
}

/* Archived conversations, listed under the canvas. */
interface HistoryEntry {
  id: string;
  title: string;
  at: number;
  messages: Message[];
}

function loadHistory(): HistoryEntry[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    return raw ? (JSON.parse(raw) as HistoryEntry[]) : [];
  } catch {
    return [];
  }
}

const [history, setHistory] = createSignal<HistoryEntry[]>(loadHistory());

/* Several conversations at once. `thread`/`setThread` stay the only API the
 * rest of the file uses - they just address the active tab - so every send
 * path keeps working unchanged while tabs are added underneath. */
type ThreadTab = { id: string; title: string; messages: Message[] };

function loadTabs(): ThreadTab[] {
  try {
    const raw = localStorage.getItem(TABS_KEY);
    const saved = raw ? (JSON.parse(raw) as ThreadTab[]) : [];
    if (Array.isArray(saved) && saved.length) return saved;
  } catch {
    /* corrupted storage - fall back to the single legacy thread */
  }
  return [{ id: "t0", title: "main", messages: loadThread() }];
}

const [tabs, setTabs] = createSignal<ThreadTab[]>(loadTabs());
const [activeTab, setActiveTab] = createSignal<string>(
  localStorage.getItem(ACTIVE_TAB_KEY) ?? tabs()[0]?.id ?? "t0",
);
const activeTabData = () => tabs().find((t) => t.id === activeTab()) ?? tabs()[0];
const thread = (): Message[] => activeTabData()?.messages ?? [];
const setThread = (next: Message[] | ((prev: Message[]) => Message[])) =>
  setTabs((ts) =>
    ts.map((t) => {
      if (t.id !== activeTab()) return t;
      const messages = typeof next === "function" ? next(t.messages) : next;
      // The label follows the first thing Jack said in the tab.
      const first = messages.find((m) => m.role === "user")?.text;
      const raw = first?.replace(/\s+/g, " ").trim();
      const title = raw ? (raw.length > 24 ? `${raw.slice(0, 23).trimEnd()}…` : raw) : t.title;
      return { ...t, messages, title };
    }),
  );
const addTab = () => {
  const id = `t${Date.now().toString(36)}`;
  setTabs((ts) => [...ts, { id, title: "new", messages: [] }]);
  setActiveTab(id);
};
const closeTab = (id: string) => {
  setTabs((ts) => {
    const rest = ts.filter((t) => t.id !== id);
    const kept = rest.length ? rest : [{ id: "t0", title: "main", messages: [] as Message[] }];
    if (id === activeTab()) setActiveTab(kept[kept.length - 1].id);
    return kept;
  });
};

/* Handshake actions live at module scope so the inbox can settle an ask
 * without reaching into the conversation component. */
const newMsgId = () => `m${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

/* Live reply text from the runtime, routed by client id: one sink per prompt
 * in flight, so two agents streaming at once never share a bubble. */
const deltaSinks = new Map<string, (text: string) => void>();
let deltaSeq = 0;
const newClientId = () => `s${Date.now().toString(36)}${deltaSeq++}`;

/* How many prompts are in flight; >0 means the runtime has work to stop. */
const [inflightPrompts, setInflightPrompts] = createSignal(0);

/** Stop whatever prompt the runtime is running (it runs them one at a time). */
const stopPrompt = async () => {
  try {
    await cancelPrompt();
    appendEvent("system", "stop requested", "JEBAT");
  } catch (e) {
    appendEvent("system", `stop failed · ${String(e)}`, "JEBAT");
  }
};

/**
 * Send a prompt with live text: a draft bubble grows as `prompt/delta`
 * notifications arrive, and the draft is removed when the call settles -
 * the caller still posts the final message from the reply as before.
 */
async function streamedPrompt(
  agentId: string,
  text: string,
  opts?: Parameters<typeof sendPrompt>[1] & { noDraft?: boolean },
  onDelta?: (delta: string) => void,
): Promise<PromptReply> {
  const { noDraft, ...rpcOpts } = opts ?? {};
  const clientId = newClientId();
  const draftId = newMsgId();
  let buffered = "";
  let frame = 0;
  const flush = () => {
    frame = 0;
    const shown = buffered;
    setThread((t) => t.map((m) => (m.id === draftId ? { ...m, text: shown } : m)));
  };
  deltaSinks.set(clientId, (delta) => {
    buffered += delta;
    onDelta?.(delta);
    // One state update per frame: markdown is not re-parsed per token.
    if (!frame) frame = requestAnimationFrame(flush);
  });
  // noDraft: the caller already shows the stream somewhere else (a handshake
  // card), so a second bubble with the same text would just be a duplicate.
  if (!noDraft) setThread((t) => [...t, { id: draftId, agentId, role: "agent", text: "", streaming: true }]);
  setInflightPrompts((n) => n + 1);
  let kept = false;
  try {
    const reply = await sendPrompt(text, { ...opts, stream: true, clientId });
    if (reply.cancelled) {
      // Stopped by Jack: what arrived stays as the reply, marked stopped.
      kept = true;
      setThread((t) =>
        t.map((m) =>
          m.id === draftId
            ? { ...m, streaming: false, text: `${m.text || reply.text || ""}\n\n*stopped*`.trim() }
            : m,
        ),
      );
    }
    return reply;
  } finally {
    deltaSinks.delete(clientId);
    if (frame) cancelAnimationFrame(frame);
    if (!kept) setThread((t) => t.filter((m) => m.id !== draftId));
    setInflightPrompts((n) => n - 1);
  }
}

const patchHandshake = (id: string, patch: Partial<Handshake>) =>
  setThread((t) => t.map((m) => (m.id === id ? { ...m, handshake: { ...m.handshake!, ...patch } } : m)));

/** Append streamed output to a handshake card, keeping only the tail. */
const appendHandshakeLive = (id: string, delta: string) =>
  setThread((t) =>
    t.map((m) =>
      m.id === id && m.handshake
        ? { ...m, handshake: { ...m.handshake, live: ((m.handshake.live ?? "") + delta).slice(-2000), liveAt: Date.now() } }
        : m,
    ),
  );

/** Stop a job from its card: mark it stopped, and abort the running prompt. */
const stopJob = (id: string) => {
  patchHandshake(id, { status: "error", note: "stopped by Jack", doneAt: Date.now() });
  void stopPrompt();
};

/** Run the target agent's half of an accepted handshake, then report back. */
/* Set by the conversation view, so a handoff that leads to more work can
   start the next handoff without the runner knowing about the view. */
let continueWith: ((to: string, task: string, depth: number) => void) | null = null;

const runHandshake = async (id: string, agentId: string, task: string, depth = 0) => {
  const a = resolveAgent(agentId);
  if (!a) {
    patchHandshake(id, { status: "error", note: `unknown agent: ${agentId}` });
    pushOutcome("error", `handoff → ${agentId}`, "unknown agent", agentId);
    return;
  }
  const cfg = settings.agents[agentId];
  const name = cfg?.name ?? a.name;
  const convo = transcript(thread().slice(0, -1), 8, 800);
  patchHandshake(id, { status: "working", since: Date.now() });
  setRunningAgents((r) => (r.includes(agentId) ? r : [...r, agentId]));
  startActivity(`handoff → ${task}`, name);
  appendEvent("handshake", `handoff → ${task}`, name);
  try {
    let res = await streamedPrompt(
      agentId,
      [
        `[handoff] You are ${name}, the ${cfg?.role ?? a.role} agent in JEBAT's crew.`,
        cfg?.description ?? "",
        memoryPreamble(5),
        convo.length ? `[conversation so far]\n${convo}\n[end of conversation so far]` : "",
        cfg?.sandbox?.enabled
          ? [
              `You have your own computer: a docker sandbox (image ${cfg.sandbox.image}, ${cfg.sandbox.memory} RAM, ${cfg.sandbox.cpus} cpu, network ${cfg.sandbox.network ? "on" : "off"}).`,
              "There is no shell or terminal tool. Do the work THERE, not only in your reply. Call the agent_sandbox tool with",
              `agent_id="${agentId}" and a shell command that creates the file in /workspace (mkdir -p /workspace first),`,
              "then list the folder so the result is confirmed. Finish by returning the final file in your reply as the delivery rules require.",
            ].join("\n")
          : "",
        "JEBAT handed you this task:",
        task,
        "Do it fully, then reply with the result.",
        DELIVERY_RULES,
      ]
        .filter(Boolean)
        .join("\n"),
      { model: cfg?.model || settings.app.model, provider: cfg?.model ? undefined : settings.app.provider || undefined, maxIterations: cfg?.maxIterations, planFirst: cfg?.planFirst || wantsPlan(task), maxTokens: cfg?.maxTokens ?? 16000, fallback: fallbackSpec(), noDraft: true, agent: agentId },
      (d) => appendHandshakeLive(id, d),
    );
    if (res.cancelled) {
      finishActivity(false);
      patchHandshake(id, { status: "error", note: "stopped by Jack", doneAt: Date.now() });
      pushOutcome("error", `${name}'s handoff was stopped`, task, name);
      return;
    }
    // Whatever the specialist made belongs on the canvas, with or without a
    // handoff summary: the idea should always be loaded when code arrives.
    pushArtifacts(res.text, agentId);
    // Whatever the agent delivered also lands on its own computer, so the file
    // exists there whether or not the model thought to write it itself.
    // A specialist who tried a tool that does not exist often gives up saying it
    // has no computer. It does: point it at the sandbox once and let it finish.
    if (
      !splitReply(res.text).blocks.some((b) => b.code.length > 200) &&
      res.tool_log?.some((c: { tool?: string; ok?: boolean }) => c.tool !== "agent_sandbox" && c.ok === false)
    ) {
      startActivity(`showing ${name} its computer`, "JEBAT");
      res = await sendPrompt(
        [
          "[continuation] You do have a computer. The tool you tried does not exist here.",
          "Call the agent_sandbox tool with",
          `agent_id="${agentId}" and shell="<your command>" (files go in /workspace), then finish the task:`,
          task,
          "Deliver the result in your reply as the delivery rules require.",
        ].join("\n"),
        { model: cfg?.model || settings.app.model, provider: cfg?.model ? undefined : settings.app.provider || undefined, fallback: fallbackSpec() },
      );
    }
    let finalText = res.text;
    const delivered = splitReply(res.text).blocks.find((b) => b.lang === "html" && b.code.length > 200);
    // A reply that stops mid-page delivers half a page. Ask once for the rest.
    if (delivered && !/<\/html>\s*$/i.test(delivered.code)) {
      startActivity(`finishing the cut-off page`, name);
      const rest = await sendPrompt(
        [
          `[handoff] You are ${name}, the ${cfg?.role ?? a.role} agent in JEBAT's crew.`,
          "Your last reply was cut off before the page was finished. Its last lines were:",
          finalText.slice(-1500),
          "Reply with ONLY the missing remainder of the page: continue from exactly where it stopped, up to and including </html>, in one ```html block. No introduction, no repetition of what you already wrote.",
        ].join("\n"),
        { model: cfg?.model || settings.app.model, provider: cfg?.model ? undefined : settings.app.provider || undefined, fallback: fallbackSpec() },
      );
      const tail = rest.text.replace(/^[\s\S]*?```(?:html)?\s*/i, "").replace(/\s*```[\s\S]*$/, "");
      if (tail.includes("</html>")) {
        finalText = `${finalText.replace(/\s*```?\s*$/, "")}\n${tail.trim()}\n\`\`\``;
      }
    }
    if (delivered && cfg?.sandbox?.enabled) {
      const file = `page-${Date.now().toString(36)}.html`;
      try {
        const saved = await runTool("agent_sandbox", {
          agent_id: agentId,
          image: cfg.sandbox.image,
          network: cfg.sandbox.network,
          memory: cfg.sandbox.memory,
          cpu: cfg.sandbox.cpus,
          timeout: 60,
          code: [
            "import os",
            'os.makedirs("/workspace", exist_ok=True)',
            `path = "/workspace/${file}"`,
            'with open(path, "w", encoding="utf-8") as f:',
            // Base64, not a quoted literal: the page's own quotes and
            // backslashes must not be able to break the Python that writes it.
            `    f.write(__import__("base64").b64decode("${toBase64(delivered.code)}").decode("utf-8"))`,
            'print(path, os.path.getsize(path), "bytes")',
          ].join("\n"),
        });
        finalText += `\n\nSaved on ${name}'s computer (jebat-agent-${agentId}): /workspace/${file} · ${String(saved.result).trim()}`;
      } catch (e) {
        finalText += `\n\nCould not save the page on ${name}'s computer: ${String(e)}`;
      }
    }
    setThread((t) => [
      ...t,
      {
        id: newMsgId(),
        agentId,
        role: "agent",
        text: finalText,
        tools: toolCards(res.tools, res.tool_log),
        model: res.model,
        provider: res.provider,
      },
    ]);
    pushArtifacts(finalText, agentId);
    recordUsage(res.tokens ?? 0, res.latency_ms ?? 0);
    patchHandshake(id, { status: "done", doneAt: Date.now(), live: undefined });
    pushOutcome("done", `${name} finished the handoff`, task, name);
    startActivity(`summary → ${task}`, "JEBAT");
    // Not just a summary: JEBAT checks whether Jack's request is actually
    // finished, and either continues the work or says plainly where it stands.
    const summary = await sendPrompt(
      orchestratorPrompt(
        [
          `[continuation] ${name} (${cfg.role}) finished this handoff.`,
          `Task: ${task}`,
          "Their reply:",
          res.text.slice(0, 4000),
          "",
          "Decide what Jack still needs, using the conversation above for his original request.",
          "If the request is not fully delivered yet (for example a page, a file or code that is still owed), finish it now: hand it to the right specialist, or build it yourself in this reply.",
          "Hand off at most once more, and only if something is genuinely still owed; a specialist who already delivered the page needs no second turn.",
          "Write each task so it stands entirely on its own: the specialist has not seen this conversation, so repeat the subject, the audience and every detail the work needs.",
          "When everything is delivered, reply to Jack in plain words with what was made.",
          "If the specialist failed, could not do the work, or asked a question, say so plainly; never describe their reply as a result it does not contain.",
        ].join("\n"),
        thread(),
      ),
      { model: settings.agents.jebat?.model || settings.app.model, provider: settings.agents.jebat?.model ? undefined : settings.app.provider || undefined, planFirst: settings.agents.jebat?.planFirst, fallback: fallbackSpec() },
    );
    const again = parseHandoffs(summary.text) ?? (() => { const one = parseHandoff(summary.text); return one ? [one] : null; })();
    // Depth is per agent: a coordinator may be allowed to keep the chain going.
    const depthCap = Math.min(Math.max(settings.agents[agentId]?.maxDepth ?? 2, 0), 8);
    if (again && depth < depthCap) {
      // More work to do: JEBAT's reply is a new handoff, not a chat message.
      for (const h of again) continueWith?.(h.to, h.task, depth + 1);
    } else if (again?.length) {
      // At the depth limit the next hop becomes an ask Jack can take himself,
      // shown as a card - the raw directive JSON is never posted as prose.
      const h = again[0];
      const prose = withoutDirective(summary.text);
      if (prose) {
        setThread((t) => [...t, { id: newMsgId(), agentId: "jebat", role: "agent", text: prose }]);
        pushArtifacts(prose, "jebat");
      }
      const target = resolveAgent(h.to);
      if (target) {
        setThread((t) => [
          ...t,
          {
            id: newMsgId(),
            agentId: "jebat",
            role: "agent",
            text: "",
            handshake: { from: "jebat", to: target.id, task: h.task, status: "pending" },
          },
        ]);
        appendEvent("handshake", `asked → ${h.task}`, agentLabel(target.id));
      } else if (!prose) {
        setThread((t) => [...t, { id: newMsgId(), agentId: "jebat", role: "agent", text: `Still open: ${h.task}` }]);
      }
    } else {
      setThread((t) => [...t, { id: newMsgId(), agentId: "jebat", role: "agent", text: summary.text, tools: toolCards(summary.tools, summary.tool_log) }]);
      pushArtifacts(summary.text, "jebat");
    }
    recordUsage(summary.tokens ?? 0, summary.latency_ms ?? 0);
    finishActivity(true);
  } catch (err) {
    finishActivity(false);
    patchHandshake(id, { status: "error", note: String(err), doneAt: Date.now() });
    pushOutcome("error", `${name} failed the handoff`, String(err), name);
  } finally {
    setRunningAgents((r) => r.filter((x) => x !== agentId));
  }
};

const acceptHandshake = (id: string, always = false) => {
  const m = thread().find((x) => x.id === id);
  if (!m?.handshake || m.handshake.status !== "pending") return;
  if (always) {
    // Trust is per agent and persists - a standing grant earns one confirmation.
    if (!window.confirm(`Trust ${agentLabel(m.handshake.to)}? Their future handoffs run without asking.`)) return;
    setAgent(m.handshake.to, { trusted: true });
    patchHandshake(id, {
      status: "accepted",
      note: `trusted · ${agentLabel(m.handshake.to)} won't ask again`,
    });
  } else {
    patchHandshake(id, { status: "accepted" });
  }
  void runHandshake(id, m.handshake.to, m.handshake.task);
};

const declineHandshake = (id: string) => patchHandshake(id, { status: "declined" });

/* ---------- routines: an agent wakes on a schedule ----------
 * Runs only while the app is open and the runtime answers. Each fire writes
 * its result (or failure) into the inbox like any other run.
 */

const routineRunning = new Set<string>();

const globalModelOptions = () => settings.app.model ? { provider: settings.app.provider || undefined, model: settings.app.model } : {};

/** The fallback picker stores provider + model; the runtime takes both. */
const fallbackSpec = () =>
  settings.app.fallbackModel
    ? { provider: settings.app.fallbackProvider || undefined, model: settings.app.fallbackModel }
    : undefined;

async function runRoutine(agentId: string) {
  const cfg = settings.agents[agentId];
  if (!cfg || routineRunning.has(agentId)) return;
  const task = cfg.routine.prompt.trim();
  if (!task) return;
  if (!resolveAgent(agentId)) return;
  const name = cfg.name || agentId;
  routineRunning.add(agentId);
  // Stamp before the call: a slow run must not re-fire on the next tick.
  setAgent(agentId, { routine: { ...cfg.routine, lastRun: Date.now() } });
  setRunningAgents((r) => (r.includes(agentId) ? r : [...r, agentId]));
  startActivity(`routine → ${task}`, name);
  appendEvent("system", `routine → ${task}`, name);
  try {
    const res = await streamedPrompt(
      agentId,
      [
        `[routine] You are ${name}, the ${cfg.role} agent in JEBAT's crew.`,
        cfg.description,
        memoryPreamble(5),
        "Your scheduled task:",
        task,
        "Do it fully, then reply with the result.",
      ]
        .filter(Boolean)
        .join("\n"),
      { model: cfg.model || settings.app.model, provider: cfg.model ? undefined : settings.app.provider || undefined, maxIterations: cfg.maxIterations, planFirst: cfg.planFirst, maxTokens: cfg.maxTokens, fallback: fallbackSpec(), agent: agentId },
    );
    if (res.cancelled) {
      finishActivity(false);
      pushOutcome("error", `${name} routine stopped`, task, name);
      return;
    }
    setThread((t) => [
      ...t,
      { id: newMsgId(), agentId, role: "agent", text: res.text, tools: toolCards(res.tools, res.tool_log), model: res.model, provider: res.provider },
    ]);
    pushArtifacts(res.text, agentId);
    recordUsage(res.tokens ?? 0, res.latency_ms ?? 0);
    pushOutcome("done", `${name} routine finished`, task, name);
    finishActivity(true);
  } catch (err) {
    finishActivity(false);
    pushOutcome("error", `${name} routine failed`, String(err), name);
  } finally {
    routineRunning.delete(agentId);
    setRunningAgents((r) => r.filter((x) => x !== agentId));
  }
}

const ROUTINE_TICK_MS = 30_000;

/** Poll the schedules while the app runs; returns the stop function. */
function startRoutines(ready: () => boolean) {
  const tick = () => {
    if (!ready()) return;
    const now = Date.now();
    for (const [id, cfg] of Object.entries(settings.agents)) {
      const r = cfg.routine;
      if (!r.enabled || !r.prompt.trim() || settings.hiddenAgents.includes(id)) continue;
      if (now - r.lastRun < r.every * 60_000) continue;
      void runRoutine(id);
    }
  };
  const timer = setInterval(tick, ROUTINE_TICK_MS);
  tick();
  return () => clearInterval(timer);
}


function saveHistory(entries: HistoryEntry[]) {
  setHistory(entries);
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(entries.slice(0, 50)));
  } catch {
    /* storage unavailable */
  }
}

/** Park the current conversation in history before it is cleared or swapped. */
function archiveThread(messages: Message[]) {
  const firstUser = messages.find((m) => m.role === "user");
  if (!messages.length || !firstUser) return;
  const entry: HistoryEntry = {
    id: `h${Date.now()}`,
    title: firstUser.text.slice(0, 80),
    at: Date.now(),
    messages,
  };
  saveHistory([entry, ...history()]);
}

function restoreThread(id: string) {
  const entry = history().find((h) => h.id === id);
  if (!entry) return;
  // Branch, don't consume: the archived thread stays available for another
  // fork. Only the ✕ button drops it.
  archiveThread(thread());
  setThread(entry.messages);
}

function dropHistory(id: string) {
  saveHistory(history().filter((h) => h.id !== id));
}

function clearHistory() {
  saveHistory([]);
}

/** Search titles and the messages inside, so "that kitten page" is findable. */
function matchHistory(h: HistoryEntry, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  if (h.title.toLowerCase().includes(q)) return true;
  return h.messages.some((m) => m.text.toLowerCase().includes(q));
}

/** The line that matched, trimmed around the hit, so a body match is visible. */
function historySnippet(h: HistoryEntry, query: string): string {
  const q = query.trim();
  if (!q) return "";
  const hit = h.messages.find((m) => m.text.toLowerCase().includes(q.toLowerCase()));
  if (!hit) return "";
  const at = hit.text.toLowerCase().indexOf(q.toLowerCase());
  const start = Math.max(0, at - 28);
  const end = Math.min(hit.text.length, at + q.length + 48);
  return `${start > 0 ? "…" : ""}${hit.text.slice(start, end).replace(/\s+/g, " ")}${end < hit.text.length ? "…" : ""}`;
}

function clearChat() {
  archiveThread(thread());
  setThread([]);
}

/** Minimal shape of the browser's SpeechRecognition, which TS lib.dom lacks. */
interface SpeechRec {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
}

const speechCtor = (): (new () => SpeechRec) | undefined => {
  if (typeof window === "undefined") return undefined;
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRec;
    webkitSpeechRecognition?: new () => SpeechRec;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
};

/* A draft per tab: switching conversations never carries text across, never
 * loses it. Module scope so the palette can prefill the composer too. */
const [drafts, setDrafts] = createSignal<Record<string, string>>({});
const draft = () => drafts()[activeTab()] ?? "";
const setDraft = (next: string | ((prev: string) => string)) =>
  setDrafts((d) => {
    const id = activeTab();
    const prev = d[id] ?? "";
    return { ...d, [id]: typeof next === "function" ? next(prev) : next };
  });

/* Runtime skills, loaded once for the composer menu and the palette. */
const [skillCatalog, setSkillCatalog] = createSignal<{ name: string; source: string }[]>([]);
void skills()
  .then((r) => setSkillCatalog(r.skills))
  .catch(() => {});

function Conversation(props: {
  avatarState: AgentState;
  activeModel: string;
  onSettings: (tab?: Tab) => void;
  onCanvas: () => void;
  canvasCount: number;
}) {
  const [busy, setBusy] = createSignal(false);
  let nextId = 100 + thread().length;
  let threadEl: HTMLDivElement | undefined;
  let inputEl: HTMLInputElement | undefined;
  // The chip row is one line; when it overflows, a chevron scrolls it.
  let chipRow: HTMLDivElement | undefined;
  const [chipsOverflow, setChipsOverflow] = createSignal(false);

  // History survives restarts: every change is written back. A streaming
  // draft is skipped - it is display-only and must never reload half-written.
  createEffect(() => {
    const all = tabs();
    if (all.some((t) => t.messages.some((m) => m.streaming))) return;
    try {
      localStorage.setItem(
        TABS_KEY,
        JSON.stringify(all.map((t) => ({ ...t, messages: t.messages.slice(-200) }))),
      );
      localStorage.setItem(ACTIVE_TAB_KEY, activeTab());
    } catch {
      /* storage unavailable - history stays in-session */
    }
  });

  const clearChatLocal = () => {
    clearChat();
    inputEl?.focus();
  };

  // Keep the composer focused: it is the only thing Jack types into.
  const focusComposer = () => {
    if (settings.app.autofocusComposer) inputEl?.focus();
  };
  onMount(() => {
    // Seed the canvas from the demo thread once (browser preview only: the
    // real app starts with an empty canvas).
    if (artifacts().length === 0 && !("__TAURI_INTERNALS__" in window)) {
      for (const m of initialThread) if (m.role === "agent") pushArtifacts(m.text, m.agentId);
    }
    focusComposer();
    // Clicking anywhere that isn't a control returns focus to the composer.
    const onPointer = (e: PointerEvent) => {
      const el = e.target as HTMLElement;
      if (el.closest("button, a, input, textarea, select, [contenteditable]")) return;
      if (window.getSelection()?.toString()) return;
      focusComposer();
    };
    document.addEventListener("pointerup", onPointer);
    onCleanup(() => document.removeEventListener("pointerup", onPointer));
  });

  // New messages scroll the thread up instead of growing the page.
  createEffect(() => {
    thread().length;
    busy();
    if (!settings.app.autoscroll) return;
    queueMicrotask(() => threadEl?.scrollTo({ top: threadEl.scrollHeight }));
  });

  const setHandshake = patchHandshake;

  /* ---------- push-to-talk: dictate into the composer ---------- */
  const [listening, setListening] = createSignal(false);
  let rec: SpeechRec | null = null;
  let voiceBase = "";
  const toggleVoice = () => {
    if (listening()) {
      rec?.stop();
      return;
    }
    const Ctor = speechCtor();
    if (!Ctor || busy()) return;
    voiceBase = draft().trim();
    rec = new Ctor();
    rec.lang = "en-US";
    rec.continuous = false;
    rec.interimResults = true;
    rec.onresult = (e) => {
      let said = "";
      for (let i = 0; i < e.results.length; i++) said += e.results[i][0].transcript;
      setDraft([voiceBase, said.trim()].filter(Boolean).join(" "));
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    setListening(true);
    rec.start();
  };
  onCleanup(() => rec?.abort());

  /* ---------- slash commands + @mentions ---------- */
  const say = (text: string, agentId = "jebat") =>
    setThread((t) => [...t, { id: `a${nextId++}`, agentId, role: "agent", text }]);

  const [menuIndex, setMenuIndex] = createSignal(0);

  /* ---------- sent history: ↑ walks back through what you typed ---------- */
  const SENT_KEY = "jebat.sent.v1";
  const loadSent = (): string[] => {
    try {
      const raw = localStorage.getItem(SENT_KEY);
      return raw ? (JSON.parse(raw) as string[]).slice(0, 50) : [];
    } catch {
      return [];
    }
  };
  const [sent, setSent] = createSignal<string[]>(loadSent());
  const [sentIdx, setSentIdx] = createSignal(-1);
  let savedDraft = "";

  const rememberSent = (text: string) => {
    const next = [text, ...sent().filter((t) => t !== text)].slice(0, 50);
    setSent(next);
    setSentIdx(-1);
    try {
      localStorage.setItem(SENT_KEY, JSON.stringify(next));
    } catch {
      /* storage unavailable - history stays in-session */
    }
  };

  /** delta +1 = older (↑), -1 = newer (↓); -1 index means the live draft. */
  const recall = (delta: 1 | -1) => {
    const list = sent();
    if (!list.length) return;
    let idx = sentIdx();
    if (idx === -1) {
      if (delta < 0) return;
      savedDraft = draft();
      idx = 0;
    } else {
      idx += delta;
    }
    if (idx < 0) {
      setSentIdx(-1);
      setDraft(savedDraft);
      return;
    }
    const i = Math.min(idx, list.length - 1);
    setSentIdx(i);
    setDraft(list[i]);
    queueMicrotask(() => inputEl?.setSelectionRange(list[i].length, list[i].length));
  };

  /* Runtime skills are slash entries: picking one writes a prompt line
     instead of running a command - they are context, not CLI verbs. */
  const skillList = skillCatalog;
  /* One adaptive list for commands, runtime skills and crew mentions: the
     same ranking feeds the menu, the keyboard and the accessibility tree. */
  const menu = (): MenuEntry[] =>
    menuEntries(
      draft(),
      SLASH_COMMANDS,
      skillList(),
      crew().map(({ agent }) => ({
        id: agent.id,
        name: settings.agents[agent.id]?.name ?? agent.name,
        role: settings.agents[agent.id]?.role ?? agent.role,
      })),
    );
  const menuCursor = () => clampCursor(menuIndex(), menu().length);
  const activeEntry = () => menu()[menuCursor()];
  const menuId = (e: MenuEntry) => `composer-menu-${e.key}`;
  /* The menu is a listbox driven from the input: the focused option is
     announced by id, and the active entry is read once for aria wiring. */
  const activeId = () => {
    const entry = activeEntry();
    return entry ? menuId(entry) : undefined;
  };

  const applyMenuEntry = (entry: MenuEntry, completeOnly: boolean) => {
    if (pickAction(entry, completeOnly) === "run" && entry.run) {
      rememberSent(entry.run);
      setDraft("");
      void runSlash(entry.run);
    } else {
      setDraft(entry.insert);
      inputEl?.focus();
    }
    setMenuIndex(0);
  };
  /** Picking an @mention keeps whatever came before it in the draft. */
  const applyMention = (id: string) => {
    setDraft(draft().replace(/@([\w-]*)$/, `@${id} `));
    inputEl?.focus();
    setMenuIndex(0);
  };

  /** Start a handoff without the orchestrator deciding: explicit @mention. */
  const startHandoff = (target: Agent, task: string, depth = 0) => {
    continueWith = (to, t, d) => {
      const next = agentById(to);
      if (next) void startHandoff(next, t, d);
    };
    const level = settings.agents[target.id]?.autonomy ?? "L2";
    // Trusted once means trusted from then on; otherwise autonomy decides.
    const auto = settings.agents[target.id]?.trusted === true || (level !== "L0" && level !== "L1");
    const hsId = `h${nextId++}`;
    setThread((t) => [
      ...t,
      {
        id: hsId,
        agentId: "jebat",
        role: "agent",
        text: "",
        handshake: { from: "jebat", to: target.id, task, status: auto ? "accepted" : "pending" },
      },
    ]);
    if (auto) return runHandshake(hsId, target.id, task, depth);
    appendEvent("handshake", `asked → ${task}`, agentLabel(target.id));
    return undefined;
  };

  /** Files dropped or pasted into the composer become text in the draft:
   *  the runtime only takes text, so read them here instead of losing them. */
  const attachFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    const parts: string[] = [];
    for (const f of Array.from(files)) {
      if (f.size > 2_000_000) {
        parts.push(`[file: ${f.name} - skipped, ${Math.round(f.size / 1024)}kB is too large]`);
        continue;
      }
      try {
        const text = await f.text();
        const ext = f.name.includes(".") ? f.name.split(".").pop() : "";
        parts.push(`[file: ${f.name}]\n\`\`\`${ext ?? ""}\n${text}\n\`\`\``);
      } catch {
        parts.push(`[file: ${f.name} - could not be read]`);
      }
    }
    if (!parts.length) return;
    setDraft((d) => [d, ...parts].filter(Boolean).join("\n\n"));
    inputEl?.focus();
  };

  const exportMarkdown = async () => {
    const md = thread()
      .filter((m) => m.text.trim())
      .map((m) => `### ${m.role === "user" ? "Jack" : agentLabel(m.agentId)}\n\n${m.text}`)
      .join("\n\n---\n\n");
    try {
      await navigator.clipboard.writeText(md);
      say(`copied ${thread().length} messages as markdown`);
    } catch {
      const url = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `jebat-chat-${new Date().toISOString().slice(0, 10)}.md`;
      a.click();
      URL.revokeObjectURL(url);
      say(`exported ${thread().length} messages as markdown`);
    }
  };

  const runSlash = async (line: string) => {
    const cmd = line.trim().split(/\s+/)[0];
    switch (cmd) {
      case "/help":
        say(
          [
            "commands:",
            ...SLASH_COMMANDS.map((s) => `${s.cmd} — ${s.hint}`),
            skillList().length
              ? `skills: ${skillList().map((s) => `/${s.name}`).join(" ")} (picking one writes a prompt line)`
              : "skills: none loaded from the runtime",
            "@<agent> <task> — hand work straight to an agent",
          ].join("\n"),
        );
        break;
      case "/new":
      case "/clear":
        clearChatLocal();
        break;
      case "/model": {
        const id = line.trim().split(/\s+/).slice(1).join(" ").trim();
        if (!id) {
          props.onSettings("providers");
          break;
        }
        setAgent("jebat", { model: id });
        say(`jebat model → ${id}`);
        break;
      }
      case "/provider":
      case "/providers":
        props.onSettings("providers");
        break;
      case "/memory":
        setOverlayPanel("memory");
        break;
      case "/inbox":
        setOverlayPanel("inbox");
        break;
      case "/routines":
        setOverlayPanel("routines");
        break;
      case "/ledger":
        setOverlayPanel("ledger");
        break;
      case "/forge":
        setOverlayPanel("forge");
        break;
      case "/vm": {
        // /vm                      -> status
        // /vm new [name]           -> local box
        // /vm ssh <host> [name]    -> lease a real VM over ssh
        // /vm run <lease> <cmd>    -> run a command in a lease
        // /vm stop <lease>         -> destroy it
        const [sub, ...rest] = line.trim().split(/\s+/).slice(1);
        let params: Record<string, unknown> = { action: "status" };
        if (sub === "new" || sub === "spin") params = { action: "create", name: rest[0] || undefined };
        else if (sub === "ssh") params = { action: "create", backend: "ssh", host: rest[0], name: rest[1] || undefined };
        else if (sub === "run" && rest.length >= 2) params = { action: "run", lease: rest[0], command: rest.slice(1).join(" ") };
        else if (sub === "stop" && rest.length) params = { action: "stop", lease: rest[0] };
        else if (sub) params = { action: "run", lease: sub, command: rest.join(" ") };
        try {
          const out = await sandbox(params);
          say(`vm · ${String(params.action)}\n\`\`\`json\n${JSON.stringify(out, null, 2)}\n\`\`\``);
        } catch (e) {
          say(`vm failed · ${String(e)}`);
        }
        break;
      }
      case "/plan": {
        const on = settings.agents.jebat?.planFirst ?? false;
        setAgent("jebat", { planFirst: !on });
        say(`plan-first ${on ? "off" : "on"}`);
        break;
      }
      case "/yolo": {
        const on = settings.app.approvalMode === "yolo";
        setApp("approvalMode", on ? "ask" : "yolo");
        say(`approvals ${on ? "ask" : "yolo"}`);
        break;
      }
      case "/status":
        say(
          [
            `model · ${props.activeModel}`,
            `tokens · ${usage().tokens} over ${usage().calls} calls`,
            `crew · ${crew().length} agents · ${memories().length} memories · ${events().length} ledger events`,
            `pending · ${needsYou()} need you`,
          ].join("\n"),
        );
        break;
      case "/version":
        say(versionLine() || "unversioned");
        break;
      case "/tools":
        try {
          const r = await tools();
          say(`tools · ${r.tools.length}\n${r.tools.join(", ")}`);
        } catch (err) {
          say(`tools unavailable · ${String(err)}`);
        }
        break;
      case "/skills":
        try {
          const r = await skills();
          say(`skills · ${r.skills.length}\n${r.skills.map((s) => s.name).join(", ")}`);
        } catch (err) {
          say(`skills unavailable · ${String(err)}`);
        }
        break;
      case "/export":
        await exportMarkdown();
        break;
      case "/voice":
        toggleVoice();
        break;
      default:
        say(`unknown command ${cmd} — /help lists them`);
        break;
    }
    inputEl?.focus();
  };

  const pickMenu = (completeOnly: boolean) => {
    const entry = activeEntry();
    if (!entry) return;
    if (entry.kind === "mention") applyMention(entry.label.slice(1));
    else applyMenuEntry(entry, completeOnly);
  };

  const submit = async () => {
    const text = draft().trim();
    if (!text || busy()) return;
    rememberSent(text);
    if (text.startsWith("/")) {
      setDraft("");
      await runSlash(text);
      return;
    }
    const mention = text.match(/^@([\w-]+)\s+([\s\S]+)$/);
    if (mention) {
      const target = resolveAgent(mention[1]);
      setDraft("");
      if (!target) {
        say(`no agent named ${mention[1]} — /help lists the crew`);
        return;
      }
      setThread((t) => [
        ...t,
        { id: `u${nextId++}`, agentId: target.id, role: "user", text: mention[2] },
      ]);
      startHandoff(target, mention[2]);
      return;
    }
    setDraft("");
    setBusy(true);
    setThread((t) => [...t, { id: `u${nextId++}`, agentId: "jebat", role: "user", text }]);
    // Anything Jack tells you about himself sticks - names, handles, aliases.
    captureIdentity(text);
    startActivity(text.length > 60 ? `${text.slice(0, 60)}…` : text, "JEBAT");
    try {
      // "yes, show it" after a specialist asked to proceed goes back to that
      // specialist directly - no orchestrator round trip that could re-ask.
      const again = followUpTarget(text);
      if (again) {
        void startHandoff(
          again,
          `Jack replied "${text}" to your last message, which asked whether to proceed. That is a yes: do exactly what you proposed, now, in full.`,
        );
        finishActivity(true);
        return;
      }
      let reply = await streamedPrompt("jebat", orchestratorPrompt(text, thread().slice(0, -1)), {
        provider: settings.agents.jebat?.model ? undefined : settings.app.provider || undefined,
        model: settings.agents.jebat?.model || settings.app.model,
        maxIterations: settings.agents.jebat?.maxIterations,
        planFirst: settings.agents.jebat?.planFirst || wantsPlan(text),
        maxTokens: settings.agents.jebat?.maxTokens,
        agent: "jebat",
        fallback: fallbackSpec(),
      });
      if (reply.cancelled) {
        finishActivity(false);
        return;
      }
      // A reply cut mid-block continues itself (twice at most): making Jack
      // click "continue" for a page we both know isn't finished is just friction.
      for (let round = 0; round < 2 && !reply.cancelled && unclosedFence(reply.text); round++) {
        startActivity(`continuing a cut-off reply (${round + 1}/2)`, "JEBAT");
        const more = await streamedPrompt("jebat", "Continue exactly where you stopped. No commentary, no repetition.", {
          provider: settings.agents.jebat?.model ? undefined : settings.app.provider || undefined,
          model: settings.agents.jebat?.model || settings.app.model,
          maxIterations: settings.agents.jebat?.maxIterations,
          fallback: fallbackSpec(),
        });
        if (more.cancelled || !more.text.trim()) break;
        reply = {
          ...reply,
          text: `${reply.text}\n${more.text}`,
          tokens: (reply.tokens ?? 0) + (more.tokens ?? 0),
          latency_ms: (reply.latency_ms ?? 0) + (more.latency_ms ?? 0),
        };
      }
      recordUsage(reply.tokens ?? 0, reply.latency_ms ?? 0);
      appendEvent("prompt", text, "JEBAT");
      const spec = parseCreateAgent(reply.text);
      if (spec) {
        const base = slugify(spec.id ?? spec.name);
        let id = base;
        for (let i = 2; settings.agents[id]; i++) id = `${base.slice(0, 22)}-${i}`;
        addAgent(
          id,
          {
            name: spec.name,
            role: spec.role?.trim() || "Specialist",
            description: spec.description?.trim() || "",
            model: "",
            autonomy: spec.autonomy ?? "L2",
            avatarState: "idle",
            avatarSize: 28,
            skills: spec.skills ?? [],
            sandbox: { enabled: true, image: "python:3.11-slim", network: false, memory: "512m", cpus: 1, snapshot: true },
            maxIterations: 8,
            planFirst: false,
            routine: { enabled: false, every: 60, prompt: "", lastRun: 0 },
          },
          "default",
          false,
        );
        appendEvent("system", `agent created · ${spec.name}`, spec.name);
        say(
          [
            `created @${id} · ${spec.name}`,
            `role · ${spec.role ?? "Specialist"} · autonomy ${spec.autonomy ?? "L2"}`,
            spec.skills?.length ? `skills · ${spec.skills.join(", ")}` : "",
            spec.description ?? "",
            "it is in the crew rail now - open its ⚙ to tune the sandbox or model.",
          ]
            .filter(Boolean)
            .join("\n"),
        );
        finishActivity(true);
        return;
      }
      const many = parseHandoffs(reply.text);
      if (many?.length) {
        // A discussion: run the specialists in order so each sees the prior answers.
        for (const h of many) {
          const t = resolveAgent(h.to);
          if (!t || t.id === "jebat") continue;
          await startHandoff(
            t,
            `${h.task}\n\nThis is a multi-specialist discussion: the other specialists' answers are in the conversation above. Build on them, and say where you agree or disagree.`,
          );
        }
        finishActivity(true);
        return;
      }
      const handoff = parseHandoff(reply.text);
      const target = handoff ? resolveAgent(handoff.to) : undefined;
      if (!handoff || !target || target.id === "jebat") {
        // A directive that names nobody we know is still not prose: show the
        // words around it, and say plainly what could not be routed.
        const prose = withoutDirective(reply.text);
        const text = prose || `I could not route this to a known agent: ${handoff?.to ?? "unnamed"}`;
        setThread((t) => [
          ...t,
          {
            id: `a${nextId++}`,
            agentId: "jebat",
            role: "agent",
            text,
            tools: toolCards(reply.tools, reply.tool_log),
            model: reply.model,
            provider: reply.provider,
          },
        ]);
        pushArtifacts(text, "jebat");
        finishActivity(true);
        return;
      }
      // Acceptance follows the target's autonomy; L2+ runs in the background
      // so the composer stays free for more handoffs.
      startHandoff(target, handoff.task);
      finishActivity(true);
    } catch (err) {
      finishActivity(false);
      pushOutcome("error", "prompt failed", String(err), "JEBAT");
      setThread((t) => [
        ...t,
        { id: `e${nextId++}`, agentId: "jebat", role: "agent", text: `error: ${String(err)}` },
      ]);
    } finally {
      setBusy(false);
      focusComposer();
    }
  };

  /** Re-run the prompt a reply belongs to: retry after an error, or regenerate. */
  const retryMessage = (m: Message) => {
    if (busy()) return;
    const t = thread();
    const i = t.findIndex((x) => x.id === m.id);
    const prevUser = [...t.slice(0, i)].reverse().find((x) => x.role === "user");
    if (!prevUser) return;
    setDraft(prevUser.text);
    queueMicrotask(() => void submit());
  };

  /** Next-step chips, derived from the last reply - no extra model call. */
  const suggestions = () => {
    const t = thread();
    const last = t[t.length - 1];
    if (!last || busy() || last.role !== "agent" || last.streaming) return [] as string[];
    const prior = [...t.slice(0, -1)].reverse().find((m) => m.role === "user");
    return suggestChips({
      text: last.text,
      task: last.handshake?.task,
      prior: prior?.text,
      tools: Boolean(last.tools?.length),
      handshakeStatus: last.handshake?.status,
    });
  };

  return (
    <section class="canvas" aria-label="Conversation">
      <div class="tabs" role="tablist" aria-label="Conversations">
        <For each={tabs()}>
          {(t) => (
            <div
              class={`tab${t.id === activeTab() ? " on" : ""}${busy() && t.id !== activeTab() ? " locked" : ""}`}
              role="tab"
              aria-selected={t.id === activeTab()}
              title={busy() ? "wait for the running reply" : t.title}
              onClick={() => {
                // One prompt runs at a time and its deltas land in the active
                // tab - switching mid-reply would write them into the wrong one.
                if (!busy()) setActiveTab(t.id);
              }}
            >
              <span class="tab-title">{t.title || "new"}</span>
              <Show when={tabs().length > 1}>
                <button
                  class="tab-x"
                  title="close"
                  aria-label={`close ${t.title || "this"} tab`}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!busy()) closeTab(t.id);
                  }}
                >
                  ×
                </button>
              </Show>
            </div>
          )}
        </For>
        <button class="tab-add" title="new conversation" aria-label="new conversation" onClick={() => !busy() && addTab()}>
          +
        </button>
      </div>
      <header class="canvas-head">
        <div class="canvas-title">
          <Avatar state={props.avatarState} size={36} />
          <div>
            <h1>
              JEBAT
              <span class="version-chip" title="desktop · paired MCP server">{versionLine()}</span>
            </h1>
            <span class="muted">Panglima · {props.activeModel}</span>
          </div>
        </div>
        <div
          class="meter"
          title={`context ${usage().tokens} of ${CONTEXT_WINDOW} tokens · ${usage().calls} call${usage().calls === 1 ? "" : "s"}`}
        >
          <span class="meter-label">ctx</span>
          <div class="meter-bar">
            <div
              class="meter-fill"
              style={{ width: `${Math.min(100, Math.round((usage().tokens / CONTEXT_WINDOW) * 100))}%` }}
            />
          </div>
          <span class="meter-value">{usage().tokens >= 1000 ? `${(usage().tokens / 1000).toFixed(1)}K` : `${usage().tokens}`}</span>
        </div>
        {/* Narrow windows hide the canvas column: this is its way back in. */}
        <button class="btn btn-quiet canvas-toggle" title="show the canvas" onClick={props.onCanvas}>
          canvas
          <Show when={props.canvasCount > 0}>
            <span class="tab-count">{props.canvasCount}</span>
          </Show>
        </button>
      </header>

      <div class="thread" ref={threadEl}>
        <Show when={thread().length === 0}>
          <div class="thread-empty">
            <p class="thread-empty-title">what are we making?</p>
            <p class="muted small">a page, a script, a tool, a vm - ask, or drop a file in.</p>
            <div class="thread-empty-chips">
              <For each={["build me a landing page", "read this code and tell me what breaks", "spin a vm and poke around"]}>
                {(s) => (
                  <button
                    class="suggestion"
                    onClick={() => {
                      setDraft(s);
                      inputEl?.focus();
                    }}
                  >
                    {s}
                  </button>
                )}
              </For>
            </div>
          </div>
        </Show>
        <For each={thread()}>
          {(m) => (
            <article class={`msg msg-${m.role} ${m.streaming ? "is-streaming" : ""}`}>
              <Show when={m.role === "agent"}>
                <Avatar state="acting" size={26} />
              </Show>
              <div class="msg-body">
                <Show when={m.role === "agent" && m.agentId !== "jebat"}>
                  <span class="msg-from">{agentLabel(m.agentId)}</span>
                </Show>
                <Show when={m.streaming}>
                  <Show
                    when={!m.text}
                    fallback={<span class="pending-dot" title="writing" aria-label="writing" />}
                  >
                    <span class="hs-shimmer msg-shimmer">thinking…</span>
                  </Show>
                </Show>
                <Show when={m.handshake} fallback={<MessageBody m={m} onRetry={() => retryMessage(m)} onCanvas={(b) => { sendToCanvas(b, m.agentId); }} />}>
                  {(hs) => (
                    <HandshakeCard
                      h={hs()}
                      onAccept={() => acceptHandshake(m.id)}
                      onAlways={() => acceptHandshake(m.id, true)}
                      onDecline={() => declineHandshake(m.id)}
                      onStop={() => stopJob(m.id)}
                    />
                  )}
                </Show>
                <Show when={m.tools}>
                  <div class="tools">
                    <For each={m.tools}>{(t) => <ToolCard tool={t} agentId={m.agentId} />}</For>
                  </div>
                </Show>
                <Show when={m.role === "agent" && !m.streaming}>
                  <div class="msg-actions">
                    <Show when={m.text}>
                      <CopyButton text={m.text} class="msg-action" label="copy" />
                      <Show when={canSpeak()}>
                        <button class="msg-action" onClick={() => speak(m.text)}>
                          speak
                        </button>
                      </Show>
                      <Show when={m.role === "agent" && !m.streaming && m.text.length > 200}>
                        <button
                          class="msg-action"
                          title="turn this answer into a skill"
                          onClick={() => {
                            setDraft(
                              "save what you just did as a skill: use skill_manage to write it - a description in the \"Use when …\" form, the steps, and the pitfalls you hit",
                            );
                            inputEl?.focus();
                          }}
                        >
                          → skill
                        </button>
                      </Show>
                    </Show>
                    <Show when={m.text.startsWith("error:") || thread()[thread().length - 1]?.id === m.id}>
                      <button class="msg-action" onClick={() => retryMessage(m)}>
                        retry
                      </button>
                    </Show>
                  </div>
                </Show>
              </div>
            </article>
          )}
        </For>
        <Show when={busy() && !thread().some((m) => m.streaming)}>
          <article class="msg msg-agent">
            <Avatar state="thinking" size={26} />
            <div class="msg-body msg-pending">
              <span class="pending-dot" />
              <span class="pending-dot" />
              <span class="pending-dot" />
            </div>
          </article>
        </Show>
      </div>

      <footer class="composer">
        <Avatar state={busy() ? "thinking" : "listening"} size={28} />
        <div class="composer-field" title="⌘K commands · @ mention an agent · ⇧⏎ new line">
          <input
            ref={inputEl}
            value={draft()}
            role="combobox"
            aria-expanded={menu().length > 0}
            aria-controls="composer-menu"
            aria-activedescendant={activeId()}
            aria-autocomplete="list"
            onInput={(e) => {
              setDraft(e.currentTarget.value);
              setMenuIndex(0);
              setSentIdx(-1);
            }}
            onKeyDown={(e) => {
              const count = menu().length;
              // Ctrl/⌘+N jumps to the Nth entry: 1-9, then 0 for the tenth.
              if (count > 0 && (e.metaKey || e.ctrlKey) && /^[0-9]$/.test(e.key)) {
                e.preventDefault();
                const n = e.key === "0" ? 9 : Number(e.key) - 1;
                const entry = menu()[Math.min(n, count - 1)];
                if (entry) {
                  setMenuIndex(Math.min(n, count - 1));
                  if (entry.kind === "mention") applyMention(entry.label.slice(1));
                  else applyMenuEntry(entry, false);
                }
                return;
              }
              if (count > 0) {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setMenuIndex((i) => Math.min(i + 1, count - 1));
                  return;
                }
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setMenuIndex((i) => Math.max(i - 1, 0));
                  return;
                }
                if (e.key === "Tab") {
                  e.preventDefault();
                  pickMenu(true);
                  return;
                }
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  pickMenu(false);
                  return;
                }
                if (e.key === "Escape") {
                  e.preventDefault();
                  setDraft("");
                  return;
                }
              }
              if (e.key === "ArrowUp" && (sentIdx() >= 0 || draft() === "")) {
                e.preventDefault();
                recall(1);
                return;
              }
              if (e.key === "ArrowDown" && sentIdx() >= 0) {
                e.preventDefault();
                recall(-1);
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void submit();
              }
            }}
            placeholder="Message JEBAT"
            disabled={busy()}
            onPaste={(e) => {
              const files = e.clipboardData?.files;
              if (files?.length) {
                e.preventDefault();
                void attachFiles(files);
              }
            }}
            onDrop={(e) => {
              e.preventDefault();
              void attachFiles(e.dataTransfer?.files ?? null);
            }}
            onDragOver={(e) => e.preventDefault()}
          />
          <Show when={!draft() && suggestions().length > 0}>
            <div class="suggestions-wrap">
              <div
                class="suggestions"
                ref={(el) => {
                  chipRow = el;
                  const ro = new ResizeObserver(() =>
                    setChipsOverflow(el.scrollWidth - el.clientWidth > 4),
                  );
                  ro.observe(el);
                  onCleanup(() => ro.disconnect());
                }}
              >
                <span class="suggestions-label">next</span>
                <For each={suggestions()}>
                  {(s) => (
                    <button
                      class="suggestion"
                      title="fills the composer - Enter to send"
                      onClick={() => {
                        setDraft(s);
                        inputEl?.focus();
                      }}
                    >
                      {s}
                    </button>
                  )}
                </For>
              </div>
              <Show when={chipsOverflow()}>
                <button
                  class="suggestions-more"
                  aria-label="more suggestions"
                  title="more suggestions"
                  onClick={() => chipRow?.scrollBy({ left: 180, behavior: "smooth" })}
                >
                  ›
                </button>
              </Show>
            </div>
          </Show>
          <Show when={menu().length > 0}>
            <div class="composer-menu" id="composer-menu" role="listbox" aria-label="commands, skills and agents">
              <For each={menu()}>
                {(entry, i) => (
                  <button
                    id={menuId(entry)}
                    role="option"
                    aria-selected={i() === menuCursor()}
                    class={`composer-menu-item ${i() === menuCursor() ? "is-active" : ""}`}
                    onMouseEnter={() => setMenuIndex(i())}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      if (entry.kind === "mention") applyMention(entry.label.slice(1));
                      else applyMenuEntry(entry, false);
                    }}
                  >
                    <code>{entry.label}</code>
                    <span class="muted small">{entry.hint}</span>
                    <Show when={entry.kind !== "command"}>
                      <kbd class="composer-menu-kind">{entry.kind === "skill" ? "skill" : "agent"}</kbd>
                    </Show>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </div>
        <Show when={inflightPrompts() > 0}>
          <button class="btn btn-quiet composer-stop" title="stop the running prompt" onClick={() => void stopPrompt()}>
            ■ stop
          </button>
        </Show>
        <Show when={speechCtor()}>
          <button
            class={`btn btn-quiet composer-mic ${listening() ? "is-live" : ""}`}
            title={listening() ? "stop dictation" : "voice input"}
            disabled={busy()}
            onClick={toggleVoice}
          >
            {listening() ? "■" : "◉"}
          </button>
        </Show>
        <button
          class="btn btn-quiet composer-clear"
          title="Clear chat (history is saved until you clear it)"
          onClick={clearChatLocal}
        >
          clear
        </button>
      </footer>
    </section>
  );
}

function ForgePanel(props: { runtimeUp: boolean }) {
  const [dockerUp, setDockerUp] = createSignal<boolean | null>(null);
  const [agentId, setAgentId] = createSignal("jebat");
  const [code, setCode] = createSignal("print('hello from the forge')\nimport os\nprint(os.uname().sysname)");
  const [running, setRunning] = createSignal(false);
  const [output, setOutput] = createSignal<string | null>(null);
  const [durationMs, setDurationMs] = createSignal<number | null>(null);

  const sandbox = () => settings.agents[agentId()]?.sandbox;

  const check = async () => {
    try {
      const res = await runTool("sandbox_check");
      setDockerUp(String(res.result).trim() === "true");
    } catch {
      setDockerUp(null);
    }
  };
  // Re-check once the sidecar is up (the panel may mount before it answers).
  createEffect(() => {
    if (props.runtimeUp) void check();
  });

  const run = async () => {
    if (running()) return;
    setRunning(true);
    setOutput(null);
    const started = performance.now();
    try {
      const sb = sandbox();
      const res = await runTool("agent_sandbox", {
        agent_id: agentId(),
        code: code(),
        image: sb?.image,
        network: sb?.network,
        memory: sb?.memory,
        cpu: sb?.cpus,
        timeout: 60,
      });
      setOutput(res.result);
    } catch (err) {
      setOutput(`error: ${String(err)}`);
    } finally {
      setDurationMs(Math.round(performance.now() - started));
      setRunning(false);
    }
  };

  return (
    <div class="panel">
      <div class="lease">
        <div class="lease-head">
          <span class={`dot ${dockerUp() ? "dot-live" : ""}`} />
          docker sandbox
          <span class="muted small">
            {dockerUp() === null ? "checking…" : dockerUp() ? "available" : "not available"}
          </span>
        </div>
        <div class="set-chips">
          <For each={agents}>
            {(a) => (
              <button class={`chip ${agentId() === a.id ? "is-active" : ""}`} onClick={() => setAgentId(a.id)}>
                {settings.agents[a.id]?.name ?? a.name}
              </button>
            )}
          </For>
        </div>
        <dl class="lease-grid">
          <dt>vm</dt><dd>jebat-agent-{agentId()}</dd>
          <dt>image</dt><dd>{sandbox()?.image ?? "python:3.11-slim"}</dd>
          <dt>limits</dt><dd>{sandbox()?.memory ?? "512m"} · {sandbox()?.cpus ?? 1} cpu · 60s</dd>
          <dt>network</dt><dd>{sandbox()?.network ? "on" : "off"}</dd>
        </dl>
        <textarea
          class="forge-code"
          rows="5"
          spellcheck={false}
          value={code()}
          onInput={(e) => setCode(e.currentTarget.value)}
        />
        <div class="approval-actions">
          <button class="btn btn-primary" disabled={running()} onClick={() => void run()}>
            {running() ? "running…" : `Run in ${agentLabel(agentId())}'s VM`}
          </button>
          <button class="btn" onClick={() => void check()}>Re-check</button>
        </div>
        <Show when={output() !== null}>
          <div class="forge-output">
            <div class="forge-output-head">
              <span class="muted small">output · jebat-agent-{agentId()}</span>
              <Show when={durationMs() !== null}>
                <span class="muted small">{durationMs()}ms</span>
              </Show>
            </div>
            <pre>{output()}</pre>
          </div>
        </Show>
      </div>
    </div>
  );
}

function ArtifactView(props: { artifact: Artifact; tall?: boolean }) {
  const isMarkup = () => {
    const lang = props.artifact.lang;
    return ["html", "svg", "xml", "htm"].includes(lang) || /^\s*</.test(props.artifact.code);
  };
  // A page is laid out for a desktop window. In the narrow canvas it is shown
  // at a desktop width and scaled down to fit, so nothing is squeezed or reflowed.
  const [fit, setFit] = createSignal(true);
  const [scale, setScale] = createSignal(1);
  let box: HTMLDivElement | undefined;
  onMount(() => {
    const ro = new ResizeObserver(() => {
      if (box) setScale(Math.min(1, box.clientWidth / 1280));
    });
    if (box) ro.observe(box);
    onCleanup(() => ro.disconnect());
  });
  const doc = () =>
    props.artifact.lang === "svg"
      ? `<!doctype html><html><body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#0d0d0d">${props.artifact.code}</body></html>`
      : props.artifact.code;
  const s = () => scale().toFixed(3);
  return (
    <Show
      when={isMarkup() || isVideo(props.artifact.lang, props.artifact.code)}
      fallback={<pre class="canvas-code">{props.artifact.code}</pre>}
    >
      <Show
        when={isVideo(props.artifact.lang, props.artifact.code)}
        fallback={
          <div class="canvas-fitbox" ref={box}>
            <button
              class="btn btn-quiet canvas-fit-toggle"
              title={fit() ? "Show at the canvas width" : "Show at a desktop width, scaled to fit"}
              onClick={() => setFit(!fit())}
            >
              {fit() ? `${Math.round(Number(s()) * 100)}% · fit` : "actual width"}
            </button>
                        <div
              class="canvas-fit"
              style={fit() ? `height:${Math.round((props.tall ? 760 : 640) * scale())}px` : ""}
            >
              <iframe
                class={`canvas-frame ${props.tall ? "is-tall" : ""}`}
                style={fit() ? `width:1280px;height:${props.tall ? 760 : 640}px;transform:scale(${s()});transform-origin:0 0` : ""}
                sandbox="allow-scripts"
                title="artifact preview"
                srcdoc={doc()}
              />
            </div>
          </div>
        }
      >
        <VideoPlayer src={props.artifact.code} />
      </Show>
    </Show>
  );
}

/* One file on a specialist's own computer. */
interface WorkFile { agentId: string; name: string; size: string }
const [workFiles, setWorkFiles] = createSignal<WorkFile[]>([]);
const [workBusy, setWorkBusy] = createSignal<string | null>(null);

/** Ask a specialist's computer what is in its /workspace. */
async function refreshWorkFiles(agentId: string) {
  try {
    const res = await runTool("agent_sandbox", {
      agent_id: agentId,
      shell: "cd /workspace 2>/dev/null && ls -lp 2>/dev/null | grep -v '/$' | awk '{print $5, $NF}'",
      timeout: 30,
    });
    const out = String(res.result ?? "");
    const mine: WorkFile[] = [];
    for (const line of out.split("\n")) {
      const m = line.trim().match(/^(\d+)\s+(\S+)$/);
      if (m) mine.push({ agentId, name: m[2], size: `${Math.max(1, Math.round(Number(m[1]) / 1024))} KB` });
    }
    setWorkFiles((prev) => [...prev.filter((f) => f.agentId !== agentId), ...mine.reverse()]);
  } catch {
    /* the computer may be off or the tool unavailable: the list simply stays as it was */
  }
}

/** Bring a file over from the specialist's computer and show it on the canvas. */
async function openWorkFile(f: WorkFile) {
  setWorkBusy(f.name);
  try {
    const res = await runTool("agent_sandbox", {
      agent_id: f.agentId,
      shell: `cat /workspace/${f.name}`,
      timeout: 30,
    });
    const code = String(res.result ?? "");
    const lang = /\.html?$/.test(f.name) ? "html" : /\.css$/.test(f.name) ? "css" : /\.js$/.test(f.name) ? "js" : "md";
    if (code.trim().length > 20) {
      pushArtifacts("```" + lang + "\n" + code + "\n```", f.agentId);
      setPopup(false);
    }
  } finally {
    setWorkBusy(null);
  }
}

function CanvasPanel() {
  // The canvas follows the work: what is running right now, what each step
  // was, what the specialists said, and what files exist on their computers.
  const [now, setNow] = createSignal(Date.now());
  const [canvasFilter, setCanvasFilter] = createSignal<CanvasFilter>("all");
  onMount(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    onCleanup(() => clearInterval(t));
  });
  const live = () =>
    thread().filter((m) => m.handshake && ["pending", "accepted", "working"].includes(m.handshake.status));
  const own = () => {
    const a = activity();
    return a && !a.done ? a : null;
  };
  const handshakes = () => thread().filter((m) => m.handshake);
  const steps = () => {
    const out: { agentId: string; tool: NonNullable<Message["tools"]>[number] }[] = [];
    for (const m of thread()) for (const t of m.tools ?? []) out.push({ agentId: m.agentId, tool: t });
    return out.reverse();
  };
  const briefs = () =>
    handshakes()
      .filter((h) => h.handshake!.status === "done")
      .map((h) => {
        const reply = thread().find((m) => m.agentId === h.handshake!.to && m.role === "agent" && m.id > h.id);
        return { h: h.handshake!, text: reply?.text ?? "" };
      })
      .filter((b) => b.text.trim().length > 0)
      .reverse();
  const elapsed = (h: Handshake) => {
    if (!h.since) return "";
    const secs = Math.max(0, Math.floor(((h.doneAt ?? (h.status === "working" ? now() : h.since)) - h.since) / 1000));
    return secs >= 60 ? `${Math.floor(secs / 60)}m${secs % 60}s` : `${secs}s`;
  };
  const quip = (h: Handshake) => WORK_QUIPS[[...h.to].reduce((a, c) => a + c.charCodeAt(0), 0) % WORK_QUIPS.length];

  // Each time the conversation grows, look at the computers of everyone involved.
  createEffect(() => {
    const n = thread().length;
    const agents = [...new Set(handshakes().map((h) => h.handshake!.to))];
    if (!agents.length || n === 0) return;
    const t = setTimeout(() => agents.forEach(refreshWorkFiles), 400);
    onCleanup(() => clearTimeout(t));
  });

  return (
    <div class="panel canvas-live">
      <div class="cv-section">
        <div class="cv-title">Now</div>
        <Show
          when={live().length || own()}
          fallback={<p class="muted small">nothing in flight</p>}
        >
          <Show when={own()}>
            {(a) => (
              <div class="cv-row">
                <span class="cv-spin" />
                <span class="cv-strong">JEBAT</span>
                <span class="hs-shimmer small">{a().label}</span>
              </div>
            )}
          </Show>
          <For each={live()}>
            {(m) => (
              <div class="cv-row">
                <span class="cv-spin" />
                <span class="cv-strong">{resolveAgent(m.handshake!.to)?.name ?? m.handshake!.to}</span>
                <span class="muted small">{m.handshake!.task}</span>
                <span class="cv-right muted small">{elapsed(m.handshake!)}</span>
                <span class="hs-shimmer small cv-quip">{quip(m.handshake!)}</span>
              </div>
            )}
          </For>
        </Show>
      </div>

      <div class="cv-section">
        <div class="cv-title">
          Steps
          <Show when={steps().length}>
            <span class="cv-count">{steps().length}</span>
          </Show>
        </div>
        <Show when={steps().length} fallback={<p class="muted small">no tool has run yet</p>}>
          {/* A summary, not a second transcript: the cards live in the thread. */}
          <For each={steps().slice(0, 8)}>
            {(s) => (
              <div class="cv-step-row" title={`${s.tool.tool} ${s.tool.arg}`}>
                <span class="cv-step-agent">{resolveAgent(s.agentId)?.name ?? s.agentId}</span>
                <span class="cv-step-tool">{s.tool.tool}</span>
                <span class="cv-step-arg">{s.tool.arg}</span>
                <span class={`verdict verdict-${s.tool.verdict.toLowerCase()}`}>{s.tool.verdict}</span>
              </div>
            )}
          </For>
        </Show>
      </div>

      <Show when={briefs().length > 0}>
        <div class="cv-section">
          <div class="cv-title">From the specialists</div>
          <For each={briefs()}>
            {(b) => (
              <details class="cv-brief">
                <summary>
                  <span class="cv-strong">{resolveAgent(b.h.to)?.name ?? b.h.to}</span>
                  <span class="muted small">{b.h.task}</span>
                </summary>
                <pre>{b.text.replace(/```[\s\S]*?```/g, "[code shown under Files]").replace(/\*\*(.+?)\*\*/g, "$1").trim().slice(0, 2500)}</pre>
              </details>
            )}
          </For>
        </div>
      </Show>

      <Show when={workFiles().length > 0}>
        <div class="cv-section">
          <div class="cv-title">Files on their computers</div>
          <For each={workFiles()}>
            {(f) => (
              <button class="cv-file" disabled={workBusy() === f.name} onClick={() => openWorkFile(f)}>
                <code>{f.name}</code>
                <span class="muted small">{resolveAgent(f.agentId)?.name ?? f.agentId} · {f.size}</span>
              </button>
            )}
          </For>
        </div>
      </Show>

      <Show when={artifacts().length > 0}>
        <div class="cv-section">
          <div class="cv-title">
            Canvas
            <span class="cv-count">{artifacts().length}</span>
            <button
              class="cv-clear"
              title="remove every artifact from the canvas"
              onClick={() => {
                if (window.confirm("Clear the canvas? The replies stay in the chat.")) clearArtifacts();
              }}
            >
              clear
            </button>
          </div>
          <div
            class="canvas-filters"
            role="tablist"
            aria-label="filter artifacts"
            onKeyDown={(e) => {
              if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
              e.preventDefault();
              setCanvasFilter(stepFilter(canvasFilter(), e.key === "ArrowRight" ? 1 : -1));
            }}
          >
            <For each={["all", "page", "code", "data"] as CanvasFilter[]}>
              {(f) => {
                const count = () => artifacts().filter((a) => f === "all" || langKind(a.lang) === f).length;
                return (
                  <button
                    role="tab"
                    aria-selected={canvasFilter() === f}
                    tabindex={canvasFilter() === f ? 0 : -1}
                    class={`chip ${canvasFilter() === f ? "is-active" : ""}`}
                    onClick={() => setCanvasFilter(f)}
                  >
                    {FILTER_LABEL[f]}
                    <Show when={count()}>
                      <span class="chip-count">{count()}</span>
                    </Show>
                  </button>
                );
              }}
            </For>
          </div>
          <div class="canvas-list" role="list" aria-label="canvas artifacts">
            <For each={canvasList(artifacts(), canvasFilter())}>
              {(a) => (
                <div class="canvas-row" role="listitem">
                  <button
                    aria-current={activeArtifact()?.id === a.id ? "true" : undefined}
                    class={`canvas-item ${activeArtifact()?.id === a.id ? "is-active" : ""}`}
                    onClick={() => setActiveId(a.id)}
                    onKeyDown={(e) => {
                      // ↑/↓ walk the visible list; Enter/click opens the artifact.
                      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
                      e.preventDefault();
                      const list = canvasList(artifacts(), canvasFilter());
                      const i = list.findIndex((x) => x.id === a.id);
                      const next = list[(i + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length];
                      setActiveId(next.id);
                      document.getElementById(`canvas-item-${next.id}`)?.focus();
                    }}
                    id={`canvas-item-${a.id}`}
                  >
                    <span class="sandbox-badge sandbox-bwrap">{a.lang}</span>
                    <code>{artifactLabel(a.code)}</code>
                  </button>
                  <button
                    class="canvas-item-x"
                    aria-label={`remove ${a.lang} artifact`}
                    title="remove from canvas"
                    onClick={() => removeArtifact(a.id)}
                  >
                    ✕
                  </button>
                </div>
              )}
            </For>
            <Show when={canvasList(artifacts(), canvasFilter()).length === 0}>
              <p class="muted small">nothing here of that kind yet</p>
            </Show>
          </div>
          <Show when={activeArtifact()}>
            {(a) => (
              <>
                <div class="canvas-head-row">
                  <span class="muted small">{a().lang} · {a().code.split("\n").length} lines · {resolveAgent(a().agentId)?.name ?? a().agentId}</span>
                  <span class="canvas-head-actions">
                    <CopyButton text={a().code} label="copy" class="btn" />
                    <button class="btn" onClick={() => setPopup(true)}>open popup</button>
                  </span>
                </div>
                <ArtifactView artifact={a()} />
              </>
            )}
          </Show>
        </div>
      </Show>
    </div>
  );
}

function InboxPanel() {
  const items = () => inboxItems();
  return (
    <div class="panel">
      <Show
        when={items().length > 0}
        fallback={
          <p class="muted small">
            nothing needs you - approvals, handshake asks, finished and failed runs land here.
          </p>
        }
      >
        <For each={items()}>
          {(item) => (
            <div class={`inbox-item is-${item.kind}`}>
              <div class="inbox-head">
                <span class={`inbox-kind is-${item.kind}`}>{INBOX_LABEL[item.kind]}</span>
                <span class="inbox-title">{item.title}</span>
                <span class="muted small">
                  {new Date(item.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                </span>
              </div>
              <Show when={item.detail}>
                <code class="inbox-detail">{item.detail}</code>
              </Show>
              <div class="inbox-foot">
                {/* A handshake title already names the recipient: no second label. */}
                <Show when={item.agent && item.kind !== "handshake"}>
                  <span class="muted small">{item.agent}</span>
                </Show>
                <Show when={item.approvalId}>
                  <span class="inbox-actions">
                    <button class="btn btn-primary" onClick={() => settleApproval(item.approvalId!, true)}>
                      Accept
                    </button>
                    <button class="btn" onClick={() => settleApproval(item.approvalId!, false)}>Decline</button>
                    <button
                      class="btn"
                      title="approve this tool from now on - no more asks"
                      onClick={() => settleApproval(item.approvalId!, true, true)}
                    >
                      Always allow
                    </button>
                  </span>
                </Show>
                <Show when={item.handshakeId}>
                  <span class="inbox-actions">
                    <button class="btn btn-primary" onClick={() => acceptHandshake(item.handshakeId!)}>
                      Accept
                    </button>
                    <button class="btn" onClick={() => declineHandshake(item.handshakeId!)}>Decline</button>
                    <button
                      class="btn"
                      title="trust this agent — accept and stop asking"
                      onClick={() => acceptHandshake(item.handshakeId!, true)}
                    >
                      Always allow
                    </button>
                  </span>
                </Show>
                <Show when={item.kind === "done" || item.kind === "error"}>
                  <button class="btn btn-quiet inbox-dismiss" onClick={() => dismissOutcome(item.id)}>
                    dismiss
                  </button>
                </Show>
              </div>
            </div>
          )}
        </For>
      </Show>
    </div>
  );
}

function MemoryPanel() {
  const [text, setText] = createSignal("");
  const [query, setQuery] = createSignal("");
  const add = () => {
    if (!text().trim()) return;
    remember(text(), "jebat", 0.8);
    setText("");
  };
  const [editing, setEditing] = createSignal<string | null>(null);
  const [editText, setEditText] = createSignal("");
  const filtered = () => {
    const q = query().trim().toLowerCase().replace(/^#/, "");
    const list = q
      ? memories().filter((m) => [m.text, m.agent, ...m.tags].some((v) => v.toLowerCase().includes(q)))
      : memories();
    return [...list].sort((a, b) => memoryStrength(b) - memoryStrength(a));
  };
  const startEdit = (m: MemoryEntry) => {
    setEditing(m.id);
    setEditText(m.tags.length ? `${m.text} ${m.tags.map((t) => `#${t}`).join(" ")}` : m.text);
  };
  const commitEdit = () => {
    const id = editing();
    if (id) editMemory(id, editText());
    setEditing(null);
  };
  const allTags = () => [...new Set(memories().flatMap((m) => m.tags))].sort();
  return (
    <div class="panel">
      <div class="mem-add">
        <input
          value={text()}
          onInput={(e) => setText(e.currentTarget.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") add();
          }}
          placeholder="remember something… #tag"
        />
        <button class="btn" onClick={add} disabled={!text().trim()}>remember</button>
      </div>
      <div class="mem-search">
        <input
          value={query()}
          onInput={(e) => setQuery(e.currentTarget.value)}
          placeholder="search memory · text, tag, agent"
        />
        <Show when={query()}>
          <button class="btn btn-quiet" onClick={() => setQuery("")}>clear</button>
        </Show>
      </div>
      <Show when={allTags().length > 0}>
        <div class="set-chips mem-tags">
          <For each={allTags()}>
            {(tag) => (
              <button
                class={`chip ${query().replace(/^#/, "") === tag ? "is-active" : ""}`}
                onClick={() => setQuery(query().replace(/^#/, "") === tag ? "" : tag)}
              >
                #{tag}
              </button>
            )}
          </For>
        </div>
      </Show>
      <Show when={memories().length === 0}>
        <p class="muted small">
          nothing yet - tell JEBAT your name or say "remember …", and it sticks across chats.
        </p>
      </Show>
      <Show when={memories().length > 0 && filtered().length === 0}>
        <p class="muted small">nothing matches “{query()}”.</p>
      </Show>
      <For each={filtered()}>
        {(m) => (
          <div class="mem">
            <div class="mem-head">
              <code>{m.id}</code>
              <span class="muted" title={`stored strength ${Math.round(m.strength * 100)}% · recall ${Math.round(memoryStrength(m) * 100)}%`}>
                {Math.round(memoryStrength(m) * 100)}%
              </span>
              <button class="btn btn-quiet mem-forget" title="edit" onClick={() => startEdit(m)}>
                ✎
              </button>
              <button class="btn btn-quiet mem-forget" title="forget" onClick={() => forget(m.id)}>
                ✕
              </button>
            </div>
            <Show
              when={editing() === m.id}
              fallback={<p class="small">{m.text}</p>}
            >
              <input
                class="mem-edit"
                value={editText()}
                onInput={(e) => setEditText(e.currentTarget.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commitEdit();
                  if (e.key === "Escape") setEditing(null);
                }}
                onBlur={commitEdit}
                autofocus
              />
            </Show>
            <Show when={m.tags.length > 0}>
              <div class="mem-row">
                <For each={m.tags}>
                  {(tag) => (
                    <button class="mem-tag" onClick={() => setQuery(tag)}>
                      #{tag}
                    </button>
                  )}
                </For>
              </div>
            </Show>
            <div class="strength"><div style={{ width: `${m.strength * 100}%` }} /></div>
          </div>
        )}
      </For>
    </div>
  );
}

const LEDGER_KINDS = ["approval", "handshake", "tool", "prompt", "mcp", "system"] as const;

function LedgerPanel() {
  const [filter, setFilter] = createSignal<string>("all");
  const shown = () => (filter() === "all" ? events() : events().filter((e) => e.kind === filter()));
  return (
    <div class="panel">
      <div class="ledger-filters" role="tablist" aria-label="ledger filter">
        <button class={`btn ${filter() === "all" ? "btn-primary" : "btn-quiet"}`} onClick={() => setFilter("all")}>
          all <span class="tab-count">{events().length}</span>
        </button>
        <For each={[...LEDGER_KINDS]}>
          {(k) => (
            <button class={`btn ${filter() === k ? "btn-primary" : "btn-quiet"}`} onClick={() => setFilter(k)}>
              {k} <span class="tab-count">{events().filter((e) => e.kind === k).length}</span>
            </button>
          )}
        </For>
      </div>
      <Show
        when={shown().length > 0}
        fallback={
          <p class="muted small">
            {filter() === "all"
              ? "nothing recorded yet - prompts, handshakes, approvals and tool runs land here as they happen."
              : `no ${filter()} events recorded.`}
          </p>
        }
      >
        <For each={shown()}>
          {(e) => (
            <div class="ledger-row">
              <span class="muted small">
                {new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
              </span>
              <span class={`ledger-kind is-${e.kind}`}>{e.kind}</span>
              <span class="small">{e.text}</span>
              <Show when={e.agent}>
                <span class="muted small">{e.agent}</span>
              </Show>
            </div>
          )}
        </For>
      </Show>
    </div>
  );
}

/** The drag strip shared by the rail and the canvas: pointer drag, arrow keys,
 *  double-click to reset. The host positions it and maps pointer x to width. */
function ResizeHandle(props: {
  label: string;
  class: string;
  min: number;
  max: number;
  reset: number;
  width: number;
  widthAt: (clientX: number) => number;
  onWidth: (w: number) => void;
  onCommit: (w: number) => void;
}) {
  let dragging = false;
  const clamp = (w: number) => Math.min(props.max, Math.max(props.min, Math.round(w)));
  const start = (e: PointerEvent) => {
    dragging = true;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    document.body.classList.add("is-resizing");
  };
  const move = (e: PointerEvent) => {
    if (dragging) props.onWidth(clamp(props.widthAt(e.clientX)));
  };
  const end = (e: PointerEvent) => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("is-resizing");
    props.onCommit(clamp(props.widthAt(e.clientX)));
  };
  return (
    <div
      class={props.class}
      role="separator"
      aria-orientation="vertical"
      aria-label={props.label}
      aria-valuemin={props.min}
      aria-valuemax={props.max}
      aria-valuenow={props.width}
      tabindex="0"
      onPointerDown={start}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onDblClick={() => props.onCommit(props.reset)}
      onKeyDown={(e) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        e.preventDefault();
        const next = clamp(props.width + (e.key === "ArrowLeft" ? 24 : -24));
        props.onWidth(next);
        props.onCommit(next);
      }}
    />
  );
}

/* Right side is canvas only: anything an agent produces lands here. */
function ContextPanel(props: {
  width: number;
  /** Narrow windows: the canvas slides in over the chat instead of hiding. */
  open: boolean;
  onClose: () => void;
  /** Live width while dragging (not persisted). */
  onWidth: (w: number) => void;
  /** Final width, persisted. */
  onCommit: (w: number) => void;
}) {
  let panel: HTMLElement | undefined;
  return (
    <aside class={`context ${props.open ? "is-open" : ""}`} aria-label="Canvas" ref={panel}>
      <ResizeHandle
        class="context-resize"
        label="Resize canvas"
        min={240}
        max={760}
        reset={340}
        width={props.width}
        // Measured from the panel's own right edge, so the pointer lands
        // exactly on the column boundary whatever the window size.
        widthAt={(x) => (panel?.getBoundingClientRect().right ?? window.innerWidth) - x}
        onWidth={props.onWidth}
        onCommit={props.onCommit}
      />
      <div class="tabs" role="tablist">
        <button role="tab" aria-selected class="tab is-active">
          canvas
          <Show when={artifacts().length > 0}>
            <span class="tab-count">{artifacts().length}</span>
          </Show>
        </button>
        <button class="tab-x canvas-close" title="close" aria-label="close canvas" onClick={props.onClose}>
          ×
        </button>
      </div>
      <CanvasPanel />
      <HistoryPanel />
    </aside>
  );
}

/* Past conversations, kept under the canvas: click to restore, ✕ to drop. */
function HistoryPanel() {
  const [query, setQuery] = createSignal("");
  const shown = () => history().filter((h) => matchHistory(h, query()));
  return (
    <section class="history" aria-label="History">
      <header class="history-head">
        <span class="rail-label">History</span>
        <Show when={history().length > 0}>
          <span class="muted small">{shown().length}/{history().length}</span>
          <button class="btn btn-quiet history-clear" title="clear history" onClick={() => clearHistory()}>
            clear all
          </button>
        </Show>
      </header>
      <Show when={history().length > 0}>
        <input
          class="history-search"
          value={query()}
          onInput={(e) => setQuery(e.currentTarget.value)}
          placeholder="search chats"
          aria-label="Search history"
        />
      </Show>
      <Show
        when={shown().length > 0}
        fallback={
          <p class="muted small history-empty">
            {history().length ? `nothing matches “${query()}”` : "cleared chats land here"}
          </p>
        }
      >
        <div class="history-list">
          <For each={shown()}>
            {(h) => (
              <div class="history-item">
                <button
                  class="history-open"
                  onClick={() => restoreThread(h.id)}
                  title={`${h.title} — opens in place; the chat you are in is kept in history`}
                >
                  <span class="history-title">{h.title}</span>
                  <Show when={historySnippet(h, query())}>
                    <span class="history-hit">{historySnippet(h, query())}</span>
                  </Show>
                  <span class="muted small">
                    {new Date(h.at).toDateString() === new Date().toDateString()
                      ? new Date(h.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
                      : new Date(h.at).toLocaleDateString([], { month: "short", day: "numeric" })}{" "}
                    · {h.messages.length} msg
                  </span>
                </button>
                <button class="btn btn-quiet history-drop" title="delete" onClick={() => dropHistory(h.id)}>
                  ✕
                </button>
              </div>
            )}
          </For>
        </div>
      </Show>
    </section>
  );
}

/* Approvals / Forge / Memory / Ledger open as overlays from the left rail. */
/* ⌘K palette: every action in the app, one keystroke away. */
interface PaletteAction {
  id: string;
  label: string;
  hint?: string;
  /** Shortcut shown on the right when the action has one. */
  keys?: string;
  run: () => void;
}

const [paletteOpen, setPaletteOpen] = createSignal(false);

/* Which palette actions were used, most recent first: the palette ranks by
 * use, so the third "Open settings" is one keystroke again. */
const PALETTE_RECENT_KEY = "jebat.palette.recent.v1";
function loadPaletteRecent(): string[] {
  try {
    const raw = localStorage.getItem(PALETTE_RECENT_KEY);
    const list = raw ? (JSON.parse(raw) as unknown) : [];
    return Array.isArray(list) ? list.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}
function notePaletteUse(id: string) {
  try {
    const next = [id, ...loadPaletteRecent().filter((x) => x !== id)].slice(0, 30);
    localStorage.setItem(PALETTE_RECENT_KEY, JSON.stringify(next));
  } catch {
    /* storage unavailable - ranking falls back to declaration order */
  }
}

function CommandPalette(props: { actions: PaletteAction[] }) {
  const [query, setQuery] = createSignal("");
  const [cursor, setCursor] = createSignal(0);
  let inputEl: HTMLInputElement | undefined;

  const matches = () => {
    const q = query().trim().toLowerCase();
    if (!q) {
      // No query: what was used lately first, then the rest in declaration order.
      const recent = loadPaletteRecent();
      const byUse = (a: PaletteAction) => {
        const i = recent.indexOf(a.id);
        return i < 0 ? recent.length : i;
      };
      return [...props.actions].sort((a, b) => byUse(a) - byUse(b));
    }
    // Ranked: prefix of the label, then anywhere in label/hint.
    return props.actions
      .map((a) => {
        const label = a.label.toLowerCase();
        const hay = `${label} ${a.hint ?? ""}`.toLowerCase();
        const score = label.startsWith(q) ? 3 : label.includes(q) ? 2 : hay.includes(q) ? 1 : 0;
        return { a, score };
      })
      .filter((x) => x.score > 0)
      .sort((a, b) => b.score - a.score)
      .map((x) => x.a);
  };

  createEffect(() => {
    if (paletteOpen()) {
      setQuery("");
      setCursor(0);
      queueMicrotask(() => inputEl?.focus());
    }
  });

  const choose = (i: number) => {
    const action = matches()[i];
    if (!action) return;
    notePaletteUse(action.id);
    setPaletteOpen(false);
    action.run();
  };

  return (
    <Show when={paletteOpen()}>
      <div
        class="canvas-popup palette-popup"
        onClick={(e) => {
          if (e.target === e.currentTarget) setPaletteOpen(false);
        }}
      >
        <div class="palette">
          <input
            ref={inputEl}
            value={query()}
            onInput={(e) => {
              setQuery(e.currentTarget.value);
              setCursor(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") setPaletteOpen(false);
              else if (e.key === "ArrowDown") {
                e.preventDefault();
                setCursor((c) => Math.min(c + 1, matches().length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setCursor((c) => Math.max(c - 1, 0));
              } else if (e.key === "Enter") {
                e.preventDefault();
                choose(cursor());
              }
            }}
            placeholder="type a command…"
          />
          <div class="palette-list">
            <For each={matches()}>
              {(a, i) => (
                <button
                  class={`palette-item ${i() === cursor() ? "is-active" : ""}`}
                  onMouseEnter={() => setCursor(i())}
                  onClick={() => choose(i())}
                >
                  <span>{a.label}</span>
                  <Show when={a.hint}>
                    <span class="muted small">{a.hint}</span>
                  </Show>
                  <Show when={a.keys}>
                    <kbd class="palette-keys">{a.keys}</kbd>
                  </Show>
                </button>
              )}
            </For>
            <Show when={matches().length === 0}>
              <p class="muted small palette-empty">no matching command</p>
            </Show>
          </div>
        </div>
      </div>
    </Show>
  );
}

/* Per-agent schedules: set an interval and a task, results land in the inbox. */
function RoutinesPanel() {
  const intervals = [15, 60, 360, 1440];
  const when = (ms: number) => {
    const mins = Math.round((Date.now() - ms) / 60_000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins}m ago`;
    return `${Math.round(mins / 60)}h ago`;
  };
  return (
    <div class="panel">
      <p class="muted small">
        routines run while the app is open; each result or failure lands in the inbox.
      </p>
      <For each={crew().map((c) => c.agent)}>
        {(a) => {
          const cfg = () => settings.agents[a.id];
          const r = () => cfg()?.routine;
          const patchRoutine = (patch: Partial<AgentRoutine>) =>
            cfg() && setAgent(a.id, { routine: { ...cfg().routine, ...patch } });
          return (
            <div class={`routine ${r()?.enabled ? "is-on" : ""}`}>
              <div class="routine-head">
                <Avatar state={cfg()?.avatarState ?? a.state} size={22} />
                <span class="routine-name">{cfg()?.name ?? a.name}</span>
                <Show when={r()?.lastRun}>
                  <span class="muted small">last {when(r()!.lastRun)}</span>
                </Show>
                <button
                  class={`btn btn-quiet routine-toggle ${r()?.enabled ? "is-on" : ""}`}
                  onClick={() => patchRoutine({ enabled: !r()?.enabled })}
                >
                  {r()?.enabled ? "on" : "off"}
                </button>
              </div>
              <div class="routine-row">
                <span class="muted small">every</span>
                <select
                  value={String(r()?.every ?? 60)}
                  onChange={(e) => patchRoutine({ every: Number(e.currentTarget.value) })}
                >
                  <For each={intervals}>
                    {(m) => <option value={String(m)}>{m < 60 ? `${m}m` : `${m / 60}h`}</option>}
                  </For>
                </select>
                <button
                  class="btn btn-quiet"
                  disabled={!r()?.prompt.trim()}
                  onClick={() => void runRoutine(a.id)}
                >
                  run now
                </button>
              </div>
              <input
                class="routine-prompt"
                value={r()?.prompt ?? ""}
                placeholder="what should this agent do on schedule?"
                onInput={(e) => patchRoutine({ prompt: e.currentTarget.value })}
              />
            </div>
          );
        }}
      </For>
    </div>
  );
}

function PanelOverlay(props: { runtimeUp: boolean; onClose: () => void }) {
  const panel = overlayPanel;
  return (
    <Show when={panel()}>
      <div
        class="canvas-popup"
        onClick={(e) => {
          if (e.target === e.currentTarget) props.onClose();
        }}
      >
        <div class="canvas-popup-card panel-overlay is-panel">
          <header class="modal-head">
            <h2>
              {panel()}
              <Show when={panel() === "inbox" && needsYou() > 0}>
                <span class="panel-count">{needsYou()} need{needsYou() === 1 ? "s" : ""} you</span>
              </Show>
            </h2>
            <button class="btn btn-quiet" onClick={props.onClose}>close ✕</button>
          </header>
          <Show when={panel() === "inbox"}><InboxPanel /></Show>
          <Show when={panel() === "routines"}><RoutinesPanel /></Show>
          <Show when={panel() === "forge"}><ForgePanel runtimeUp={props.runtimeUp} /></Show>
          <Show when={panel() === "memory"}><MemoryPanel /></Show>
          <Show when={panel() === "ledger"}><LedgerPanel /></Show>
          <Show when={panel() === "workbench"}><Workbench /></Show>
        </div>
      </div>
    </Show>
  );
}

/* Bottom status strip: activity state (kaomoji spinner while working) plus
 * live usage - model, spend, tokens, calls, context-window pressure. */
const SPINNER = ["(-_-)", "(o_o)", "(O_o)", "(o_O)", "(O_O)", "(o_o)", "(^_^)"];
const DOTS = ["·  ", "·· ", "···"];

function StatusBar(props: { runtimeUp: boolean; working: () => string[] }) {
  const [tick, setTick] = createSignal(0);
  onMount(() => {
    const t = setInterval(() => setTick((n) => n + 1), 350);
    if (typeof t === "object" && "unref" in t) (t as unknown as { unref: () => void }).unref();
  });

  const act = () => activity();
  const running = () => !!act() && !act()!.done;
  // Specialists running a handoff are work too, even when JEBAT itself has
  // nothing in flight: the bar must not read "idle" while they are busy.
  const crew = () => (running() ? [] : props.working());
  const names = () => crew().map((id) => resolveAgent(id)?.name ?? id).join(", ");
  const elapsed = () => {
    const a = act();
    if (!a) return 0;
    return Math.max(0, Math.floor(((a.done ?? Date.now()) - a.started) / 1000));
  };
  const face = () => SPINNER[tick() % SPINNER.length];
  const dots = () => DOTS[tick() % DOTS.length];
  const pct = () => Math.min(100, Math.round((usage().tokens / CONTEXT_WINDOW) * 100));
  const cost = () => ((usage().tokens / 1_000_000) * COST_PER_MTOKEN).toFixed(2);
  const tokens = () => (usage().tokens >= 1000 ? `${(usage().tokens / 1000).toFixed(1)}K` : `${usage().tokens}`);
  const bar = () => {
    const filled = Math.round(pct() / 4);
    return "█".repeat(filled) + "░".repeat(25 - filled);
  };
  const secs = (n: number) => (n >= 60 ? `${Math.floor(n / 60)}m${n % 60}s` : `${n}s`);

  return (
    <footer class="statusbar" aria-label="Status">
      <div class="statusbar-row">
        <span class="statusbar-state">
          <Show
            when={crew().length === 0}
            fallback={
              <>
                <span class="status-face">{face()}</span>
                <span class="status-label">working{dots()} · {names()}</span>
                <span class="muted small">{crew().length} specialist{crew().length > 1 ? "s" : ""} on it</span>
              </>
            }
          >
          <Show
            when={act()}
            fallback={
              <>
                <span class="status-ico">○</span>
                <span class="muted">idle</span>
              </>
            }
          >
            {(a) => (
              <>
                <Show
                  when={running()}
                  fallback={
                    <span class={`status-ico ${a().ok ? "ok" : "bad"}`}>{a().ok ? "✓" : "✕"}</span>
                  }
                >
                  <span class="status-face">{face()}</span>
                </Show>
                <span class="status-label">
                  <Show when={running()} fallback={<>{a().ok ? "Complete" : "Failed"} · {a().label}</>}>
                    synthesizing{dots()} · {a().label}
                  </Show>
                </span>
                <span class="muted small">{a().agent}</span>
                <span class="status-elapsed">⏱ {secs(elapsed())}</span>
              </>
            )}
          </Show>
          </Show>
        </span>
        <span class="statusbar-meta">
          <span
            class={props.runtimeUp ? "dot dot-live" : "dot dot-warn"}
            title={props.runtimeUp ? "runtime connected" : "runtime offline"}
          />
          <span class="status-cost" title="spend this session">${cost()}</span>
          <span class="status-sep">·</span>
          <span class="muted small" title="tokens in and out this session">
            ◈ {tokens()} tok
          </span>
          <span class="status-sep">·</span>
          <span class="muted small" title="model calls this session">
            {usage().calls} calls
          </span>
          <span class="status-sep">·</span>
          <span
            class={`status-pct ${pct() >= 80 ? "is-hot" : pct() >= 50 ? "is-warm" : ""}`}
            title="context window used"
          >
            {pct()}% ctx
          </span>
        </span>
      </div>
      <div class="statusbar-gauge">
        <span class="statusbar-bar" aria-hidden="true">{bar()}</span>
          <span
            class="status-mcp is-under-pct"
            title={
              pairingInfo()
                ? `paired ${pairingInfo()!.url} · protocol ${pairingInfo()!.protocol_version} · ${pairingInfo()!.tools} tools`
                : "not paired - Settings → MCP / Plugins"
            }
          >
            <Show when={pairingInfo()} fallback="mcp · not paired">
              {(p) => <>mcp · {p().server_name} v{p().server_version}</>}
            </Show>
          </span>
      </div>
    </footer>
  );
}

export default function App() {
  const [runtimeUp, setRuntimeUp] = createSignal(false);
  const [modelCatalog, setModelCatalog] = createSignal<Provider[]>([]);
  // Canvas width: the saved setting is the truth, a drag overrides it until
  // released (so localStorage is written once per drag, not per pixel).
  const [dragWidth, setDragWidth] = createSignal<number | null>(null);
  const canvasWidth = () => dragWidth() ?? settings.app.canvasWidth;
  const [dragRail, setDragRail] = createSignal<number | null>(null);
  const railWidth = () => dragRail() ?? settings.app.railWidth;
  // What the next prompt will actually use: the saved pick wins, the runtime's
  // active provider is only the default when nothing is saved. Derived - so a
  // change made anywhere (Settings card, dropdown) shows everywhere at once.
  const activeModel = () => {
    if (settings.app.provider && settings.app.model) {
      return `${settings.app.provider} · ${settings.app.model}`;
    }
    const active = modelCatalog().find((p) => p.active) ?? modelCatalog()[0];
    return active ? `${active.id} · ${active.model}` : "runtime default";
  };
  const modelOptions = () => {
    const options = modelCatalog().map((p) => ({
      value: `${p.id}:${p.model}`,
      label: `${p.id} · ${p.model}`,
    }));
    const currentKey = settings.app.provider && settings.app.model
      ? `${settings.app.provider}:${settings.app.model}`
      : "";
    if (currentKey && !options.some((option) => option.value === currentKey)) {
      options.unshift({ value: currentKey, label: `${settings.app.provider} · ${settings.app.model}` });
    }
    return options;
  };
  const modelValue = () => settings.app.provider && settings.app.model
    ? `${settings.app.provider}:${settings.app.model}`
    : "";
  const chooseModel = (key: string) => {
    const selected = modelCatalog().find((p) => `${p.id}:${p.model}` === key);
    if (!selected) {
      setApp("model", "");
      setApp("provider", "");
      return;
    }
    setApp("model", selected.model);
    setApp("provider", selected.id);
  };

  const [showSettings, setShowSettings] = createSignal(false);
  const [settingsAgent, setSettingsAgent] = createSignal<string | undefined>();
  const [settingsTab, setSettingsTab] = createSignal<Tab | undefined>();

  const openSettings = (agent?: string, tab?: Tab) => {
    setSettingsAgent(agent);
    setSettingsTab(tab);
    setShowSettings(true);
  };

  const paletteActions = (): PaletteAction[] => [
    { id: "clear", label: "Clear chat", hint: "archive and start empty", run: clearChat },
    { id: "new-tab", label: "New conversation tab", keys: "⌘T", run: () => !inflightPrompts() && addTab() },
    { id: "close-tab", label: "Close conversation tab", keys: "⌘W", run: () => tabs().length > 1 && !inflightPrompts() && closeTab(activeTab()) },
    { id: "cycle-tab", label: "Next conversation tab", keys: "⌘⇥", run: () => { const all = tabs(); const i = all.findIndex((t) => t.id === activeTab()); setActiveTab(all[(i + 1) % all.length].id); } },
    { id: "settings", label: "Open settings", keys: "⌘,", run: () => openSettings() },
    { id: "agents", label: "Settings · Agents", run: () => openSettings(undefined, "agents") },
    { id: "mcp", label: "Settings · MCP / Plugins", hint: "pair with jebat.online", run: () => openSettings(undefined, "plugins") },
    { id: "providers", label: "Settings · API / OAuth / BYOK", run: () => openSettings(undefined, "providers") },
    { id: "inbox", label: "Panel · Inbox", hint: "what needs you", run: () => setOverlayPanel("inbox") },
    { id: "routines", label: "Panel · Routines", hint: "scheduled agent tasks", run: () => setOverlayPanel("routines") },
    { id: "forge", label: "Panel · Forge", hint: "run code in an agent sandbox", run: () => setOverlayPanel("forge") },
    { id: "memory", label: "Panel · Memory", run: () => setOverlayPanel("memory") },
    { id: "ledger", label: "Panel · Ledger", run: () => setOverlayPanel("ledger") },
    { id: "sync", label: "Sync MCP pairing", hint: "re-read version + tools", run: () => void refreshVersion() },
    ...skillCatalog().map((s) => ({
      id: `skill-${s.name}`,
      label: `Skill · ${s.name}`,
      hint: "use it in the composer",
      run: () => setDraft(`use the ${s.name} skill: `),
    })),
    tg().running
      ? { id: "telegram-stop", label: "Stop Telegram gateway", hint: tg().who ?? "", run: () => void stopTelegram() }
      : { id: "telegram-start", label: "Start Telegram gateway", hint: "token + allowlist in Settings", run: () => openSettings(undefined, "plugins") },
  ];

  onMount(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      } else if (mod && e.key.toLowerCase() === "t") {
        // New conversation tab.
        e.preventDefault();
        if (inflightPrompts() === 0) addTab();
      } else if (mod && e.key.toLowerCase() === "w") {
        // Close the active tab - never the last one, never mid-reply.
        e.preventDefault();
        if (tabs().length > 1 && inflightPrompts() === 0) closeTab(activeTab());
      } else if (mod && e.key === "Tab") {
        // Cycle conversations; blocked while a reply streams into the active tab.
        e.preventDefault();
        if (inflightPrompts() === 0) {
          const all = tabs();
          const i = all.findIndex((t) => t.id === activeTab());
          setActiveTab(all[(i + 1) % all.length].id);
        }
      } else if (mod && e.key === ",") {
        e.preventDefault();
        openSettings();
      }
    };
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
  });

  onMount(() => {
    const stop = startRoutines(() => runtimeUp());
    onCleanup(stop);
  });

  onMount(() => {
    // Route streamed reply text to the prompt that asked for it.
    let stop: (() => void) | undefined;
    void onPromptDelta((d) => {
      if (d.client_id) deltaSinks.get(d.client_id)?.(d.text);
    }).then((un) => {
      stop = un;
    });
    onCleanup(() => stop?.());
  });

  onMount(async () => {
    void listenForApprovals();
    // Version strip: the build itself and whatever MCP endpoint is paired.
    void refreshVersion();
    // The sidecar boots asynchronously in the Rust shell; poll until it answers.
    for (let attempt = 0; attempt < 15; attempt++) {
      try {
        const up = await runtimeStatus();
        if (up) {
          setRuntimeUp(true);
          const m = await models();
          setModelCatalog(m.providers);
          return;
        }
      } catch {
        /* still booting */
      }
      await new Promise((r) => setTimeout(r, 700));
    }
    setRuntimeUp(false);
  });

  const avatarState = (): AgentState => (runtimeUp() ? "acting" : "idle");

  // Esc closes whatever is on top, unless the key belongs to a field.
  onMount(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (showSettings()) setShowSettings(false);
      else if (overlayPanel()) setOverlayPanel(null);
      else if (popup()) setPopup(false);
      else if (canvasOpen()) setCanvasOpen(false);
    };
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
    startTelegramPolling();
  });

  return (
    <div
      class={`balai ${settings.app.density === "compact" ? "is-compact" : ""}`}
      style={{ "--canvas-w": `${canvasWidth()}px`, "--rail-w": `${railWidth()}px` }}
    >
      <Rail
        models={modelCatalog()}
        activeModel={activeModel()}
        modelValue={modelValue()}
        modelOptions={modelOptions()}
        onModelChange={chooseModel}
        runtimeUp={runtimeUp()}
        onSettings={() => openSettings()}
        onAgentSettings={(id) => openSettings(id, "agents")}
        width={railWidth()}
        onWidth={(w) => setDragRail(w)}
        onCommit={(w) => {
          setApp("railWidth", w);
          setDragRail(null);
        }}
      />
      <Conversation
        avatarState={avatarState()}
        activeModel={activeModel()}
        onSettings={(tab) => openSettings(undefined, tab)}
        onCanvas={() => setCanvasOpen((v) => !v)}
        canvasCount={artifacts().length}
      />
      <ContextPanel
        width={canvasWidth()}
        open={canvasOpen()}
        onClose={() => setCanvasOpen(false)}
        onWidth={(w) => setDragWidth(w)}
        onCommit={(w) => {
          setApp("canvasWidth", w);
          setDragWidth(null);
        }}
      />
      <PanelOverlay runtimeUp={runtimeUp()} onClose={() => setOverlayPanel(null)} />
      <StatusBar
        runtimeUp={runtimeUp()}
        working={() => thread().filter((m) => m.handshake?.status === "working").map((m) => m.handshake!.to)}
      />
      <CommandPalette actions={paletteActions()} />
      <Show when={showSettings()}>
        <SettingsModal
          onClose={() => setShowSettings(false)}
          initialAgent={settingsAgent()}
          initialTab={settingsTab()}
          tg={tg}
          onTgChange={setTg}
          working={(id) => runningAgents().includes(id)}
        />
      </Show>
      <Show when={popup() && activeArtifact()}>
        <div
          class="canvas-popup"
          tabindex="-1"
          onClick={(e) => {
            if (e.target === e.currentTarget) setPopup(false);
          }}
          onKeyDown={(e) => {
            // ← / → cycle artifacts without leaving the popup.
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            const list = canvasList(artifacts(), "all");
            const i = list.findIndex((x) => x.id === activeArtifact()?.id);
            setActiveId(list[(i + (e.key === "ArrowRight" ? 1 : -1) + list.length) % list.length].id);
          }}
        >
          <div class="canvas-popup-card" role="dialog" aria-modal="true" aria-label="Canvas artifact">
            <header class="modal-head">
              <h2>
                Canvas · {activeArtifact()?.lang} · {activeArtifact()?.code.split("\n").length} lines
              </h2>
              <span class="canvas-popup-nav">
                <button
                  class="btn btn-quiet"
                  aria-label="previous artifact"
                  onClick={() => {
                    const list = canvasList(artifacts(), "all");
                    const i = list.findIndex((x) => x.id === activeArtifact()?.id);
                    setActiveId(list[(i - 1 + list.length) % list.length].id);
                  }}
                >
                  ‹
                </button>
                <span class="muted small">
                  {Math.max(1, canvasList(artifacts(), "all").findIndex((x) => x.id === activeArtifact()?.id) + 1)} / {canvasList(artifacts(), "all").length}
                </span>
                <button
                  class="btn btn-quiet"
                  aria-label="next artifact"
                  onClick={() => {
                    const list = canvasList(artifacts(), "all");
                    const i = list.findIndex((x) => x.id === activeArtifact()?.id);
                    setActiveId(list[(i + 1) % list.length].id);
                  }}
                >
                  ›
                </button>
              </span>
              <button class="btn btn-quiet" onClick={() => setPopup(false)}>close ✕</button>
            </header>
            <Show when={activeArtifact()}>
              {(a) => <ArtifactView artifact={a()} tall />}
            </Show>
          </div>
        </div>
      </Show>
    </div>
  );
}
