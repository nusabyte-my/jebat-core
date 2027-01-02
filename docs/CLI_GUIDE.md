# JEBAT CLI Guide

JEBAT is a provider-independent coding agent: one console, one tool bus, any
model. This guide covers install, configuration, the interactive console,
one-shot automation, MCP, and upgrades.

Version shown here is **9.3.0** (`jebat --version`). If a command disagrees with
this page, run `jebat <command> --help` — the binary is the authority.

---

## 1. Requirements

- Python **3.11+** with `pip`
- Node.js **18+** (only if you use the npm launcher)
- A model provider for inference (local Ollama is optional, not required)

Do not `pip install jebat`: that PyPI name is an unrelated project.

---

## 2. Install

### npm launcher (recommended)

```bash
# Run without installing
npx @nusabyte/jebat --version
npx @nusabyte/jebat repl

# Or install globally
npm install -g @nusabyte/jebat
jebat repl
```

The launcher provisions its own Python runtime under `$JEBAT_HOME` (default
`~/.local/jebat`) on first use.

### Assisted setup

```bash
npx @nusabyte/jebat setup
npx @nusabyte/jebat setup --dry-run      # preview, changes nothing
npx @nusabyte/jebat setup --yes          # no prompts (CI)
npx @nusabyte/jebat setup --ide=cursor,vscode
```

Detects Python and installed IDEs, shows a plan, and asks before each step.

### Install script

```bash
curl -fsSL https://raw.githubusercontent.com/nusabyte-my/jebat-core/main/install.sh | bash
```

Profiles: `--cli` (default), `--desktop`, `--mcp`, `--all`, `--ide=kiro`.

### From source

```bash
git clone https://github.com/nusabyte-my/jebat-core.git
cd jebat-core
python -m pip install -e .
python -m pytest tests -q
```

### Upgrade

```bash
npm install -g @nusabyte/jebat@latest
```

---

## 3. First run

```bash
jebat provider add     # configure a provider (wizard)
jebat repl             # start the interactive console
```

State lives in `~/.jebat/`:

| Path | Contents |
|------|----------|
| `~/.jebat/jebat-cli-providers.json` | providers + active selection |
| `~/.jebat/sessions/` | saved sessions |
| `~/.jebat/memory.json` | stored memory |
| `~/.jebat/config.yaml` | model roles (`roles:` key) |

Use `--profile NAME` to isolate all of it under
`~/.jebat/profiles/<name>/` (sets `HOME` for the process).

---

## 4. The interactive console

Start with `jebat repl` (or bare `jebat`).

The session header shows the active agent, model and provider. Click the
agent name or press **F4** between turns. Type to filter, move with **↑/↓**
and press **Enter** to switch. The conversation, unsent text, loaded skills
and model stay in place. **Esc** closes the picker.

Choose **Create agent** or run `/agent new`. Name the agent, describe its
job, choose tool access and review the settings. **Esc** goes back one step.
**Save and switch** stores the profile under `~/.jebat/chat-agents/` and
activates it in this chat. Profiles store instructions as plain text, so
leave out credentials. A new chat starts with Code. Use `/agent list` to
find saved names and `/agent <name>` to switch directly.

New agents default to reading, listing and searching files. **Chat only**
disables tool calls, **Edit files** adds file writes without a shell, and
**Session tools** uses the session's original permissions. These choices
limit model tool calls, not commands you enter yourself. Switching does not
launch a subagent.

The default interactive console fills the terminal. The composer stays at the
bottom as you resize it. Scroll with the wheel or **Page Up/Down** and press
**Ctrl+End** to return to live chat. The console keeps the last 1,000 transcript
lines and tool cards. Hold **Shift** to select text in terminals that support it.
`/banner compact` switches back to inline prompts.

`/menu` opens a keyboard picker. Use **↑/↓** to select, **←/→** to jump
between sections, or type to filter. **Enter** opens a read-only view or
puts a command in the composer for editing. **Esc** backs out. Click a panel
heading for details or use these shortcuts:

