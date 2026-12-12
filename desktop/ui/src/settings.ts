/**
 * Persistent app settings.
 *
 * One versioned JSON blob in localStorage, exposed as a Solid store so every
 * panel reacts to changes. API keys stay in this machine's storage only -
 * nothing is ever sent anywhere except the provider you paste it for.
 * (OS-keyring storage is the planned upgrade; the shape stays the same.)
 */

import { createStore } from "solid-js/store";
import type { AgentState } from "./mock";

export interface AgentRoutine {
  enabled: boolean;
  /** Minutes between runs. */
  every: number;
  prompt: string;
  /** Epoch ms of the last fire; 0 = never. */
  lastRun: number;
}

export interface AgentSandbox {
  enabled: boolean;
  image: string;
  network: boolean;
  memory: string;
  cpus: number;
  /** docker commit the sandbox after each run so installed state survives. */
  snapshot: boolean;
}

export interface AgentConfig {
  name: string;
  role: string;
  description: string;
  /** Model id for this agent's calls; blank = the active provider's model. */
  model: string;
  autonomy: "L0" | "L1" | "L2" | "L3" | "L4";
  /**
   * Accept this agent's handoffs without asking. Set from the handshake card's
   * "Always", revocable in Settings -> Agents; L2+ already auto-runs.
   */
  trusted?: boolean;
  avatarState: AgentState;
  avatarSize: number;
  avatarData?: string;
  skills: string[];
  sandbox: AgentSandbox;
  /** tool-loop headroom: how many tool hops this agent may take per prompt. */
  maxIterations: number;
  /** handoff hops this agent may start (default 2); deeper crews need more. */
  maxDepth?: number;
  /** output budget per call in tokens (the runtime enforces it). */
  maxTokens?: number;
  /** plan before acting (the runtime's plan-first mode). */
  planFirst: boolean;
  /** schedule: run `prompt` every `every` minutes while the app is open. */
  routine: AgentRoutine;
}

/* Tools Jack approved with "always" - kept across restarts, forgettable in Settings. */
const ALWAYS_KEY = "jebat.always.v1";
export function loadAlwaysApproved(): string[] {
  try {
    return JSON.parse(localStorage.getItem(ALWAYS_KEY) ?? "[]") as string[];
  } catch {
    return [];
  }
}
export function saveAlwaysApproved(tools: string[]) {
  try {
    localStorage.setItem(ALWAYS_KEY, JSON.stringify(tools));
  } catch {
    /* storage unavailable - approvals stay for this session only */
  }
}

export interface AppPrefs {
  autofocusComposer: boolean;
  autoscroll: boolean;
  density: "comfortable" | "compact";
  approvalMode: "ask" | "yolo";
  /** UI-selected provider/model. Empty means the runtime's active provider. */
  model: string;
  provider: string;
  /** Tried when the primary inference call fails. Empty = no fallback. */
  fallbackModel: string;
  fallbackProvider: string;
  /** Canvas panel width in px (the right column); drag its edge to change. */
  canvasWidth: number;
  /** Crew rail width in px (the left column); drag its edge to change. */
  railWidth: number;
  /** Rail sections folded away by the user; the rail remembers it. */
  railCollapsed: string[];
}

export interface ProviderConfig {
  apiKey: string;
  baseUrl: string;
  auth: "api-key" | "oauth" | "local";
}

export interface Settings {
  agents: Record<string, AgentConfig>;
  customAgents: { id: string; model: string }[];
  /** Built-in agents removed from the crew; kept so re-adding restores them. */
  hiddenAgents: string[];
  app: AppPrefs;
  providers: Record<string, ProviderConfig>;
}

export const AGENT_STATES: AgentState[] = [
  "idle",
  "listening",
  "thinking",
  "acting",
  "waiting",
  "error",
];

export const AUTONOMY_LEVELS = ["L0", "L1", "L2", "L3", "L4"] as const;
export const AUTONOMY_LABEL: Record<(typeof AUTONOMY_LEVELS)[number], string> = {
  L0: "ask - every step waits for you",
  L1: "suggest - proposes, you run",
  L2: "approve - runs, tools gated",
  L3: "mission - runs the whole task",
  L4: "fleet - may spawn other agents",
};

const baseAgent = (name: string, role: string, avatarState: AgentState, autonomy: AgentConfig["autonomy"]): AgentConfig => ({
  name,
  role,
  description: "",
  model: "",
  autonomy,
  trusted: false,
  avatarState,
  avatarSize: 28,
  skills: [],
  sandbox: { enabled: true, image: "python:3.11-slim", network: false, memory: "512m", cpus: 1, snapshot: true },
  maxIterations: 8,
  planFirst: false,
  routine: { enabled: false, every: 60, prompt: "", lastRun: 0 },
});

