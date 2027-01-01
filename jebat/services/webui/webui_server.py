"""
JEBAT WebUI - Simplified Version

A reliable web interface for JEBAT AI Assistant.
"""

import asyncio
import hmac
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[3]

# Router for WebUI
webui_router = APIRouter(tags=["webui"])

# Store for active connections
active_connections: Dict[str, WebSocket] = {}


# ==================== Models ====================


class ChatMessage(BaseModel):
    user_id: str
    message: str
    thinking_mode: Optional[str] = "deliberate"
    preset: Optional[str] = "default"
    conversation_id: Optional[str] = None
    agent_profile_id: Optional[str] = None
    agent_to_agent: Optional[bool] = None
    harness: Optional[str] = None
    peer_agent_profile_id: Optional[str] = None
    max_rounds: Optional[int] = Field(default=None, ge=1, le=3)
    cwd: Optional[str] = Field(default=None, max_length=4096)
    worktree_id: Optional[str] = Field(default=None, max_length=255)
    provider: Optional[str] = Field(default=None, max_length=255)
    model: Optional[str] = Field(default=None, max_length=255)
    role: Optional[str] = Field(default=None, max_length=64)
    tool: Optional[Dict[str, Any]] = None


class AgentToAgentSettingsRequest(BaseModel):
    enabled: bool = False
    harness: str = "jebat"
    peer_agent_profile_id: Optional[str] = None
    max_rounds: int = Field(default=1, ge=1, le=3)


A2A_HARNESSES = [
    {"id": "jebat", "label": "Full JEBAT harness", "description": "Complete JEBAT operator harness (agents, skills, memory).", "bin": None},
    {"id": "hermes", "label": "Hermes", "description": "Hermes Agent harness.", "bin": "hermes", "fallbacks": ["/usr/local/bin/hermes", "/opt/hermes/.venv/bin/hermes", "/home/humm1ngb1rd/.local/bin/hermes"]},
    {"id": "openclaw", "label": "OpenClaw", "description": "OpenClaw workspace harness.", "bin": "openclaw", "fallbacks": ["/usr/bin/openclaw"]},
    {"id": "deepseek", "label": "DeepSeek harness", "description": "DeepSeek agent harness.", "bin": "deepseek"},
    {"id": "muse", "label": "Muse", "description": "Muse agent function.", "bin": "muse"},
]
AGENT_TO_AGENT_SETTINGS: Dict[str, Any] = {
    "enabled": False,
    "harness": "jebat",
    "peer_agent_profile_id": None,
    "max_rounds": 1,
}
_HANDOFF_RE = re.compile(r"^\s*HANDOFF\s+@([^:\n]+?)\s*:\s*(.+?)\s*$", re.MULTILINE)

# Visible handoff audit (T14): one record per completed handoff batch.
CHAT_A2A_AUDIT: List[Dict[str, Any]] = []


def _save_a2a_audit() -> None:
    _write_json(_data_path("a2a_audit.json"), CHAT_A2A_AUDIT[-200:])


def _load_a2a_audit() -> None:
    saved = _read_json(_data_path("a2a_audit.json"), [])
    if isinstance(saved, list):
        CHAT_A2A_AUDIT[:] = saved



def _harness_available(spec: Dict[str, Any]) -> bool:
    harness_id = spec.get("id")
    if harness_id == "jebat":
        return True
    if os.environ.get(f"JEBAT_HARNESS_CMD_{harness_id.upper()}"):
        return True
    names = [spec.get("bin")] + list(spec.get("fallbacks") or [])
    for name in names:
        if not name:
            continue
        if name.startswith("/"):
            if Path(name).exists():
                return True
        elif shutil.which(name):
            return True
    if harness_id == "hermes" and shutil.which("docker") and Path("/var/run/docker.sock").exists():
        try:
            import subprocess
            out = subprocess.run(
                ["docker", "ps", "--filter", "name=^/nusabyte-orchestrator$", "--format", "{{.Names}}"],
                capture_output=True, text=True, timeout=3,
            )
            if "nusabyte-orchestrator" in (out.stdout or ""):
                return True
        except Exception:
            pass
    return False


def _harness_command(harness_id: str, prompt: str) -> Optional[list[str]]:
    override = os.environ.get(f"JEBAT_HARNESS_CMD_{harness_id.upper()}")
    if override:
        return [part.replace("{prompt}", prompt) if part == "{prompt}" else part for part in override.split()] if "{prompt}" in override else override.split() + [prompt]
    if harness_id == "hermes":
        if shutil.which("hermes"):
            return ["hermes", "-z", prompt]
        if shutil.which("docker"):
            return [
                "docker", "exec", "-u", "10000", "-e", "HOME=/opt/data",
                "nusabyte-orchestrator", "/opt/hermes/.venv/bin/hermes", "-z", prompt,
            ]
    elif harness_id == "openclaw":
        if shutil.which("openclaw"):
            return ["openclaw", "agent", "--local", "--agent", "main", "--message", prompt]
    elif harness_id == "deepseek":
        if shutil.which("deepseek"):
            return ["deepseek", prompt]
    elif harness_id == "muse":
        if shutil.which("muse"):
            return ["muse", prompt]
    return None


async def _run_harness_prompt(harness_id: str, prompt: str, timeout: float = 180.0) -> str:
    """Run a one-shot prompt through an external harness CLI and return its reply."""
    cmd = _harness_command(harness_id, prompt)
    if not cmd:
        raise RuntimeError(f"{harness_id} harness is not installed")
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"},
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"{harness_id} harness timed out after {int(timeout)}s")
    text = (stdout or b"").decode("utf-8", "replace")
    if proc.returncode != 0:
        detail = (stderr or b"").decode("utf-8", "replace").strip() or text.strip()
        raise RuntimeError(f"{harness_id} harness failed (exit {proc.returncode}): {detail[:400]}")
    clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text).strip()
    if not clean:
        raise RuntimeError(f"{harness_id} harness returned an empty reply")
    return clean


def _agent_to_agent_payload() -> Dict[str, Any]:
    harnesses = [
        {
            "id": spec["id"],
            "label": spec["label"],
            "description": spec["description"],
            "available": _harness_available(spec),
        }
        for spec in A2A_HARNESSES
    ]
    return {**AGENT_TO_AGENT_SETTINGS, "harnesses": harnesses}


def _persist_agent_to_agent() -> None:
    _write_json(_data_path("agent_to_agent.json"), AGENT_TO_AGENT_SETTINGS)


def _a2a_prompt_addon(user_id: str, primary_profile_id: Optional[str], config: Dict[str, Any]) -> str:
    if not config.get("enabled"):
        return ""
    harness_id = config.get("harness") or "jebat"
    harness = next((item for item in A2A_HARNESSES if item["id"] == harness_id), A2A_HARNESSES[0])
    peers = [
        profile for profile in AGENT_PROFILES.values()
        if profile.get("user_id") == user_id and profile.get("id") != primary_profile_id
    ]
    peer_names = ", ".join(profile.get("name", "agent") for profile in peers[:12]) or "none configured"
    return (
        f"\n\n[Agent-to-agent mode ON — harness: {harness['label']}] "
        f"Available peer agents: {peer_names}. "
        "You may hand work to another agent by replying with a line exactly like "
        "`HANDOFF @<Agent Name>: <task for that agent>` followed by nothing else on that line. "
        "Use HANDOFF only when delegation genuinely helps; otherwise answer directly."
    )


def _resolve_peer_profile(
    user_id: str,
    peer_name: str,
    preferred_id: Optional[str],
    task: str = "",
) -> Optional[Dict[str, Any]]:
    peers = [p for p in AGENT_PROFILES.values() if p.get("user_id") == user_id]
    needle = (peer_name or "").strip().casefold()
    preferred = AGENT_PROFILES.get(preferred_id or "")
    if not preferred or preferred.get("user_id") != user_id:
        preferred = None
    if needle and needle not in {"auto", "any", "peer"}:
        for profile in peers:
            if str(profile.get("name", "")).strip().casefold() == needle:
                return profile
        return preferred
    # Auto routing: score peers by capability/name/description overlap with the task.
    words = {w for w in re.findall(r"[a-z0-9]+", (task or "").casefold()) if len(w) > 2}
    best = None
    best_score = -1
    candidates = ([preferred] if preferred else []) + [p for p in peers if p is not preferred]
    for profile in candidates:
        hay = " ".join([
            str(profile.get("name", "")),
            str(profile.get("description", "")),
            " ".join(str(c) for c in (profile.get("capabilities") or [])),
            str(profile.get("agent_type", "")),
        ]).casefold()
        score = sum(1 for w in words if w in hay)
        if preferred is profile:
            score += 1
        if score > best_score:
            best, best_score = profile, score
    return best or preferred or (peers[0] if peers else None)


async def _run_a2a_handoffs(
    *,
    response_text: str,
    message: "ChatMessage",
    user_id: str,
    primary_profile_id: Optional[str],
    config: Dict[str, Any],
) -> str:
    """Resolve HANDOFF markers by asking the named peer agent and appending its reply."""
    if not config.get("enabled"):
        return response_text
    from jebat.llm import generate_chat_reply

    extra = ""
    current = response_text
    rounds = max(1, min(int(config.get("max_rounds") or 1), 3))
    if getattr(message, "conversation_id", None):
        _conv = CHAT_CONVERSATIONS.get(message.conversation_id)
        if _conv and _conv.get("a2a_paused"):
            rounds = 0
    handoffs: list[Dict[str, Any]] = []
    fallback_note = ""
    for _ in range(rounds):
        match = _HANDOFF_RE.search(current or "")
        if not match:
            break
        peer_name, task = match.group(1).strip(), match.group(2).strip()
        peer = _resolve_peer_profile(
            user_id, peer_name,
            message.peer_agent_profile_id or config.get("peer_agent_profile_id"),
            task=task,
        )
        if not peer:
            extra += f"\n\n— agent-to-agent: no peer agent named @{peer_name} was found —"
            break
        guidance = peer.get("system_prompt") or peer.get("description") or ""
        peer_prompt = f"You are {peer.get('name', 'peer')}, a {peer.get('agent_type', 'conversational')} agent.\n{guidance}"
        harness_id = config.get("harness") or "jebat"
        harness = next((item for item in A2A_HARNESSES if item["id"] == harness_id), A2A_HARNESSES[0])
        peer_reply = None
        harness_note = ""
        if harness_id != "jebat" and _harness_available(harness):
            try:
                peer_reply = await _run_harness_prompt(
                    harness_id,
                    f"{peer_prompt}\n\nTask from another agent:\n{task}",
                )
            except Exception as exc:  # noqa: BLE001
                harness_note = f" (fallback to JEBAT runtime: {str(exc)[:120]})"
        if peer_reply is None:
            try:
                peer_reply, _provider, _cfg = await generate_chat_reply(
                    prompt=task,
                    mode=message.thinking_mode,
                    preset=message.preset,
                    provider_override=RUNTIME_OVERRIDES["provider"],
                    model_override=peer.get("model") or RUNTIME_OVERRIDES["model"],
                    system_prompt_override=peer_prompt,
                )
            except Exception as exc:  # noqa: BLE001
                extra += f"\n\n— @{peer.get('name', 'peer')} could not reply: {exc} —"
                break
        block = f"\n\n— @{peer.get('name', 'peer')} ({harness['label']}{harness_note}) replied —\n{peer_reply}"
        extra += block
        handoffs.append({
            "peer": peer.get("name", "peer"),
            "harness": harness["label"],
            "task": task[:200],
            "replied": True,
            "fallback": bool(harness_note),
            "note": harness_note,
        })
        if harness_note:
            fallback_note = harness_note
        current = peer_reply
        if not _HANDOFF_RE.search(current):
            break
    try:
        if handoffs:
            CHAT_A2A_AUDIT.append({
                "conversation_id": getattr(message, "conversation_id", None),
                "user_id": user_id,
                "handoffs": handoffs,
                "fallback": fallback_note,
                "rounds_requested": rounds,
                "at": _now_iso(),
            })
            _save_a2a_audit()
    except Exception:  # noqa: BLE001 -- audit must not break a reply
        pass
    return response_text + extra


class ConversationCreateRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=255)
    title: Optional[str] = Field(default=None, max_length=255)
    cwd: Optional[str] = Field(default=None, max_length=4096)
    worktree_id: Optional[str] = Field(default=None, max_length=255)
    provider: Optional[str] = Field(default=None, max_length=255)
    model: Optional[str] = Field(default=None, max_length=255)
    role: Optional[str] = Field(default=None, max_length=64)
    harness: Optional[str] = Field(default=None, max_length=64)


class ThreadUpdateRequest(BaseModel):
    """PATCH payload for a thread: title/cwd/model/etc plus pin/archive."""

    title: Optional[str] = Field(default=None, max_length=255)
    cwd: Optional[str] = Field(default=None, max_length=4096)
    worktree_id: Optional[str] = Field(default=None, max_length=255)
    provider: Optional[str] = Field(default=None, max_length=255)
    model: Optional[str] = Field(default=None, max_length=255)
    role: Optional[str] = Field(default=None, max_length=64)
    harness: Optional[str] = Field(default=None, max_length=64)
    pinned: Optional[bool] = None
    archived: Optional[bool] = None


class WorkspaceCommitRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)


class WorkspacePrRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default="", max_length=20000)