| Shortcut | View |
|---|---|
| Ctrl+K | Search commands, workspace files, skills and recent sessions |
| F1 | Search keyboard shortcuts |
| Ctrl+Space | Next actions and AutoSkill preview, or complete a command or file |
| Ctrl+R / Ctrl+T or Alt+T | Conversation history / tasks |
| Ctrl+G or Alt+D | Session edits, individual hunks and Git changes |
| Alt+Q | Queue and saved drafts. Enter returns an item to the composer, Ctrl+↑/↓ moves it, Delete removes it |
| Alt+Enter / Ctrl+Y | Insert a newline / copy the last reply to the system clipboard |
| F2 | Preview long pastes. The full text is sent with your message, not run as a command |
| Alt+F | Fork while keeping the current draft |
| Alt+S / Alt+M | Skills / MCP servers |
| Alt+A | Pendekar: inspect agent output, **X** then **Enter** to stop a worker |
| Alt+I / Alt+W | Model rates, capabilities and context / Workspace Pulse |
| Alt+R | Mimpi Recall: see why a memory was included, **E** to correct or **X** then Enter to forget |
| Alt+P / Alt+L | Pencak Live phases / session timeline |
| Alt+U | Numbered research sources and previews |

In search or skills, **Ctrl+F** pins or unpins a command or skill. Pinned
items appear first in completions and in `/favorites`. Click a file reference
to preview it. Press **O** to open the line in VS Code Insiders.

Click a numbered research source to read the returned excerpt without opening
an external website. In `/sources` and `/timeline`, filter by typing, press
**Enter** for details and use **←/→** to move between entries.

After an edit, click the hunk number to inspect it, **Keep** to accept it,
or **Reject** and then **Confirm reject** to restore just that hunk.
The card is a record of the original edit. The review actions apply to the
remaining session changes for that file. They don't stage anything.

In `/review`, open a session edit or hunk with **Enter**. **A** keeps it without
staging; **R** then **Enter** restores the pre-edit contents and saves a
backup under `~/.jebat/rejected/`. JEBAT refuses to overwrite subsequent
edits. Other Git changes are read-only. Pulse reports observed commands
and active jobs, not a background test run.

Use `/decision <text>` to pin a decision across compaction. At 70% of a
known context window the sidebar suggests `/compact`. If a session is
interrupted, `/recover` restores its saved chat and puts unfinished input in
the composer for review. It does not replay tools. Ghost sessions and
sessions without persistence skip recovery.

The right panel stays beside the prompt and replies. It shows loaded skills
and MCP servers from `~/.jebat/config.yaml` (or `JEBAT_MCP_CONFIG`). The
sidebar summarizes healthy servers and shows failures first. **Alt+M**
opens the full inventory. The home screen highlights unfinished tasks,
changed files and recent failed checks for the workspace.
Disabled servers are marked and never started. On small
terminals, the lists appear below the welcome line instead. Use `/banner compact`
to use the compact layout or `/banner auto` to restore it. **Ctrl+B** toggles
the panel without changing your draft. Context is an estimate of prompt text
in tokens. The meter shows a percentage only for known model windows.

During a turn, the activity view shows the current request, tool calls,
elapsed time, and completed calls out of the batch. Coding, research, and
Git calls show a bordered preview by default. File edits show a numbered
diff, web searches show sources, and long shell output shows the last lines.
Running terminal calls show output as it arrives. Other tools may return
their results only when they finish.

Click a card header to reveal omitted lines or fold an open card. **Ctrl+O**
does the same for the latest card, or expands live output during a command.
Use **PgUp/PgDn** to scroll and **Ctrl+End** to follow new output. `/tool open`
opens the tool log. Choose `/details full`, `/details compact` (one line), or
`/details preview` for new cards. Failures open in every mode. Preview mode
keeps four recent successful previews open. `/autofold off` leaves them open.
If successful calls are hidden, use `/focus off`. Card mode, automatic folding,
focus, sidebar visibility, motion and round budget are saved in the profile.
`JEBAT_REDUCED_MOTION=1` overrides animations without changing the saved choice.

