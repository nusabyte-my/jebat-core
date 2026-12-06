/**
 * Settings modal: agents, avatars, skills, app prefs, providers (API/OAuth/BYOK).
 */

import { For, Show, createSignal, onMount } from "solid-js";
import { Avatar } from "./Avatar";
import { agents as mockAgents } from "./mock";
import { mcp, models, runTool, skills as fetchSkills, mcpPair, mcpPairing, mcpUnpair, telegramStart, telegramStop, type McpPayload, type Provider } from "./bridge";

type TgStatus = { running: boolean; who: string | null };
import { refreshVersion } from "./version";
import {
  AGENT_STATES,
  AUTONOMY_LABEL,
  AUTONOMY_LEVELS,
  resetSettings,
  setAgent,
  setApp,
  setProvider,
  settings,
  updateSettings,
} from "./settings";

export type Tab = "agents" | "avatar" | "skills" | "app" | "plugins" | "providers";
const TABS: Tab[] = ["agents", "avatar", "skills", "app", "plugins", "providers"];
const TAB_LABEL: Record<Tab, string> = {
  agents: "Agents",
  avatar: "Avatar",
  skills: "Skills",
  app: "App",
  plugins: "MCP / Plugins",
  providers: "API / OAuth / BYOK",
};

function Toggle(props: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label class="set-toggle">
      <input
        type="checkbox"
        checked={props.checked}
        onChange={(e) => props.onChange(e.currentTarget.checked)}
      />
      <span>{props.label}</span>
      <Show when={props.hint}>
        <span class="muted small">{props.hint}</span>
      </Show>
    </label>
  );
}

