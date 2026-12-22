"""Switching models is one command.

/model used to say "No curated models" for a custom gateway even with 15
providers configured, because it only looked up the curated catalog by
provider kind. It now falls back to the provider's live /models list and
also lets you switch provider from the same command.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Import jebat first, as the CLI does: it seeds repl_console's shims.
from jebat_cli_new import jebat  # noqa: E402,F401
from jebat_cli_new import repl_console  # noqa: E402
from jebat_cli_new.models import ProviderConfig  # noqa: E402


class FakeRegistry:
    def __init__(self, active_id, *cfgs):
        self.configs = {c.id: c for c in cfgs}
        self.active_id = active_id
        self.saved = 0

    def get_active(self):
        return self.configs.get(self.active_id)

    def list_all(self):
        return list(self.configs.values())

    def use(self, key):
        if key in self.configs:
            self.active_id = key
            return True
        return False

    def save(self):
        self.saved += 1


def _st(registry, arg=""):
    return repl_console.ReplState(agent=object(), registry=registry, taskdb=object(),
                                  skills=object(), arg=arg, cmd="/model")


def _capture(fn):
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        fn()
    return buf.getvalue()


def test_gateway_without_curated_catalog_uses_live_models(monkeypatch):
    monkeypatch.setattr(repl_console, "_get_models_for_provider", lambda kind: ())
    monkeypatch.setattr(repl_console, "_fetch_live_models",
                        lambda base, key=None: ["mercury-3", "mercury-3-mini"])
    reg = FakeRegistry("bozrouter", ProviderConfig(
        id="bozrouter", name="BozRouter", api_base="https://gw/v1", model="old", kind="openai-compat"))
    out = _capture(lambda: repl_console._cmd_model(_st(reg)))
    assert "mercury-3" in out and "mercury-3-mini" in out
    assert "No curated models" not in out


def test_pick_a_model_by_number(monkeypatch):
    monkeypatch.setattr(repl_console, "_get_models_for_provider", lambda kind: ())
    monkeypatch.setattr(repl_console, "_fetch_live_models", lambda base, key=None: ["a", "b"])
    cfg = ProviderConfig(id="x", name="X", api_base="https://gw/v1", model="old", kind="openai-compat")
    reg = FakeRegistry("x", cfg)
    _capture(lambda: repl_console._cmd_model(_st(reg, "2")))
    assert cfg.model == "b"
    assert reg.saved == 1


def test_switch_provider_from_the_same_command(monkeypatch):
    monkeypatch.setattr(repl_console, "_get_models_for_provider", lambda kind: ())
    monkeypatch.setattr(repl_console, "_fetch_live_models", lambda base, key=None: [])
    a = ProviderConfig(id="a", name="A", api_base="https://a/v1", model="m", kind="openai-compat")
    b = ProviderConfig(id="b", name="B", api_base="https://b/v1", model="n", kind="openai-compat")
    reg = FakeRegistry("a", a, b)
    out = _capture(lambda: repl_console._cmd_model(_st(reg)))
    assert "p1" in out and "Other providers" in out
    _capture(lambda: repl_console._cmd_model(_st(reg, "p1")))
    assert reg.active_id == "b"


def test_curated_catalog_wins_over_live(monkeypatch):
    curated = [("gpt-x", "GPT X", 128000, 8000, 1.0, 2.0, ["code"])]
    monkeypatch.setattr(repl_console, "_get_models_for_provider", lambda kind: curated)
    called = []
    monkeypatch.setattr(repl_console, "_fetch_live_models",
                        lambda base, key=None: called.append(1) or [])
    cfg = ProviderConfig(id="o", name="O", api_base="https://o/v1", model="m", kind="openai")
    out = _capture(lambda: repl_console._cmd_model(_st(FakeRegistry("o", cfg))))
    assert "GPT X" in out
    assert called == [], "no network call when the curated catalog has entries"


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
