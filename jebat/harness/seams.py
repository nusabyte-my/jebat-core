"""Swappable pieces of the Pencak loop.

The Engine used to hard-wire three things: the model call, the tool call
and how context is assembled into a role prompt. Each is now a small
interface with the shipped implementation as its default, so a deployment
can replace one without forking the loop:

    ContextPolicy   what a role sees (memory, tool guidance, truncation)
    ModelAdapter    one chat turn (LLM by default)
    ToolExecutor    one tool call (the MCP bridge by default)

Pass your own to Engine(root, context_policy=..., model=..., tools=...).
"""
from __future__ import annotations


class ContextPolicy:
    """Assemble the system/user text a role receives.

    Default behavior is exactly what the engine shipped with: L1 memory in
    the system prompt, domain tool guidance for executor roles, and the
    context truncated to 2,500 chars.
    """

    CONTEXT_LIMIT = 2500

    def system_prompt(self, engine, role_key: str, role: dict) -> str:
        system = engine.role_overrides.get(role_key, role["system"])
        system = system + "\n\nMEMORY (L1):\n" + (engine.memory.read_l1() or "none")
        if role_key in ("pawang", "hulubalang") and engine._harness_domain:
            from . import tool_stats

            tip = tool_stats.guidance(engine.memory.root, engine._harness_domain)
            if tip:
                system += "\n\n" + tip
        return system

    def user_prompt(self, task: str, context: str) -> str:
        return f"TASK:\n{task}\n\nCONTEXT:\n{context[: self.CONTEXT_LIMIT]}"


class ModelAdapter:
    """One chat turn. The shipped default is the OpenAI-compatible LLM."""

    def chat(self, system: str, user: str, timeout=None) -> dict:
        from .llm import LLM

        return self._llm().chat(system, user, timeout=timeout)

    def _llm(self):
        from .llm import LLM

        return LLM()


class ToolExecutor:
    """One tool call, tier-gated. The shipped default is the MCP bridge."""

    def call(self, engine, tool: str, args, parent_id=None) -> dict:
        engine.bus.emit("tool.called", tool=tool, args=args, initiator=engine.initiator)
        res = engine.mcp.call_tool(tool, args, confirmed=engine.auto_confirm,
                                  initiator=engine.initiator, run_id=engine.run_id)
        pol = res.get("policy", {})
        engine.bus.emit("tool.result", tool=tool, tier=res.get("tier"),
                        ok="error" not in res, policy=pol.get("action"))
        engine._record("mcp", f"tool.{tool}", args, res, parent=parent_id,
                       extra={"domain": engine._harness_domain or ""})
        return res