JEBAT shows public progress updates, the current operation, file and line when
known, plus the active task and remaining count. Test counters reflect runner
output as it arrives; a buffered runner may only report final counts.

For a fullscreen commit, stage only the intended files with `!git add -- path`.
Use `/commit MESSAGE` to review the staged paths, edit the message or cancel.
A changed index requires another review. The interactive auto-commit option also
requires staged files and confirmation. No files are automatically staged there.

Tool approvals open below the conversation, with your draft and sidebar still
visible. `file_patch` shows the proposed replacement as a diff. Scroll the
preview with the wheel or **PgUp/PgDn**. Review the command and arguments,
use **←/→** or **Y/N**, then press **Enter**. **Esc** denies. Edit cards
show the affected line numbers with `+` for additions and `-` for deletions.
A follow-up draft stays in the composer across tool calls until you send it.
Choose **Inspect** for arguments or **Session · exact call** to approve the
same tool, arguments and working directory until exit. File replacements
also require the same original contents. Separate safety checks still apply.

Use **Alt+P** to inspect timings and output. `/report` separates completed
operations, observed checks, skipped actions and blockers. `/cost` groups
chat usage by provider and model. Prices are estimates, not charges.
`/context` estimates the space used by the latest request, including skill
bodies, file attachments, memory and tool exchanges.

- **Ctrl+Z** in the idle composer, or `/undo-edit`, asks before restoring
  one tracked edit. JEBAT keeps the most recent 20 edits and refuses to
  overwrite a file changed outside the edit. `/undo` still rolls back a checkpoint.
- `/focus` hides successful calls, not errors. `/focus off` restores the cards.
- `/failure` explains the last failed tool. `/retry` prepares an editable
  recovery request. Review it and press Enter to send; nothing runs automatically.
- `/handoff` previews the request, outstanding tasks, decisions, edits and
  latest test. Switching model or provider attaches this summary to the next request.
- `/pin Prefer pytest for Python tests` saves a personal instruction across
  sessions in the current profile. `/pin` lists instructions, `/pin --remove 1`
  removes one, and `/pin --clear` removes all. Pins are plain text sent to the
  model when memory is enabled outside ghost mode. Use `/secret` for secrets.
- `/rounds` shows the interactive allowance (120 model requests by default).
  `/rounds 200` saves a new limit (1–500). More requests may cost
  more. Three consecutive failures of the same tool batch pause work early.
  Use `/more` or type `continue` to resume the paused request with recent
  tool results in this session. `/continue` still loads a saved session.

### Personal settings and local secrets

- `/name Sam` changes your chat label and tells the model how to address
  you. `/name` checks the profile and `/name --clear` forgets the preference.
  The `preferred_name` tool asks before saving or clearing a name.
- `/secret set LABEL` opens a masked prompt. Enter the value there, never
  in the command. The first save asks for a new passphrase. Keep it safe:
  there is no recovery. `/secret list` lists labels, `/secret show LABEL`
  reveals a value on your terminal until Enter, and `/secret delete LABEL`
  asks before deleting. Anyone recording your terminal can see a reveal.
  The local vault (`~/.jebat/local-secrets.enc`) is separate from provider
  keys and hosted vaults. JEBAT does not send vault contents to the model.
- `/find KEYWORDS` ranks project source by matching words in lines and
  paths. Scores are keyword coverage, not probabilities. A partial scan
  means the search reached a file or size limit. Select a `path:line` to
  inspect it. The model can search with `find_code` and use `todo` in
  unrestricted chat to track steps. It can update only tasks it created
  in the current session.


**First launch.** Choose a local or hosted model, decide when JEBAT should
load skills and ask for parallel work, then choose a first step. Esc skips
setup. Replay with `/onboard`, or set `JEBAT_NO_ONBOARDING=1` to bypass it.

