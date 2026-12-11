/**
 * Workbench -- worktrees, orchestration, sessions and bots in one panel.
 *
 * Four tabs over the same runtime methods the CLI and MCP use:
 *   Worktrees  create/list/merge/remove parallel git worktrees
 *   Orchestrate plan or run a coordinator -> workers mission, then collect
 *   Sessions   the shared conversation list; resume one in this surface
 *   Bots       SOUL/MEMORY bots with schedules and triggers
 *
 * Every call goes through `workbench(method, params)` in bridge.ts, so the
 * panel works against the real runtime -- and against the mock outside Tauri.
 */
import { createSignal, For, onMount, Show, type Component } from "solid-js";
import { workbench } from "./bridge";

type Tab = "worktrees" | "orchestrate" | "sessions" | "bots";

const TABS: { id: Tab; label: string }[] = [
  { id: "worktrees", label: "Worktrees" },
  { id: "orchestrate", label: "Orchestrate" },
  { id: "sessions", label: "Sessions" },
  { id: "bots", label: "Bots" },
];

interface Worktree {
  id: string;
  path: string;
  branch: string;
  task: string;
  state: string;
  agent?: { status?: string };
}
interface SessionRow {
  id: string;
  title: string;
  surface: string;
  updated_at: number;
}
interface BotRow {
  slug: string;
  name: string;
  schedule?: { every?: string } | null;
  triggers: { source: string; event: string }[];
  memory_bytes: number;
}
interface Worker {
  index: number;
  task: string;
  status: string;
  diff_stat?: string;
  answer?: string | null;
  error?: string | null;
}

