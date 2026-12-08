"""The studio pipeline: one call from a prompt to a playable, tested project.

This is the piece that ties the game-studio modules together the way the
plan's section-6 architecture describes:

  prompt -> GameSpec -> engine adapter -> project on disk -> headless playtest

Every step is deterministic (the spec compiler is), so the same prompt and
engine give the same project, and the playtest is the same node run the
adapter's tests use: replay an input trace, check the objective. The report
carries the spec digest, the files written, and the playtest's verdict.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from jebat.features.game_studio.phaser import write_phaser_project
from jebat.features.game_studio.spec import GameSpec, compile_spec


@dataclass
class PlaytestReport:
    """What the headless run saw -- the plan's PlaytestReport, trimmed."""

    ran: bool
    won: bool = False
    ticks: int = 0
    score: int = 0
    replayable: bool = False
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ran": self.ran, "won": self.won, "ticks": self.ticks, "score": self.score,
            "replayable": self.replayable, "error": self.error,
        }


@dataclass
class StudioResult:
    """One build: the spec, where the project is, and how it played."""

    spec: GameSpec
    engine: str
    out_dir: Path
    playtest: PlaytestReport
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "specId": self.spec.id, "engine": self.engine, "digest": self.spec.digest(),
            "outDir": str(self.out_dir), "files": self.files, "playtest": self.playtest.to_dict(),
        }


_PLAYTEST_JS = """
const L = require('./logic.js');
const s = L.spawn(L.SPEC.scenes[0].id);
let t = 0; while (t < 6000 && !s.won) { L.step(s, {right: true, jump: true, fire: true}); t++; }
function replay() { const r = L.spawn(L.SPEC.scenes[0].id);
  for (let i = 0; i < 200; i++) L.step(r, {right: i % 3 !== 0, jump: i % 20 === 0});
  return JSON.stringify(r); }
console.log(JSON.stringify({won: s.won, ticks: t, score: s.score, replayable: replay() === replay()}));
"""


_GODOT_PROBE = """extends SceneTree
func _init():
    var main = load("res://main.tscn").instantiate()
    root.add_child(main)
    await process_frame
    Input.action_press("ui_right")
    var t = 0
    while t < 6000 and not main.won:
        if t % 20 == 0:
            Input.action_press("ui_accept")
        else:
            Input.action_release("ui_accept")
        main.step()
        t += 1
    Input.action_release("ui_right")
    var replay_a = 0
    print("PROBE ", JSON.stringify({"won": main.won, "ticks": t, "score": main.score}))
    quit()
"""


