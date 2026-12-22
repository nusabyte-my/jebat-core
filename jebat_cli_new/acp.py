"""`jebat acp` / `--mode acp` — the JEBAT agent as an ACP agent.

Binds the shared protocol core in ``jebat/harness/acp.py`` to the JEBAT CLI
agent (the same ``Agent.step`` that serves the REPL and ``--mode rpc``), so an
editor such as Zed can host JEBAT.

stdout carries protocol only; all logs go to stderr.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

from jebat.harness.acp import AcpAgent


class _NullSpinner:
    def start(self, *args, **kwargs):
        return None

    def stop(self):
        return None


def _log(text: str) -> None:
    sys.stderr.write(f"[jebat acp] {text}\n")
    sys.stderr.flush()


class AcpRunner:
    """One prompt turn through the JEBAT CLI agent, streaming to ACP callbacks."""

    def __init__(self, ns) -> None:
        self.ns = ns
        self.agent = None

    def _agent(self):
        if self.agent is not None:
            return self.agent
        from jebat_cli_new.jebat import Agent, ProviderRegistry, SkillManager, TaskDB

        agent = Agent(
            ProviderRegistry(), TaskDB(), SkillManager(),
            yolo=self.ns.yolo, plan_first=self.ns.plan, ghost_mode=True,
        )
        agent.spinner = _NullSpinner()
        self.agent = agent
        return agent

    def __call__(self, text: str, on_delta, on_tool, history=None):
        agent = self._agent()

        def token_sink(chunk: str) -> None:
            on_delta(chunk)

        step = agent.step(text, on_token=token_sink)
        for entry in step.tool_log or []:
            on_tool(
                str(entry.get("tool") or ""),
                entry.get("args") or {},
                str(entry.get("result") or entry.get("output") or ""),
                int(entry.get("ms") or 0),
                bool(entry.get("ok", True)),
            )
        info = {
            "provider": step.response.provider,
            "model": step.response.model,
            "tokens": int(step.tokens or 0),
            "latency_ms": int(step.latency_ms or 0),
        }
        return step.response.text or "", info


def run_acp(ns) -> int:
    """Entry point for `jebat acp` / `--mode acp`."""
    from jebat_cli_new import __version__
    from jebat.workbench.sessions import SessionStore

    runner = AcpRunner(ns)
    agent = AcpAgent(
        runner,
        sessions=SessionStore(),
        version=__version__,
        cwd=Path.cwd(),
        context_window=int(getattr(ns, "context_window", 0) or 16384),
    )
    _log("serving ACP on stdio")
    return agent.serve()