With an empty composer, **Left/Right** selects a suggestion, **Enter** opens
it and **Esc** hides the row. Suggestions that send a task or commit changes
only fill the draft. `/changelog` links to relevant commands. `/motion off`
or `JEBAT_REDUCED_MOTION=1` stops the animation without hiding progress.

- `/skill why` explains loaded skills. `/autoskill on|ask|off` controls matching
  before file expansion. `/unskill NAME` excludes a skill until manually reloaded.
  **Ctrl+O** opens the skill card; use **PgUp/PgDn** to read more.
- `/todo add TEXT`, `/todo start ID`, `/todo done ID` and `/todo reopen ID`
  update the task tree. `/unfinished` lists open tasks across sessions.
- `/autoswarm ask --max 3 --budget 50k` offers read-only parallel analysis for
  independent requests such as `Review routes; explain caching`. `on` skips
  the offer, `off` disables it. Budgets are divided among agents with an
  estimated input reserve; provider token accounting may vary. **Alt+A**
  expands the agent rows. `/swarm board`, `/swarm results` and `/stop [id]`
  inspect or cancel a run. Automation overrides last for this session.
  For explicit dependencies use `/swarm --parallel Review @app.py; after:t1 Review @test_app.py`.
  The second assignment waits for a successful first job. `@` labels file
  assignments, not access restrictions. Waiting jobs can also be cancelled.

### Finish a word

After three letters, a muted ending may appear at the cursor. Press **Tab**
or click **Tab complete** to insert just that ending. Keep typing to ignore
it. This uses recent words from your messages and a local vocabulary, with
no model calls. **Enter** sends only the text you accepted or typed.

### Command palette

Type `/` to see commands and descriptions immediately. Keep typing to filter,
move with **Up/Down** or **Tab**, then press **Enter** to run the command.
**Escape** dismisses suggestions. Type `/skill` to see available skills, or
`/skill:part` to filter by name. **Tab** fills the name and **Enter** loads
it. Submitting `/skill` without a name opens the searchable picker.
For the full searchable palette, press **Ctrl+P** or submit `/` by itself.

### Input forms

| Form | Effect |
|------|--------|
| `@FILE` | attach file content to the prompt (fuzzy, gitignore-aware) |
| `!COMMAND` | run a shell command inline; output joins the context |
| `"""` | enter multi-line input mode |
| `/editor` | open `$EDITOR` for a multi-line prompt |
| Ctrl+O | expand or fold the latest tool card |
| Ctrl+P | open the command palette at the prompt |
| Ctrl+C | cancel a running turn; at the prompt, save and close |
| Ctrl+D | save and exit |

### Slash commands

Run `/help` for the live list. The common ones:

| Command | Purpose |
|---------|---------|
| `/help` | show all commands |
| `/plan` | toggle plan-before-execution |
| `/agent` | switch chat agents or create a new one |
| `/mode` | switch operating mode |
| `/provider` | pick a provider; `add`/`remove`/`test`/`<id>` |
| `/model` | pick a provider, then a model |
| `/skills` | pick a skill and load it |
| `/unskill [name]` | unload a skill from this session without deleting its files |
| `load jebat` or `/load-jebat` | show startup status, reconnect if needed and load the installed `jebat-harness` or `jebat` skill if present |
| `/changelog` | read the current release notes |
| `/mcp` | list all configured MCP servers, including disabled ones |
| `/mcp check [server]` | initialize one or all enabled servers and validate their tool catalogs |
| `/update` | review unavailable tools, failed servers and upgrade instructions; `/update check` rechecks discovery |
| `/agents` | list specialist delegation profiles |
| `/delegate PROFILE:TASK` | delegate a focused task |
| `/swarm TASK` | auto-orchestrate a task |
| `/tool list` | discover shared tools |
| `/yolo [on\|off]` | control automatic tool approvals |
| `/diff` | inspect repository changes |
| `/commit [MESSAGE]` | review staged files, edit the message and confirm |
| `/resume` | restore a saved conversation, with this branch and project first |
| `/fork` | save the original conversation and keep working on a copy |
| `/rewind` | preview and confirm removal of chat turns, without changing files |
| `/compact` | compact conversation context |
| `/clear` | wipe the conversation (asks first) |
| `/ctx` | show context per turn (`sent → spent` + growth) |
| `/status` | show agent, desktop and provider state |
| `/themes`, `/skin` | pick a theme with a live role preview |
| `/exit` | save when enabled and exit |