class WorkspaceRollbackRequest(BaseModel):
    checkpoint_id: str = Field(default="", max_length=255)


class AgentProfileCreateRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    agent_type: str = Field(default="conversational", max_length=50)
    personality: str = Field(default="professional", max_length=50)
    capabilities: List[str] = Field(default_factory=list, max_length=20)
    provider: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=255)
    system_prompt: str = Field(default="", max_length=4000)


class AgentRunPlanRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=255)
    agent_profile_id: str = Field(min_length=1)
    objective: str = Field(min_length=1, max_length=4000)
    conversation_id: Optional[str] = None


class HermesRunRequest(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    solution: str = Field(default="codebase-investigator", max_length=100)
    agents: int = Field(default=3, ge=2, le=3)
    provider: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=255)


class ThinkRequest(BaseModel):
    problem: str
    mode: str = "deliberate"
    timeout: Optional[float] = 30.0


class RuntimeControlRequest(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None


class ProviderAuthRequest(BaseModel):
    provider: str
    secret: Optional[str] = None
    host: Optional[str] = None


class GoogleOAuthStartRequest(BaseModel):
    client_id: Optional[str] = None
    client_secret: Optional[str] = None


class GoogleOAuthPollRequest(BaseModel):
    device_code: str


GOOGLE_OAUTH_SESSIONS: Dict[str, Dict[str, Any]] = {}


RUNTIME_OVERRIDES: Dict[str, Optional[str]] = {"provider": None, "model": None}
CHAT_CONVERSATIONS: Dict[str, Dict[str, Any]] = {}
AGENT_PROFILES: Dict[str, Dict[str, Any]] = {}
AGENT_RUNS: Dict[str, Dict[str, Any]] = {}


class ChannelConnectRequest(BaseModel):
    channel: str
    config: Dict[str, Any]


class WorkstationConnectRequest(BaseModel):
    workstation: str
    path: Optional[str] = None
    notes: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_user: Optional[str] = None
    deploy_path: Optional[str] = None


class WorkstationActionRequest(BaseModel):
    workstation: str


class SahabatBriefingRequest(BaseModel):
    timezone: str = "Asia/Kuala_Lumpur"
    extra_context: Optional[str] = None


class SahabatTaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    priority: str = "medium"
    category: str = "general"
    due_date: Optional[str] = None
    tags: List[str] = Field(default_factory=list)


class SahabatTaskUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=500)
    description: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    category: Optional[str] = None
    due_date: Optional[str] = None


class SahabatMeetingRequest(BaseModel):
    transcript: str = Field(min_length=1)
    title: Optional[str] = None
    generate_followup: bool = False


CHANNEL_CONNECTIONS: Dict[str, Dict[str, Any]] = {}
WORKSTATION_CONNECTIONS: Dict[str, Dict[str, Any]] = {}
CHANNEL_SECRETS: Dict[str, Dict[str, Any]] = {}
ACTIVE_CHANNELS: Dict[str, Any] = {}
CHANNEL_TASKS: Dict[str, asyncio.Task] = {}
STATE_LOCK = asyncio.Lock()
STATE_LOADED = False
DATA_DIR: Optional[Path] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_data_dir() -> Path:
    candidates = [
        Path("/app/data/webui"),
        REPO_ROOT / ".webui_state",
        Path(tempfile.gettempdir()) / "jebat_webui_state",
    ]
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok")
            probe.unlink(missing_ok=True)
            return candidate
        except Exception:
            continue
    raise RuntimeError("no writable webui state directory available")


def _data_path(filename: str) -> Path:
    global DATA_DIR
    if DATA_DIR is None:
        DATA_DIR = _resolve_data_dir()
    return DATA_DIR / filename


_ULTRA_LOOP_INSTANCE = None


async def _get_ultra_loop():
    """Lazily build a runtime Ultra-Loop bridge for channel adapters."""
    global _ULTRA_LOOP_INSTANCE
    if _ULTRA_LOOP_INSTANCE is not None:
        return _ULTRA_LOOP_INSTANCE

    from jebat.features.ultra_loop import create_ultra_loop

    loop = create_ultra_loop(enable_db_persistence=False)
    try:
        from jebat.features.ultra_think import create_ultra_think

        loop.ultra_think = await create_ultra_think(config={"max_thoughts": 20})
    except Exception as exc:
        logger.warning("Channel bridge: ultra_think unavailable: %s", exc)
        loop.ultra_think = None

    _ULTRA_LOOP_INSTANCE = loop
    return loop


def _whatsapp_verify_token() -> Optional[str]:
    """Resolve the WhatsApp verify token from an active channel or env."""
    channel = ACTIVE_CHANNELS.get("whatsapp")
    if channel is not None and getattr(channel, "verify_token", None):
        return channel.verify_token
    return os.environ.get("WHATSAPP_VERIFY_TOKEN")


def _ensure_data_dir() -> None:
    _data_path(".init")


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        logger.exception("Failed to read JSON state: %s", path)
        return default


def _write_json(path: Path, payload: Any, chmod_600: bool = False) -> None:
    _ensure_data_dir()
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))
    if chmod_600:
        path.chmod(0o600)


def _provider_env_targets(provider: str) -> list[str]:
    mapping = {
        "openai": ["OPENAI_API_KEY"],
        "google": ["GOOGLE_API_KEY"],
        "anthropic": ["ANTHROPIC_API_KEY"],
        "openrouter": ["OPENROUTER_API_KEY"],
        "llamacpp": ["LLAMA_CPP_HOST"],
        "ollama": ["OLLAMA_HOST"],
    }
    targets = mapping.get(provider)
    if targets is not None:
        return targets
    from jebat.features.auth.custom_providers import get_custom_provider

    cp = get_custom_provider(provider)
    if cp is not None:
        return [cp.api_key_env, cp.base_url_env]
    return []


def _read_provider_auth_store() -> Dict[str, str]:
    data = _read_json(_data_path("provider_auth.json"), {})
    return data if isinstance(data, dict) else {}


def _write_provider_auth_store(store: Dict[str, str]) -> None:
    _write_json(_data_path("provider_auth.json"), store, chmod_600=True)


def _sanitize_channel_state(channel: str, state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "channel": channel,
        "status": state.get("status", "unknown"),
        "required": state.get("required", []),
        "missing": state.get("missing", []),
        "updated_at": state.get("updated_at"),
        "config_keys": state.get("config_keys", []),
        "active": state.get("active", False),
        "last_error": state.get("last_error"),
        "instructions": state.get("instructions"),
    }


def _sanitize_workstation_state(name: str, state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "workstation": name,
        "status": state.get("status", "unknown"),
        "path": state.get("path"),
        "notes": state.get("notes", ""),
        "ssh_host": state.get("ssh_host"),
        "ssh_user": state.get("ssh_user"),
        "deploy_path": state.get("deploy_path"),
        "updated_at": state.get("updated_at"),
        "health": state.get("health"),
    }


_OLLAMA_MODELS_CACHE: Dict[str, Any] = {"fetched_at": 0.0, "models": None}


def _ollama_installed_models() -> list[str] | None:
    """Installed Ollama model names, or None when the daemon is unreachable.

    TTL-cached (60s) so page polls never hammer the daemon. /api/tags does
    not load models, so a live daemon answers in milliseconds.
    """
    global _OLLAMA_MODELS_CACHE
    cache_age = time.time() - _OLLAMA_MODELS_CACHE["fetched_at"]
    cached_models = _OLLAMA_MODELS_CACHE["models"]
    if cached_models is not None and cache_age < 60:
        return list(cached_models)
    if cached_models is None and _OLLAMA_MODELS_CACHE["fetched_at"] > 0 and cache_age < 30:
        return None  # negative cache: daemon was down recently, don't retry every poll
    try:
        from jebat.llm import load_llm_config

        host = load_llm_config().ollama_host
    except Exception:
        host = "http://127.0.0.1:11434"
    try:
        import httpx

        with httpx.Client(timeout=1.5) as client:
            response = client.get(f"{host}/api/tags")
            response.raise_for_status()
        names = sorted(
            str(item.get("name", "")).strip()
            for item in response.json().get("models", [])
            if str(item.get("name", "")).strip()
        )
    except Exception:
        # Unreachable daemon: fail open (callers skip validation)
        _OLLAMA_MODELS_CACHE = {"fetched_at": time.time(), "models": None}
        return None
    _OLLAMA_MODELS_CACHE = {"fetched_at": time.time(), "models": names}
    return names


def _provider_model_catalog() -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {
        "openai": {
            "label": "OpenAI",
            "supports_custom": False,
            "models": [
                "gpt-5.4",
                "gpt-5.4-mini",
                "gpt-5.3-codex",
                "gpt-5.2",
            ],
        },
        "google": {
            "label": "Google",
            "supports_custom": False,
            "models": [
                "gemini-3-flash-preview",
                "gemini-3.1-pro-preview",
                "gemini-2.5-pro",
            ],
        },
        "anthropic": {
            "label": "Anthropic",
            "supports_custom": False,
            "models": [
                "claude-sonnet-4-5",
                "claude-opus-4-1",
                "claude-3-7-sonnet-latest",
            ],
        },
        "openrouter": {
            "label": "OpenRouter",
            "supports_custom": True,
            "models": [
                "openai/gpt-5.4",
                "anthropic/claude-sonnet-4-5",
                "google/gemini-2.5-pro",
            ],
        },
        "llamacpp": {
            "label": "llama.cpp",
            "supports_custom": True,
            "models": [],
        },
        "ollama": {
            "label": "Ollama",
            "supports_custom": True,
            "models": [
                "hermes3:8b",
                "qwen2.5-coder:7b",
                "hermes-sec-v2:latest",
                "llama3:8b",
            ],
        },
        "local": {
            "label": "Local",
            "supports_custom": False,
            "models": ["local-echo"],
        },
    }
    from jebat.features.auth.custom_providers import CUSTOM_PROVIDERS

    for pid, cp in CUSTOM_PROVIDERS.items():
        if pid not in catalog:
            catalog[pid] = {
                "label": cp.label,
                "supports_custom": True,
                "models": list(cp.default_models),
            }
    return catalog


def _default_model_for_provider(provider: str, configured_model: str) -> str:
    catalog = _provider_model_catalog()
    provider_entry = catalog.get(provider, {})
    models = provider_entry.get("models", [])
    if configured_model in models:
        return configured_model
    return models[0] if models else configured_model


async def _ensure_connection_state() -> None:
    global STATE_LOADED
    if STATE_LOADED:
        return
    async with STATE_LOCK:
        if STATE_LOADED:
            return
        CHANNEL_CONNECTIONS.update(_read_json(_data_path("channel_connections.json"), {}))
        CHANNEL_SECRETS.update(_read_json(_data_path("channel_secrets.json"), {}))
        WORKSTATION_CONNECTIONS.update(_read_json(_data_path("workstation_connections.json"), {}))
        RUNTIME_OVERRIDES.update(_read_json(_data_path("runtime_overrides.json"), {"provider": None, "model": None}))
        CHAT_CONVERSATIONS.update(_read_json(_data_path("conversations.json"), {}))
        AGENT_PROFILES.update(_read_json(_data_path("agent_profiles.json"), {}))
        AGENT_RUNS.update(_read_json(_data_path("agent_runs.json"), {}))
        _load_a2a_audit()
        saved_a2a = _read_json(_data_path("agent_to_agent.json"), {})
        if isinstance(saved_a2a, dict):
            for key in AGENT_TO_AGENT_SETTINGS:
                if key in saved_a2a:
                    AGENT_TO_AGENT_SETTINGS[key] = saved_a2a[key]
        STATE_LOADED = True
        await _reactivate_saved_channels()


async def _persist_channel_state() -> None:
    _write_json(_data_path("channel_connections.json"), CHANNEL_CONNECTIONS)
    _write_json(_data_path("channel_secrets.json"), CHANNEL_SECRETS, chmod_600=True)


def _persist_workstation_state() -> None:
    _write_json(_data_path("workstation_connections.json"), WORKSTATION_CONNECTIONS)


def _persist_runtime_state() -> None:
    _write_json(_data_path("runtime_overrides.json"), RUNTIME_OVERRIDES)


def _persist_conversations() -> None:
    _write_json(_data_path("conversations.json"), CHAT_CONVERSATIONS)


def _persist_agent_profiles() -> None:
    _write_json(_data_path("agent_profiles.json"), AGENT_PROFILES)


def _persist_agent_runs() -> None:
    _write_json(_data_path("agent_runs.json"), AGENT_RUNS)


def _agent_profile_summary(profile: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: profile[key]
        for key in (
            "id", "name", "description", "agent_type", "personality", "capabilities",
            "provider", "model", "created_at", "updated_at",
        )
    }


def _agent_run_summary(run: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: run[key]
        for key in (
            "id", "agent_profile_id", "agent_name", "conversation_id", "objective",
            "status", "plan", "created_at", "updated_at",
        )
    }


def _conversation_summary(conversation: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": conversation["id"],
        "title": conversation["title"],
        "created_at": conversation["created_at"],
        "updated_at": conversation["updated_at"],
        "message_count": len(conversation["messages"]),
    }


