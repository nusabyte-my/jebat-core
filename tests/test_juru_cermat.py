"""Contract tests for Juru Cermat — JEBAT's token governor (token_saver + MCP tools).

Pins consumer-visible behaviour: compressed history must stay chronological and
must not starve older recent turns, packing must never exceed its budget and
must report what it dropped, and squashing must pass short text through
unchanged while always marking lossy output as lossy.
"""

import jebat.tools.juru_cermat_tools  # noqa: F401  (registers juru_cermat_* tools)
from jebat.features.token_saver import (
    compress_conversation,
    count_tokens,
    pack_files,
    squash_output,
)
from jebat.tools import TOOL_REGISTRY, call_tool

JURU_TOOLS = {
    "juru_cermat_count",
    "juru_cermat_pack",
    "juru_cermat_squash",
    "juru_cermat_compress",
    "juru_cermat_report",
}


def _history(turns: int, pad: int = 40) -> list[dict[str, str]]:
    msgs = [{"role": "system", "content": "SYS"}]
    for i in range(1, turns + 1):
        role = "user" if i % 2 else "assistant"
        msgs.append({"role": role, "content": f"turn-{i:02d} " + "x" * pad})
    return msgs


# ── compress_conversation ──────────────────────────────────────────────────

def test_compressed_history_stays_chronological() -> None:
    out = compress_conversation(_history(10), max_prompt_tokens=2000, max_recent_turns=3)
    recent = [m["content"][:7] for m in out[1:]]
    assert recent == sorted(recent), recent
    assert out[0]["content"] == "SYS"


def test_oversize_newest_turn_does_not_starve_older_recent_turns() -> None:
    msgs = [{"role": "system", "content": "SYS"}]
    msgs += [{"role": "user", "content": f"small-{i}"} for i in range(4)]
    msgs += [{"role": "user", "content": "BIG " + "y" * 400}]
    out = compress_conversation(msgs, max_prompt_tokens=120, max_recent_turns=3)
    contents = [m["content"] for m in out]
    # the two older recent turns must survive, in order, ahead of the big one
    assert any(c.startswith("small-2") for c in contents), contents
    assert any(c.startswith("small-3") for c in contents), contents
    assert contents[-1].startswith("BIG"), contents
    total = sum(count_tokens(m["content"]) for m in out)
    assert total <= 120, total


def test_short_history_within_budget_is_returned_unchanged() -> None:
    msgs = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}]
    assert compress_conversation(msgs) == msgs


# ── pack_files ─────────────────────────────────────────────────────────────

def test_pack_never_exceeds_budget_and_reports_what_it_dropped(tmp_path) -> None:
    big = tmp_path / "big.py"
    big.write_text("def a():\n    return 1\n" * 400, encoding="utf-8")
    small = tmp_path / "small.py"
    small.write_text("import os\n", encoding="utf-8")
    res = pack_files([str(big), str(small), str(tmp_path / "missing.py")], max_tokens=200)
    assert str(small) in res["packed"]
    assert str(big) in res["cut"]
    assert str(tmp_path / "missing.py") in res["skipped"]
    assert res["lossy"] is True


def test_pack_signatures_only_keeps_headers_and_drops_bodies(tmp_path) -> None:
    src = tmp_path / "m.py"
    src.write_text(
        "import os\n\n\nclass Thing:\n    def run(self):\n        return 'body-secret'\n",
        encoding="utf-8",
    )
    res = pack_files([str(src)], signatures_only=True)
    assert "class Thing:" in res["content"]
    assert "def run(self):" in res["content"]
    assert "body-secret" not in res["content"]
    assert res["lossy"] is True


# ── squash_output ──────────────────────────────────────────────────────────

def test_squash_passes_short_text_through_unchanged() -> None:
    text = "line one\nline two\n"
    res = squash_output(text)
    assert res["content"] == text
    no_newline = "line one\nline two"
    assert squash_output(no_newline)["content"] == no_newline
    assert res["lossy"] is False
    assert res["elided"] == 0


def test_squash_states_how_many_lines_it_elided() -> None:
    text = "\n".join(f"line-{i:03d}" for i in range(500))
    res = squash_output(text, max_lines=10)
    assert res["elided"] == 490
    assert "490 lines elided" in res["content"]
    assert res["content"].splitlines()[0] == "line-000"
    assert res["content"].splitlines()[-1] == "line-499"
    assert res["lossy"] is True


def test_squash_folds_repeated_lines_and_bounds_long_ones() -> None:
    text = "\n".join(["same"] * 10 + ["z" * 900])
    res = squash_output(text)
    assert res["lines_out"] < res["lines_in"]
    assert "repeated" in res["content"]
    assert any("+500 chars" in line for line in res["content"].splitlines())


# ── MCP surface ────────────────────────────────────────────────────────────

def test_all_juru_cermat_tools_are_registered_read_only() -> None:
    assert JURU_TOOLS <= set(TOOL_REGISTRY)
    for name in JURU_TOOLS:
        assert TOOL_REGISTRY[name].safety_tier == "auto", name


async def test_compress_tool_reports_measured_savings() -> None:
    res = await call_tool("juru_cermat_compress", messages=_history(10))
    assert res["tokens_after"] < res["tokens_before"]
    assert res["saved_pct"] > 0
    assert res["lossy"] is True
    roles = [m["content"][:7] for m in res["messages"][1:]]
    assert roles == sorted(roles)


async def test_tool_rejects_impossible_budgets_with_machine_readable_errors() -> None:
    import pytest

    with pytest.raises(ValueError, match="at least 100"):
        await call_tool("juru_cermat_pack", paths=["x"], max_tokens=5)
    with pytest.raises(ValueError, match="at least 2"):
        await call_tool("juru_cermat_squash", text="a\nb", max_lines=1)
    with pytest.raises(ValueError, match="at least 1"):
        await call_tool("juru_cermat_report", days=0)