Plan mode shows the plan before running: approve, edit it in `$EDITOR`, or
cancel. `--plan` on the command line does the same for one-shot runs.

### Sub-agent context

`/delegate` and `/swarm` children inherit the parent's last 8 turns, so
"review that fix" has something to refer to. History is copied, not shared.

---

## 5. Providers and models

### Configure

```bash
jebat provider add                 # wizard
jebat provider list                # show all, active marked with *
jebat provider use <id>            # switch active
jebat provider test                # probe every endpoint
jebat provider remove              # remove one
```

Note: `provider` subcommands end by starting the console, so for scripting use
`jebat provider list </dev/null` or drive the registry from Python.

Built-in provider kinds include Ollama, OpenAI, Anthropic, Gemini, GitHub
Models, OpenRouter, Groq, Cerebras, Mistral, Together, DeepSeek, xAI,
Cloudflare AI, SambaNova, Novita, Z.AI, Fireworks, Perplexity, DeepInfra, plus
custom OpenAI-compatible gateways (`openai-compat`, `omp`, `opencode_go`,
`opencode_zen`, `zenmux`, `tokerrouter`, `agent_router`, `rootsys_cloud`,
`osiris`).

Credentials can come from an environment variable or JEBAT's auth store instead
of being embedded in the config file. Prefer environment variables in CI and on
shared machines.

### Models

```bash
jebat model                 # list the active provider's models
jebat model <model-name>    # set the active model
```

Inside the console, `/model` walks provider → model, and `/model list` prints
the full overview.

### Model roles

```bash
jebat --set-role default=openai/gpt-5
jebat --set-role smol=groq/llama-3.3-70b-versatile
```

Roles: `default`, `smol`, `slow`, `plan`, `vision`, `task`, `advisor`.
Override per run with `--role NAME`, `--smol`, `--slow`, `--plan-model`,
`--vision`, `--task`, `--advisor`.

---

## 6. One-shot and automation

```bash
jebat code "Review the CLI dispatch flow"
jebat chat "What is a monad?"
jebat agent "audit all API endpoints in src/services"

# Explicit provider/model
jebat --provider openai --model gpt-4.1 code "Review this repository"

# Plan before executing
jebat --plan code "Refactor the command dispatcher"

# Resume work
jebat --continue
jebat --session SESSION_ID
```

`code` and `agent` are aliases; `chat` is tool-less.

A one-shot `code` run drops into the REPL afterward **only** when both stdin
and stdout are a real terminal. Piped or redirected runs (and `chat`, and
`-p`) print the answer and exit — a redirect means you wanted the answer, not
a session.

### Machine output

```bash
jebat -p "Summarize this repo" --mode json
jebat tool list --json
jebat tool call file_tree --args '{"path":".","depth":1}' --json
```

`--mode json` emits one JSON object on stdout; no banner, spinner or ANSI.

### Flags