function SandboxConsole(props: { agentId: string }) {
  const sandbox = () => settings.agents[props.agentId]?.sandbox;
  const [cmd, setCmd] = createSignal("uname -a && python --version");
  const [out, setOut] = createSignal<string | null>(null);
  const [busy, setBusy] = createSignal(false);
  const [resetNext, setResetNext] = createSignal(false);

  const run = async () => {
    if (busy()) return;
    setBusy(true);
    setOut(null);
    try {
      const sb = sandbox();
      const res = await runTool("agent_sandbox", {
        agent_id: props.agentId,
        shell: cmd(),
        image: sb?.image,
        network: sb?.network,
        memory: sb?.memory,
        cpu: sb?.cpus,
        reset: resetNext(),
      });
      setResetNext(false);
      setOut(res.result);
    } catch (err) {
      setOut(`error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div class="sandbox-console">
      <div class="set-card-head">
        <span class="muted small">docker sandbox · jebat-agent-{props.agentId}</span>
        <button class={`chip ${sandbox()?.enabled ? "is-active" : ""}`} onClick={() => setAgent(props.agentId, { sandbox: { ...sandbox(), enabled: !sandbox()?.enabled } })}>
          enabled
        </button>
        <button class={`chip ${sandbox()?.network ? "is-active" : ""}`} onClick={() => setAgent(props.agentId, { sandbox: { ...sandbox(), network: !sandbox()?.network } })}>
          network
        </button>
      </div>
      <div class="set-row">
        <label class="set-field">
          <span>image</span>
          <input value={sandbox()?.image ?? ""} onInput={(e) => setAgent(props.agentId, { sandbox: { ...sandbox(), image: e.currentTarget.value } })} />
        </label>
        <label class="set-field">
          <span>memory</span>
          <input value={sandbox()?.memory ?? ""} onInput={(e) => setAgent(props.agentId, { sandbox: { ...sandbox(), memory: e.currentTarget.value } })} />
        </label>
        <label class="set-field">
          <span>cpus</span>
          <input
            type="number"
            step="0.5"
            min="0.5"
            value={sandbox()?.cpus ?? 1}
            onInput={(e) => setAgent(props.agentId, { sandbox: { ...sandbox(), cpus: Number(e.currentTarget.value) } })}
          />
        </label>
      </div>
      <div class="sandbox-run">
        <input
          class="sandbox-cmd"
          value={cmd()}
          spellcheck={false}
          onInput={(e) => setCmd(e.currentTarget.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void run(); }}
          placeholder="shell command in this agent's sandbox"
        />
        <button class="btn btn-primary" disabled={busy()} onClick={() => void run()}>{busy() ? "running…" : "Run"}</button>
        <button class="btn" disabled={busy()} onClick={() => { setResetNext(true); void run(); }}>Reset VM</button>
      </div>
      <Show when={out() !== null}>
        <pre class="sandbox-out">{out()}</pre>
      </Show>
    </div>
  );
}

const SANDBOX_IMAGES = ["python:3.11-slim", "node:20-slim", "ubuntu:24.04", "golang:1.22", "rust:1.78"];
const WIZARD_STEPS = ["identity", "describe", "runtime", "review"] as const;

/** Guided setup: four short steps, then the agent joins the crew. */
function NewAgentWizard() {
  const [open, setOpen] = createSignal(false);
  const [step, setStep] = createSignal(0);
  const [name, setName] = createSignal("");
  const [role, setRole] = createSignal("");
  const [id, setId] = createSignal("");
  const [description, setDescription] = createSignal("");
  const [model, setModel] = createSignal("poolside/laguna-m.1");
  const [autonomy, setAutonomy] = createSignal<"L0" | "L1" | "L2" | "L3" | "L4">("L2");
  const [image, setImage] = createSignal(SANDBOX_IMAGES[0]);
  const [network, setNetwork] = createSignal(false);
  const [maxIterations, setMaxIterations] = createSignal(8);
  const [planFirst, setPlanFirst] = createSignal(false);
  const [snapshot, setSnapshot] = createSignal(true);

  const slug = (s: string) =>
    s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  const finalId = () => (id() || slug(name()) || "agent").slice(0, 24);
  const idTaken = () => !!settings.agents[finalId()];
  const canNext = () => {
    if (step() === 0) return !!name().trim() && !idTaken();
    return true;
  };

  const reset = () => {
    setStep(0); setName(""); setRole(""); setId(""); setDescription("");
    setModel("poolside/laguna-m.1"); setAutonomy("L2"); setImage(SANDBOX_IMAGES[0]); setNetwork(false);
  };

  const create = () => {
    const aid = finalId();
    updateSettings((draft) => {
      draft.agents[aid] = {
        name: name().trim(),
        role: role().trim() || "Specialist",
        description: description().trim(),
        model: model().trim() === "default" ? "" : model().trim(),
        autonomy: autonomy(),
        avatarState: "idle",
        avatarSize: 28,
        skills: [],
        sandbox: { enabled: true, image: image(), network: network(), memory: "512m", cpus: 1, snapshot: snapshot() },
        maxIterations: maxIterations(),
        planFirst: planFirst(),
        routine: { enabled: false, every: 60, prompt: "", lastRun: 0 },
      };
      draft.customAgents.push({ id: aid, model: model().trim() || "default" });
    });
    reset();
    setOpen(false);
  };

  return (
    <div class="wizard">
      <button class="wizard-toggle" onClick={() => setOpen((o) => !o)}>
        {open() ? "− close setup" : "+ create an agent"}
      </button>
      <Show when={open()}>
        <div class="wizard-body">
          <div class="wizard-steps">
            <For each={WIZARD_STEPS}>
              {(label, i) => (
                <span class={`wizard-step ${i() === step() ? "is-active" : i() < step() ? "is-done" : ""}`}>
                  {i() + 1} · {label}
                </span>
              )}
            </For>
          </div>

          <Show when={step() === 0}>
            <label class="set-field">
              <span>name</span>
              <input value={name()} onInput={(e) => setName(e.currentTarget.value)} placeholder="e.g. Hang Kasturi" />
            </label>
            <label class="set-field">
              <span>id</span>
              <input
                value={id()}
                onInput={(e) => setId(e.currentTarget.value)}
                placeholder={slug(name()) || "auto from name"}
              />
            </label>
            <Show when={idTaken()}>
              <p class="muted small">an agent with id “{finalId()}” already exists - pick another.</p>
            </Show>
            <label class="set-field">
              <span>role</span>
              <input value={role()} onInput={(e) => setRole(e.currentTarget.value)} placeholder="e.g. Recon" />
            </label>
          </Show>

          <Show when={step() === 1}>
            <label class="set-field set-field-col">
              <span>describe</span>
              <textarea
                rows="3"
                value={description()}
                onInput={(e) => setDescription(e.currentTarget.value)}
                placeholder="What this agent is for, how it should behave, what it owns…"
              />
            </label>
            <label class="set-field">
              <span>model</span>
              <input value={model()} onInput={(e) => setModel(e.currentTarget.value)} placeholder="provider/model" />
            </label>
          </Show>

          <Show when={step() === 2}>
            <div class="set-card-head"><span class="muted small">autonomy</span></div>
            <div class="set-chips">
              <For each={AUTONOMY_LEVELS}>
                {(lvl) => (
                  <button
                    class={`chip ${autonomy() === lvl ? "is-active" : ""}`}
                    title={AUTONOMY_LABEL[lvl]}
                    onClick={() => setAutonomy(lvl)}
                  >
                    {lvl}
                  </button>
                )}
              </For>
              <span class="muted small">{AUTONOMY_LABEL[autonomy()]}</span>
            </div>
            <label class="set-field">
              <span>sandbox image</span>
              <select value={image()} onChange={(e) => setImage(e.currentTarget.value)}>
                <For each={SANDBOX_IMAGES}>{(img) => <option value={img}>{img}</option>}</For>
              </select>
            </label>
            <label class="set-field">
              <span>network</span>
              <input type="checkbox" checked={network()} onChange={(e) => setNetwork(e.currentTarget.checked)} />
            </label>
            <label class="set-field">
              <span>tool hops</span>
              <input
                type="number"
                min="1"
                max="64"
                value={maxIterations()}
                onInput={(e) => setMaxIterations(Math.min(64, Math.max(1, Number(e.currentTarget.value) || 1)))}
              />
            </label>
            <label class="set-field">
              <span>plan first</span>
              <input type="checkbox" checked={planFirst()} onChange={(e) => setPlanFirst(e.currentTarget.checked)} />
            </label>
            <label class="set-field">
              <span>snapshot sandbox</span>
              <input type="checkbox" checked={snapshot()} onChange={(e) => setSnapshot(e.currentTarget.checked)} />
            </label>
            <p class="muted small">
              each agent gets its own docker vm: {image()} · 512m · 1 cpu · network {network() ? "on" : "off"} ·{" "}
              {maxIterations()} tool hops{planFirst() ? " · plans first" : ""}
              {snapshot() ? " · kept between runs" : ""}
            </p>
          </Show>

          <Show when={step() === 3}>
            <div class="wizard-review">
              <div><span class="muted small">id</span> <code>{finalId()}</code></div>
              <div><span class="muted small">name</span> {name()}</div>
              <div><span class="muted small">role</span> {role() || "Specialist"}</div>
              <div><span class="muted small">model</span> {model()}</div>
              <div><span class="muted small">autonomy</span> {autonomy()} · {AUTONOMY_LABEL[autonomy()]}</div>
              <div><span class="muted small">sandbox</span> {image()} · network {network() ? "on" : "off"}</div>
              <Show when={description()}>
                <p class="small">{description()}</p>
              </Show>
            </div>
          </Show>

          <div class="wizard-actions">
            <Show when={step() > 0}>
              <button class="btn" onClick={() => setStep((s) => s - 1)}>back</button>
            </Show>
            <span class="wizard-spacer" />
            <Show
              when={step() < WIZARD_STEPS.length - 1}
              fallback={<button class="btn btn-primary" onClick={create}>create agent</button>}
            >
              <button class="btn btn-primary" disabled={!canNext()} onClick={() => setStep((s) => s + 1)}>
                next
              </button>
            </Show>
          </div>
        </div>
      </Show>
    </div>
  );
}

function AgentsTab(props: { focus?: string; working?: (id: string) => boolean }) {
  const [modelOptions, setModelOptions] = createSignal<string[]>([]);
  onMount(async () => {
    try {
      const m = await models();
      setModelOptions([...new Set(m.providers.map((p) => p.model).filter(Boolean))]);
    } catch {
      /* runtime offline - free-text still works */
    }
  });
  const roster = () => [
    ...mockAgents.map((a) => ({ id: a.id, name: a.name, model: a.model, state: a.state })),
    ...settings.customAgents.map((c) => ({
      id: c.id,
      name: settings.agents[c.id]?.name ?? c.id,
      model: c.model,
      state: (settings.agents[c.id]?.avatarState ?? "idle") as (typeof mockAgents)[number]["state"],
    })),
  ];
  return (
    <div class="set-section">
      <datalist id="agent-models">
        <For each={modelOptions()}>{(m) => <option value={m} />}</For>
      </datalist>
      <NewAgentWizard />
      <For each={roster()}>
        {(a) => {
          const cfg = () => settings.agents[a.id];
          return (
            <div class={`set-card ${props.focus === a.id ? "is-focus" : ""}`}>
              <div class="set-card-head">
                <Avatar
                  state={cfg()?.avatarState ?? a.state}
                  size={26}
                  src={cfg()?.avatarData}
                />
                <code>{a.id}</code>
                <Show when={props.working?.(a.id)}>
                  <span class="dot dot-live" title="working" aria-label="working" />
                </Show>
                <span class="muted small">{cfg()?.model || a.model}</span>
              </div>
              <label class="set-field">
                <span>name</span>
                <input
                  value={cfg()?.name ?? a.name}
                  onInput={(e) => setAgent(a.id, { name: e.currentTarget.value })}
                />
              </label>
              <label class="set-field">
                <span>role</span>
                <input
                  value={cfg()?.role ?? ""}
                  onInput={(e) => setAgent(a.id, { role: e.currentTarget.value })}
                />
              </label>
              <label class="set-field">
                <span>model</span>
                <input
                  list="agent-models"
                  value={cfg()?.model ?? ""}
                  placeholder="model id · blank = active provider"
                  onInput={(e) => setAgent(a.id, { model: e.currentTarget.value })}
                />
              </label>
              <label class="set-field set-field-col">
                <span>describe</span>
                <textarea
                  rows="3"
                  placeholder="What this agent is for, how it should behave, what it owns…"
                  value={cfg()?.description ?? ""}
                  onInput={(e) => setAgent(a.id, { description: e.currentTarget.value })}
                />
              </label>
              <div class="set-card-head"><span class="muted small">autonomy</span></div>
              <div class="set-chips">
                <For each={AUTONOMY_LEVELS}>
                  {(lvl) => (
                    <button
                      class={`chip ${cfg()?.autonomy === lvl ? "is-active" : ""}`}
                      title={AUTONOMY_LABEL[lvl]}
                      onClick={() => setAgent(a.id, { autonomy: lvl })}
                    >
                      {lvl}
                    </button>
                  )}
                </For>
                <span class="muted small">{AUTONOMY_LABEL[cfg()?.autonomy ?? "L2"]}</span>
              </div>
              <SandboxConsole agentId={a.id} />
            </div>
          );
        }}
      </For>
    </div>
  );
}

function AvatarTab() {
  const upload = (id: string, file: File | undefined) => {
    if (!file) return;
    if (file.size > 1024 * 1024) {
      alert("avatar must be under 1 MB");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setAgent(id, { avatarData: String(reader.result) });
    reader.readAsDataURL(file);
  };

  return (
    <div class="set-section">
      <p class="muted small">avatar state, size, and your own uploaded image per agent - the rail shows them live.</p>
      <For each={mockAgents}>
        {(a) => {
          const cfg = () => settings.agents[a.id];
          return (
            <div class="set-card">
              <div class="set-card-head">
                <Avatar
                  state={cfg()?.avatarState ?? "idle"}
                  size={cfg()?.avatarSize ?? 28}
                  src={cfg()?.avatarData}
                />
                <strong>{cfg()?.name ?? a.name}</strong>
              </div>
              <div class="set-chips">
                <For each={AGENT_STATES}>
                  {(s) => (
                    <button
                      class={`chip ${cfg()?.avatarState === s ? "is-active" : ""}`}
                      onClick={() => setAgent(a.id, { avatarState: s })}
                    >
                      {s}
                    </button>
                  )}
                </For>
              </div>
              <label class="set-field">
                <span>size</span>
                <input
                  type="range"
                  min="16"
                  max="64"
                  value={cfg()?.avatarSize ?? 28}
                  onInput={(e) => setAgent(a.id, { avatarSize: Number(e.currentTarget.value) })}
                />
                <code>{cfg()?.avatarSize ?? 28}px</code>
              </label>
              <label class="set-field">
                <span>image</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/svg+xml"
                  onChange={(e) => upload(a.id, e.currentTarget.files?.[0])}
                />
                <Show when={cfg()?.avatarData}>
                  <button class="btn btn-quiet" onClick={() => setAgent(a.id, { avatarData: undefined })}>
                    reset to glyph
                  </button>
                </Show>
              </label>
            </div>
          );
        }}
      </For>
    </div>
  );
}

function SkillsTab() {
  const [available, setAvailable] = createSignal<{ name: string; source: string }[]>([]);
  const [note, setNote] = createSignal("loading skills from the runtime…");
  onMount(async () => {
    try {
      const res = await fetchSkills();
      setAvailable(res.skills);
      setNote(res.skills.length ? "" : "the runtime reports no installed skills");
    } catch (err) {
      setNote(`runtime unavailable (${String(err)}) - showing known list`);
      setAvailable([
        { name: "jebat", source: "builtin" },
        { name: "humm1ngb1rd-core", source: "builtin" },
      ]);
    }
  });
  return (
    <div class="set-section">
      <p class="muted small">
        toggle which runtime skills each agent may use. {note()}
      </p>
      <For each={mockAgents}>
        {(a) => (
          <div class="set-card">
            <div class="set-card-head">
              <Avatar state={settings.agents[a.id]?.avatarState ?? a.state} size={22} />
              <strong>{settings.agents[a.id]?.name ?? a.name}</strong>
            </div>
            <div class="set-skills">
              <For each={available()}>
                {(s) => (
                  <label class="set-toggle">
                    <input
                      type="checkbox"
                      checked={(settings.agents[a.id]?.skills ?? []).includes(s.name)}
                      onChange={(e) => {
                        const current = settings.agents[a.id]?.skills ?? [];
                        const next = e.currentTarget.checked
                          ? [...current, s.name]
                          : current.filter((n) => n !== s.name);
                        setAgent(a.id, { skills: next });
                      }}
                    />
                    <span>{s.name}</span>
                    <span class="muted small">{s.source}</span>
                  </label>
                )}
              </For>
            </div>
          </div>
        )}
      </For>
    </div>
  );
}

function PairingCard(props: { onConfigured: (url: string) => Promise<void> }) {
  const [url, setUrl] = createSignal("https://jebat.online/mcp");
  const [token, setToken] = createSignal("");
  const [busy, setBusy] = createSignal(false);
  const [note, setNote] = createSignal("");

  onMount(async () => {
    try {
      const p = await mcpPairing();
      if (p) {
        setUrl(p.url);
        setNote(`paired · ${p.server_name} ${p.server_version} · ${p.tools} tools`);
      }
    } catch {
      /* not paired */
    }
  });

  const pair = async () => {
    if (busy()) return;
    setBusy(true);
    setNote("handshaking…");
    try {
      const res = await mcpPair(url(), token());
      setNote(`paired · ${res.server} ${res.version} · ${res.tools} tools`);
      // Register it with the runtime too, so its tools are actually callable.
      await props.onConfigured(res.url);
      await refreshVersion();
    } catch (err) {
      setNote(`pairing failed: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const unpair = async () => {
    await mcpUnpair().catch(() => {});
    setNote("unpaired");
    await refreshVersion();
  };

  return (
    <div class="set-card">
      <div class="set-card-head">
        <strong>pair with jebat.online</strong>
        <span class="muted small">keeps this desktop in sync with what you update there</span>
      </div>
      <label class="set-field">
        <span>endpoint</span>
        <input value={url()} onInput={(e) => setUrl(e.currentTarget.value)} placeholder="https://jebat.online/mcp" />
      </label>
      <label class="set-field">
        <span>token</span>
        <input
          type="password"
          value={token()}
          onInput={(e) => setToken(e.currentTarget.value)}
          placeholder="optional bearer token"
        />
      </label>
      <div class="set-chips">
        <button class="btn btn-primary" disabled={busy()} onClick={() => void pair()}>
          {busy() ? "pairing…" : "pair"}
        </button>
        <button class="btn" disabled={busy()} onClick={() => void pair()}>sync now</button>
        <button class="btn btn-quiet" onClick={() => void unpair()}>unpair</button>
      </div>
      <Show when={note()}>
        <p class="muted small">{note()}</p>
      </Show>
    </div>
  );
}

function TelegramCard(p: { tg: () => TgStatus; onTgChange: (s: TgStatus) => void }) {
  const [token, setToken] = createSignal("");
  const [allow, setAllow] = createSignal("");
  const [note, setNote] = createSignal("");
  // Card and rail share one status; no second poll, no disagreement.
  const on = () => p.tg().running;
  const who = () => p.tg().who;
  const setGateway = (running: boolean, who: string | null) => p.onTgChange({ running, who });

  const start = async () => {
    const allowlist = allow()
      .split(/[\s,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!token().trim() || allowlist.length === 0) {
      setNote("token and at least one allowlisted chat id/@username are required");
      return;
    }
    setNote("connecting…");
    try {
      const me = await telegramStart(token().trim(), allowlist);
      setGateway(true, me.username ? `@${me.username}` : (me.first_name ?? null));
      setNote(`connected as ${me.username ? `@${me.username}` : (me.first_name ?? "bot")} - only allowlisted chats are served`);
    } catch (err) {
      setNote(`failed: ${String(err)}`);
    }
  };

  return (
    <div class="set-card">
      <div class="set-card-head">
        <strong>telegram gateway</strong>
        <span class="muted small">
          <span class={`dot ${on() ? "dot-live" : ""}`} />{" "}
          {on() ? who() ?? "gateway on" : "message JEBAT from your phone"}
        </span>
      </div>
      <label class="set-field">
        <span>bot token</span>
        <input type="password" value={token()} onInput={(e) => setToken(e.currentTarget.value)} placeholder="123456:ABC…" />
      </label>
      <label class="set-field">
        <span>allowlist</span>
        <input value={allow()} onInput={(e) => setAllow(e.currentTarget.value)} placeholder="@yourhandle, 123456789" />
      </label>
      <div class="set-chips">
        <button class="btn btn-primary" onClick={() => void start()}>start</button>
        <button
          class="btn"
          disabled={!on()}
          onClick={() => {
            void telegramStop();
            setGateway(false, null);
            setNote("stopped");
          }}
        >
          stop
        </button>
      </div>
      <Show when={note()}>
        <p class="muted small">{note()}</p>
      </Show>
    </div>
  );
}

function PluginsTab(props: { tg?: () => TgStatus; onTgChange?: (s: TgStatus) => void }) {
  const [data, setData] = createSignal<McpPayload | null>(null);
  const [note, setNote] = createSignal("loading MCP servers…");
  const [busy, setBusy] = createSignal(false);
  const [name, setName] = createSignal("");
  const [where, setWhere] = createSignal("");
  const [transport, setTransport] = createSignal<"stdio" | "http">("stdio");
  const [lastAction, setLastAction] = createSignal("none");

  const refresh = async (params: Record<string, unknown> = {}) => {
    try {
      const res = await mcp(params);
      setData(res);
      const bits: string[] = [];
      if (res.added?.length) bits.push(`added ${res.added.join(", ")}`);
      if (res.replaced?.length) bits.push(`replaced ${res.replaced.join(", ")}`);
      if (res.skipped?.length) bits.push(`skipped ${res.skipped.join(", ")} (already configured)`);
      setNote(bits.join(" · "));
    } catch (err) {
      setNote(`runtime error: ${String(err)}`);
    }
  };
  onMount(() => void refresh());

  const act = async (params: Record<string, unknown>) => {
    setLastAction(`fired ${JSON.stringify(params)}`);
    if (busy()) return;
    setBusy(true);
    await refresh(params);
    setBusy(false);
  };

  const addServer = async () => {
    const n = name().trim();
    const w = where().trim();
    if (!n || !w) return;
    const params: Record<string, unknown> = { action: "add", name: n, transport: transport() };
    if (transport() === "http") params.url = w;
    else {
      const [cmd, ...args] = w.split(/\s+/);
      params.command = cmd;
      params.args = args;
    }
    await act(params);
    setName("");
    setWhere("");
  };

  /** Register the paired endpoint with the runtime so its tools are callable. */
  const registerPaired = async (url: string) => {
    await act({ action: "add", name: "jebat-online", transport: "http", url });
  };

  return (
    <div class="set-section">
      <PairingCard onConfigured={registerPaired} />
      <TelegramCard
        tg={props.tg ?? (() => ({ running: false, who: null }))}
        onTgChange={props.onTgChange ?? (() => {})}
      />
      <p class="muted small">
        MCP servers live in <code>{data()?.config ?? "~/.jebat/config.yaml"}</code> and are shared
        with every surface - the same <code>mcpServers</code> shape Claude Code / Codex / omp /
        opencode use, so one setup serves them all. {note()}
      </p>
      <p class="muted small">
        debug: last={lastAction()} busy={String(busy())} sources=
        {JSON.stringify((data()?.sources ?? []).map((s) => [s.id, s.path]))}
      </p>

      <div class="set-card">
        <div class="set-card-head"><strong>import from</strong></div>
        <div class="set-chips">
          <For each={data()?.sources ?? []}>
            {(s) => (
              <button
                class="chip"
                disabled={!s.path || busy()}
                title={s.path ?? "not found on this machine"}
                onClick={() => void act({ action: "import", source: s.id })}
              >
                {s.id}
                <Show when={s.path}> · {s.path?.split("/").pop()}</Show>
              </button>
            )}
          </For>
        </div>
      </div>

      <div class="set-card">
        <div class="set-card-head"><strong>configured servers</strong></div>
        <Show
          when={(data()?.servers ?? []).length > 0}
          fallback={<p class="muted small">no MCP servers configured yet</p>}
        >
          <For each={data()?.servers ?? []}>
            {(s) => (
              <div class="mcp-row">
                <label class="set-toggle">
                  <input
                    type="checkbox"
                    checked={s.enabled}
                    onChange={(e) => void act({ action: "toggle", name: s.name, enabled: e.currentTarget.checked })}
                  />
                  <span>{s.name}</span>
                </label>
                <span class="sandbox-badge sandbox-bwrap">{s.transport}</span>
                <code class="mcp-where">{s.where}</code>
                <button class="btn btn-quiet" onClick={() => void act({ action: "remove", name: s.name })}>
                  remove
                </button>
              </div>
            )}
          </For>
        </Show>
      </div>

      <div class="set-card">
        <div class="set-card-head"><strong>add server</strong></div>
        <label class="set-field">
          <span>name</span>
          <input value={name()} onInput={(e) => setName(e.currentTarget.value)} placeholder="my-server" />
        </label>
        <div class="set-chips">
          <For each={["stdio", "http"] as const}>
            {(t) => (
              <button class={`chip ${transport() === t ? "is-active" : ""}`} onClick={() => setTransport(t)}>
                {t}
              </button>
            )}
          </For>
        </div>
        <label class="set-field">
          <span>{transport() === "http" ? "url" : "command"}</span>
          <input
            value={where()}
            onInput={(e) => setWhere(e.currentTarget.value)}
            placeholder={transport() === "http" ? "https://mcp.example.com/sse" : "uvx my-mcp --stdio"}
          />
        </label>
        <button class="btn btn-primary" disabled={busy() || !name().trim() || !where().trim()} onClick={() => void addServer()}>
          Add MCP server
        </button>
      </div>
    </div>
  );
}


function AppTab() {
  return (
    <div class="set-section">
      <div class="set-card">
        <Toggle
          label="Focus the composer"
          hint="keep the chat bar focused and refocus it after clicks"
          checked={settings.app.autofocusComposer}
          onChange={(v) => setApp("autofocusComposer", v)}
        />
        <Toggle
          label="Auto-scroll the thread"
          hint="new messages scroll the conversation up"
          checked={settings.app.autoscroll}
          onChange={(v) => setApp("autoscroll", v)}
        />
      </div>
      <div class="set-card">
        <div class="set-card-head"><strong>density</strong></div>
        <div class="set-chips">
          <For each={["comfortable", "compact"] as const}>
            {(d) => (
              <button
                class={`chip ${settings.app.density === d ? "is-active" : ""}`}
                onClick={() => setApp("density", d)}
              >
                {d}
              </button>
            )}
          </For>
        </div>
      </div>
      <div class="set-card">
        <div class="set-card-head"><strong>approval mode</strong></div>
        <div class="set-chips">
          <For each={["ask", "yolo"] as const}>
            {(m) => (
              <button
                class={`chip ${settings.app.approvalMode === m ? "is-active" : ""}`}
                onClick={() => setApp("approvalMode", m)}
              >
                {m === "ask" ? "ask me" : "yolo (auto-approve)"}
              </button>
            )}
          </For>
        </div>
        <p class="muted small">
          yolo answers every runtime approval with approve - the ledger still records it.
        </p>
      </div>
      <button class="btn btn-danger" onClick={() => resetSettings()}>Reset all settings</button>
    </div>
  );
}

function ProvidersTab() {
  const [providers, setProviders] = createSignal<Provider[]>([]);
  const [active, setActive] = createSignal("");
  const [note, setNote] = createSignal("loading providers…");
  const [reveal, setReveal] = createSignal<string | null>(null);

  onMount(async () => {
    try {
      const m = await models();
      setProviders(m.providers);
      setActive(m.active);
      setNote("");
    } catch (err) {
      setNote(`runtime unavailable (${String(err)})`);
    }
  });

  return (
    <div class="set-section">
      <p class="muted small">
        keys are stored on this machine only and never leave it except to the provider
        you paste them for. {note()}
      </p>
      <For each={providers()}>
        {(p) => {
          const cfg = () => settings.providers[p.id] ?? { apiKey: "", baseUrl: "", auth: "api-key" as const };
          return (
            <div class="set-card">
              <div class="set-card-head">
                <strong>{p.id}</strong>
                <span class="sandbox-badge sandbox-bwrap">{p.kind}</span>
                <Show when={p.id === active()}>
                  <span class="chip is-active">active</span>
                </Show>
                <span class="muted small">{p.model}</span>
              </div>
              <div class="set-chips">
                <For each={["api-key", "oauth", "local"] as const}>
                  {(auth) => (
                    <button
                      class={`chip ${cfg().auth === auth ? "is-active" : ""}`}
                      onClick={() => setProvider(p.id, { auth })}
                    >
                      {auth === "api-key" ? "BYOK (API key)" : auth === "oauth" ? "OAuth" : "Local"}
                    </button>
                  )}
                </For>
              </div>
              <Show when={cfg().auth === "api-key"}>
                <label class="set-field">
                  <span>api key</span>
                  <input
                    type={reveal() === p.id ? "text" : "password"}
                    placeholder="sk-…"
                    value={cfg().apiKey}
                    onInput={(e) => setProvider(p.id, { apiKey: e.currentTarget.value })}
                  />
                  <button class="btn btn-quiet" onClick={() => setReveal(reveal() === p.id ? null : p.id)}>
                    {reveal() === p.id ? "hide" : "show"}
                  </button>
                </label>
              </Show>
              <Show when={cfg().auth === "oauth"}>
                <div class="set-oauth">
                  <p class="muted small">
                    device flow: the runtime prints a code, you approve it in the browser,
                    the token lands in the keyring. needs a runtime OAuth endpoint.
                  </p>
                  <button class="btn" disabled title="no OAuth endpoint in this runtime yet">
                    Start device flow
                  </button>
                </div>
              </Show>
              <label class="set-field">
                <span>base url</span>
                <input
                  placeholder={
                    cfg().auth === "local" ? "http://localhost:11434" : "https://api.provider.com/v1"
                  }
                  value={cfg().baseUrl}
                  onInput={(e) => setProvider(p.id, { baseUrl: e.currentTarget.value })}
                />
              </label>
            </div>
          );
        }}
      </For>
    </div>
  );
}

export function SettingsModal(props: {
  onClose: () => void;
  initialAgent?: string;
  initialTab?: Tab;
  tg?: () => TgStatus;
  onTgChange?: (s: TgStatus) => void;
  working?: (id: string) => boolean;
}) {
  const [tab, setTab] = createSignal<Tab>(props.initialTab ?? "agents");
  return (
    <div class="modal-scrim" onClick={(e) => { if (e.target === e.currentTarget) props.onClose(); }}>
      <div class="modal" role="dialog" aria-label="Settings">
        <header class="modal-head">
          <h2>Settings</h2>
          <button class="btn btn-quiet" onClick={props.onClose}>close ✕</button>
        </header>
        <div class="modal-body">
          <nav class="set-nav">
            <For each={TABS}>
              {(t) => (
                <button class={`set-nav-item ${tab() === t ? "is-active" : ""}`} onClick={() => setTab(t)}>
                  {TAB_LABEL[t]}
                </button>
              )}
            </For>
          </nav>
          <div class="set-content">
            <Show when={tab() === "agents"}><AgentsTab focus={props.initialAgent} working={props.working} /></Show>
            <Show when={tab() === "avatar"}><AvatarTab /></Show>
            <Show when={tab() === "skills"}><SkillsTab /></Show>
            <Show when={tab() === "app"}><AppTab /></Show>
            <Show when={tab() === "plugins"}><PluginsTab tg={props.tg} onTgChange={props.onTgChange} /></Show>
            <Show when={tab() === "providers"}><ProvidersTab /></Show>
          </div>
        </div>
      </div>
    </div>
  );
}
