"""SEO long-tail pages: /vs/* comparisons, /learn/* explainers, /use/* use cases.

Each is a real page built in the site shell, with its own canonical URL, its own
JSON-LD (Article + BreadcrumbList; FAQPage where a page carries questions) and
a sitemap entry. Facts come from the pages already on the site (proof.html,
harness.html, the gate and the CLI tour); nothing here claims a feature that is
not shipped.
"""

from __future__ import annotations

import json
import re
from html import escape

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import build as site  # the shell, tree, footer, jsonld helpers

# id -> (path, title, description, h1, body html, keywords)
PAGES = [
    # ------------------------------------------------------------------ /vs/
    ("vs-claude-code", "vs/claude-code.html",
     "JEBAT vs Claude Code: governance and self-hosting",
     "How JEBAT differs from Claude Code: a self-hosted agent runtime with a tool-call approval gate, a hash-chained harness ledger and any model provider.",
     "JEBAT vs Claude Code",
     """<p class="lead">Claude Code is Anthropic's agent CLI for your terminal. JEBAT is a self-hosted agent runtime: it classifies every tool call before it runs, asks a person for risky ones, and records harness runs in a hash-chained ledger. The two are not the same product; this page is about where they overlap and where they differ.</p>
<section id="overlap" data-file="vs/claude-code/overlap.md">
<h2>What both do.</h2>
<ul>
<li>A terminal agent that reads, edits and runs code with your permissions.</li>
<li>MCP tool use: both speak the Model Context Protocol.</li>
<li>An approval step for risky actions (Claude Code's permission prompts, JEBAT's gate).</li>
</ul>
</section>
<section id="difference" data-file="vs/claude-code/difference.md">
<h2>Where JEBAT differs.</h2>
<ul>
<li><strong>Self-hosted loop.</strong> The agent loop runs on your machine against any provider you configure — a local llama.cpp or Ollama endpoint, or your own API key.</li>
<li><strong>Gate before the call.</strong> Every shell command is classified by content, not by the tool name: <code>curl ... | bash</code>, <code>sudo rm</code>, <code>rm -rf /</code> are dangerous; <code>rm</code>, <code>dd</code>, <code>chmod</code>, <code>sudo</code>, <code>mkfs</code> mark confirm. With nobody at the prompt, the call is refused.</li>
<li><strong>Hash-chained ledger.</strong> Harness runs record SHA-256 hashes of input and output plus the previous record's hash, so <code>verify</code> reports where a chain was edited.</li>
<li><strong>MCP server allowlist.</strong> JEBAT can be the MCP server your IDE calls: <code>JEBAT_MCP_TOOLS_ALLOW</code> narrows 169 tools, and confirm/dangerous tools answer <code>approval_required</code> over MCP.</li>
<li><strong>Parallel swarm.</strong> <code>/swarm "a; b; c" --budget 50k</code> runs independent subtasks as background jobs with a live board and a token budget.</li>
</ul>
</section>
<section id="choose" data-file="vs/claude-code/choose.md">
<h2>Which to choose.</h2>
<p>If you want a polished terminal agent backed by Anthropic's models, use Claude Code. If you want the loop on your own hardware with a visible gate and a verifiable ledger — or you want to put a governed MCP server in front of the agent you already use — start with JEBAT: <a href="../../install.html">install</a>, or read <a href="../../proof.html">proof</a> for the tool-call path.</p>
</section>""",
     ["claude code alternative", "self-hosted claude code", "agent approval gate"]),

    ("vs-codex-cli", "vs/codex-cli.html",
     "JEBAT vs Codex CLI: self-hosted agent with an approval gate",
     "How JEBAT compares with OpenAI's Codex CLI: local provider, tool-call classification before execution, hash-chained ledger and parallel background agents.",
     "JEBAT vs Codex CLI",
     """<p class="lead">Codex CLI is OpenAI's terminal coding agent. JEBAT is a self-hosted agent runtime with the same terminal loop, plus a gate that classifies every tool call before it runs and a ledger that records what happened. This page lists the differences that matter for governance.</p>
<section id="overlap" data-file="vs/codex-cli/overlap.md">
<h2>What both do.</h2>
<ul>
<li>Run in the terminal next to your repository.</li>
<li>Read and write files, run commands, call tools.</li>
<li>Speak MCP in both directions.</li>
</ul>
</section>
<section id="difference" data-file="vs/codex-cli/difference.md">
<h2>Where JEBAT differs.</h2>
<ul>
<li><strong>The provider is yours.</strong> Setup accepts a local endpoint (llama.cpp, Ollama) or an API key for a provider you choose — no account required.</li>
<li><strong>Classification is content-based.</strong> A shell command is judged by its text, not by the tool's name; a pattern like <code>curl.*|\\s*(sh|bash)</code> is dangerous regardless of the tool.</li>
<li><strong>Refusal when unattended.</strong> In the default auto mode confirm and dangerous calls do not run when nobody is there to answer.</li>
<li><strong>Ledger.</strong> Harness runs append SHA-256 records; change one line and <code>verify</code> reports the break.</li>
<li><strong>Swarm.</strong> Independent subtasks run as background jobs with a board and a budget, instead of one turn at a time.</li>
</ul>
</section>
<section id="choose" data-file="vs/codex-cli/choose.md">
<h2>Which to choose.</h2>
<p>For OpenAI-only workflows Codex CLI is the shortest path. For a self-hosted loop with an explicit gate and an audit trail, start with <a href="../../install.html">install</a> and read <a href="../../harness.html">the harness</a>.</p>
</section>""",
     ["codex cli alternative", "openai codex self hosted", "terminal ai agent approval"]),

    ("vs-aider", "vs/aider.html",
     "JEBAT vs Aider: governed agent runtime vs pair programmer",
     "Aider is a Git-aware pair programmer. JEBAT is a self-hosted agent runtime: gate on every tool call, hash-chained ledger, MCP server allowlist and a WebUI for approvals.",
     "JEBAT vs Aider",
     """<p class="lead">Aider is an open-source AI pair programmer that edits code in your repository. JEBAT is an agent runtime: the terminal loop plus a gate on every tool call, a hash-chained ledger and a WebUI where approvals live. Both are open source; both stay on your machine.</p>
<section id="overlap" data-file="vs/aider/overlap.md">
<h2>What both do.</h2>
<ul>
<li>Open-source terminal coding tools with no required cloud account.</li>
<li>Work against local endpoints such as Ollama or llama.cpp.</li>
<li>Talk to MCP servers.</li>
</ul>
</section>
<section id="difference" data-file="vs/aider/difference.md">
<h2>Where JEBAT differs.</h2>
<ul>
<li><strong>Tool-call gate.</strong> Every call is classified auto, confirm or dangerous before it runs; risky calls wait for a person, and with nobody there they are refused.</li>
<li><strong>Evidence.</strong> Harness runs land in a SHA-256 hash-chained ledger you can verify; <code>trace</code> shows the lineage.</li>
<li><strong>MCP server.</strong> JEBAT is also an MCP server your IDE can call, with an allowlist and <code>approval_required</code> for confirm/dangerous tools.</li>
<li><strong>WebUI and remote pairing.</strong> Threads, approvals, diff/commit/PR, and a single-use Tailscale pairing URL.</li>
<li><strong>Swarm.</strong> Parallel background jobs with a live board and a budget.</li>
</ul>
</section>
<section id="choose" data-file="vs-aider/choose.md">
<h2>Which to choose.</h2>
<p>If you want a focused pair programmer that edits files in Git, Aider does that well. If you want the agent's actions gated and recorded, read <a href="../../proof.html">proof</a> and <a href="../../install.html">install JEBAT</a>.</p>
</section>""",
     ["aider alternative", "open source. ai pair programmer with approval", "mcp agent runtime"]),

    # ------------------------------------------------------------------ /learn/
    ("learn-mcp-approval-gate", "learn/mcp-approval-gate.html",
     "How an MCP approval gate works: classify, stop, retry",
     "An MCP approval gate classifies a tool call before it runs and returns approval_required for risky ones. Here is how JEBAT does it, with the source path of each step.",
     "How an MCP approval gate works",
     """<p class="lead">An approval gate sits between an agent and the tools it can call. Before a call runs, it decides whether the call is safe, needs a person, or is dangerous. This page explains the mechanism in JEBAT and why an MCP server should stop rather than guess.</p>
<section id="steps" data-file="learn/mcp-approval-gate/steps.md">
<h2>The path of a tool call.</h2>
<ol class="flow">
<li class="step"><p class="cw-title">Request</p><p>A client sends JSON-RPC <code>tools/call</code> over stdio or Streamable HTTP.</p></li>
<li class="step"><p class="cw-title">Allowlist</p><p><code>JEBAT_MCP_TOOLS_ALLOW</code> and <code>JEBAT_MCP_TOOL_PACKS</code> narrow the registry. A tool outside them answers <code>Tool not found</code>.</p></li>
<li class="step"><p class="cw-title">Tier</p><p>Each tool declares auto, confirm or dangerous. Over MCP, only auto runs.</p></li>
<li class="step"><p class="cw-title">Approval stop</p><p>A confirm or dangerous call returns <code>approval_required</code> with the exact arguments and does not run. Run it from the JEBAT CLI, which asks you first.</p></li>
<li class="step"><p class="cw-title">Deadline</p><p>30 s by default (600 s for agent, SQL and pentest tools). A timeout stops the wait; it does not kill a process already started.</p></li>
</ol>
</section>
<section id="shell" data-file="learn/mcp-approval-gate/shell.md">
<h2>Why classification is by content.</h2>
<p>A tool called <code>run</code> and a tool called <code>shell</code> can run the same command. JEBAT classifies the command text: patterns like <code>rm -rf /</code>, <code>mkfs.</code> and <code>curl ... | bash</code> are dangerous; the substrings <code>rm</code>, <code>dd</code>, <code>chmod</code>, <code>sudo</code>, <code>mkfs</code> mark confirm. The match is a plain substring, so <code>npm run format</code> asks too.</p>
</section>
<section id="try" data-file="learn/mcp-approval-gate/try.md">
<h2>Try it on the landing page.</h2>
<p>The gate console on <a href="../../#gate">the home page</a> runs the same rules in your browser; nothing is sent anywhere. The source is <a href="https://github.com/nusabyte-my/jebat-core/blob/main/jebat/tools/__init__.py">jebat/tools/__init__.py</a> and <a href="https://github.com/nusabyte-my/jebat-core/blob/main/jebat/core/agent_loop.py">jebat/core/agent_loop.py</a>.</p>
</section>""",
     ["mcp approval gate", "mcp tool approval", "ai agent human in the loop"]),

    ("learn-hash-chained-audit-log", "learn/hash-chained-audit-log.html",
     "Hash-chained audit log for AI agents (SHA-256)",
     "What a hash-chained ledger is, how JEBAT records every harness input and output hash plus the previous hash, and how verify reports a broken chain.",
     "Hash-chained audit log for AI agents",
     """<p class="lead">A hash-chained ledger is an append-only list of records where each record carries the hash of the one before it. Edit any line and the chain no longer verifies. JEBAT uses one for harness runs.</p>
<section id="record" data-file="learn/hash-chained-audit-log/record.md">
<h2>What a record holds.</h2>
<ul>
<li>SHA-256 of the input and of the output.</li>
<li>The hash of the record before it.</li>
<li>The role and the step that acted.</li>
</ul>
</section>
<section id="verify" data-file="learn/hash-chained-audit-log/verify.md">
<h2>Verify, don't trust.</h2>
<p><code>harness verify</code> walks the chain and reports the index where it breaks; <code>trace</code> shows the lineage of a run. The code is <a href="https://github.com/nusabyte-my/jebat-core/blob/main/jebat/harness/ledger.py">jebat/harness/ledger.py</a>. The landing page's ledger demo runs the same check in your browser.</p>
</section>""",
     ["hash chained audit log", "ai agent audit trail", "sha256 ledger agent"]),

    # ------------------------------------------------------------------ /use/
    ("use-pentest-approval-queue", "use/pentest-approval-queue.html",
     "Pentest tools behind one approval queue",
     "How JEBAT's cybersecurity toolkit holds confirm-tier pentest actions in the approval inbox instead of blocking on stdin in a server worker.",
     "Pentest tools behind one approval queue",
     """<p class="lead">Security tooling is dual-use: the same command that audits your host can scan someone else's. JEBAT's menu puts the pentest tools behind one confirm gate and one inbox, so an action waits for a person instead of running on a guess.</p>
<section id="menu" data-file="use/pentest-approval-queue/menu.md">
<h2>The menu.</h2>
<pre><code>/cyber scan &lt;target&gt;        pentest_scan — assess a target (confirm-gated)
/cyber subs &lt;domain&gt;        subdomain enumeration
/cyber cve &lt;keyword&gt;        CVE search
/cyber secrets [path]        scan a tree for committed secrets
/cyber pend                 pending approvals</code></pre>
</section>
<section id="inbox" data-file="use/pentest-approval-queue/inbox.md">
<h2>Where the decision lives.</h2>
<p>A confirm-tier call is recorded in the approval inbox (<code>/webui/api/cyber/pending</code>, the WebUI Approvals page, or <code>jebat cyber pend</code>). It is never blocked on standard input inside a server worker, so an unattended server does not hang. Use these tools only on systems you own or are explicitly authorised to test — see the <a href="../../legal/acceptable-use.html">acceptable use policy</a>.</p>
</section>""",
     ["pentest approval queue", "ai agent pentest tool", "jebat cyber"]),
]


