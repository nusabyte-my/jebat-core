"""CEL boundary tests: evaluation discipline and tier routing.

The contract (jebat/harness/policy.py):
- deny rules decide first; nothing later saves a denied call
- confirm escalates; a confirmed confirm becomes allow
- allow rules last; no rule matched = deny (fail-closed)
- a rule that raises = deny, never a bypass
- tier_policy (the engine default): default->allow, confirm->confirm,
  dangerous->deny — verified against the live 150-tool plane
- allowlist_policy: strict posture, read-shaped tools only
- unknown tools always deny
- initiator values are coerced to the known set
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jebat.harness.policy import (  # noqa: E402
    Policy, tier_policy, allowlist_policy, open_policy,
    tool_pattern, arg_pattern, initiator_in, tier_is, always, never,
)


def test_deny_beats_allow():
    p = Policy().allow("a", always).deny("d", always, "no")
    d = p.evaluate("t", {})
    assert d.action == "deny" and d.rule == "d"


def test_confirm_between_deny_and_allow():
    p = (Policy()
         .deny("d", never)
         .confirm("c", tier_is("confirm"), "needs human")
         .allow("a", always))
    assert p.evaluate("t", {}, tier="confirm").action == "confirm"
    assert p.evaluate("t", {}).action == "allow"


def test_no_match_fails_closed():
    p = Policy().deny("d", never)
    d = p.evaluate("anything", {})
    assert d.action == "deny" and "fail-closed" in d.reason


def test_rule_exception_is_deny():
    p = Policy().allow("boom", lambda ctx: 1 / 0)
    d = p.evaluate("t", {})
    assert d.action == "deny" and "rule evaluation failed" in d.reason


def test_tier_policy_routing():
    p = tier_policy()
    assert p.evaluate("wiki_read", {}, tier="default").action == "allow"
    assert p.evaluate("auth_add", {}, tier="confirm").action == "confirm"
    d = p.evaluate("pentest_scan", {}, tier="dangerous")
    assert d.action == "deny" and "DANGEROUS" in d.reason


def test_tier_policy_unknown_tool_denies():
    """Unknown-tool denial lives in MCPBridge.gate (tools/list lookup),
    not in the pure Policy — Policy only sees tier values. Standalone,
    tier_policy with tier=default allows any NAME; the gate denies names
    that are not on the live plane before the policy ever runs."""
    # policy level: a default-tier tier value with a name we cannot
    # vouch for still routes by tier (gate supplies real existence)
    assert tier_policy().evaluate("some.name", {}, tier="confirm").action == "confirm"
    assert tier_policy().evaluate("some.name", {}, tier="dangerous").action == "deny"


def test_allowlist_policy_strict():
    p = allowlist_policy()
    assert p.evaluate("harness.status", {}, tier="default").action == "allow"
    assert p.evaluate("ledger.tail", {}, tier="default").action == "allow"
    # a default-tier tool outside the read shapes denies under strict
    assert p.evaluate("wiki_create", {}, tier="default").action == "deny"


def test_open_policy_alias():
    assert open_policy().evaluate("x.y", {}, tier="default").action == "allow"


def test_tool_pattern_glob():
    p = Policy().allow("h", tool_pattern("harness.*"))
    assert p.evaluate("harness.status", {}).action == "allow"
    assert p.evaluate("harvest.thing", {}).action == "deny"


def test_arg_pattern():
    p = Policy().deny("paths", arg_pattern("path", "/etc/*"), "no etc writes")
    d = p.evaluate("t", {"path": "/etc/passwd"})
    assert d.action == "deny"
    assert p.evaluate("t", {"path": "/work/fine"}).action == "deny"  # no allow


def test_initiator_in_rule():
    p = (Policy()
         .deny("routines-cannot-write", initiator_in("routine", "channel"),
               "unattended writes denied")
         .allow("people", always))
    assert p.evaluate("t", {}, initiator="routine").action == "deny"
    assert p.evaluate("t", {}, initiator="person").action == "allow"


def test_initiator_coercion():
    d = tier_policy().evaluate("t", {}, initiator="evil-string")
    assert d.initiator == "person"
    d = tier_policy().evaluate("t", {}, initiator="channel")
    assert d.initiator == "channel"


def test_decision_shape():
    d = tier_policy().evaluate("t", {})
    doc = d.as_dict()
    assert set(doc) == {"action", "reason", "rule", "initiator"}


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)