| Flag | Meaning |
|------|---------|
| `-p`, `--print` | non-interactive: run the prompt and exit |
| `--mode {text,json,rpc,rpc-ui,acp}` | output mode |
| `--quiet` | suppress banner, spinner and panels |
| `--provider NAME`, `--model NAME` | override for this run |
| `--profile NAME` | isolated profile dir |
| `--cwd PATH` | working directory to start in |
| `-c`, `--continue [ID]` | continue the previous session |
| `-s`, `--session [ID]` | resume a session by id |
| `--thinking {off,minimal,low,medium,high,xhigh,max,auto}` | thinking level |
| `--no-tools`, `--tools a,b` | disable / allowlist tools |
| `--no-skills`, `--skills 'git-*'` | skill discovery |
| `--no-session` | don't persist this session |
| `--yolo` | auto-approve tool calls |
| `--plan` | plan before executing |
| `--verbose`, `--ghost` | verbose / silent execution |
| `--auto-commit` | Git commit after file changes |
| `--export PATH` | write a markdown transcript and exit |
| `-e/--extension PATH`, `--hook PATH` | load extensions/hooks |
| `--no-extensions` | disable extension discovery |
| `--version`, `--set-role ROLE=MODEL` | version / persist a role |

Keep staged approvals on for untrusted repositories and production systems.
Remote providers receive the prompts and context sent to them; local execution
does not imply that inference is local.

---

## 7. Tools and workflows

```bash
jebat tool list                       # discover shared tools
jebat tool call <name> --args '{}'    # invoke one
jebat workflow list                   # operator playbooks
jebat workflow show plan-act-verify-remember
```

Playbooks include `plan-act-verify-remember`, `workflow-audit`,
`quickwin-triage`, `spec-to-ship`, `release-readiness`, `incident-response`,
`dependency-upgrade` and `automation-readiness`.

---

## 8. Agentix, learning and the wiki

```bash
jebat agentix templates              # specialist catalog
jebat agentix create NAME --from SPEC
jebat agentix build NAME
jebat agentix run NAME "task text"
jebat agentix status
jebat agentix runs                   # list recorded runs
jebat agentix team run               # declared specialist pipeline
jebat agentix doctor                 # registry/build/budget health

jebat learning analyze               # project evidence
jebat learning dream --dry-run       # consolidate, shows what changes
jebat learning advise                # cited, deterministic; no model calls
jebat learning status
jebat learning search QUERY

jebat wiki lint                      # orphans, broken links, stale pages
jebat wiki search QUERY
jebat wiki list
```

---

## 9. MCP (IDE integration)

```bash
jebat mcp ide-config                 # print config templates
jebat mcp pair                       # detect IDEs and merge registration
jebat mcp pair --ide kiro
jebat mcp pair --list                # inspect without changing files
jebat mcp serve --transport stdio    # run the local stdio server
```

Pairing preserves other settings and MCP servers and backs up existing JSON.
Restart/reconnect the IDE afterward.

See [`MCP.md`](../MCP.md) for client configuration and transport security.

---

## 10. Worktrees, sessions and bots

```bash
jebat workbench worktree             # parallel git worktrees
jebat workbench orchestrate          # coordinator → parallel workers
jebat workbench merge                # land worktrees one at a time
jebat workbench session              # shared conversations across surfaces
jebat workbench bot                  # SOUL/MEMORY bots
```

---

## 10.5 Remote control: pair + service

```bash
jebat service install --start     # systemd --user unit, binds 127.0.0.1 only
jebat pair --tailscale            # prints https://<magicdns>/webui/?pair=<code>
jebat pair --no-tailscale         # http://127.0.0.1:8787/webui/?pair=<code>
jebat service status | logs | restart | stop | uninstall
```

WebUI control plane endpoints (all behind the API key): threads
(`PATCH /webui/api/threads/<id>` for title/cwd/model/pin/archive,
`GET /webui/api/threads/<id>/diff`, `POST .../commit|pr|rollback`,
`GET|POST .../bundle` for AGENTS.md + tool policy), approvals
(`GET /webui/api/approvals`, `POST .../approvals/<id>`), workbench
(`GET /webui/api/workbench`, `GET|POST /webui/api/jobs`), hosts
(`/webui/api/hosts` + probe), governance ledger (`GET /webui/api/governance`),
A2A audit (`GET /webui/api/a2a/audit`, `/a2a/harnesses`).

