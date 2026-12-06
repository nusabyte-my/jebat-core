"""The sensitivity-aware model router: classification, policy, denial."""

import pytest

from jebat.llm.routing import Provider, RoutingPolicy, classify, decide

pytestmark = pytest.mark.unit

LOCAL = Provider("local", True, max_level="secret", cost="free")
OPENAI = Provider("openai", False, max_level="public")


def test_classification_levels() -> None:
    assert classify("what is MCP?") == ("public", [])
    level, markers = classify("look at my repo please")
    assert level == "private" and "my repo" in markers
    level, markers = classify("the key is ghp_abc and the password too")
    assert level == "secret" and len(markers) >= 2


def test_secret_never_leaves_even_with_external_providers() -> None:
    policy = RoutingPolicy(providers=(LOCAL, OPENAI), allow_private_external=("openai",))
    route = decide("my api_key is sk-live-123", policy)
    assert route.level == "secret" and route.provider is LOCAL


def test_secret_is_refused_without_a_local_provider() -> None:
    route = decide("password hunter2", RoutingPolicy(providers=(OPENAI,)))
    assert route.level == "secret" and route.provider is None
    assert "no configured provider" in route.reason


def test_private_stays_local_unless_allowed() -> None:
    assert decide("my code is broken", RoutingPolicy(providers=(OPENAI, LOCAL))).provider is LOCAL
    allowed = RoutingPolicy(providers=(LOCAL, OPENAI), allow_private_external=("openai",))
    # local is still first when present
    assert decide("my code is broken", allowed).provider is LOCAL
    no_local = RoutingPolicy(providers=(OPENAI,), allow_private_external=("openai",))
    assert decide("my code is broken", no_local).provider is OPENAI
    assert decide("my code is broken", RoutingPolicy(providers=(OPENAI,))).provider is None


def test_public_prefers_local_but_uses_external() -> None:
    policy = RoutingPolicy(providers=(OPENAI, LOCAL))
    assert decide("what is MCP?", policy).provider is LOCAL
    assert decide("what is MCP?", RoutingPolicy(providers=(OPENAI,))).provider is OPENAI


def test_model_is_only_passed_to_a_provider_that_lists_it() -> None:
    fleet = Provider("local", True, models=("qwen", "llama"), max_level="secret")
    assert decide("hi", RoutingPolicy(providers=(fleet,)), model="qwen").model == "qwen"
    assert decide("hi", RoutingPolicy(providers=(fleet,)), model="gpt") .model == "qwen"
    assert decide("hi", RoutingPolicy(providers=(OPENAI,)), model="gpt-5").model == "gpt-5"


def test_policy_from_config():
    class Cfg:
        data = {
            "model_route.providers": {"box": {"local": True, "max_level": "secret", "models": ["m"]}},
            "model_route.allow_private_external": ["openai"],
        }

        def get(self, key, default=None):
            return self.data.get(key, default)

    policy = RoutingPolicy.from_config(Cfg())
    assert [p.name for p in policy.providers] == ["box"]
    assert policy.allow_private_external == ("openai",)
    default = RoutingPolicy.from_config()
    assert {p.name for p in default.providers} >= {"local", "openai"}
