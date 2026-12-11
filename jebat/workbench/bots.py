"""Bots -- long-lived agents defined by SOUL.md and MEMORY.md.

A bot is a directory:

    ~/.jebat/workbench/bots/<slug>/
        SOUL.md       who it is: persona, rules, what it refuses (hand-edited)
        MEMORY.md     what it learned: append-only, the bot grows it itself
        bot.json      machine config: channel bindings, schedule, triggers, model

The Markdown files are deliberately plain text: the owner can read, diff and
edit a bot's identity, and every run feeds the same memory back in. Intake
(Slack/Linear) and scheduling only enqueue work; execution stays with the
runtime that owns the agent loop.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
SOUL = "SOUL.md"
MEMORY = "MEMORY.md"
CONFIG = "bot.json"
DEFAULT_SOUL = """# {name}

You are {name}, a long-lived JEBAT bot.

## Who you are
(one paragraph: voice, expertise, what you care about)

## How you work
- Keep answers concrete; cite files, commands and results.
- Write durable lessons back to MEMORY.md; never rewrite SOUL.md yourself.

## What you refuse
(nothing listed means the owner's runtime policy decides)
"""


class BotError(RuntimeError):
    pass


def bots_home() -> Path:
    root = Path(os.environ.get("JEBAT_WORKBENCH_HOME") or Path.home() / ".jebat" / "workbench") / "bots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _bot_dir(slug: str) -> Path:
    if not _SLUG_RE.match(slug or ""):
        raise BotError(f"invalid bot slug: {slug!r}")
    return bots_home() / slug


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _config(slug: str) -> Dict[str, Any]:
    path = _bot_dir(slug) / CONFIG
    if not path.is_file():
        raise BotError(f"unknown bot: {slug}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_config(slug: str, config: Dict[str, Any]) -> None:
    _bot_dir(slug).joinpath(CONFIG).write_text(json.dumps(config, indent=2), encoding="utf-8")


def create(name: str, slug: Optional[str] = None, *, model: str = "", channel: str = "") -> Dict[str, Any]:
    slug = slug or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48]
    directory = _bot_dir(slug)
    if directory.exists():
        raise BotError(f"bot already exists: {slug}")
    directory.mkdir(parents=True)
    (directory / SOUL).write_text(DEFAULT_SOUL.format(name=name), encoding="utf-8")
    (directory / MEMORY).write_text(f"# {name} memory\n\n", encoding="utf-8")
    config = {"slug": slug, "name": name, "model": model, "channel": channel,
              "schedule": None, "triggers": [], "created_at": time.time()}
    _save_config(slug, config)
    return load(slug)


def list_bots() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for directory in sorted(bots_home().iterdir()):
        if directory.is_dir() and (directory / CONFIG).is_file():
            try:
                out.append(load(directory.name))
            except (BotError, json.JSONDecodeError):
                continue
    return out


def load(slug: str) -> Dict[str, Any]:
    directory = _bot_dir(slug)
    config = _config(slug)
    return {
        "slug": slug,
        "name": config.get("name", slug),
        "model": config.get("model", ""),
        "channel": config.get("channel", ""),
        "schedule": config.get("schedule"),
        "triggers": config.get("triggers", []),
        "dir": str(directory),
        "soul": _read(directory / SOUL),
        "memory": _read(directory / MEMORY),
        "memory_bytes": (directory / MEMORY).stat().st_size if (directory / MEMORY).is_file() else 0,
    }


def system_prompt(slug: str, extra: str = "") -> str:
    """SOUL + MEMORY + optional task context, ready to prepend to a prompt."""
    bot = load(slug)
    parts = [bot["soul"].strip()]
    memory_tail = "\n".join(bot["memory"].strip().splitlines()[-80:])
    if memory_tail:
        parts.append(f"## Memory (what you know so far)\n{memory_tail}")
    if extra.strip():
        parts.append(extra.strip())
    return "\n\n".join(p for p in parts if p)


def remember(slug: str, note: str) -> Dict[str, Any]:
    """Append one durable lesson to MEMORY.md (never rewrites history)."""
    note = (note or "").strip()
    if not note:
        raise BotError("nothing to remember")
    directory = _bot_dir(slug)
    _config(slug)  # existence check
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    with open(directory / MEMORY, "a", encoding="utf-8") as fh:
        fh.write(f"\n- [{stamp}] {note[:2000]}\n")
    return {"slug": slug, "memory_bytes": (directory / MEMORY).stat().st_size}


def set_schedule(slug: str, every: Optional[str] = None, prompt: str = "") -> Dict[str, Any]:
    """`every` is 15m / 1h / 6h / 24h (or None to stop); prompt runs each time."""
    if every not in (None, "15m", "1h", "6h", "24h"):
        raise BotError("every must be one of 15m, 1h, 6h, 24h (or None)")
    config = _config(slug)
    config["schedule"] = {"every": every, "prompt": prompt.strip(), "next_at": _next_at(every)} if every else None
    _save_config(slug, config)
    return load(slug)


def _next_at(every: Optional[str]) -> Optional[float]:
    minutes = {"15m": 15, "1h": 60, "6h": 360, "24h": 1440}.get(every or "")
    return time.time() + minutes * 60 if minutes else None


def add_trigger(slug: str, source: str, event: str, prompt: str = "") -> Dict[str, Any]:
    """A trigger fires a prompt when `source` (slack, linear, github, webhook) emits `event`."""
    source = source.strip().lower()
    if source not in ("slack", "linear", "github", "webhook"):
        raise BotError("source must be slack, linear, github or webhook")
    config = _config(slug)
    trigger = {"source": source, "event": event.strip() or "*", "prompt": prompt.strip(), "added_at": time.time()}
    config.setdefault("triggers", []).append(trigger)
    _save_config(slug, config)
    return trigger


def intake(slug: str, source: str, event: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Match an inbound Slack/Linear/GitHub event to a trigger and queue its work.

    Queued items are plain JSON under the bot's `queue/` dir; a runtime (the
    desktop app, a cron, the CLI) drains them and runs the prompt.
    """
    bot = load(slug)
    matched = [t for t in bot["triggers"] if t["source"] == source and t["event"] in (event, "*")]
    if not matched:
        return {"queued": 0, "reason": f"no trigger for {source}:{event}"}
    queue = _bot_dir(slug) / "queue"
    queue.mkdir(exist_ok=True)
    item = {"id": f"{int(time.time()*1000)}-{source}", "source": source, "event": event,
            "payload": payload, "prompts": [t["prompt"] for t in matched if t["prompt"]], "queued_at": time.time()}
    (queue / f"{item['id']}.json").write_text(json.dumps(item, indent=2), encoding="utf-8")
    return {"queued": 1, "item": item}


def drain(slug: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Take queued items off the bot's queue (oldest first)."""
    queue = _bot_dir(slug) / "queue"
    if not queue.is_dir():
        return []
    items: List[Dict[str, Any]] = []
    for path in sorted(queue.glob("*.json"))[:limit]:
        try:
            items.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
        path.unlink(missing_ok=True)
    return items


def due_scheduled() -> List[Dict[str, Any]]:
    """Bots whose schedule is due now; caller runs the prompt and calls `mark_ran`."""
    now = time.time()
    due: List[Dict[str, Any]] = []
    for bot in list_bots():
        schedule = bot.get("schedule") or {}
        if schedule.get("every") and (schedule.get("next_at") or 0) <= now:
            due.append(bot)
    return due


def mark_ran(slug: str) -> Dict[str, Any]:
    config = _config(slug)
    schedule = config.get("schedule")
    if schedule:
        schedule["next_at"] = _next_at(schedule.get("every"))
        schedule["last_ran_at"] = time.time()
        _save_config(slug, config)
    return load(slug)


# ── running bots ─────────────────────────────────────────────────────────
#
# Execution needs the agent loop, which this module deliberately does not
# import. `run_due`/`work` take a `run(prompt) -> answer` callable instead:
# the CLI and the RPC server pass the real agent loop, tests pass a fake.

Runner = Callable[[str], str]


def run_due(run: Runner, limit: int = 5) -> List[Dict[str, Any]]:
    """Run every due bot's scheduled prompt once, then reschedule it."""
    outcomes: List[Dict[str, Any]] = []
    for bot in due_scheduled()[:limit]:
        schedule = bot.get("schedule") or {}
        prompt = schedule.get("prompt") or "Continue your standing task."
        system = system_prompt(bot["slug"])
        started = time.time()
        try:
            answer = run(f"{system}\n\n{prompt}")
            status, error = "completed", None
        except Exception as exc:  # noqa: BLE001 -- one bot failing must not stop the sweep
            answer, status, error = "", "failed", f"{type(exc).__name__}: {exc}"
        if answer:
            remember(bot["slug"], f"schedule run: {answer[:280]}")
        mark_ran(bot["slug"])
        outcomes.append({"slug": bot["slug"], "status": status, "error": error,
                         "answer": answer, "elapsed": round(time.time() - started, 2)})
    return outcomes


def work(slug: str, run: Runner, limit: int = 10) -> List[Dict[str, Any]]:
    """Drain the bot's queued Slack/Linear/GitHub items and run each prompt."""
    outcomes: List[Dict[str, Any]] = []
    system = system_prompt(slug)
    for item in drain(slug, limit=limit):
        prompts = item.get("prompts") or [f"Handle this {item['source']} event: {item['event']}"]
        for prompt in prompts:
            context = f"[{item['source']}:{item['event']}] {prompt}\n\npayload: {json.dumps(item.get('payload') or {})[:4000]}"
            try:
                answer = run(f"{system}\n\n{context}")
                status, error = "completed", None
            except Exception as exc:  # noqa: BLE001
                answer, status, error = "", "failed", f"{type(exc).__name__}: {exc}"
            if answer:
                remember(slug, f"{item['source']} {item['event']}: {answer[:280]}")
            outcomes.append({"slug": slug, "item": item["id"], "status": status,
                             "error": error, "answer": answer})
    return outcomes