def _new_conversation(user_id: str, title: Optional[str] = None) -> Dict[str, Any]:
    timestamp = _now_iso()
    conversation = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "title": title or "New conversation",
        "created_at": timestamp,
        "updated_at": timestamp,
        "messages": [],
    }
    CHAT_CONVERSATIONS[conversation["id"]] = conversation
    return conversation


def _conversation_prompt(conversation: Dict[str, Any], profile: Optional[Dict[str, Any]] = None) -> str:
    messages = conversation["messages"][-12:]
    if len(messages) <= 1:
        prompt = messages[-1]["content"]
    else:
        transcript = "\n".join(
            f"{message['role'].title()}: {message['content']}" for message in messages
        )
        prompt = f"Continue this conversation.\n\n{transcript}\nAssistant:"

    if profile is None:
        return prompt

    guidance = profile.get("system_prompt") or profile.get("description")
    identity = f"You are {profile['name']}, a {profile['agent_type']} agent."
    return f"{identity}\n{guidance}\n\n{prompt}" if guidance else f"{identity}\n\n{prompt}"


async def _reactivate_saved_channels() -> None:
    for channel, state in list(CHANNEL_CONNECTIONS.items()):
        secret = CHANNEL_SECRETS.get(channel, {})
        if state.get("status") in {"active", "configured", "starting"} and secret:
            await _activate_channel(channel, secret, persist=False)


async def _activate_channel(channel: str, config: Dict[str, Any], persist: bool = True) -> Dict[str, Any]:
    state = CHANNEL_CONNECTIONS.setdefault(channel, {})
    state.setdefault("required", [])
    state["config_keys"] = sorted(config.keys())
    state["updated_at"] = _now_iso()
    state["active"] = False
    state["last_error"] = None

    try:
        loop = await _get_ultra_loop()

        if channel == "telegram":
            from jebat.integrations.channels.telegram import create_telegram_channel

            instance = await create_telegram_channel(
                bot_token=config["bot_token"], ultra_loop=loop
            )
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "whatsapp":
            from jebat.integrations.channels.whatsapp import create_whatsapp_channel

            instance = await create_whatsapp_channel(
                phone_number_id=config["phone_number_id"],
                access_token=config["access_token"],
                verify_token=config["verify_token"],
                ultra_loop=loop,
            )
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "slack":
            from jebat.integrations.channels.slack import SlackChannel

            instance = SlackChannel(
                bot_token=config["bot_token"],
                signing_secret=config["signing_secret"],
                ultra_loop=loop,
            )
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "discord":
            from jebat.integrations.channels.discord import create_discord_channel

            instance = await create_discord_channel(
                bot_token=config["bot_token"],
                ultra_loop=loop,
            )
            task = asyncio.create_task(instance.start())
            CHANNEL_TASKS[channel] = task
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "starting"
            state["active"] = True
        else:
            state["status"] = "configured"
        if persist:
            await _persist_channel_state()
        return _sanitize_channel_state(channel, state)
    except Exception as exc:
        logger.exception("Channel activation failed for %s", channel)
        state["status"] = "error"
        state["active"] = False
        state["last_error"] = str(exc)
        if persist:
            await _persist_channel_state()
        return _sanitize_channel_state(channel, state)


# ==================== Routes ====================


# Public chat redirect (legacy path) — delegate to SPA
@webui_router.get("/chat", response_class=HTMLResponse)
@webui_router.get("/chat/", response_class=HTMLResponse)
async def get_public_chat():
    """Legacy public chat path — redirect to main webui."""
    return FileResponse(STATIC_DIR / "index.html")


# ==================== Warkah Cockpit (proxy + page) ====================
# The browser NEVER sees the warkah bearer token: the webui holds it
# (WARKAH_URL + WARKAH_TOKEN env) and forwards a limited, read-mostly
# subset of the daemon API. This keeps the public cockpit usable
# without leaking a root-equivalent secret into client JS.

_WARKAH_URL = os.environ.get("WARKAH_URL", "http://127.0.0.1:8791").rstrip("/")
_WARKAH_TOKEN = os.environ.get("WARKAH_TOKEN", "")


async def _warkah_get(path: str) -> Any:
    """Proxy GET to the warkah daemon with the server-side token."""
    import urllib.request

    req = urllib.request.Request(
        _WARKAH_URL + path,
        headers={"Authorization": f"Bearer {_WARKAH_TOKEN}"} if _WARKAH_TOKEN else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read() or b"{}")
    except Exception as exc:  # noqa: BLE001 — degrade, never crash the webui
        raise HTTPException(status_code=502, detail=f"warkah unreachable: {exc}")


@webui_router.get("/webui/warkah", response_class=HTMLResponse)
@webui_router.get("/webui/warkah/", response_class=HTMLResponse)
async def get_warkah_cockpit():
    """The Warkah Cockpit — one page for missions, ledger, routines,
    channels, harness library, and the MCP tool plane."""
    return FileResponse(STATIC_DIR / "warkah.html")


@webui_router.get("/webui/bot", response_class=HTMLResponse)
@webui_router.get("/webui/bot/", response_class=HTMLResponse)
async def get_bot_panel():
    """The Hang Tuah bot panel — bot status, fleet, capabilities, setup."""
    return FileResponse(STATIC_DIR / "bot.html")


@webui_router.get("/webui/api/bot/overview")
async def bot_overview():
    """One call: full bot state — snapshot, TG/WA pairing, box, compute."""
    snap = await _warkah_get("/api/snapshot")
    box = await _warkah_get("/api/box")
    extras: dict[str, dict] = {}
    for key in ("tg", "wa", "compute"):
        try:
            extras[key] = await _warkah_get(f"/api/{key}")
        except HTTPException:
            extras[key] = {}
    return {
        "version": snap.get("version"),
        "mission": (snap.get("mission") or "")[:200],
        "ledger": snap.get("ledger"),
        "memory": snap.get("memory"),
        "runs": snap.get("runs", [])[:10],
        "box": box,
        "telegram": extras["tg"],
        "whatsapp": extras["wa"],
        "compute": extras["compute"],
    }


@webui_router.post("/webui/api/bot/pair")
async def bot_mint_pair():
    """Mint a Telegram pairing code through the proxy (bot panel button)."""
    import urllib.request

    req = urllib.request.Request(
        _WARKAH_URL + "/api/tg/pair", data=b"", method="POST",
        headers={"Authorization": f"Bearer {_WARKAH_TOKEN}"} if _WARKAH_TOKEN else {},
    )
    loop = asyncio.get_event_loop()
    try:
        r = await loop.run_in_executor(None, urllib.request.urlopen, req)
        return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=exc.code, detail=exc.read().decode(errors="replace")[:200])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"warkah unreachable: {exc}")


@webui_router.get("/webui/api/warkah/overview")
async def warkah_overview():
    """One call: snapshot + channel states + box status for the cockpit."""
    snap = await _warkah_get("/api/snapshot")
    box = await _warkah_get("/api/box")
    try:
        tg = await _warkah_get("/api/tg")
    except HTTPException:
        tg = {"telegram": "unknown"}
    return {
        "version": snap.get("version"),
        "ledger": snap.get("ledger"),
        "mission": (snap.get("mission") or "")[:200],
        "runs": snap.get("runs", [])[:10],
        "box": box,
        "telegram": tg,
    }


@webui_router.get("/webui/api/warkah/runs")
async def warkah_runs():
    return await _warkah_get("/api/runs")


@webui_router.get("/webui/api/warkah/run")
async def warkah_run(run_id: str):
    return await _warkah_get(f"/api/run?id={run_id}")


@webui_router.get("/webui/api/warkah/box-check")
async def warkah_box_check():
    """The 7-invariant bot-box self-check, proxied."""
    return await _warkah_get("/api/box/check")


@webui_router.get("/webui/api/warkah/compute")
async def warkah_compute():
    return await _warkah_get("/api/compute")


@webui_router.get("/webui/api/warkah/events")
async def warkah_events():
    """SSE proxy: the daemon's /api/events stream, token attached
    server-side. The browser connects with EventSource to THIS route —
    the warkah bearer token never reaches client JS."""
    import urllib.request

    req = urllib.request.Request(
        _WARKAH_URL + "/api/events",
        headers={"Authorization": f"Bearer {_WARKAH_TOKEN}"} if _WARKAH_TOKEN else {},
    )

    async def gen():
        loop = asyncio.get_event_loop()
        try:
            r = await loop.run_in_executor(None, urllib.request.urlopen, req)
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"
            return
        try:
            while True:
                chunk = await loop.run_in_executor(None, r.read1, 4096)
                if not chunk:
                    break
                yield chunk.decode(errors="replace")
        finally:
            r.close()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@webui_router.post("/webui/api/warkah/run")
async def warkah_fire_run(request: Request):
    """Fire a mission through the proxy (cockpit button). Read-mostly
    posture is kept by limiting to /api/run with a capped payload."""
    body = await request.json()
    path = body.get("path", "/api/run")
    if path != "/api/run":
        raise HTTPException(status_code=403, detail="proxy allows /api/run only")
    payload = body.get("body", {})
    payload["task"] = str(payload.get("task", ""))[:500]
    data = json.dumps(payload).encode()
    import urllib.request

    req = urllib.request.Request(
        _WARKAH_URL + "/api/run", data=data, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {_WARKAH_TOKEN}"} if _WARKAH_TOKEN else {},
    )
    loop = asyncio.get_event_loop()
    try:
        r = await loop.run_in_executor(None, urllib.request.urlopen, req)
        return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=exc.code, detail=exc.read().decode(errors="replace")[:200])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"warkah unreachable: {exc}")
@webui_router.get("/webui/api/workbench/summary")
async def workbench_summary():
    from jebat.services.webui import workbench_view

    state = workbench_view.workbench_state()
    return {
        "worktrees": len(state.get("worktrees", [])),
        "runs": len(state.get("runs", [])),
        "queue": len(state.get("queue", [])),
        "jobs": len(workbench_view.jobs_state().get("jobs", [])),
    }


@webui_router.get("/webui/api/status")
async def get_status():
    """Get system status"""
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": {
            "ultra_loop": "operational",
            "ultra_think": "operational",
            "memory_manager": "operational",
            "cache_manager": "operational",
            "decision_engine": "operational",
            "agent_orchestrator": "operational",
        },
        "active_connections": len(active_connections),
    }


@webui_router.get("/webui/api/console-meta")
async def get_console_meta():
    """Return UI metadata grounded in repo assets."""
    return _console_meta()


@webui_router.get("/webui/api/integrations/overview")
async def integrations_overview():
    """Return a secret-free operational summary for the integration console."""
    await _ensure_connection_state()
    meta = _console_meta()
    gateway = meta["jebat-gateway"]
    template = _gateway_template()
    mcp_config = template.get("mcpServers") or template.get("mcp_servers") or {}
    if not mcp_config and isinstance(template.get("mcp"), dict):
        mcp_config = template["mcp"].get("servers") or {}
    mcp_count = len(mcp_config) if isinstance(mcp_config, (dict, list)) else 0

    channel_items = [
        _sanitize_channel_state(name, state)
        for name, state in sorted(CHANNEL_CONNECTIONS.items())
    ]
    channel_statuses = sorted({item["status"] for item in channel_items})
    integration_items = meta["integrations"]
    integration_statuses = sorted({item["state"] for item in integration_items})

    try:
        from jebat.features.security import read_audit_log

        audit_entries = read_audit_log(limit=50)
        audit_summary = {
            "status": "available",
            "recent_count": len(audit_entries),
            "approved_count": sum(entry.get("approved") is True for entry in audit_entries),
            "latest_at": audit_entries[-1].get("ts") if audit_entries else None,
        }
    except Exception:
        logger.exception("Unable to read integration audit summary")
        audit_summary = {
            "status": "unavailable",
            "recent_count": 0,
            "approved_count": 0,
            "latest_at": None,
        }

    return {
        "timestamp": _now_iso(),
        "gateway": {
            "status": "configured" if gateway["gateway_port"] is not None else "unavailable",
            "port": gateway["gateway_port"],
            "agent_count": len(gateway["agent_names"]),
            "channel_count": len(gateway["channel_names"]),
        },
        "integrations": {
            "status": "available" if integration_items else "unavailable",
            "count": len(integration_items),
            "statuses": integration_statuses,
        },
        "channels": {
            "status": "active" if any(item["active"] for item in channel_items) else "idle",
            "available_count": len(meta["channels"]),
            "configured_count": len(channel_items),
            "active_count": sum(item["active"] for item in channel_items),
            "statuses": channel_statuses,
            "items": channel_items,
        },
        "mcp": {
            "status": "configured" if mcp_count else "unconfigured",
            "server_count": mcp_count,
        },
        "skills": {
            "status": "available" if meta["skills"]["count"] else "unavailable",
            "count": meta["skills"]["count"],
            "featured_count": len(meta["skills"]["top"]),
        },
        # WorkflowEngine instances are process-local; this endpoint does not invent runtime activity.
        "workflow": {"status": "available", "tracked_workflows": 0, "tracked_executions": 0},
        "audit": audit_summary,
    }


@webui_router.post("/webui/api/sahabat/briefing")
async def sahabat_briefing(payload: SahabatBriefingRequest):
    """Generate a daily briefing through the Sahabat companion service."""
    from jebat.features.companion.briefing import DailyBriefing

    briefing = await DailyBriefing().generate(
        timezone_str=payload.timezone,
        extra_context=payload.extra_context,
    )
    return {
        "success": True,
        "briefing": briefing.content,
        "date": briefing.date,
        "task_count": briefing.task_count,
        "recent_topics": briefing.recent_topics,
        "generated_at": briefing.generated_at,
        "provider": briefing.provider,
    }