`pair` mints a single-use code (default 300 s) that the browser exchanges at
`POST /webui/api/pair/exchange` for the server API key. The key stays in
`sessionStorage`; the `pair=` query is stripped from the address bar. The
key and code are never printed by default (`--show-key` / `--json` are
explicit). See `docs/REMOTE-WORK.md` for the Tailscale and `/srv/rog` mount
runbook.

---

## 11. Governed missions

```bash
jebat harness run --task "ship the fix"
jebat harness status
jebat harness verify                 # walk the evidence ledger hash chain
jebat harness trace --id ID
jebat harness runs
jebat harness export --id ID
jebat harness fork --id ID --dest PATH
jebat harness stream --task "..."
jebat harness mcp                    # probe the jebat.online tool plane
jebat harness serve --port 8765
```

`jebat warkah` exposes the same loop as a daemon (`serve`, `status`, `runs`,
`run`, `trace`, `pair`, `tg-pair`).

---

## 12. State and diagnostics

```bash
jebat status                         # providers, solutions, sessions
jebat doctor                         # registry/build/budget health
jebat doctor --fix                   # prune dangling registry entries
jebat --version
```

`jebat init [--dir PATH] [--force]` scans the workspace and writes `AGENTS.md`
(backs up an existing one first). It is a workspace command, not a prompt.

---

## 13. Profiles and isolation

```bash
jebat --profile work repl
```

Isolates providers, sessions, memory, checkpoints and caches under
`~/.jebat/profiles/work/`. Useful for separating personal and client work.

---

## 14. Extension and hooks

```bash
jebat -e ./extensions repl
jebat --hook ./hooks/audit.py code "..."
```

Extensions register slash commands; `--no-extensions` disables discovery.
Hooks run around tool calls.

---

## 15. Troubleshooting

| Symptom | Fix |
|---------|-----|
| `No provider configured` | `jebat provider add` |
| `401` from a provider | check the API key or env var |
| `unrecognized arguments: --fix` | upgrade: subcommand flags were fixed in 9.2.0+ |
| `sync is not available in this build` | `jebat sync` is not shipped in this build |
| Provider models list empty | the endpoint has no `/models`; set one with `jebat model <name>` |
| Session won't resume | `jebat --continue` prints the reason; check `~/.jebat/sessions/` |

Run `jebat --help` for the global parser, `jebat <command> --help` for a
subcommand, and `/help` inside the console.

---

## 16. Related docs

- [Custom providers](CUSTOM_PROVIDERS.md)
- [MCP integration](../MCP.md)
- [Workflows](JEBAT_WORKFLOWS.md)
- [Workbench](WORKBENCH.md)
- [Remote work runbook](REMOTE-WORK.md)
- [Harness](HARNESS.md)
- [CLI package guide](../jebat_cli_new/README.md)

### Startup loading

Each interactive start checks for updates in the background. **What's new**
shows the installed release, update status and a CLI highlight. `/changelog`
shows CLI changes first. Type `/changelog ` to pick a section or use
`/changelog all` for the full release. The
composer shows the mode, model, provider and keyboard shortcuts. Set
`JEBAT_NO_UPDATE_CHECK=1` to skip automatic checks. `jebat load-jebat` runs
an explicit check. Checks use GitHub releases, then npm, and label offline
results from `~/.jebat/latest-release.json`. No update is installed automatically.

The console starts `jebat-mcp`, initializes MCP and discovers its tools without
calling any. A configured `jebat-mcp` or `jebat` entry takes precedence, including
`enabled: false` to opt out. Otherwise JEBAT uses its own local stdio server,
with approval required for tool calls. The connection closes when you exit.
If a local `jebat` or `jebat-mcp` HTTP server refuses the connection, the
console uses the bundled stdio server under the same name for that session.
Tool calls require approval. The next launch tries HTTP again. This applies
only to plain `http://127.0.0.1:PORT/mcp` endpoints (also `localhost` and
`[::1]`), without credentials or custom transport options. Set
`allow_stdio_fallback: false` on the entry to require HTTP.

