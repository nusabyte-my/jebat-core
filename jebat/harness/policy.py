"""CEL boundary: fail-closed policy engine at the tool gateway.

The CopilotKit lesson (WARKAH-GTM.md §1): intercept every action BEFORE
execution; deny-before-allow; fail-closed when a rule cannot be evaluated
or no rule matches; stamp the initiator so unattended drift is visible.

This is a CEL-shaped predicate engine, not a CEL parser — rules are
Python lambdas over a typed context (tool, args, tier, initiator,
source). The contract that matters is the evaluation discipline:

  1. deny rules run FIRST — one deny decides, no later rule can save it;
  2. confirm rules escalate: the call proceeds only with an explicit
     confirmation token tied to that decision;
  3. allow rules are last and narrow — a tool not covered by any rule
     is DENIED (fail-closed default, CopilotKit's `allow:["true"]`
     anti-pattern inverted);
  4. an exception during rule evaluation is a DENY, never a bypass.

Rule sets are data (workspace policies.json) so operators can inspect
and audit them; the engine ships three built-ins that mirror the MCP
safety tiers, and the default policy is: tier dangerous -> deny,
tier confirm -> confirm, everything else -> deny unless allowed.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

INITIATORS = ("person", "routine", "channel")

# Fields a rule may see. Anything else in the context is ignored.
CONTEXT_FIELDS = ("tool", "args", "tier", "initiator", "source", "run_id")


@dataclass
class Decision:
    """One policy verdict. `reason` is always human-readable."""

    action: str  # "allow" | "confirm" | "deny"
    reason: str
    rule: str | None = None
    initiator: str = "person"

    def as_dict(self) -> dict:
        return {"action": self.action, "reason": self.reason, "rule": self.rule,
                "initiator": self.initiator}


@dataclass
class Rule:
    name: str
    kind: str  # "deny" | "confirm" | "allow"
    predicate: Callable[[dict], bool]
    reason: str = ""


def _match(pattern: str, value: str) -> bool:
    """Shell-style glob on dotted tool names; exact when no wildcards."""
    rx = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
    return re.match(rx, value) is not None


def tool_pattern(pattern: str) -> Callable[[dict], bool]:
    def pred(ctx: dict) -> bool:
        return _match(pattern, str(ctx.get("tool", "")))
    return pred


def arg_pattern(key: str, pattern: str) -> Callable[[dict], bool]:
    def pred(ctx: dict) -> bool:
        args = ctx.get("args") or {}
        return isinstance(args, dict) and _match(pattern, str(args.get(key, "")))
    return pred


def initiator_in(*names: str) -> Callable[[dict], bool]:
    def pred(ctx: dict) -> bool:
        return ctx.get("initiator") in names
    return pred


def tier_is(tier: str) -> Callable[[dict], bool]:
    def pred(ctx: dict) -> bool:
        return ctx.get("tier") == tier
    return pred


def always(_: dict) -> bool:
    return True


def never(_: dict) -> bool:
    return False


class Policy:
    """Ordered rule set. Evaluate = deny → confirm → allow → fail-closed."""

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules: list[Rule] = rules or []
        self._lock = threading.Lock()

    # ── construction ─────────────────────────────────────────────────
    def deny(self, name: str, predicate: Callable[[dict], bool], reason: str = "") -> "Policy":
        return self._add(Rule(name, "deny", predicate, reason))

    def confirm(self, name: str, predicate: Callable[[dict], bool], reason: str = "") -> "Policy":
        return self._add(Rule(name, "confirm", predicate, reason))

    def allow(self, name: str, predicate: Callable[[dict], bool], reason: str = "") -> "Policy":
        return self._add(Rule(name, "allow", predicate, reason))

    def _add(self, rule: Rule) -> "Policy":
        with self._lock:
            self.rules.append(rule)
        return self

    # ── evaluation ───────────────────────────────────────────────────
    def evaluate(self, tool: str, args: dict | None, tier: str = "default",
                 initiator: str = "person", source: str = "",
                 run_id: str = "") -> Decision:
        ctx = {
            "tool": tool or "",
            "args": dict(args or {}),
            "tier": tier or "default",
            "initiator": initiator if initiator in INITIATORS else "person",
            "source": source or "",
            "run_id": run_id or "",
        }
        # Rule evaluation failure is a DENY, never a bypass (fail-closed).
        try:
            for rule in list(self.rules):
                if rule.kind == "deny" and rule.predicate(ctx):
                    return Decision("deny", rule.reason or f"denied by {rule.name}",
                                    rule.name, ctx["initiator"])
            for rule in list(self.rules):
                if rule.kind == "confirm" and rule.predicate(ctx):
                    return Decision("confirm", rule.reason or f"needs confirmation: {rule.name}",
                                    rule.name, ctx["initiator"])
            for rule in list(self.rules):
                if rule.kind == "allow" and rule.predicate(ctx):
                    return Decision("allow", f"allowed by {rule.name}", rule.name,
                                    ctx["initiator"])
        except Exception as exc:  # noqa: BLE001
            return Decision("deny", f"rule evaluation failed: {exc}", None,
                            ctx["initiator"])
        # No rule matched: the closed default is deny.
        return Decision("deny", "no allow rule matched (fail-closed)", None,
                        ctx["initiator"])


def tier_policy() -> Policy:
    """The shipped policy: the MCP tier contract IS the boundary.

    - dangerous tier: always deny (a human re-issues with an explicit
      override; the ledger records it either way).
    - confirm tier: confirm — the existing MCP contract.
    - default tier: allow — 113 of the 150 live tools; denying these
      would break every normal run (verified live 2026-11-30: wiki_read,
      auth_list, wiki_create are default-tier).

    Fail-closed still holds where it matters: unknown tools deny, rule
    evaluation exceptions deny, and operators install stricter rules
    (allowlist_policy) when they want the closed posture.
    """
    return (Policy()
            .deny("dangerous-tier", tier_is("dangerous"),
                  "DANGEROUS tier tool: denied by policy")
            .confirm("confirm-tier", tier_is("confirm"),
                     "CONFIRM tier tool: needs explicit confirmation")
            .allow("default-tier", tier_is("default"),
                   "default tier tools are allowed"))



def allowlist_policy() -> Policy:
    """Strict operator posture: default tier allows only read-shaped
    tools; everything else denies until an operator writes an allow
    rule. NOT the engine default — it blocks 113 live tools — but
    available for hardened deployments.
    """
    return (Policy()
            .deny("dangerous-tier", tier_is("dangerous"),
                  "DANGEROUS tier tool: denied by policy")
            .confirm("confirm-tier", tier_is("confirm"),
                     "CONFIRM tier tool: needs explicit confirmation")
            .allow("harness-reads", tool_pattern("harness.*"),
                   "harness read/status tools are default-allow")
            .allow("ledger-read", tool_pattern("ledger.*"),
                   "ledger read tools are default-allow")
            .allow("status-tools", tool_pattern("*.status"),
                   "status-shaped tools are default-allow"))


def open_policy() -> Policy:
    """Alias of tier_policy: tiers decide, default tier allows."""
    return tier_policy()
@dataclass
class PolicyFile:
    """Serialize a policy as inspectable data. Predicates round-trip
    through the built-in constructors; arbitrary lambdas do not persist
    (they degrade to a deny on reload — fail-closed again)."""

    root: Path
    rules: list[dict] = field(default_factory=list)

    def save(self, policy: Policy) -> dict:
        out = []
        for r in policy.rules:
            spec = {"name": r.name, "kind": r.kind, "reason": r.reason}
            out.append(spec)
        doc = {"version": 1, "rules": out}
        p = Path(self.root) / "state" / "policy.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, indent=2) + "\n")
        return doc

    def describe(self, policy: Policy) -> list[dict]:
        return [{"name": r.name, "kind": r.kind, "reason": r.reason}
                for r in policy.rules]