@webui_router.get("/webui/api/sahabat/tasks")
async def sahabat_tasks(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 50,
):
    """List tasks from the Sahabat task manager."""
    from jebat.features.companion.tasks import TaskManager

    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    tasks = TaskManager().list_tasks(
        status=status,
        priority=priority,
        category=category,
        limit=limit,
    )
    return {"success": True, "tasks": [_sahabat_task_payload(task) for task in tasks]}


@webui_router.post("/webui/api/sahabat/tasks")
async def create_sahabat_task(payload: SahabatTaskCreateRequest):
    """Create a task through the Sahabat task manager."""
    from jebat.features.companion.tasks import TaskManager

    _validate_sahabat_task_values(priority=payload.priority)
    task = TaskManager().add_task(**payload.model_dump())
    return {"success": True, "task": _sahabat_task_payload(task)}


@webui_router.patch("/webui/api/sahabat/tasks/{task_id}")
async def update_sahabat_task(task_id: str, payload: SahabatTaskUpdateRequest):
    """Update a Sahabat task, including marking it complete."""
    from jebat.features.companion.tasks import TaskManager

    _validate_sahabat_task_values(status=payload.status, priority=payload.priority)
    task = TaskManager().update_task(task_id, **payload.model_dump(exclude_unset=True))
    if task is None:
        raise HTTPException(status_code=404, detail=f"task not found: {task_id}")
    return {"success": True, "task": _sahabat_task_payload(task)}


@webui_router.post("/webui/api/sahabat/meeting")
async def sahabat_meeting(payload: SahabatMeetingRequest):
    """Summarize a meeting transcript through the Sahabat companion service."""
    from jebat.features.companion.meeting import MeetingSummarizer

    meeting = await MeetingSummarizer().summarize(
        transcript=payload.transcript,
        title=payload.title,
        generate_followup=payload.generate_followup,
    )
    return {
        "success": True,
        "meeting_id": meeting.meeting_id,
        "title": meeting.title,
        "summary": meeting.summary,
        "action_items": meeting.action_items,
        "decisions": meeting.decisions,
        "participants": meeting.participants,
        "created_at": meeting.created_at,
        "provider": meeting.provider,
        "followup_email": meeting.metadata.get("followup_email"),
    }


@webui_router.get("/webui/api/runtime")
async def get_runtime():
    """Return live runtime info for the WebUI shell."""
    await _ensure_connection_state()
    return _runtime_state()


@webui_router.post("/webui/api/runtime")
async def update_runtime(payload: RuntimeControlRequest):
    """Set a preferred provider/model override for the live WebUI shell."""
    await _ensure_connection_state()
    state = _runtime_state()
    status_items = state["providers"]["available"]
    catalog = state["providers"]["catalog"]
    allowed = {item["provider"] for item in status_items}
    provider = (payload.provider or "").strip().lower() or None
    model = (payload.model or "").strip() or None

    if provider and provider not in allowed:
        raise HTTPException(status_code=400, detail=f"unknown provider: {provider}")
    if provider == "ollama" and model:
        installed = _ollama_installed_models()
        if installed is not None and model not in installed:
            raise HTTPException(
                status_code=400,
                detail=f"model not installed in Ollama: {model} (available: {', '.join(installed) or 'none'})",
            )
    if provider and provider in catalog:
        provider_models = catalog[provider].get("models", [])
        supports_custom = bool(catalog[provider].get("supports_custom"))
        if model and not supports_custom and model not in provider_models:
            raise HTTPException(
                status_code=400,
                detail=f"invalid model for provider {provider}: {model}",
            )
        if not model:
            model = _default_model_for_provider(provider, state["provider"]["configured_model"])

    RUNTIME_OVERRIDES["provider"] = provider
    RUNTIME_OVERRIDES["model"] = model
    _persist_runtime_state()
    return _runtime_state()


@webui_router.get("/webui/api/settings/agent-to-agent")
async def get_agent_to_agent_settings():
    """Return the agent-to-agent collaboration setting plus harness availability."""
    await _ensure_connection_state()
    return _agent_to_agent_payload()


@webui_router.post("/webui/api/settings/agent-to-agent")
async def update_agent_to_agent_settings(payload: AgentToAgentSettingsRequest):
    """Persist the agent-to-agent collaboration setting."""
    await _ensure_connection_state()
    harness_ids = {item["id"] for item in A2A_HARNESSES}
    harness = (payload.harness or "jebat").strip().lower()
    if harness not in harness_ids:
        raise HTTPException(status_code=400, detail=f"unknown harness: {harness}")
    peer_id = (payload.peer_agent_profile_id or "").strip() or None
    if peer_id and peer_id not in AGENT_PROFILES:
        raise HTTPException(status_code=404, detail="peer agent profile not found")
    async with STATE_LOCK:
        AGENT_TO_AGENT_SETTINGS["enabled"] = bool(payload.enabled)
        AGENT_TO_AGENT_SETTINGS["harness"] = harness
        AGENT_TO_AGENT_SETTINGS["peer_agent_profile_id"] = peer_id
        AGENT_TO_AGENT_SETTINGS["max_rounds"] = int(payload.max_rounds)
        _persist_agent_to_agent()
    return _agent_to_agent_payload()

@webui_router.get("/webui/api/a2a/audit")
async def a2a_audit(conversation_id: Optional[str] = None, limit: int = 50):
    await _ensure_connection_state()
    rows = CHAT_A2A_AUDIT
    if conversation_id:
        rows = [r for r in rows if r.get("conversation_id") == conversation_id]
    return {"handoffs": rows[-max(1, min(int(limit), 200)):]}


@webui_router.post("/webui/api/threads/{conversation_id}/a2a/pause")
async def a2a_pause(conversation_id: str, payload: Dict[str, Any] = None):
    """Pause or resume the handoff loop for one thread (T14)."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    body = payload or {}
    async with STATE_LOCK:
        ensure_thread_fields(conversation)
        conversation["a2a_paused"] = bool(body.get("paused", True))
        conversation["updated_at"] = _now_iso()
        _persist_conversations()
    return {"ok": True, "a2a_paused": conversation["a2a_paused"]}


@webui_router.get("/webui/api/a2a/harnesses")
async def a2a_harnesses():
    return {"harnesses": [
        {"id": h["id"], "label": h["label"], "available": _harness_available(h)}
        for h in A2A_HARNESSES
    ]}


@webui_router.post("/webui/api/provider-auth")
async def update_provider_auth(payload: ProviderAuthRequest):
    """Store provider auth or host data for the WebUI runtime."""
    await _ensure_connection_state()
    provider = payload.provider.strip().lower()
    targets = _provider_env_targets(provider)
    if not targets:
        raise HTTPException(status_code=400, detail=f"provider does not support auth storage: {provider}")

    store = _read_provider_auth_store()
    if provider in {"ollama", "llamacpp"}:
        value = (payload.host or payload.secret or "").strip()
        if not value:
            raise HTTPException(status_code=400, detail=f"missing host for {provider}")
        store["OLLAMA_HOST" if provider == "ollama" else "LLAMA_CPP_HOST"] = value
    else:
        value = (payload.secret or "").strip()
        if not value:
            raise HTTPException(status_code=400, detail="missing API key")
        store[targets[0]] = value
        # Custom providers also need a base URL; persist it from `host` when present.
        if len(targets) > 1 and payload.host:
            store[targets[1]] = payload.host.strip()
    _write_provider_auth_store(store)
    return {
        "ok": True,
        "provider": provider,
        "configured_targets": targets,
        "runtime": _runtime_state(),
    }


@webui_router.post("/webui/api/provider-auth/google/oauth/start")
async def google_oauth_start(payload: GoogleOAuthStartRequest):
    """Begin Google OAuth device flow (works from remote/headless WebUI)."""
    from jebat.llm.oauth import google_device_start

    client_id = (payload.client_id or "").strip() or os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = (payload.client_secret or "").strip() or os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "client_id required — create an OAuth client of type "
                "'TVs and Limited Input devices' in Google Cloud Console "
                "(APIs & Services > Credentials) and enable the Generative Language API"
            ),
        )
    try:
        session = await google_device_start(client_id, client_secret)
    except Exception as exc:  # noqa: BLE001 — surface provider error verbatim
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    GOOGLE_OAUTH_SESSIONS[session["device_code"]] = {
        "client_id": client_id,
        "client_secret": client_secret,
        "created_at": time.time(),
    }
    # never echo the device_code back in logs; it is a short-lived secret
    return {
        "user_code": session["user_code"],
        "verification_url": session["verification_url"],
        "expires_in": session["expires_in"],
        "interval": session["interval"],
        "device_code": session["device_code"],
        "scopes": session["scopes"],
    }


@webui_router.post("/webui/api/provider-auth/google/oauth/poll")
async def google_oauth_poll(payload: GoogleOAuthPollRequest):
    """Poll the Google device-flow session once."""
    from jebat.llm.oauth import google_oauth_status

    session = GOOGLE_OAUTH_SESSIONS.get(payload.device_code)
    if session is None:
        raise HTTPException(status_code=404, detail="unknown or expired device session")
    from jebat.llm.oauth import google_device_poll

    result = await google_device_poll(
        payload.device_code,
        session["client_id"],
        session.get("client_secret", ""),
    )
    if result.get("status") in {"ok", "expired", "denied", "error"}:
        GOOGLE_OAUTH_SESSIONS.pop(payload.device_code, None)
    if result.get("status") == "ok":
        status = google_oauth_status()
        result["expires_at"] = status.expires_at
        # a chat provider just became available; refresh the runtime view
        result["runtime"] = _runtime_state()
    return result


@webui_router.post("/webui/api/provider-auth/google/oauth/disconnect")
async def google_oauth_disconnect_endpoint():
    from jebat.llm.oauth import google_oauth_disconnect

    return {"ok": True, "removed": google_oauth_disconnect()}


@webui_router.get("/webui/api/provider-auth/oauth")
async def oauth_status():
    """OAuth connection status per provider (currently google)."""
    from jebat.llm.oauth import google_oauth_status

    status = google_oauth_status()
    return {
        "google": {
            "connected": status.connected,
            "expires_at": status.expires_at,
            "scopes": list(status.scopes),
            "error": status.error,
        }
    }


@webui_router.get("/webui/api/channels/connect")
async def get_channel_connections():
    """Return channel connection status and requirements."""
    await _ensure_connection_state()
    return {
        "available": _channel_catalog(),
        "connections": {
            name: _sanitize_channel_state(name, state)
            for name, state in CHANNEL_CONNECTIONS.items()
        },
        "timestamp": _now_iso(),
    }


@webui_router.post("/webui/api/channels/connect")
async def connect_channel(payload: ChannelConnectRequest):
    """Store channel connection intent/config summary for the console."""
    await _ensure_connection_state()
    catalog = {item["id"]: item for item in _channel_catalog()}
    channel = payload.channel.strip().lower()
    if channel not in catalog:
        raise HTTPException(status_code=400, detail=f"unknown channel: {channel}")

    required = catalog[channel]["required"]
    missing = [item for item in required if not str(payload.config.get(item, "")).strip()]
    status = "configured" if not missing else "incomplete"
    CHANNEL_CONNECTIONS[channel] = {
        "status": status,
        "required": required,
        "missing": missing,
        "updated_at": _now_iso(),
        "config_keys": sorted(payload.config.keys()),
        "instructions": catalog[channel]["instructions"],
    }
    CHANNEL_SECRETS[channel] = dict(payload.config)
    await _persist_channel_state()
    connection = (
        await _activate_channel(channel, CHANNEL_SECRETS[channel])
        if not missing
        else _sanitize_channel_state(channel, CHANNEL_CONNECTIONS[channel])
    )
    return {
        "ok": True,
        "channel": channel,
        "connection": connection,
        "instructions": catalog[channel]["instructions"],
    }


@webui_router.api_route(
    "/webui/api/channels/whatsapp/webhook",
    methods=["GET", "POST"],
)
async def whatsapp_webhook(request: Request):
    """WhatsApp Business API webhook endpoint.

    - GET/POST with hub.mode=subscribe performs the verification handshake
      and echoes back hub.challenge.
    - POST with an entry payload dispatches messages to the active
      WhatsAppChannel.process_webhook.
    """
    await _ensure_connection_state()

    if request.method == "GET":
        params = dict(request.query_params)
        if params.get("hub.mode") == "subscribe":
            if params.get("hub.verify_token") == _whatsapp_verify_token():
                return Response(
                    content=str(params.get("hub.challenge", "")),
                    media_type="text/plain",
                )
            return Response(content="Forbidden", status_code=403)
        return Response(content="Bad Request", status_code=400)

    try:
        data = await request.json()
    except Exception:
        data = {}

    if isinstance(data, dict) and data.get("hub.mode") == "subscribe":
        if data.get("hub.verify_token") == _whatsapp_verify_token():
            return Response(
                content=str(data.get("hub.challenge", "")),
                media_type="text/plain",
            )
        return Response(content="Forbidden", status_code=403)

    channel = ACTIVE_CHANNELS.get("whatsapp")
    if channel is not None and hasattr(channel, "process_webhook"):
        result = await channel.process_webhook(data)
        return JSONResponse(result)

    logger.warning("WhatsApp webhook received but no active channel")
    return JSONResponse({"status": "no_active_channel"}, status_code=200)


@webui_router.get("/webui/api/workstations/connect")
async def get_workstation_connections():
    """Return workstation connection status."""
    await _ensure_connection_state()
    return {
        "available": _workstation_catalog(),
        "connections": {
            name: _sanitize_workstation_state(name, state)
            for name, state in WORKSTATION_CONNECTIONS.items()
        },
        "timestamp": _now_iso(),
    }


@webui_router.post("/webui/api/workstations/connect")
async def connect_workstation(payload: WorkstationConnectRequest):
    """Store workstation connection intent/config summary for the console."""
    await _ensure_connection_state()
    catalog = {item["id"]: item for item in _workstation_catalog()}
    workstation = payload.workstation.strip().lower()
    if workstation not in catalog:
        raise HTTPException(status_code=400, detail=f"unknown workstation: {workstation}")

    state = {
        "status": "connected" if payload.path else "pending",
        "path": payload.path or catalog[workstation]["path"],
        "notes": payload.notes or "",
        "ssh_host": payload.ssh_host or "",
        "ssh_user": payload.ssh_user or "",
        "deploy_path": payload.deploy_path or "",
        "updated_at": _now_iso(),
    }
    if workstation == "vps":
        state["status"] = "connected" if (state["ssh_host"] or state["path"]) else "pending"
    WORKSTATION_CONNECTIONS[workstation] = state
    _persist_workstation_state()
    return {
        "ok": True,
        "workstation": workstation,
        "connection": _sanitize_workstation_state(workstation, WORKSTATION_CONNECTIONS[workstation]),
    }


@webui_router.post("/webui/api/workstations/check")
async def check_workstation(payload: WorkstationActionRequest):
    """Run a lightweight health check for a stored workstation profile."""
    await _ensure_connection_state()
    workstation = payload.workstation.strip().lower()
    state = WORKSTATION_CONNECTIONS.get(workstation)
    if not state:
        raise HTTPException(status_code=404, detail=f"unknown workstation: {workstation}")

    health: Dict[str, Any] = {"ok": False, "detail": "No health check available", "checked_at": _now_iso()}
    if workstation == "vps":
        target = state.get("ssh_host") or state.get("path") or ""
        if target:
            health = {
                "ok": True,
                "detail": f"Stored VPS target ready for operator use: {target}",
                "checked_at": _now_iso(),
            }
        else:
            health = {
                "ok": False,
                "detail": "Missing VPS host. Save ssh_host or path first.",
                "checked_at": _now_iso(),
            }
    elif workstation in {"cli", "jebat-gateway", "vscode"}:
        target = state.get("path") or ""
        health = {
            "ok": bool(target),
            "detail": f"Stored path: {target}" if target else "Missing path",
            "checked_at": _now_iso(),
        }

    state["health"] = health
    state["updated_at"] = _now_iso()
    _persist_workstation_state()
    return {
        "ok": True,
        "workstation": workstation,
        "connection": _sanitize_workstation_state(workstation, state),
    }


@webui_router.get("/webui/api/conversations")
async def list_conversations(user_id: str = "webui", include_archived: bool = False,
                             q: str = "", cwd: str = "", model: str = "", pinned: bool = False):
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import search_threads

    mine = {cid: c for cid, c in CHAT_CONVERSATIONS.items() if c.get("user_id") == user_id}
    conversations = search_threads(mine, query=q, cwd=cwd, model=model,
                                   pinned=pinned, include_archived=include_archived)
    conversations.sort(key=lambda conversation: conversation["updated_at"], reverse=True)
    return {"conversations": conversations}


@webui_router.post("/webui/api/conversations")
async def create_conversation(payload: ConversationCreateRequest):
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, thread_summary

    async with STATE_LOCK:
        conversation = _new_conversation(payload.user_id, payload.title)
        ensure_thread_fields(conversation)
        for field in ("cwd", "worktree_id", "provider", "model", "role", "harness"):
            value = getattr(payload, field, None)
            if value is not None:
                conversation[field] = value
        _persist_conversations()
    return thread_summary(conversation)


@webui_router.patch("/webui/api/threads/{conversation_id}")
async def update_thread(conversation_id: str, payload: ThreadUpdateRequest):
    """Rename/pin/archive a thread or rebind its workspace/model."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, thread_summary

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    async with STATE_LOCK:
        ensure_thread_fields(conversation)
        for field in ("title", "cwd", "worktree_id", "provider", "model", "role", "harness"):
            value = getattr(payload, field, None)
            if value is not None:
                conversation[field] = value
        if payload.pinned is not None:
            conversation["pinned"] = bool(payload.pinned)
        if payload.archived is not None:
            conversation["archived"] = bool(payload.archived)
        conversation["updated_at"] = _now_iso()
        _persist_conversations()
    return thread_summary(conversation)