const STORAGE_KEY = "jebat.settings.v1";

export const defaultSettings: Settings = {
  agents: {
    jebat: baseAgent("JEBAT", "Panglima", "acting", "L2"),
    lekir: baseAgent("Hang Lekir", "Fullstack", "thinking", "L2"),
    lekiu: baseAgent("Hang Lekiu", "Exposure audit", "idle", "L1"),
    sari: baseAgent("Walinong Sari", "SEO", "waiting", "L1"),
  },
  customAgents: [],
  hiddenAgents: [],
  app: {
    autofocusComposer: true,
    autoscroll: true,
    density: "comfortable",
    approvalMode: "ask",
    // Jack's default: NVIDIA NIM's nemotron ultra. Blank still works -
    // it means whatever provider the runtime has active.
    model: "nvidia/nemotron-3-ultra-550b-a55b",
    provider: "nvidia",
    fallbackModel: "",
    fallbackProvider: "",
    canvasWidth: 340,
    railWidth: 260,
    railCollapsed: [],
  },
  providers: {},
};

export function loadSettings(): Settings {
  if (typeof localStorage === "undefined") return defaultSettings;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultSettings;
    const saved = JSON.parse(raw) as Partial<Settings>;
    // Per-agent merge: saved fields win, but agents saved before a new field
    // existed still get its default instead of losing it.
    const mergedAgents: Record<string, AgentConfig> = {};
    for (const [id, def] of Object.entries(defaultSettings.agents)) {
      const savedAgent = (saved.agents ?? {})[id] ?? {};
      mergedAgents[id] = {
        ...def,
        ...savedAgent,
        sandbox: { ...def.sandbox, ...(savedAgent.sandbox ?? {}) },
        routine: { ...def.routine, ...(savedAgent.routine ?? {}) },
      };
    }
    // Agents created in the app are not in the defaults; keep them as saved.
    for (const [id, cfg] of Object.entries(saved.agents ?? {})) {
      if (mergedAgents[id]) continue;
      const fallback = baseAgent("", "", "idle", "L2");
      mergedAgents[id] = {
        ...cfg,
        model: cfg.model ?? "",
        sandbox: { ...fallback.sandbox, ...(cfg.sandbox ?? {}) },
        routine: { ...fallback.routine, ...(cfg.routine ?? {}) },
      };
    }
    return {
      agents: mergedAgents,
      customAgents: saved.customAgents ?? defaultSettings.customAgents,
      hiddenAgents: saved.hiddenAgents ?? defaultSettings.hiddenAgents,
      app: { ...defaultSettings.app, ...(saved.app ?? {}) },
      providers: { ...defaultSettings.providers, ...(saved.providers ?? {}) },
    };
  } catch {
    return defaultSettings;
  }
}

const [settings, setSettings] = createStore<Settings>(loadSettings());
export { settings };

export function updateSettings(fn: (draft: Settings) => void) {
  setSettings((prev) => {
    const next: Settings = JSON.parse(JSON.stringify(prev));
    fn(next);
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    }
    return next;
  });
}

export function setAgent(id: string, patch: Partial<AgentConfig>) {
  updateSettings((s) => {
    s.agents[id] = { ...(s.agents[id] ?? defaultSettings.agents[id]), ...patch };
  });
}

export function addAgent(
  id: string,
  config: AgentConfig,
  model: string,
  builtin: boolean,
) {
  updateSettings((s) => {
    s.hiddenAgents = s.hiddenAgents.filter((h) => h !== id);
    s.agents[id] = config;
    if (!builtin && !s.customAgents.some((c) => c.id === id)) {
      s.customAgents.push({ id, model });
    }
  });
}

/** Custom agents are deleted; built-ins are hidden so the crew stays reversible. */
export function removeAgent(id: string, builtin: boolean) {
  updateSettings((s) => {
    s.customAgents = s.customAgents.filter((c) => c.id !== id);
    if (builtin) {
      if (!s.hiddenAgents.includes(id)) s.hiddenAgents.push(id);
    } else {
      delete s.agents[id];
    }
  });
}

export function setApp<K extends keyof AppPrefs>(key: K, value: AppPrefs[K]) {
  updateSettings((s) => {
    s.app[key] = value;
  });
}

export function setProvider(id: string, patch: Partial<ProviderConfig>) {
  updateSettings((s) => {
    const current = s.providers[id] ?? { apiKey: "", baseUrl: "", auth: "api-key" };
    s.providers[id] = { ...current, ...patch };
  });
}

export function resetSettings() {
  if (typeof localStorage !== "undefined") localStorage.removeItem(STORAGE_KEY);
  setSettings(JSON.parse(JSON.stringify(defaultSettings)));
}