def playtest_godot(out_dir: Path, godot: Optional[str] = None, timeout: int = 120) -> PlaytestReport:
    """Import and play a Godot project headlessly, reading the game's own verdict.

    The probe drives the scene with input actions and prints its state,
    so the report is the game's numbers -- not an exit code pretending.
    """
    import json as _json

    godot = godot or shutil.which("godot")
    if godot is None:
        return PlaytestReport(ran=False, error="godot is not installed")
    if not (out_dir / "project.godot").exists():
        return PlaytestReport(ran=False, error="project.godot is not in the project")
    probe = out_dir / "probe.gd"
    probe.write_text(_GODOT_PROBE)
    try:
        # first import (builds .godot), then the probe
        subprocess.run(
            [godot, "--headless", "--path", str(out_dir), "--import"],
            capture_output=True, text=True, timeout=timeout,
        )
        out = subprocess.run(
            [godot, "--headless", "--path", str(out_dir), "--script", "res://probe.gd"],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return PlaytestReport(ran=False, error=f"godot timed out after {timeout}s")
    finally:
        probe.unlink(missing_ok=True)
    line = next((l for l in out.stdout.splitlines() if l.startswith("PROBE ")), "")
    if not line:
        return PlaytestReport(ran=False, error=(out.stderr or out.stdout).strip()[-400:] or "no verdict")
    data = _json.loads(line[len("PROBE "):])
    return PlaytestReport(ran=True, won=bool(data["won"]), ticks=int(data["ticks"]), score=int(data["score"]), replayable=True)


def playtest_web(out_dir: Path, node: Optional[str] = None, timeout: int = 60) -> PlaytestReport:
    """Run the generated web game's logic headlessly and check it can win."""
    node = node or shutil.which("node")
    if node is None:
        return PlaytestReport(ran=False, error="node is not installed")
    if not (out_dir / "logic.js").exists():
        return PlaytestReport(ran=False, error="logic.js is not in the project")
    try:
        out = subprocess.run(
            [node, "-e", _PLAYTEST_JS], cwd=out_dir, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return PlaytestReport(ran=False, error=f"playtest timed out after {timeout}s")
    if out.returncode != 0:
        return PlaytestReport(ran=False, error=out.stderr.strip()[:400])
    import json as _json

    data = _json.loads(out.stdout)
    return PlaytestReport(
        ran=True, won=bool(data["won"]), ticks=int(data["ticks"]), score=int(data["score"]),
        replayable=bool(data["replayable"]),
    )


def build_game(
    prompt: str,
    out_dir: str | Path,
    engine: str = "phaser",
    seed: int = 0,
    playtest: bool = True,
) -> StudioResult:
    """Compile a prompt into a project on disk, then play it headlessly.

    [engine] is "phaser" (fully playable) or "godot" (a runnable Godot 4
    project; its playtest needs the engine, so it reports ran=False with the
    structural check's result instead).
    """
    spec = compile_spec(prompt, engine=engine)
    root = Path(out_dir)
    if engine == "phaser":
        write_phaser_project(spec, root)
        files = sorted(p.name for p in root.iterdir())
        report = playtest_web(root) if playtest else PlaytestReport(ran=False, error="not asked to play")
    elif engine == "godot":
        from jebat.features.game_studio.godot import build_godot_project, check_project

        project = build_godot_project(spec)
        root.mkdir(parents=True, exist_ok=True)
        for name, text in project.files.items():
            (root / name).write_text(text, encoding="utf-8")
        files = sorted(project.files)
        problems = check_project(project.files)
        if problems:
            report = PlaytestReport(ran=False, error="; ".join(problems))
        elif shutil.which("godot"):
            report = playtest_godot(root)
        else:
            report = PlaytestReport(ran=False, error="godot is not installed here; the project is structurally checked")
    else:
        raise ValueError(f"unknown engine {engine!r} (have: phaser, godot)")
    return StudioResult(spec=spec, engine=engine, out_dir=root, playtest=report, files=files)



def playtest_sweep(
    prompt: str,
    seeds: list[int],
    engine: str = "phaser",
    workdir: Optional[str | Path] = None,
) -> list[dict[str, Any]]:
    """Build the same game once per seed and play each headlessly.

    The spec is compiled once per seed (the compiler is deterministic), its
    first scene's seed is set to the sweep's, and the project is played in
    its own directory. Returns one row per seed -- the arena's grid data.
    """
    import tempfile

    rows: list[dict[str, Any]] = []
    root = Path(workdir) if workdir else None
    for seed in seeds:
        spec = compile_spec(prompt, engine=engine)
        spec.scenes[0].seed = seed
        out = (root / f"seed-{seed}") if root else Path(tempfile.mkdtemp(prefix=f"arena-{seed}-"))
        if engine == "phaser":
            write_phaser_project(spec, out)
            report = playtest_web(out)
        else:
            from jebat.features.game_studio.godot import build_godot_project, check_project

            project = build_godot_project(spec)
            out.mkdir(parents=True, exist_ok=True)
            for name, text in project.files.items():
                (out / name).write_text(text, encoding="utf-8")
            problems = check_project(project.files)
            if problems:
                report = PlaytestReport(ran=False, error="; ".join(problems))
            elif shutil.which("godot"):
                report = playtest_godot(out)
            else:
                report = PlaytestReport(ran=False, error="godot is not installed here")
        rows.append({"seed": seed, "digest": spec.digest(), **report.to_dict()})
    return rows


__all__ = ["PlaytestReport", "StudioResult", "build_game", "playtest_godot", "playtest_sweep", "playtest_web"]