@webui_router.delete("/webui/api/threads/{conversation_id}")
async def delete_thread(conversation_id: str):
    await _ensure_connection_state()
    async with STATE_LOCK:
        if CHAT_CONVERSATIONS.pop(conversation_id, None) is None:
            raise HTTPException(status_code=404, detail="thread not found")
        _persist_conversations()
    return {"ok": True, "id": conversation_id}


@webui_router.get("/webui/api/threads/{conversation_id}/diff")
async def thread_diff(conversation_id: str):
    """Working-tree status + diff for the thread's bound workspace."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, workspace_diff

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    ensure_thread_fields(conversation)
    return workspace_diff(conversation.get("cwd"))


@webui_router.post("/webui/api/threads/{conversation_id}/commit")
async def thread_commit(conversation_id: str, payload: WorkspaceCommitRequest):
    """Explicit user commit. Never pushes."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, workspace_commit

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    ensure_thread_fields(conversation)
    result = workspace_commit(conversation.get("cwd"), payload.message)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "commit_failed"))
    return result


@webui_router.post("/webui/api/threads/{conversation_id}/pr")
async def thread_pr(conversation_id: str, payload: WorkspacePrRequest):
    """Explicit user PR creation. Never pushes on its own."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, workspace_pr

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    ensure_thread_fields(conversation)
    result = workspace_pr(conversation.get("cwd"), payload.title, payload.body)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "pr_failed"))
    return result


@webui_router.post("/webui/api/threads/{conversation_id}/rollback")
async def thread_rollback(conversation_id: str, payload: WorkspaceRollbackRequest):
    """Explicit rollback to the newest CLI checkpoint for the workspace."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields, workspace_rollback

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    ensure_thread_fields(conversation)
    result = workspace_rollback(conversation.get("cwd"), payload.checkpoint_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "rollback_failed"))
    return result


@webui_router.get("/webui/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, user_id: str = "webui"):
    await _ensure_connection_state()
    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None or conversation.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="conversation not found")
    return {**_conversation_summary(conversation), "messages": conversation["messages"]}


@webui_router.post("/webui/api/chat")
async def chat(message: ChatMessage):
    """Process chat message with the configured LLM provider."""
    try:
        from jebat.llm import generate_chat_reply

        await _ensure_connection_state()
        # Tool policy is enforced here, not only at the check endpoint: a
        # thread with a restrictive policy refuses a requested tool call with
        # the same TOOL_DENIED reason the CLI uses.
        if message.tool is not None and message.conversation_id:
            from jebat.services.webui.thread_ops import check_tool_call

            _existing = CHAT_CONVERSATIONS.get(message.conversation_id)
            if _existing is not None:
                _allowed, _reason = check_tool_call(_existing, str(message.tool.get("name") or ""))
                if not _allowed:
                    return {"success": False, "error": _reason, "conversation_id": message.conversation_id}
        async with STATE_LOCK:
            conversation = CHAT_CONVERSATIONS.get(message.conversation_id or "")
            if conversation is None:
                conversation = _new_conversation(message.user_id, message.message[:80])
            elif conversation.get("user_id") != message.user_id:
                raise HTTPException(status_code=404, detail="conversation not found")

            profile = None
            if message.agent_profile_id:
                profile = AGENT_PROFILES.get(message.agent_profile_id)
                if profile is None or profile.get("user_id") != message.user_id:
                    raise HTTPException(status_code=404, detail="agent profile not found")
                conversation["agent_profile_id"] = profile["id"]
            elif conversation.get("agent_profile_id"):
                profile = AGENT_PROFILES.get(conversation["agent_profile_id"])

            from jebat.services.webui.thread_ops import ensure_thread_fields

            ensure_thread_fields(conversation)
            for _field in ("cwd", "worktree_id", "provider", "model", "role", "harness"):
                _value = getattr(message, _field, None)
                if _value and not conversation.get(_field):
                    conversation[_field] = _value
            conversation["messages"].append({"role": "user", "content": message.message, "created_at": _now_iso()})
            conversation["updated_at"] = _now_iso()
            _persist_conversations()

            system_prompt = None
            if profile:
                guidance = profile.get("system_prompt") or profile.get("description")
                system_prompt = f"You are {profile['name']}, a {profile['agent_type']} agent.\n{guidance}"

            a2a_config = dict(AGENT_TO_AGENT_SETTINGS)
            if message.agent_to_agent is not None:
                a2a_config["enabled"] = bool(message.agent_to_agent)
            if message.harness:
                a2a_config["harness"] = message.harness.strip().lower()
            if message.peer_agent_profile_id:
                a2a_config["peer_agent_profile_id"] = message.peer_agent_profile_id
            if message.max_rounds:
                a2a_config["max_rounds"] = int(message.max_rounds)
            addon = _a2a_prompt_addon(message.user_id, profile["id"] if profile else None, a2a_config)
            if addon:
                system_prompt = (system_prompt or "") + addon

        response, used_provider, config = await generate_chat_reply(
            prompt=message.message,
            mode=message.thinking_mode,
            preset=message.preset,
            provider_override=RUNTIME_OVERRIDES["provider"],
            model_override=RUNTIME_OVERRIDES["model"],
            conversation_messages=conversation["messages"][:-1],
            system_prompt_override=system_prompt,
        )
        if a2a_config.get("enabled"):
            response = await _run_a2a_handoffs(
                response_text=response,
                message=message,
                user_id=message.user_id,
                primary_profile_id=profile["id"] if profile else None,
                config=a2a_config,
            )
        async with STATE_LOCK:
            conversation["messages"].append({"role": "assistant", "content": response, "created_at": _now_iso()})
            conversation["updated_at"] = _now_iso()
            _persist_conversations()

        return {
            "success": True,
            "response": response,
            "conversation_id": conversation["id"],
            "agent_profile_id": profile["id"] if profile else None,
            "provider": used_provider,
            "model": config.model,
            "thinking_mode": message.thinking_mode,
            "preset": message.preset,
        }
    except Exception as e:
        logger.error(f"Chat error: {e}")
        return {
            "success": False,
            "error": str(e),
            "response": "Sorry, I encountered an error processing your message.",
        }


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


