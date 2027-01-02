"""The status line under the prompt.

omp and opencode keep a persistent row of state next to the prompt
(model, mode, path, git, context, cost) instead of burying it in boxed
panels. This is JEBAT's version: a small, segment-configurable line.

    model │ mode │ branch* │ ctx 42% │ $0.0123

Segments are opt-in through a list, so a narrow terminal (or a user with
opinions) can drop any of them. Every segment is best-effort: a status
line must never raise, because it renders inside the input loop.
"""
from __future__ import annotations

import subprocess
from typing import Any, Callable, Dict, List

DEFAULT_SEGMENTS = ["model", "mode", "git", "ctx", "tool", "cost"]


def _git_segment(cwd: str) -> str:
    """Branch name plus a dirty marker, or empty outside a repo."""
    try:
        r = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd,
                           capture_output=True, text=True, timeout=2)
        if r.returncode or not r.stdout.strip():
            return ""
        branch = r.stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=cwd,
                               capture_output=True, text=True, timeout=2)
        return branch + ("*" if dirty.stdout.strip() else "")
    except Exception:
        return ""


def _ctx_segment(state: Dict[str, Any]) -> str:
    used = int(state.get("tokens") or 0)
    limit = int(state.get("ctx_max") or 0)
    if not used:
        return ""
    if limit:
        return f"ctx {min(100, used * 100 // limit)}%"
    return f"{used:,} tok"


def _cost_segment(state: Dict[str, Any]) -> str:
    cost = float(state.get("cost_usd") or 0.0)
    return f"${cost:.4f}" if cost > 0 else ""


def _tool_segment(state: Dict[str, Any]) -> str:
    """Active tool with a short progress bar (Kiro's live status idea)."""
    name = str(state.get("tool") or "")
    if not name:
        return ""
    done = int(state.get("tool_done") or 0)
    total = int(state.get("tool_total") or 0)
    if total > 0:
        filled = min(10, max(0, done * 10 // total))
        return f"{name} [{'█' * filled}{'░' * (10 - filled)}] {done}/{total}"
    return name


_SEGMENTS: Dict[str, Callable[[Any, Dict[str, Any]], str]] = {
    "model": lambda ctx, st: str(st.get("model") or ""),
    "mode": lambda ctx, st: str(st.get("mode") or ""),
    "provider": lambda ctx, st: str(st.get("provider") or ""),
    "git": lambda ctx, st: _git_segment(str(st.get("cwd") or ".")),
    "ctx": lambda ctx, st: _ctx_segment(st),
    "cost": lambda ctx, st: _cost_segment(st),
    "tokens": lambda ctx, st: f"{int(st.get('tokens') or 0):,} tok",
    "time": lambda ctx, st: str(st.get("time") or ""),
    "tool": lambda ctx, st: _tool_segment(st),
}


def render(state: Dict[str, Any], segments: List[str] | None = None,
           color: Any = None, sep: str = "│") -> str:
    """One status line as plain text (no colour codes)."""
    parts = []
    for name in (segments or DEFAULT_SEGMENTS):
        fn = _SEGMENTS.get(name)
        if fn is None:
            continue
        try:
            value = fn(None, state)
        except Exception:
            value = ""
        if value:
            parts.append(value)
    return f" {f' {sep} '.join(parts)} " if parts else ""


def print_status(state: Dict[str, Any], segments: List[str] | None = None,
                 use_color: bool = True) -> None:
    """Render the status line with the CLI palette."""
    text = render(state, segments)
    if not text.strip():
        return
    if not use_color:
        print(text)
        return
    from jebat_cli_new.theme import C

    print(f"{C.TEXT_DIM}{text}{C.RESET}")


# ─── Key hints ──────────────────────────────────────────────────────────
#
# The hint is the only place key bindings are surfaced at the prompt
# (/help lists commands, not keys). It must be HONEST: Ctrl+C exits at the
# prompt and only cancels while a run is in progress.
HINT_SEGMENTS: List[tuple[str, str]] = [
    ("/", "commands"),
    ("Ctrl+B", "panel"),
    ("@", "files"),
    ("!", "shell"),
    ('"""', "multi-line"),
    ("Tab", "complete"),
    ("Ctrl+O", "cards"),
    ("Ctrl+C", "cancel run"),
    ("Ctrl+D", "exit"),
]

# Shown while a run is in progress: the one binding that matters then.
RUNNING_HINT: List[tuple[str, str]] = [("Ctrl+C", "cancel this run")]


def hint_text(segments: List[tuple[str, str]] | None = None) -> str:
    return "  ".join(f"{key} {label}" for key, label in (segments or HINT_SEGMENTS))


def fit_hint(width: int, available: str = "", segments: List[tuple[str, str]] | None = None) -> str:
    """Drop hint segments from the right until the row fits `width`.

    The toolbar must never wrap: a wrapped hint pushes the prompt up and
    makes the layout jump. Status text is kept whole; the hint gives way.
    """
    budget = width - len(available) - 3  # separators and margin
    kept = []
    for key, label in (segments or HINT_SEGMENTS):
        candidate = "  ".join(f"{k} {l}" for k, l in kept + [(key, label)])
        if len(candidate) > budget:
            break
        kept.append((key, label))
    return hint_text(kept) if kept else ""


def render_hint(segments: List[tuple[str, str]] | None = None, use_color: bool = True) -> str:
    """Key chips (reverse video) with dim descriptions."""
    from jebat_cli_new.theme import C, USE_COLOR

    parts = []
    for key, label in (segments or HINT_SEGMENTS):
        if use_color and USE_COLOR:
            parts.append(f"\033[7m {key} \033[0m {C.DIM}{label}{C.RESET}")
        else:
            parts.append(f"{key} {label}")
    return "  ".join(parts)



def update(status_state: Dict[str, Any], **changes: Any) -> Dict[str, Any]:
    """Apply changes to the shared status state, dropping None keys."""
    for key, value in changes.items():
        if value is None:
            status_state.pop(key, None)
        else:
            status_state[key] = value
    return status_state


def render_live(status_state: Dict[str, Any], width: int | None = None) -> str:
    """Render the *running* toolbar: status + one running hint, width-aware.

    Kept here so the REPL and the approval prompt agree on what the toolbar
    looks like while a tool is executing.
    """
    text = render(status_state).strip()
    if width and width > 0:
        hint = fit_hint(width, text, segments=RUNNING_HINT).strip()
        if text and hint:
            return f"{text} · {hint}"[:max(1, width)]
        return (text or hint)[:max(1, width)]
    return text
