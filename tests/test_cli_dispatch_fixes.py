"""Dispatch contracts for the CLI subcommands.

Each case here was a real defect found while writing docs/CLI_GUIDE.md:

- `jebat init --help` ignored the flag and rewrote AGENTS.md in the cwd
- `jebat code --help` / `chat --help` / `repl --help` sent "help" to the model
- `jebat help` was treated as a prompt for the provider
- `jebat model` had no branch at all and fell through to inference
- `jebat doctor --fix` was parsed but the flag was dropped
- `jebat sync` raised ModuleNotFoundError (sync_mirror is not shipped)
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run(args: list[str], cwd: Path, home: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        PYTHONPATH=str(REPO_ROOT),
        NO_COLOR="1",
    )
    return subprocess.run(
        [sys.executable, "-m", "jebat_cli_new", "--no-extensions", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.unit
def test_init_help_prints_usage_and_writes_nothing(tmp_path: Path) -> None:
    """`jebat init --help` must not regenerate AGENTS.md in the cwd."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()

    completed = _run(["init", "--help"], work, home)

    assert completed.returncode == 0
    assert "jebat init" in completed.stdout
    assert not (work / "AGENTS.md").exists()


@pytest.mark.unit
def test_code_help_never_reaches_inference(tmp_path: Path) -> None:
    """`jebat code --help` prints usage instead of prompting the provider."""
    home = tmp_path / "home"
    home.mkdir()

    completed = _run(["code", "--help"], tmp_path, home)

    assert completed.returncode == 0
    assert "jebat code" in completed.stdout
    assert "Traceback" not in completed.stderr


@pytest.mark.unit
@pytest.mark.parametrize("command", ["chat", "repl", "think", "provider"])
def test_subcommand_help_is_answered_locally(tmp_path: Path, command: str) -> None:
    """Every parser-less subcommand answers --help without provider state."""
    home = tmp_path / "home"
    home.mkdir()

    completed = _run([command, "--help"], tmp_path, home)

    assert completed.returncode == 0
    assert f"jebat {command}" in completed.stdout


@pytest.mark.unit
def test_bare_help_word_is_not_a_prompt(tmp_path: Path) -> None:
    """`jebat help` prints the global parser usage."""
    home = tmp_path / "home"
    home.mkdir()

    completed = _run(["help"], tmp_path, home)

    assert completed.returncode == 0
    assert "usage: jebat" in completed.stdout


@pytest.mark.unit
def test_sync_reports_missing_module_without_traceback(tmp_path: Path) -> None:
    """`jebat sync` exits non-zero with a clear message, never a traceback."""
    home = tmp_path / "home"
    home.mkdir()

    completed = _run(["sync"], tmp_path, home)

    assert completed.returncode == 2
    assert "sync is not available in this build" in completed.stderr
    assert "Traceback" not in completed.stderr


@pytest.mark.unit
def test_model_subcommand_lists_and_sets(tmp_path: Path, monkeypatch) -> None:
    """`jebat model` shows the catalog; `jebat model NAME` persists the model."""
    import json

    from jebat_cli_new import jebat as j

    home = tmp_path / "home"
    (home / ".jebat").mkdir(parents=True)
    providers = {
        "work": {
            "id": "work",
            "name": "Work",
            "api_base": "http://127.0.0.1:9",
            "model": "old-model",
            "api_key": "k",
            "kind": "nvidia",
            "active": True,
        }
    }
    (home / ".jebat" / "jebat-cli-providers.json").write_text(
        json.dumps(providers), encoding="utf-8"
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(j, "PROVIDER_FILE", home / ".jebat" / "jebat-cli-providers.json")
    monkeypatch.setattr(
        j, "_get_models_for_provider", lambda kind: [("new-model", "New Model", 0, 0, 0, 0, ["code"])]
    )
    monkeypatch.setattr(sys, "argv", ["jebat", "--no-extensions", "model", "new-model"])

    assert j.main() == 0

    saved = json.loads((home / ".jebat" / "jebat-cli-providers.json").read_text(encoding="utf-8"))
    assert saved["work"]["model"] == "new-model"


@pytest.mark.unit
def test_doctor_fix_flag_reaches_the_checker(monkeypatch) -> None:
    """`jebat doctor --fix` must actually ask the checker to prune."""
    from jebat_cli_new import agentix_ops
    from jebat_cli_new import jebat as j

    seen: list[bool] = []

    def fake_doctor(fix: bool = False):
        seen.append(fix)
        return ["doctor: healthy"], 0

    monkeypatch.setattr(agentix_ops, "doctor", fake_doctor)
    monkeypatch.setattr(sys, "argv", ["jebat", "--no-extensions", "doctor", "--fix"])

    assert j.main() == 0
    assert seen == [True]


@pytest.mark.unit
def test_subcommand_owned_flags_survive_the_global_parser() -> None:
    """Subcommand flags are not rejected as unknown global options.

    Regression: the subcommand branch treated every leading flag as global, so
    `jebat doctor --fix` and `jebat code --json x` died with exit 2.
    """
    from jebat_cli_new import cli

    _, residual = cli.parse(["doctor", "--fix"])
    assert residual == ["doctor", "--fix"]

    _, residual = cli.parse(["code", "--json", "x"])
    assert residual == ["code", "--json", "x"]

    # Global flags in front of the subcommand still bind globally.
    ns, residual = cli.parse(["--yolo", "code", "x"])
    assert ns.yolo is True
    assert residual == ["code", "--yolo", "x"]


@pytest.mark.unit
def test_help_request_is_not_matched_inside_a_prompt() -> None:
    """A prompt word that merely contains --help is still a prompt."""
    from jebat_cli_new import cli

    ns, residual = cli.parse(["code", "explain", "--help"])
    assert ns.help_requested is False
    assert "explain" in residual

    ns, _ = cli.parse(["code", "--help"])
    assert ns.help_requested is True