# ── Project bundle: AGENTS.md / skills / tool policy (T15) ────────────────
@webui_router.get("/webui/api/threads/{conversation_id}/bundle")
async def thread_bundle(conversation_id: str):
    """The workspace context a thread inherits: AGENTS.md, skills, MCP tools."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    ensure_thread_fields(conversation)
    cwd = conversation.get("cwd") or ""
    from jebat.services.webui.thread_ops import load_workspace_bundle

    workspace = load_workspace_bundle(cwd)
    agents_md = workspace.get("agents_md", "")
    skills: List[Dict[str, Any]] = []
    try:
        from jebat.features.skills.registry import list_skills  # type: ignore

        for item in list_skills() or []:
            skills.append({"name": getattr(item, "name", None) or str(item), "description": getattr(item, "description", "")})
    except Exception:  # noqa: BLE001 -- registry shape differs across installs
        skills = []
    tools: List[str] = []
    try:
        from jebat.mcp.server import TOOL_REGISTRY

        tools = sorted(TOOL_REGISTRY)[:200]
    except Exception:  # noqa: BLE001
        tools = []
    allowlist = conversation.get("tools") or []
    return {
        "cwd": cwd,
        "agents_md": agents_md,
        "agents_md_present": bool(agents_md),
        "skills": skills,
        "tools": tools,
        "tool_allowlist": allowlist,
    }


@webui_router.post("/webui/api/threads/{conversation_id}/tool-check")
async def thread_tool_check(conversation_id: str, payload: Dict[str, Any]):
    """Backend enforcement point: may this thread invoke ``tool``?"""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import check_tool_call

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    allowed, reason = check_tool_call(conversation, str(payload.get("tool") or ""))
    return {"allowed": allowed, "reason": reason}


@webui_router.post("/webui/api/threads/{conversation_id}/bundle")
async def thread_bundle_set(conversation_id: str, payload: Dict[str, Any]):
    """Per-thread tool policy: an allowlist (empty = restricted to none when
    ``no_tools`` is true, otherwise unrestricted)."""
    await _ensure_connection_state()
    from jebat.services.webui.thread_ops import ensure_thread_fields

    conversation = CHAT_CONVERSATIONS.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="thread not found")
    async with STATE_LOCK:
        ensure_thread_fields(conversation)
        if "no_tools" in payload:
            conversation["no_tools"] = bool(payload["no_tools"])
        if "tools" in payload and isinstance(payload["tools"], list):
            conversation["tools"] = [str(t) for t in payload["tools"]][:200]
        if "plan_mode" in payload:
            conversation["plan_mode"] = bool(payload["plan_mode"])
        conversation["updated_at"] = _now_iso()
        _persist_conversations()
    return {"ok": True, "tools": conversation.get("tools", []),
            "no_tools": bool(conversation.get("no_tools")), "plan_mode": bool(conversation.get("plan_mode"))}


# ── SSE live updates (T13/T8): approvals + workbench + governance ──────────
@webui_router.get("/webui/api/events")
async def events_stream():
    """Server-sent events: pushes pending approvals, job counts, ledger health.

    The browser subscribes once; polling the three views separately would do
    the same work three times. Every event is derived from current state, not
    a stored last-known value.
    """
    import asyncio

    async def event_stream():
        last: Dict[str, str] = {}
        for _ in range(600):  # ~5 minutes, then the client reconnects
            from jebat.services.webui import approvals, workbench_view

            payload: Dict[str, Any] = {}
            try:
                payload["approvals"] = approvals.pending()
            except Exception:  # noqa: BLE001
                payload["approvals"] = []
            try:
                state = workbench_view.workbench_state()
                jobs = workbench_view.jobs_state()
                payload["workbench"] = {
                    "worktrees": len(state.get("worktrees", [])),
                    "runs": len(state.get("runs", [])),
                    "queue": len(state.get("queue", [])),
                    "jobs": len(jobs.get("jobs", [])),
                }
            except Exception:  # noqa: BLE001
                payload["workbench"] = {}
            signature = json.dumps(payload, sort_keys=True)
            if signature != last.get("sig"):
                last["sig"] = signature
                yield _sse({"type": "state", **payload})
            yield ": ping\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ── Governance ledger (T12) ────────────────────────────────────────────────
@webui_router.get("/webui/api/governance")
async def governance_overview(tail: int = 50):
    """Harness runs + hash-chain verification for the audit page."""
    from jebat.harness.ledger import Ledger

    home = Path(os.environ.get("JEBAT_HARNESS_HOME") or Path.home() / ".jebat" / "harness")
    runs_dir = home / "runs"
    runs: List[Dict[str, Any]] = []
    if runs_dir.is_dir():
        import json as _json

        for path in sorted(runs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            try:
                runs.append(_json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    ledger = Ledger(home)
    ok, broken = ledger.verify()
    entries = ledger.tail(max(1, min(int(tail), 200)))
    return {
        "runs": runs,
        "verify": {"ok": ok, "broken_index": broken, "checked": len(entries)},
        "entries": entries,
    }


# ── Host registry (T11) ────────────────────────────────────────────────────
@webui_router.get("/webui/api/hosts")
async def list_hosts():
    from jebat.services.webui.thread_ops import list_hosts

    return {"hosts": list_hosts()}


@webui_router.post("/webui/api/hosts")
async def register_host(payload: Dict[str, Any]):
    from jebat.services.webui.thread_ops import register_host as _register

    try:
        entry = _register(str(payload.get("id") or ""), str(payload.get("kind") or "local"),
                          str(payload.get("host") or ""), str(payload.get("path") or ""),
                          str(payload.get("label") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return entry


@webui_router.post("/webui/api/hosts/{host_id}/probe")
async def probe_host(host_id: str):
    from jebat.services.webui.thread_ops import host_probe, list_hosts

    entry = next((h for h in list_hosts() if h.get("id") == host_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="host not found")
    return {**entry, "probe": host_probe(entry)}


@webui_router.delete("/webui/api/hosts/{host_id}")
async def delete_host(host_id: str):
    from jebat.services.webui.thread_ops import list_hosts

    hosts = list_hosts()
    kept = [h for h in hosts if h.get("id") != host_id]
    if len(kept) == len(hosts):
        raise HTTPException(status_code=404, detail="host not found")
    import json

    path = Path.home() / ".jebat" / "webui-hosts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hosts": kept}), encoding="utf-8")
    return {"ok": True, "id": host_id}


# ── Workbench + background jobs (T9/T10) ──────────────────────────────────
@webui_router.get("/webui/api/workbench")
async def workbench_overview():
    from jebat.services.webui import workbench_view

    return workbench_view.workbench_state()


@webui_router.post("/webui/api/workbench/merge/{worktree_id}")
async def workbench_merge(worktree_id: str, payload: Dict[str, Any] = None):
    """Merge one worktree at a time, at the caller's explicit request.

    Only entries already enqueued (``jebat workbench merge enqueue``) can be
    merged; an unknown worktree is 404, never a silent no-op.
    """
    from jebat.workbench import merge_queue

    body = payload or {}
    repo = body.get("repo") or "."
    try:
        queued = [e for e in merge_queue.list_queue(repo) if e.get("worktree") == worktree_id]
    except Exception as exc:  # noqa: BLE001 -- not a git repo, etc.
        raise HTTPException(status_code=400, detail=str(exc))
    if not queued:
        raise HTTPException(status_code=404, detail="worktree is not in the merge queue")
    try:
        result = merge_queue.process(repo, limit=1)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "worktree_id": worktree_id, "result": result}


@webui_router.get("/webui/api/jobs")
async def jobs_overview():
    from jebat.services.webui import workbench_view

    return workbench_view.jobs_state()


@webui_router.get("/webui/api/jobs/{job_id}/output")
async def job_output(job_id: str, tail: int = 4000):
    from jebat_cli_new import jobs

    out = jobs.output(job_id, tail=max(100, min(int(tail), 20000)))
    if out.startswith("No such job"):
        raise HTTPException(status_code=404, detail="job not found")
    return {"id": job_id, "output": out}


@webui_router.post("/webui/api/jobs")
async def job_start(payload: Dict[str, Any]):
    """Start a background job through the CLI's own job runner."""
    from jebat_cli_new import jobs

    command = str(payload.get("command") or "").strip()
    if not command:
        raise HTTPException(status_code=400, detail="command is required")
    workdir = payload.get("cwd") or None
    job_id = jobs.start(command, workdir=workdir, label=str(payload.get("label") or ""))
    return {"id": job_id}


@webui_router.post("/webui/api/jobs/{job_id}/stop")
async def job_stop(job_id: str):
    from jebat_cli_new import jobs

    out = jobs.stop(job_id)
    if out.startswith("No running job"):
        raise HTTPException(status_code=404, detail="job not found")
    return {"id": job_id, "result": out}


# ── Approval inbox (T8) ────────────────────────────────────────────────────
@webui_router.get("/webui/api/approvals")
async def list_approvals():
    from jebat.services.webui import approvals

    return {
        "approvals": approvals.list_all(),
        "pending": approvals.pending(),
        # MCP safety gates surface as kind="mcp" in pending; the pentest queue
        # is a separate JSONL list so one inbox answers both.
        "pentest": approvals.pending_pentest(),
    }


@webui_router.post("/webui/api/approvals/{approval_id}")
async def decide_approval(approval_id: str, payload: Dict[str, Any]):
    from jebat.services.webui import approvals

    approved = payload.get("decision") == "approve" or payload.get("approved") is True
    reason = str(payload.get("reason") or "")
    try:
        record = approvals.decide(approval_id, approved, reason)
    except LookupError:
        # Not in the webui inbox: try the pentest approval queue by id.
        try:
            record = approvals.decide_pentest(approval_id, approved, note=reason)
        except LookupError:
            raise HTTPException(status_code=404, detail="approval not found")
    except ValueError:
        raise HTTPException(status_code=409, detail="approval already decided")
    return record



@webui_router.post("/webui/api/chat/stream")
async def chat_stream(message: ChatMessage):
    """Streaming twin of /webui/api/chat — SSE frames of token/meta/done/error."""
    from jebat.llm import generate_chat_reply_stream

    await _ensure_connection_state()
    if message.tool is not None and message.conversation_id:
        from jebat.services.webui.thread_ops import check_tool_call

        _existing = CHAT_CONVERSATIONS.get(message.conversation_id)
        if _existing is not None:
            _allowed, _reason = check_tool_call(_existing, str(message.tool.get("name") or ""))
            if not _allowed:
                raise HTTPException(status_code=403, detail=_reason)
    async with STATE_LOCK:
        conversation = CHAT_CONVERSATIONS.get(message.conversation_id or "")
        if conversation is None:
            conversation = _new_conversation(message.user_id, message.message[:80])
        elif conversation.get("user_id") != message.user_id:
            raise HTTPException(status_code=404, detail="conversation not found")

        profile = None
        if message.agent_profile_id:
            profile = AGENT_PROFILES.get(message.agent_profile_id)
            if profile is None or profile.get("user_id") != message.user_id:
                raise HTTPException(status_code=404, detail="agent profile not found")
            conversation["agent_profile_id"] = profile["id"]
        elif conversation.get("agent_profile_id"):
            profile = AGENT_PROFILES.get(conversation["agent_profile_id"])

        from jebat.services.webui.thread_ops import ensure_thread_fields

        ensure_thread_fields(conversation)
        for _field in ("cwd", "worktree_id", "provider", "model", "role", "harness"):
            _value = getattr(message, _field, None)
            if _value and not conversation.get(_field):
                conversation[_field] = _value
        conversation["messages"].append({"role": "user", "content": message.message, "created_at": _now_iso()})
        conversation["updated_at"] = _now_iso()
        _persist_conversations()

        system_prompt = None
        if profile:
            guidance = profile.get("system_prompt") or profile.get("description")
            system_prompt = f"You are {profile['name']}, a {profile['agent_type']} agent.\n{guidance}"

        a2a_config = dict(AGENT_TO_AGENT_SETTINGS)
        if message.agent_to_agent is not None:
            a2a_config["enabled"] = bool(message.agent_to_agent)
        if message.harness:
            a2a_config["harness"] = message.harness.strip().lower()
        if message.peer_agent_profile_id:
            a2a_config["peer_agent_profile_id"] = message.peer_agent_profile_id
        if message.max_rounds:
            a2a_config["max_rounds"] = int(message.max_rounds)
        addon = _a2a_prompt_addon(message.user_id, profile["id"] if profile else None, a2a_config)
        if addon:
            system_prompt = (system_prompt or "") + addon

        conversation_id = conversation["id"]
        primary_profile_id = profile["id"] if profile else None
        history = list(conversation["messages"][:-1])

    async def event_stream():
        collected: list[str] = []
        used_provider: str | None = None
        try:
            # Approval notification (T13): if this thread has a pending
            # approval waiting, surface it on the stream so the client can
            # render the inbox without polling.
            try:
                from jebat.services.webui import approvals as _approvals

                for _pending in _approvals.pending():
                    yield _sse({"type": "approval", "approval": _pending})
            except Exception:  # noqa: BLE001 -- notifications are best-effort
                pass
            yield _sse({"type": "meta", "conversation_id": conversation_id})
            async for chunk in generate_chat_reply_stream(
                prompt=message.message,
                mode=message.thinking_mode,
                preset=message.preset,
                provider_override=RUNTIME_OVERRIDES["provider"],
                model_override=RUNTIME_OVERRIDES["model"],
                conversation_messages=history,
                system_prompt_override=system_prompt,
            ):
                ctype = chunk.get("type")
                if ctype == "meta":
                    yield _sse({
                        "type": "meta",
                        "conversation_id": conversation_id,
                        "provider": chunk.get("provider"),
                        "model": chunk.get("model"),
                    })
                elif ctype == "token":
                    text = chunk.get("text") or ""
                    if text:
                        collected.append(text)
                        yield _sse({"type": "token", "text": text})
                elif ctype == "done":
                    used_provider = chunk.get("provider") or used_provider

            full = "".join(collected).strip()
            if a2a_config.get("enabled"):
                augmented = await _run_a2a_handoffs(
                    response_text=full,
                    message=message,
                    user_id=message.user_id,
                    primary_profile_id=primary_profile_id,
                    config=a2a_config,
                )
                if augmented.startswith(full) and len(augmented) > len(full):
                    extra = augmented[len(full):]
                    full = augmented
                    yield _sse({"type": "token", "text": extra})
            async with STATE_LOCK:
                conversation["messages"].append({"role": "assistant", "content": full, "created_at": _now_iso()})
                conversation["updated_at"] = _now_iso()
                _persist_conversations()
            yield _sse({
                "type": "done",
                "conversation_id": conversation_id,
                "provider": used_provider,
                "response": full,
            })
        except Exception as exc:  # noqa: BLE001 — surface any provider failure as a frame
            logger.error(f"Chat stream error: {exc}")
            yield _sse({"type": "error", "conversation_id": conversation_id, "error": str(exc)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # keep proxies from buffering the stream
        },
    )


