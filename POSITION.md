# JEBAT -- the one-page position

Approved 2026-12-06. Step 1 of the revamp order (SITE_REVAMP_BRIEF.md).

**The sentence.**
JEBAT is the self-hosted workstation for running AI agents on your own machines -- your code, your keys, your rules.

**The buyer.**
The developer already running coding agents every day, who likes the agents but doesn't like renting their brain, their code and their workflow from someone else's cloud. Second ring: the team that needs air-gap or on-prem for compliance and currently has no credible option.

**What they'd do instead (the real alternatives).**
Stitch Claude Code or Codex together with their own scripts and a terminal; point a generic chat UI at an API key; or keep a notebook and do it by hand. The status quo -- doing nothing -- is the biggest competitor; the pitch has to beat indecision, not just a named rival.

**What only JEBAT does (attributes -> value).**
- Runs the labs' real agent CLIs on your machine, side by side -> you keep every tool you already use, and they stop fighting for one window.
- One daemon across every linked machine, agents living outside it -> close the app and your agents keep working; restart the daemon and nothing drops.
- MCP in both directions -- server and client -> your IDE, your agents and your tools share one workspace instead of three islands.
- Air-gappable deploy, local models, an E2EE gateway that holds the keys -> your code and your prompts never leave your network unless you send them.
- Persistent memory and sessions in your own SQLite -> the context is yours and survives restarts.

**Proof (one per claim, not all at once).**
One install command that works; a real tmux pane shown doing real work; `jebat deploy` in air-gap mode with no outbound traffic; an MCP client connecting Cursor to the same workspace.

**The category frame.**
"AI agent workstation" -- a category developers already understand (they use Cursor, Claude Code, Codex). JEBAT wins inside it on one axis everyone recognizes but nobody owns: it is *yours*. Not "another coding agent", not a new category that would require selling the problem too.

**What it is not.**
Not an agent or a model of our own; not a chatbot for people talking to people; not a hosted SaaS you upload your repo to.

**The test (the tripwire).**
A stranger, after one screen, should say back: *"It's a coding-agent setup you run yourself, so your code stays on your machines."* If they say "an AI platform" or "like ChatGPT but for developers", it fails, and the revamp stays frozen until the page passes.