const Workbench: Component = () => {
  const [tab, setTab] = createSignal<Tab>("worktrees");
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal("");
  const [worktrees, setWorktrees] = createSignal<Worktree[]>([]);
  const [sessions, setSessions] = createSignal<SessionRow[]>([]);
  const [bots, setBots] = createSignal<BotRow[]>([]);
  const [tasks, setTasks] = createSignal<string[]>([]);
  const [run, setRun] = createSignal<{ run_id?: string; status?: string; workers?: Worker[] } | null>(null);
  const [outcome, setOutcome] = createSignal<Record<string, unknown> | null>(null);
  const [objective, setObjective] = createSignal("");
  const [workers, setWorkers] = createSignal(3);
  const [task, setTask] = createSignal("");

  const call = async <T,>(method: string, params: Record<string, unknown>): Promise<T | null> => {
    setBusy(true);
    setError("");
    try {
      return (await workbench(method, params)) as T;
    } catch (err) {
      setError(String(err));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const refreshWorktrees = async () => {
    const data = await call<{ worktrees: Worktree[] }>("worktree", { action: "list" });
    if (data) setWorktrees(data.worktrees || []);
  };
  const refreshSessions = async () => {
    const data = await call<{ sessions: SessionRow[] }>("session", { action: "list", limit: 30 });
    if (data) setSessions(data.sessions || []);
  };
  const refreshBots = async () => {
    const data = await call<{ bots: BotRow[] }>("bot", { action: "list" });
    if (data) setBots(data.bots || []);
  };

  onMount(() => {
    void refreshWorktrees();
    void refreshSessions();
    void refreshBots();
  });

  const createWorktree = async () => {
    const data = await call<Worktree>("worktree", { action: "create", repo: ".", task: task() || "desktop task" });
    if (data) {
      setTask("");
      await refreshWorktrees();
    }
  };

  const plan = async () => {
    const data = await call<{ tasks: string[] }>("orchestrate", {
      action: "plan",
      objective: objective(),
      workers: workers(),
    });
    if (data) setTasks(data.tasks || []);
  };

  const runMission = async () => {
    const data = await call<{ run_id: string; status: string; workers: Worker[] }>("orchestrate", {
      action: "run",
      objective: objective(),
      workers: workers(),
      tasks: tasks().length ? tasks() : undefined,
    });
    if (data) {
      setRun(data);
      await refreshWorktrees();
    }
  };

  return (
    <section class="workbench">
      <header class="workbench-tabs">
        <For each={TABS}>
          {(t) => (
            <button
              class="workbench-tab"
              classList={{ active: tab() === t.id }}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          )}
        </For>
        <Show when={busy()}>
          <span class="workbench-busy">working…</span>
        </Show>
      </header>

      <Show when={error()}>
        <p class="workbench-error">{error()}</p>
      </Show>

      <Show when={tab() === "worktrees"}>
        <div class="workbench-row">
          <input
            placeholder="task for a new isolated worktree"
            value={task()}
            onInput={(e) => setTask(e.currentTarget.value)}
          />
          <button disabled={busy()} onClick={createWorktree}>Create</button>
        </div>
        <ul class="workbench-list">
          <For each={worktrees()}>
            {(w) => (
              <li>
                <strong>{w.id}</strong> <span class="dim">{w.branch} · {w.state}</span>
                <p class="dim">{w.task || "no task"}</p>
                <div class="workbench-actions">
                  <button onClick={async () => { await call("worktree", { action: "merge", id: w.id }); await refreshWorktrees(); }}>Merge</button>
                  <button onClick={async () => { await call("worktree", { action: "remove", id: w.id }); await refreshWorktrees(); }}>Remove</button>
                </div>
              </li>
            )}
          </For>
          <Show when={worktrees().length === 0}>
            <li class="dim">No worktrees yet.</li>
          </Show>
        </ul>
      </Show>

      <Show when={tab() === "orchestrate"}>
        <div class="workbench-row">
          <textarea
            placeholder="objective: the coordinator splits it into independent slices"
            rows={3}
            value={objective()}
            onInput={(e) => setObjective(e.currentTarget.value)}
          />
        </div>
        <div class="workbench-row">
          <label class="dim">
            workers
            <input
              type="number"
              min={2}
              max={8}
              value={workers()}
              onInput={(e) => setWorkers(Number(e.currentTarget.value) || 3)}
            />
          </label>
          <button disabled={busy() || !objective().trim()} onClick={plan}>Plan</button>
          <button disabled={busy() || !objective().trim()} onClick={runMission}>Run</button>
        </div>
        <Show when={tasks().length}>
          <ol class="workbench-tasks">
            <For each={tasks()}>{(t) => <li>{t}</li>}</For>
          </ol>
        </Show>
        <Show when={run()}>
          <p class="dim">run {run()?.run_id} · {run()?.status}</p>
          <ul class="workbench-list">
            <For each={run()?.workers ?? []}>
              {(w) => (
                <li>
                  <strong>worker {w.index + 1}</strong> <span class="dim">{w.status} {w.diff_stat}</span>
                  <p>{w.answer || w.error || w.task}</p>
                </li>
              )}
            </For>
          </ul>
        </Show>
      </Show>

      <Show when={tab() === "sessions"}>
        <ul class="workbench-list">
          <For each={sessions()}>
            {(s) => (
              <li>
                <strong>{s.title}</strong> <span class="dim">{s.surface} · {new Date(s.updated_at * 1000).toLocaleString()}</span>
                <div class="workbench-actions">
                  <button onClick={() => call("session", { action: "resume", id: s.id, surface: "desktop" })}>Resume</button>
                  <button onClick={async () => { await call("session", { action: "delete", id: s.id }); await refreshSessions(); }}>Delete</button>
                </div>
              </li>
            )}
          </For>
          <Show when={sessions().length === 0}>
            <li class="dim">No sessions yet.</li>
          </Show>
        </ul>
      </Show>

      <Show when={tab() === "bots"}>
        <div class="workbench-row">
          <button disabled={busy()} onClick={async () => { await call("bot", { action: "create", name: `Bot ${bots().length + 1}` }); await refreshBots(); }}>
            New bot
          </button>
        </div>
        <ul class="workbench-list">
          <For each={bots()}>
            {(b) => (
              <li>
                <strong>{b.name}</strong> <span class="dim">{b.slug}</span>
                <p class="dim">
                  {b.schedule?.every ? `every ${b.schedule.every}` : "no schedule"} ·{" "}
                  {b.triggers.length} triggers · {(b.memory_bytes / 1024).toFixed(1)} KiB memory
                </p>
                <div class="workbench-actions">
                  <button disabled={busy()} onClick={async () => { setOutcome(await call("bot", { action: "run_due", limit: 5 })); await refreshBots(); }}>
                    Run due
                  </button>
                  <button disabled={busy()} onClick={async () => { setOutcome(await call("bot", { action: "work", slug: b.slug })); await refreshBots(); }}>
                    Work queue
                  </button>
                  <button onClick={async () => { await call("bot", { action: "schedule", slug: b.slug, every: "15m", prompt: "check for work" }); await refreshBots(); }}>
                    Every 15m
                  </button>
                </div>
              </li>
            )}
          </For>
          <Show when={bots().length === 0}>
            <li class="dim">No bots yet.</li>
          </Show>
        </ul>
        <Show when={outcome()}>
          <pre class="workbench-outcome">{JSON.stringify(outcome(), null, 2)}</pre>
        </Show>
      </Show>
    </section>
  );
};

export default Workbench;