async def warm_prompt_cache() -> None:
    """One-shot boot warmup: prime the provider's prompt cache with the default
    system prompt so the first real chat message skips cold prompt processing.

    Disable with JEBAT_WEBUI_WARMUP=0.
    """
    if os.getenv("JEBAT_WEBUI_WARMUP", "1").strip().lower() in {"0", "false", "off", "no"}:
        return
    try:
        from jebat.llm import generate_chat_reply

        await asyncio.sleep(3)  # let the server finish binding first
        await _ensure_connection_state()
        # max_tokens_override caps generation: prompt PROCESSING is what warms
        # the cache. Without the cap the model rambles for 34-81 tokens, which
        # at ~0.2 tok/s holds the single llama.cpp slot for minutes and queues
        # every user chat behind it.
        _, provider, config = await asyncio.wait_for(
            generate_chat_reply(
                prompt="ping",
                mode="deliberate",
                preset="default",
                max_tokens_override=4,
                provider_override=RUNTIME_OVERRIDES["provider"],
                model_override=RUNTIME_OVERRIDES["model"],
            ),
            timeout=900,
        )
        logger.info(f"Prompt cache warmed via {provider} ({config.model})")
    except Exception as exc:  # noqa: BLE001 — warmup is best-effort, never fatal
        logger.info(f"Prompt cache warmup skipped: {exc}")


