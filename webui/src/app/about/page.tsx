"use client"

// Read-only orientation page: what JEBAT is, what each surface does, which
// commands exist. Mirrors README.md; no network, no state.

import * as React from "react"
import Link from "next/link"

const SURFACES = [
  ["Chat", "/dashboard/chat", "Conversations with the agent: threads, approvals, diff/commit/PR."],
  ["Agents", "/dashboard/agents", "Subagents the agent can hand work to."],
  ["Missions", "/dashboard/missions", "Long-running goals with a plan and checkpoints."],
  ["Memories", "/dashboard/memories", "Eternal memory layers, recall stats."],
  ["Channels", "/dashboard/channels", "Telegram / WhatsApp / ntfy bridges."],
  ["Workbench", "/webui/workbench", "Parallel worktrees, runs, merge queue, background jobs."],
  ["Approvals", "/webui/approvals", "One inbox for tool calls, MCP safety gates and the pentest queue."],
  ["Governance", "/webui/governance", "The hash-chained harness ledger, verified live."],
  ["Studio", "/webui/studio", "Game dev tooling: prompt -> GameSpec -> Phaser/Godot project -> playtest, sprites, art bible."],
  ["Cyber", "/webui/cyber", "Cybersecurity quick menu: scan, subs, dns, headers, ssl, cve, secrets, sbom, shodan, breach."],
  ["Settings", "/dashboard/settings", "Providers, models, safety tiers."],
] as const

const COMMANDS = [
  ["jebat", "interactive REPL (same as `jebat repl`)"],
  ["jebat quickstart", "guided first run: provider, model, profile, prompt"],
  ["jebat chat \"...\"", "one-shot answer"],
  ["jebat code \"...\"", "one-shot coding task (delegates to installed CLIs)"],
  ["jebat service install --start", "keep this WebUI alive as a systemd --user unit"],
  ["jebat pair --tailscale", "print a single-use pairing URL for your tailnet"],
  ["jebat mcp serve", "serve JEBAT's tools over MCP (stdio or HTTP)"],
  ["jebat doctor", "registry / build / budget checks (--json for agents)"],
  ["jebat status --json", "one-line machine-readable status"],
  ["jebat studio build \"...\"", "game dev: prompt -> project -> playtest"],
  ["jebat cyber cve CVE-2026", "cybersecurity quick menu"],
  ["jebat vault new <name>", "create a per-user vault on vault.jebat.online"],
  ["jebat menu", "the quick menu (game dev, cyber, swarm, memory)"],
] as const

const SLASH = [
  ["/context", "token breakdown of the context window"],
  ["/compact [focus]", "compact now; AGENTS.md and MEMORY.md are reloaded"],
  ["/remember [type] <fact>", "write to MEMORY.md (user/feedback/project/reference)"],
  ["/swarm <task> [--budget 50k]", "fan subtasks out to parallel background jobs"],
  ["/swarm status", "live swarm board"],
  ["/stop", "cancel the running swarm"],
  ["/safety auto|confirm|dangerous", "switch the approval tier"],
  ["/help", "grouped command reference"],
  ["/menu", "quick menu: game dev, cyber, swarm, context/memory"],
  ["/studio <verb>", "game dev tooling (build, spec, sprites, godot, export, ...)"],
  ["/cyber <verb> <target>", "cybersecurity tools (scan, cve, secrets, pend, ...)"],
] as const

function Code({ children }: { children: React.ReactNode }) {
  return (
    <code className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-xs text-zinc-200">
      {children}
    </code>
  )
}

export default function AboutPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-10 py-6">
      <header className="space-y-3">
        <h1 className="font-display text-3xl font-semibold tracking-tight">About JEBAT</h1>
        <p className="text-sm leading-relaxed text-zinc-400">
          A self-hosted agent workstation: one daemon, persistent memory, an MCP server and client,
          and this WebUI. Every tool call is classified before it runs; confirm and dangerous calls
          wait for a person, and with nobody there they are refused. Harness runs are written to a
          hash-chained ledger you can verify.
        </p>
      </header>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Surfaces</h2>
        <ul className="divide-y divide-zinc-900 rounded-lg border border-zinc-800">
          {SURFACES.map(([name, href, what]) => (
            <li key={name} className="flex items-start justify-between gap-4 px-4 py-2.5 text-sm">
              <div>
                <Link href={href} className="font-medium text-zinc-100 hover:underline">
                  {name}
                </Link>
                <p className="text-xs text-zinc-500">{what}</p>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">CLI</h2>
        <ul className="space-y-1.5 text-sm">
          {COMMANDS.map(([cmd, what]) => (
            <li key={cmd} className="flex items-baseline gap-3">
              <Code>{cmd}</Code>
              <span className="text-zinc-500">{what}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">In the REPL</h2>
        <ul className="space-y-1.5 text-sm">
          {SLASH.map(([cmd, what]) => (
            <li key={cmd} className="flex items-baseline gap-3">
              <Code>{cmd}</Code>
              <span className="text-zinc-500">{what}</span>
            </li>
          ))}
        </ul>
      </section>

      <footer className="text-xs text-zinc-500">
        Full documentation lives in <Code>docs/</Code> and{" "}
        <a className="underline" href="https://jebat.online/docs">
          jebat.online/docs
        </a>
        .
      </footer>
    </div>
  )
}