At startup JEBAT also checks local tool definitions and handlers, and probes
the catalogs of other enabled MCP servers in the background, four at a time.
This starts configured local commands and connects to configured remote
servers. Only enable trusted servers. These probes close after discovery;
a tool count means discovery succeeded, not that every operation was run.
If discovery fails, use `/update` to see what needs attention. JEBAT never
installs updates or changes server settings during these checks.

Auto-Mimpi runs in the background when five sessions have accumulated and
the last successful cycle was at least 24 hours ago. You can type immediately
or exit while it finishes. `/status` shows the job state and log path. `/dream`
runs consolidation manually unless this session already has a cycle running.


## 9.3 quick wins

| Command | Effect |
|---|---|
| `/context` | token breakdown of the context window, window % from the catalog |
| `/compact [focus]` | compact now with a focus; `AGENTS.md` and `MEMORY.md` are re-read after |
| `/remember [type] <fact>` | append to the project `MEMORY.md` (user/feedback/project/reference) |
| `/memory` | show `MEMORY.md` plus recall stats |
| `/swarm <task> [--budget 50k] [--parallel]` | fan subtasks out to parallel background jobs; `status`/`board`/`stop` |
| `/stop [id]` | cancel the running swarm (or one task) |
| `jebat quickstart` | guided first run; `--json` for machines |
| `jebat status --json` / `jebat doctor --json` | one-line output with `error.code` + `fix` |
| `jebat service install|start|stop|restart|status --json` | structured systemd unit control |
| `jebat pair --json` | pairing URL/code as JSON; failures carry `code` + `fix` |

While a turn runs the prompt stays alive: `Enter` queues the next message, `Esc`
interrupts. The status row shows the active tool with a progress bar. Tools that
run in a pty (`job_start(pty=True)`) stream output and accept `job_write`.


### Game dev tooling and cybersecurity quick menus

| Command | Effect |
|---|---|
| `/menu` | browse shortcuts with arrow keys, type to filter, Enter to select |
| `/studio build <prompt> [out]` | prompt → GameSpec → engine project → headless playtest (or Godot structural check) |
| `/studio spec <prompt>` | compile a prompt to a validated GameSpec |
| `/studio ideas <prompt>` | seeded game ideas |
| `/studio character <prompt>` / `/studio npc <prompt>` | seeded character / NPC specs |
| `/studio balance <prompt>` | seeded progression simulation |
| `/studio audit <prompt>` | design audit of a GameSpec |
| `/studio godot <prompt> <out>` | write a Godot project |
| `/studio export <dir> [out]` | audit + hash + release archive |
| `/studio playtest <dir>` | replay a built web project headlessly |
| `/cyber scan|orchestrate|subs|dns|headers|ssl|cve|secrets|sbom|shodan|breach <target>` | cybersecurity toolkit (confirm-gated) |

One-shot CLI: `jebat studio build "a space shooter" out/`, `jebat cyber cve CVE-2026` (same code as the REPL commands); `jebat studio --help` / `jebat cyber` print the menu.


### Per-user vaults (vault.jebat.online)

The JEBAT Vault PWA is multi-tenant: every user gets their own token, their own
boards file and their own slice of the shared wiki (notes tagged `vault:<name>`).
The default vault token is the admin and keeps the legacy behaviour.

| Command | Effect |
|---|---|
| `jebat vault new <name>` | create a user vault; prints the entry URL and the user token (shown once) |
| `jebat vault list` | list user vaults on the host |
| `jebat vault del <name>` | remove a user vault (its token stops working) |
| `jebat vault url` | print the entry URL |

The admin token comes from `JEBAT_VAULT_TOKEN` or `~/.jebat/vault-token`
(the vault host's own `data/token.txt`). The tenant API is
`GET|POST /api/tenants` and `DELETE /api/tenants/{name}`, admin-only; each
tenant signs in with `POST /api/auth {"token"}` and gets a scoped cookie.