@webui_router.post("/webui/api/think")
async def think(request: ThinkRequest):
    """Run Ultra-Think session"""
    try:
        from jebat.features.ultra_think import ThinkingMode, create_ultra_think

        mode_map = {
            "fast": ThinkingMode.FAST,
            "deliberate": ThinkingMode.DELIBERATE,
            "deep": ThinkingMode.DEEP,
            "strategic": ThinkingMode.STRATEGIC,
            "creative": ThinkingMode.CREATIVE,
            "critical": ThinkingMode.CRITICAL,
        }
        thinking_mode = mode_map.get(request.mode.lower(), ThinkingMode.DELIBERATE)

        thinker = await create_ultra_think(config={"max_thoughts": 20})

        result = await asyncio.wait_for(
            thinker.think(
                problem=request.problem, mode=thinking_mode, timeout=request.timeout
            ),
            timeout=request.timeout + 5,
        )

        return {
            "success": True,
            "trace_id": result.trace.trace_id,
            "conclusion": result.conclusion,
            "confidence": result.confidence,
            "thought_count": len(result.reasoning_steps),
            "thought_chain": result.reasoning_steps,
            "alternatives": result.alternatives,
            "execution_time": result.execution_time,
            "mode": request.mode,
        }
    except Exception as e:
        logger.error(f"Think error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@webui_router.get("/webui/api/memory/stats")
async def get_memory_stats():
    """Get memory system statistics"""
    try:
        from jebat.core.memory import MemoryManager

        manager = MemoryManager()
        stats = manager.get_memory_stats()
        return {"success": True, "stats": stats}
    except Exception as e:
        return {"success": False, "error": str(e), "stats": {}}


# ── Agents status ──
@webui_router.get("/webui/api/agents/profiles")
async def list_agent_profiles(user_id: str = "webui"):
    await _ensure_connection_state()
    profiles = [
        _agent_profile_summary(profile)
        for profile in AGENT_PROFILES.values()
        if profile.get("user_id") == user_id
    ]
    profiles.sort(key=lambda profile: profile["updated_at"], reverse=True)
    return {"profiles": profiles}


@webui_router.post("/webui/api/agents/profiles")
async def create_agent_profile(payload: AgentProfileCreateRequest):
    await _ensure_connection_state()
    timestamp = _now_iso()
    async with STATE_LOCK:
        profile = {
            "id": str(uuid.uuid4()),
            "user_id": payload.user_id,
            "name": payload.name.strip(),
            "description": payload.description.strip(),
            "agent_type": payload.agent_type.strip().lower(),
            "personality": payload.personality.strip().lower(),
            "capabilities": [item.strip() for item in payload.capabilities if item.strip()],
            "provider": payload.provider.strip().lower() if payload.provider else None,
            "model": payload.model.strip() if payload.model else None,
            "system_prompt": payload.system_prompt.strip(),
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        AGENT_PROFILES[profile["id"]] = profile
        _persist_agent_profiles()
    return _agent_profile_summary(profile)


@webui_router.get("/webui/api/agent-runs")
async def list_agent_runs(user_id: str = "webui"):
    await _ensure_connection_state()
    runs = [
        _agent_run_summary(run)
        for run in AGENT_RUNS.values()
        if run.get("user_id") == user_id
    ]
    runs.sort(key=lambda run: run["updated_at"], reverse=True)
    return {"runs": runs}


@webui_router.post("/webui/api/agent-runs/plan")
async def plan_agent_run(payload: AgentRunPlanRequest):
    await _ensure_connection_state()
    async with STATE_LOCK:
        profile = AGENT_PROFILES.get(payload.agent_profile_id)
        if profile is None or profile.get("user_id") != payload.user_id:
            raise HTTPException(status_code=404, detail="agent profile not found")

        if payload.conversation_id:
            conversation = CHAT_CONVERSATIONS.get(payload.conversation_id)
            if conversation is None or conversation.get("user_id") != payload.user_id:
                raise HTTPException(status_code=404, detail="conversation not found")

        timestamp = _now_iso()
        capabilities = profile.get("capabilities") or [profile["agent_type"]]
        run = {
            "id": str(uuid.uuid4()),
            "user_id": payload.user_id,
            "agent_profile_id": profile["id"],
            "agent_name": profile["name"],
            "conversation_id": payload.conversation_id,
            "objective": payload.objective.strip(),
            "status": "planned",
            "plan": [
                f"Review the objective and profile boundaries for {profile['name']}.",
                f"Use declared capabilities: {', '.join(capabilities)}.",
                "Produce a reviewable result before any external action.",
            ],
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        AGENT_RUNS[run["id"]] = run
        _persist_agent_runs()
    return _agent_run_summary(run)


@webui_router.post("/webui/api/hermes/runs")
async def start_hermes_run(payload: HermesRunRequest):
    from jebat_cli_new.agentix import _resolve_solution
    from jebat_cli_new.agentix_parallel import run_parallel

    solution = _resolve_solution(payload.solution)
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-parallel-{payload.solution}-{uuid.uuid4().hex[:4]}"
    HERMES_WORKSTREAMS[run_id] = {
        "run_id": run_id, "solution": payload.solution, "objective": payload.objective,
        "status": "starting", "created_at": _now_iso(), "updated_at": _now_iso(),
    }
    run_task = asyncio.create_task(asyncio.to_thread(
        run_parallel, solution, payload.objective, agents=payload.agents,
        provider=payload.provider, model=payload.model, write=False, run_id=run_id,
    ))
    HERMES_TASKS[run_task] = HERMES_WORKSTREAMS[run_id]
    run_task.add_done_callback(lambda _task: None)
    return HERMES_WORKSTREAMS[run_id]


@webui_router.get("/webui/api/hermes/runs")
async def list_hermes_runs():
    from jebat_cli_new.agentix_llm import runs_dir
    records = []
    for path in sorted(runs_dir().glob("*-parallel-*"), reverse=True)[:20]:
        state_path = path / "state.json"
        brief_path = path / "brief.json"
        if not state_path.is_file() or not brief_path.is_file():
            continue
        state = json.loads(state_path.read_text(encoding="utf-8"))
        brief = json.loads(brief_path.read_text(encoding="utf-8"))
        records.append({"run_id": path.name, "solution": brief.get("solution"), "objective": brief.get("objective"), **state})
    return {"runs": records}


@webui_router.get("/webui/api/hermes/runs/{run_id}")
async def get_hermes_run(run_id: str):
    from jebat_cli_new.agentix_parallel import operation_dir, operation_status
    state = operation_status(run_id)
    result_path = operation_dir(run_id) / "result.json"
    if result_path.is_file():
        state["result"] = json.loads(result_path.read_text(encoding="utf-8"))
    return state


@webui_router.get("/webui/api/hermes/runs/{run_id}/events")
async def hermes_run_events(run_id: str):
    from jebat_cli_new.agentix_parallel import operation_dir

    async def stream():
        while True:
            path = operation_dir(run_id)
            state_path = path / "state.json"
            if state_path.is_file():
                yield f"data: {state_path.read_text(encoding='utf-8')}\n\n"
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if state.get("status") in {"completed", "failed", "cancelled", "deadline_exceeded"}:
                    break
            await asyncio.sleep(0.75)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@webui_router.post("/webui/api/hermes/runs/{run_id}/cancel")
async def cancel_hermes_run(run_id: str):
    from jebat_cli_new.agentix_parallel import cancel_operation
    return cancel_operation(run_id)


@webui_router.get("/webui/api/hermes/runs/{run_id}/artifacts")
async def hermes_run_artifacts(run_id: str):
    from jebat_cli_new.agentix_parallel import operation_dir
    artifacts = []
    for path in operation_dir(run_id).glob("worker-*.patch"):
        artifacts.append({"name": path.name, "type": "patch", "content": path.read_text(encoding="utf-8")})
    result_path = operation_dir(run_id) / "result.md"
    if result_path.is_file():
        artifacts.append({"name": "result.md", "type": "markdown", "content": result_path.read_text(encoding="utf-8")})
    return {"artifacts": artifacts}


HERMES_TASKS: Dict[asyncio.Task, Dict[str, Any]] = {}
HERMES_WORKSTREAMS: Dict[str, Dict[str, Any]] = {}


@webui_router.get("/webui/api/agents/status")
async def agents_status():
    """Return agent force status including orchestration info."""
    meta = _console_meta()
    gw = meta.get("jebat-gateway", {})
    agent_names = gw.get("agent_names", [])
    agents = [
        {
            "name": name,
            "state": "ready",
            "provider": gw.get("primary_model", "unknown"),
        }
        for name in agent_names
    ]
    return {
        "agents": agents,
        "mode": "auto",
        "sub_agents": len(agents),
        "auto_dispatch": True,
    }


# ── Health ──
@webui_router.get("/webui/api/health")
async def health_check():
    """Lightweight health check."""
    return {
        "ok": True,
        "uptime": "JEBAT online",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ── Nine-Router control ──
@webui_router.post("/webui/api/nine-router/{action}")
async def nine_router_action(action: str):
    """Control the 9-Router proxy (start, stop, status)."""
    action = action.lower()
    if action == "start":
        try:
            from jebat.services.nine_router import ensure_nine_router_running
            await ensure_nine_router_running()
            return {"status": "started", "message": "9-Router proxy started."}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    elif action == "stop":
        return {"status": "stopped", "message": "9-Router control acknowledged."}
    elif action == "status":
        import psutil
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cmd = " ".join(proc.info["cmdline"] or [])
                if "nine_router" in cmd:
                    return {"status": "running", "pid": proc.info["pid"], "message": f"9-Router running (PID {proc.info['pid']})"}
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return {"status": "stopped", "message": "9-Router not running."}
    else:
        raise HTTPException(status_code=400, detail=f"Unknown action: {action}")


# ── Skills import ──
@webui_router.post("/webui/api/skills/import")
async def skills_import(payload: dict):
    """Preview or import skills from another agent platform."""
    source = (payload.get("source") or "").lower()
    action = payload.get("action", "preview")
    repo = REPO_ROOT
    counts = {"reflex": 0, "flow": 0, "claude": 0, "codex": 0}
    skill_dir = repo / "jebat-tokguru"
    if skill_dir.exists():
        counts["reflex"] = len(list(skill_dir.glob("*/SKILL.md")))
    integrations_skills = repo / "integrations" / "jebat-gateway" / "workspace" / "skills"
    if integrations_skills.exists():
        counts["flow"] = len(list(integrations_skills.glob("*")))
    return {
        "source": source,
        "action": action,
        "count": counts.get(source, 0),
        "available": counts,
        "message": f"Found {counts.get(source, 0)} {source} skills. {action} mode." if source in counts else f"Unknown source: {source}",
    }


@webui_router.websocket("/webui/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    """WebSocket endpoint for real-time communication"""
    # A browser WebSocket is not bound by CORS: any page the user visits can
    # open this one, so the Origin must be ours (or absent, for non-browser
    # clients). Same shape as the MCP server's origin guard.
    origin = websocket.headers.get("origin", "")
    if origin and urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        await websocket.close(code=4403, reason="cross-origin websocket refused")
        return
    configured_key = os.getenv("JEBAT_API_KEY", "")
    if configured_key:
        # Header only: a key in the URL lands in proxy and access logs.
        provided_key = websocket.headers.get("x-api-key", "")
        if not provided_key:
            auth_header = websocket.headers.get("authorization", "")
            if auth_header.lower().startswith("bearer "):
                provided_key = auth_header[7:].strip()

        if not provided_key or not hmac.compare_digest(provided_key.encode(), configured_key.encode()):
            logger.warning(f"WebSocket auth failed for user_id={user_id}")
            await websocket.close(code=4401, reason="Unauthorized: invalid or missing API key")
            return

    await websocket.accept()
    active_connections[user_id] = websocket
    logger.info(f"WebSocket connected: {user_id}")

    try:
        # Send welcome message
        await websocket.send_json(
            {
                "type": "welcome",
                "message": f"Welcome to JEBAT, {user_id}!",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

        while True:
            data = await websocket.receive_text()
            try:
                message_data = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "error": "invalid JSON frame"})
                continue
            if not isinstance(message_data, dict):
                await websocket.send_json({"type": "error", "error": "expected a JSON object"})
                continue

            if message_data.get("type") == "chat":
                try:
                    from jebat.llm import generate_chat_reply

                    await _ensure_connection_state()
                    response, used_provider, config = await generate_chat_reply(
                        prompt=message_data.get("message", ""),
                        mode=message_data.get("mode", "deliberate"),
                        preset=message_data.get("preset", "default"),
                        provider_override=RUNTIME_OVERRIDES["provider"],
                        model_override=RUNTIME_OVERRIDES["model"],
                    )

                    await websocket.send_json(
                        {
                            "type": "chat_response",
                            "success": True,
                            "response": response,
                            "provider": used_provider,
                            "model": config.model,
                            "preset": message_data.get("preset", "default"),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                except Exception as e:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "error": str(e),
                        }
                    )

            elif message_data.get("type") == "ping":
                await websocket.send_json(
                    {
                        "type": "pong",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {user_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
    finally:
        # Only remove our own entry: a newer tab for the same user may have
        # overwritten the registry entry, and deleting by key alone unlisted it.
        if active_connections.get(user_id) is websocket:
            del active_connections[user_id]


# ==================== Static File Serving ====================

STATIC_DIR = Path(__file__).resolve().parent / "static"


@webui_router.get("/webui", response_class=HTMLResponse)
@webui_router.get("/webui/", response_class=HTMLResponse)
@webui_router.get("/webui/chat", response_class=HTMLResponse)
@webui_router.get("/webui/dashboard", response_class=HTMLResponse)
@webui_router.get("/webui/memory", response_class=HTMLResponse)
@webui_router.get("/webui/agents", response_class=HTMLResponse)
@webui_router.get("/webui/skills", response_class=HTMLResponse)
@webui_router.get("/webui/doctor", response_class=HTMLResponse)
@webui_router.get("/webui/control", response_class=HTMLResponse)
@webui_router.get("/webui/channels", response_class=HTMLResponse)
@webui_router.get("/webui/workstation", response_class=HTMLResponse)
@webui_router.get("/webui/integrations", response_class=HTMLResponse)
@webui_router.get("/webui/learning", response_class=HTMLResponse)
@webui_router.get("/webui/setup", response_class=HTMLResponse)
@webui_router.get("/webui/audit", response_class=HTMLResponse)
async def serve_spa():
    """Serve the Brutalist SPA shell. Client-side router handles all navigation."""
    return FileResponse(STATIC_DIR / "index.html")


@webui_router.get("/webui/api/memory")
async def webui_memory_overview():
    """Dream counter, retention, at-risk memories and KB counts for this host."""
    from jebat.features.memory.memory_views import memory_status

    return memory_status(Path.cwd())


@webui_router.get("/webui/api/learning/records")
async def webui_learning_records(q: str = "", kind: str = "", limit: int = 20):
    """Persisted learning records (dreams, advice, session reports), newest first."""
    from jebat.features.memory.memory_views import learning_records

    return learning_records(Path.cwd(), query=q, kind=kind, limit=max(1, min(100, limit)))


@webui_router.get("/webui/api/agentix/runs")
async def webui_agentix_runs(limit: int = 20):
    """Agentix run registry, newest first."""
    from jebat.features.memory.memory_views import agentix_runs

    return agentix_runs(max(1, min(100, limit)))


class WebUIAuditRequest(BaseModel):
    markup: Optional[str] = ""
    copy_text: Optional[str] = ""
    component_type: Optional[str] = "generic"


@webui_router.post("/webui/api/audit")
@webui_router.post("/api/webui/audit")
async def webui_audit_endpoint(req: WebUIAuditRequest):
    from jebat.tools.design_tools import ui_critique, component_states
    from jebat.tools.copywriting_tools import copy_audit, copy_transform_cta

    design_res = None
    states_res = None
    if req.markup and req.markup.strip():
        design_res = await ui_critique(req.markup, req.component_type or "generic")
        states_res = await component_states(req.markup)

    copy_res = None
    transformed_cta = None
    if req.copy_text and req.copy_text.strip():
        copy_res = await copy_audit(req.copy_text)
        transformed_cta = await copy_transform_cta("Get Started", "immediate access to sovereign agent")

    return {
        "status": "ok",
        "design": {
            "critique": design_res,
            "interaction_states": states_res,
        },
        "copywriting": {
            "audit": copy_res,
            "cta_recommendation": transformed_cta,
        },
    }


@webui_router.get("/webui/partials/{page}", response_class=HTMLResponse)
async def serve_partial(page: str):
    """Serve a page partial for client-side routing."""
    # Strip .html extension if present (fastapi captures it in the param)
    name = page.replace('.html', '')
    partial_path = STATIC_DIR / "partials" / f"{name}.html"
    if not partial_path.exists():
        raise HTTPException(status_code=404, detail=f"partial not found: {name}")
    return FileResponse(partial_path)


# Mount static files at /webui/static/ — CSS, JS, images
def _mount_static(app: FastAPI) -> None:
    """Mount static file routes on the app. Must be called after app creation."""
    from fastapi.staticfiles import StaticFiles

    css_dir = STATIC_DIR / "css"
    js_dir = STATIC_DIR / "js"
    css_dir.mkdir(parents=True, exist_ok=True)
    js_dir.mkdir(parents=True, exist_ok=True)

    if not any(route.path == "/webui/static/css" for route in app.routes if hasattr(route, "path")):
        app.mount("/webui/static/css", StaticFiles(directory=str(css_dir)), name="webui_css")
    if not any(route.path == "/webui/static/js" for route in app.routes if hasattr(route, "path")):
        app.mount("/webui/static/js", StaticFiles(directory=str(js_dir)), name="webui_js")
    if not any(route.path == "/webui/static/partials" for route in app.routes if hasattr(route, "path")):
        app.mount("/webui/static/partials", StaticFiles(directory=str(STATIC_DIR / "partials")), name="webui_partials")
    # Mount root static for favicon, images, etc.
    if not any(route.path == "/webui/static" for route in app.routes if hasattr(route, "path")):
        app.mount("/webui/static", StaticFiles(directory=str(STATIC_DIR)), name="webui_static")


# ==================== Utility Functions ====================


def _validate_sahabat_task_values(
    status: Optional[str] = None, priority: Optional[str] = None
) -> None:
    if status is not None and status not in {"pending", "in_progress", "completed", "cancelled"}:
        raise HTTPException(status_code=400, detail=f"invalid task status: {status}")
    if priority is not None and priority not in {"low", "medium", "high", "urgent"}:
        raise HTTPException(status_code=400, detail=f"invalid task priority: {priority}")


def _sahabat_task_payload(task: Any) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "category": task.category,
        "due_date": task.due_date,
        "created_at": task.created_at,
        "completed_at": task.completed_at,
        "tags": task.tags,
    }


def _console_meta() -> dict[str, Any]:
    jebat_gateway_data = _gateway_template()

    channel_dir = REPO_ROOT / "jebat" / "integrations" / "channels"
    available_channels = sorted(
        path.stem for path in channel_dir.glob("*.py") if path.stem != "__init__"
    )

    skill_root = REPO_ROOT / "jebat-tokguru"
    try:
        from jebat.llm.skills import build_skill_registry, summarize_skill

        registry = build_skill_registry(skill_root)
        all_skills = registry.get_all_skills()
        featured_names = [
            "reflex-agent",
            "skill-forge",
            "webfetch",
            "search",
            "test",
            "python-patterns",
            "docker-expert",
        ]
        featured_skills = []
        seen_featured = set()
        for name in featured_names:
            skill = registry.get_skill(name)
            if skill:
                featured_skills.append(summarize_skill(skill))
                seen_featured.add(skill.name)
        for skill in all_skills:
            if len(featured_skills) >= 7:
                break
            if skill.name in seen_featured:
                continue
            featured_skills.append(summarize_skill(skill))
        top_skills = featured_skills[:7]
    except Exception:
        all_skills = []
        top_skills = []

    flow_skill_path = (
        REPO_ROOT
        / "integrations"
        / "jebat-gateway"
        / "workspace"
        / "skills"
        / "reflex-agent"
        / "SKILL.md"
    )
    flow_skill_excerpt = ""
    if flow_skill_path.exists():
        flow_skill_excerpt = "\n".join(
            line.strip()
            for line in flow_skill_path.read_text().splitlines()
            if line.strip() and not line.startswith("---")
        )[:280]

    return {
        "jebat-gateway": {
            "gateway_port": jebat_gateway_data.get("gateway", {}).get("port"),
            "channel_names": sorted((jebat_gateway_data.get("channels") or {}).keys()),
            "agent_names": [
                item.get("identity", {}).get("name", item.get("id"))
                for item in jebat_gateway_data.get("agents", {}).get("list", [])
            ],
            "primary_model": jebat_gateway_data.get("agents", {})
            .get("defaults", {})
            .get("model", {})
            .get("primary"),
            "fallback_models": jebat_gateway_data.get("agents", {})
            .get("defaults", {})
            .get("model", {})
            .get("fallbacks", []),
        },
        "channels": available_channels,
        "workstations": [
            {"name": "CLI", "path": "~/.local/bin/jebat-cli", "state": "ready"},
            {"name": "Jebat Gateway", "path": "~/.jebat/flow", "state": "ready"},
            {"name": "VS Code", "path": "~/.config/Code/User", "state": "ready"},
            {"name": "VPS", "path": "jebat.online", "state": "live"},
        ],
        "integrations": [
            {"name": "Flow Bundle", "path": "integrations/flow", "state": "versioned"},
            {"name": "MCP Guide", "path": "docs/MCP_INTEGRATION_GUIDE.md", "state": "available"},
            {"name": "IDE Guide", "path": "docs/IDE_INTEGRATION_GUIDE.md", "state": "available"},
        ],
        "skills": {
            "count": len(all_skills),
            "top": top_skills,
            "jebat_gateway_excerpt": flow_skill_excerpt,
        },
        "learning": {
            "modules": [
                "jebat/continuum/skill_learning.py",
                "jebat/cortex/intelligent_skill.py",
                "jebat/cortex/skill_recommender.py",
            ]
        },
    }


def _gateway_template() -> dict[str, Any]:
    """Load the optional gateway template without allowing bad local config to break status APIs."""
    path = REPO_ROOT / "integrations" / "jebat-gateway" / "flow.template.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        logger.warning("Unable to load gateway template: %s", path)
        return {}
    return data if isinstance(data, dict) else {}


def _runtime_state() -> dict[str, Any]:
    from jebat.llm import (
        list_chat_presets,
        list_provider_auth_status,
        load_llm_config,
        normalize_chat_preset,
        select_best_provider,
    )

    config = load_llm_config()
    catalog = _provider_model_catalog()
    installed_ollama = _ollama_installed_models()
    if installed_ollama:
        # Advertise only models the daemon actually has — the static list
        # previously offered models that were not installed, and picking one
        # stored an override that could never serve a request.
        catalog["ollama"]["models"] = installed_ollama
    available = [
        {
            "provider": item.provider,
            "configured": item.configured,
            "env_vars": list(item.env_vars),
            "notes": item.notes,
            "label": catalog.get(item.provider, {}).get("label", item.provider.title()),
            "models": catalog.get(item.provider, {}).get("models", []),
            "supports_custom": bool(catalog.get(item.provider, {}).get("supports_custom")),
        }
        for item in list_provider_auth_status()
    ]
    effective_provider = (
        RUNTIME_OVERRIDES["provider"]
        or select_best_provider(config.provider, config.fallback_providers)
    )
    configured_model = config.model
    default_effective_model = _default_model_for_provider(effective_provider, configured_model)
    effective_model = RUNTIME_OVERRIDES["model"] or default_effective_model
    meta = _console_meta()
    return {
        "provider": {
            "configured": config.provider,
            "configured_model": configured_model,
            "effective": effective_provider,
            "model": effective_model,
            "fallbacks": list(config.fallback_providers),
            "override": dict(RUNTIME_OVERRIDES),
            "hosts": {
                "ollama": config.ollama_host,
                "llamacpp": config.llamacpp_host,
            },
            "presets": list_chat_presets(),
            "default_preset": normalize_chat_preset("default"),
        },
        "providers": {"available": available, "catalog": catalog},
        "workspace": {"stations": meta["workstations"], "integrations": meta["integrations"]},
        "channels": meta["channels"],
        "channel_connections": CHANNEL_CONNECTIONS,
        "workstation_connections": WORKSTATION_CONNECTIONS,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _channel_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": "telegram",
            "label": "Telegram",
            "required": ["bot_token"],
            "instructions": "Provide a Telegram bot token and route traffic through the Telegram channel adapter.",
        },
        {
            "id": "whatsapp",
            "label": "WhatsApp",
            "required": ["phone_number_id", "access_token", "verify_token"],
            "instructions": "Provide WhatsApp Business API credentials for the WhatsApp channel adapter.",
        },
        {
            "id": "discord",
            "label": "Discord",
            "required": ["bot_token", "guild_id"],
            "instructions": "Provide Discord bot credentials and target guild.",
        },
        {
            "id": "slack",
            "label": "Slack",
            "required": ["bot_token", "app_token"],
            "instructions": "Provide Slack bot/app tokens for socket mode or webhook routing.",
        },
    ]


def _workstation_catalog() -> list[dict[str, Any]]:
    return [
        {"id": "cli", "label": "CLI", "path": "~/.local/bin/jebat-cli", "supports_remote": False},
        {"id": "jebat-gateway", "label": "Jebat Gateway", "path": "~/.jebat/flow", "supports_remote": False},
        {"id": "vscode", "label": "VS Code", "path": "~/.config/Code/User", "supports_remote": False},
        {"id": "vps", "label": "VPS", "path": "jebat.online", "supports_remote": True},
]