def build():
    n = 0
    for slug, rel, title, desc, h1, body, keywords in PAGES:
        depth = rel.count("/")
        P = "../" * depth
        url = "https://jebat.online/" + rel
        folder = rel.rsplit("/", 1)[0]
        file = rel.replace(".html", ".md")
        secs = re.findall(r'<section id="([^"]+)" data-file="[^"]+">\n<h2>(.*?)</h2>', body)
        outline = [(None, [(sid, re.sub(r"<[^>]+>", "", t)) for sid, t in secs])]
        html_body = site.sections_to_buffers(site.tables(site.callouts(site.fence(site.mark_markdown(body)))))
        content = (f'    <section class="buf" id="top" data-file="{file}" aria-labelledby="page-title">\n      <div class="md">\n'
                   f'        <h1 id="page-title">{site.MK.format("#")}{escape(h1)}</h1>\n      </div>\n    </section>\n' + html_body)
        jsonld = site.ld({"@context": "https://schema.org", "@graph": [
            {"@type": "Article", "headline": h1, "description": desc, "url": url, "inLanguage": "en",
             "keywords": ", ".join(keywords),
             "about": {"@type": "SoftwareApplication", "name": "JEBAT", "softwareVersion": site.VERSION},
             "publisher": {"@type": "Organization", "name": "NusaByte IT Solutions", "url": "https://nusabyte.my/"}},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "JEBAT", "item": "https://jebat.online/"},
                {"@type": "ListItem", "position": 2, "name": folder, "item": f"https://jebat.online/{folder}/"},
                {"@type": "ListItem", "position": 3, "name": h1, "item": url}]}]})
        html = site.SHELL.format(title=escape(site.page_title(title)), desc=escape(desc), url=url, ogtype="article", P=P,
                                 jsonld=jsonld, tabline=site.tabline("", P), tree=site.tree_html(P, "", outline),
                                 crumb=f"/{folder}", file=file, content=content, footer=site.footer(P),
                                 chrome=site.chrome(f"~/jebat/{file}", P))
        out = site.ROOT / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(site._stamp(html))
        n += 1
    return n
