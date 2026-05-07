"""
JEBAT WebUI - Simplified Version

A reliable web interface for JEBAT AI Assistant.
"""

import asyncio
import json
import logging
import tempfile
from urllib.parse import urlparse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from ...features.rbac import Permission
from ..auth import (
    create_operator_token,
    current_auth_context,
    ensure_websocket_token,
    list_audit_events,
    list_operator_tokens,
    log_security_event,
    require_operator_token,
    require_permissions,
    revoke_operator_token,
    rotate_operator_token,
)

logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[3]

# Router for WebUI
webui_router = APIRouter(tags=["webui"], dependencies=[Depends(require_operator_token)])

# Store for active connections
active_connections: Dict[str, WebSocket] = {}


# ==================== Models ====================


class ChatMessage(BaseModel):
    user_id: str
    message: str
    thinking_mode: Optional[str] = "deliberate"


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


RUNTIME_OVERRIDES: Dict[str, Optional[str]] = {"provider": None, "model": None}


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


class AdminTokenCreateRequest(BaseModel):
    name: str
    roles: List[str] = ["operator"]
    expires_in_days: Optional[int] = None


CHANNEL_CONNECTIONS: Dict[str, Dict[str, Any]] = {}
WORKSTATION_CONNECTIONS: Dict[str, Dict[str, Any]] = {}
CHANNEL_SECRETS: Dict[str, Dict[str, Any]] = {}
ACTIVE_CHANNELS: Dict[str, Any] = {}
CHANNEL_TASKS: Dict[str, asyncio.Task] = {}
STATE_LOCK = asyncio.Lock()
STATE_LOADED = False
DATA_DIR: Optional[Path] = None


def _now_iso() -> str:
    return datetime.utcnow().isoformat()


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
        "ollama": ["OLLAMA_HOST"],
    }
    return mapping.get(provider, [])


def _validate_ollama_host(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="ollama host must be a valid http or https URL")
    return value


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


def _provider_model_catalog() -> dict[str, dict[str, Any]]:
    return {
        "openai": {
            "label": "OpenAI",
            "supports_custom": False,
            "models": [
                "gpt-4o",
                "gpt-4o-mini",
                "gpt-4-turbo",
                "o3-mini",
            ],
        },
        "google": {
            "label": "Google",
            "supports_custom": False,
            "models": [
                "gemini-2.5-pro",
                "gemini-2.5-flash",
                "gemini-2.0-flash",
            ],
        },
        "anthropic": {
            "label": "Anthropic",
            "supports_custom": False,
            "models": [
                "claude-sonnet-4-20250514",
                "claude-3-5-sonnet-20241022",
                "claude-3-5-haiku-20241022",
            ],
        },
        "openrouter": {
            "label": "OpenRouter",
            "supports_custom": True,
            "models": [
                "openai/gpt-4o",
                "anthropic/claude-sonnet-4-20250514",
                "google/gemini-2.5-pro",
            ],
        },
        "ollama": {
            "label": "Ollama",
            "supports_custom": True,
            "models": [
                "llama3.2:latest",
                "qwen2.5-coder:7b",
                "hermes3:8b",
                "deepseek-r1:8b",
            ],
        },
        "local": {
            "label": "Local",
            "supports_custom": False,
            "models": ["local-echo"],
        },
    }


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
        STATE_LOADED = True
        await _reactivate_saved_channels()


async def _persist_channel_state() -> None:
    _write_json(_data_path("channel_connections.json"), CHANNEL_CONNECTIONS)
    _write_json(_data_path("channel_secrets.json"), CHANNEL_SECRETS, chmod_600=True)


def _persist_workstation_state() -> None:
    _write_json(_data_path("workstation_connections.json"), WORKSTATION_CONNECTIONS)


def _persist_runtime_state() -> None:
    _write_json(_data_path("runtime_overrides.json"), RUNTIME_OVERRIDES)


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
        if channel == "telegram":
            from ...integrations.channels.telegram import create_telegram_channel

            instance = await create_telegram_channel(bot_token=config["bot_token"])
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "whatsapp":
            from ...integrations.channels.whatsapp import WhatsAppChannel

            instance = WhatsAppChannel(
                phone_number_id=config["phone_number_id"],
                access_token=config["access_token"],
                verify_token=config["verify_token"],
            )
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "slack":
            from ...integrations.channels.slack import SlackChannel

            instance = SlackChannel(
                bot_token=config["bot_token"],
                signing_secret=config["signing_secret"],
            )
            await instance.start()
            ACTIVE_CHANNELS[channel] = instance
            state["status"] = "active"
            state["active"] = True
        elif channel == "discord":
            from ...integrations.channels.discord import DiscordChannel

            instance = DiscordChannel(bot_token=config["bot_token"])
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


@webui_router.get("/webui/", response_class=HTMLResponse)
@webui_router.get("/webui", response_class=HTMLResponse)
async def get_webui():
    """Serve the main WebUI"""
    return _get_home_html()


@webui_router.get("/webui/chat", response_class=HTMLResponse)
async def get_chat():
    """Serve chat interface"""
    return _get_chat_html()


@webui_router.get("/webui/dashboard", response_class=HTMLResponse)
async def get_dashboard():
    """Serve system dashboard"""
    return _get_dashboard_html()


@webui_router.get("/webui/memory", response_class=HTMLResponse)
async def get_memory():
    """Serve memory explorer"""
    return _get_memory_html()


@webui_router.get("/webui/agents", response_class=HTMLResponse)
async def get_agents():
    """Serve agent catalog."""
    return _get_agents_html()


@webui_router.get("/webui/skills", response_class=HTMLResponse)
async def get_skills():
    """Serve skill catalog."""
    return _get_skills_html()


@webui_router.get("/webui/doctor", response_class=HTMLResponse)
async def get_doctor():
    """Serve doctor page."""
    return _get_doctor_html()


@webui_router.get("/webui/control", response_class=HTMLResponse)
async def get_control():
    """Serve Jebat Gateway-style control page."""
    return _get_control_html()


@webui_router.get("/webui/channels", response_class=HTMLResponse)
async def get_channels():
    """Serve channel overview."""
    return _get_channels_html()


@webui_router.get("/webui/workstation", response_class=HTMLResponse)
async def get_workstation():
    """Serve workstation connection page."""
    return _get_workstation_html()


@webui_router.get("/webui/integrations", response_class=HTMLResponse)
async def get_integrations():
    """Serve integrations page."""
    return _get_integrations_html()


@webui_router.get("/webui/learning", response_class=HTMLResponse)
async def get_learning():
    """Serve skill learning page."""
    return _get_learning_html()


@webui_router.get("/webui/setup", response_class=HTMLResponse)
async def get_setup():
    """Serve setup guide page."""
    return _get_setup_html()


@webui_router.get(
    "/webui/admin",
    response_class=HTMLResponse,
    dependencies=[Depends(require_permissions(Permission.ADMIN_USERS))],
)
async def get_admin():
    """Serve operator admin page."""
    return _get_admin_html()


@webui_router.get("/webui/api/status", dependencies=[Depends(require_permissions(Permission.API_READ))])
async def get_status():
    """Get system status"""
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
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


@webui_router.get("/webui/api/console-meta", dependencies=[Depends(require_permissions(Permission.API_READ))])
async def get_console_meta():
    """Return UI metadata grounded in repo assets."""
    return _console_meta()


@webui_router.get("/webui/api/runtime", dependencies=[Depends(require_permissions(Permission.API_READ))])
async def get_runtime():
    """Return live runtime info for the WebUI shell."""
    await _ensure_connection_state()
    return _runtime_state()


@webui_router.post("/webui/api/runtime", dependencies=[Depends(require_permissions(Permission.ADMIN_CONFIG))])
async def update_runtime(payload: RuntimeControlRequest, request: Request):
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
    log_security_event(
        action="webui.runtime.update",
        actor=current_auth_context(request),
        resource="webui.runtime",
        details={"provider": provider, "model": model},
    )
    return _runtime_state()


@webui_router.post("/webui/api/provider-auth", dependencies=[Depends(require_permissions(Permission.ADMIN_CONFIG))])
async def update_provider_auth(payload: ProviderAuthRequest, request: Request):
    """Store provider auth or host data for the WebUI runtime."""
    await _ensure_connection_state()
    provider = payload.provider.strip().lower()
    targets = _provider_env_targets(provider)
    if not targets:
        raise HTTPException(status_code=400, detail=f"provider does not support auth storage: {provider}")

    store = _read_provider_auth_store()
    if provider == "ollama":
        value = (payload.host or payload.secret or "").strip()
        if not value:
            raise HTTPException(status_code=400, detail="missing host for ollama")
        store["OLLAMA_HOST"] = _validate_ollama_host(value)
    else:
        value = (payload.secret or "").strip()
        if not value:
            raise HTTPException(status_code=400, detail="missing API key")
        store[targets[0]] = value
    _write_provider_auth_store(store)
    log_security_event(
        action="webui.provider_auth.update",
        actor=current_auth_context(request),
        resource="webui.provider_auth",
        details={"provider": provider, "configured_targets": targets},
    )
    return {
        "ok": True,
        "provider": provider,
        "configured_targets": targets,
        "runtime": _runtime_state(),
    }


@webui_router.get("/webui/api/admin/tokens", dependencies=[Depends(require_permissions(Permission.ADMIN_USERS))])
async def admin_list_tokens(request: Request):
    actor = current_auth_context(request)
    log_security_event(
        action="webui.admin.tokens.read",
        actor=actor,
        resource="webui.admin.tokens",
        details={},
    )
    return {"tokens": list_operator_tokens()}


@webui_router.post("/webui/api/admin/tokens", dependencies=[Depends(require_permissions(Permission.ADMIN_USERS))])
async def admin_create_token(payload: AdminTokenCreateRequest, request: Request):
    actor = current_auth_context(request)
    result = create_operator_token(
        name=payload.name,
        roles=payload.roles,
        expires_in_days=payload.expires_in_days,
        actor=actor,
    )
    return result


@webui_router.post(
    "/webui/api/admin/tokens/{token_id}/rotate",
    dependencies=[Depends(require_permissions(Permission.ADMIN_USERS))],
)
async def admin_rotate_token(token_id: str, request: Request):
    actor = current_auth_context(request)
    try:
        return rotate_operator_token(token_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@webui_router.post(
    "/webui/api/admin/tokens/{token_id}/revoke",
    dependencies=[Depends(require_permissions(Permission.ADMIN_USERS))],
)
async def admin_revoke_token(token_id: str, request: Request):
    actor = current_auth_context(request)
    try:
        return revoke_operator_token(token_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@webui_router.get("/webui/api/admin/audit", dependencies=[Depends(require_permissions(Permission.ADMIN_AUDIT))])
async def admin_audit_events(request: Request, limit: int = 100):
    actor = current_auth_context(request)
    log_security_event(
        action="webui.admin.audit.read",
        actor=actor,
        resource="webui.admin.audit",
        details={"limit": limit},
    )
    return {"events": list_audit_events(limit=max(1, min(limit, 500)))}


@webui_router.get("/webui/api/channels/connect", dependencies=[Depends(require_permissions(Permission.API_READ))])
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


@webui_router.post("/webui/api/channels/connect", dependencies=[Depends(require_permissions(Permission.API_WRITE))])
async def connect_channel(payload: ChannelConnectRequest, request: Request):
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
    log_security_event(
        action="webui.channel.connect",
        actor=current_auth_context(request),
        resource=f"webui.channel.{channel}",
        details={"missing": missing, "config_keys": sorted(payload.config.keys())},
    )
    return {
        "ok": True,
        "channel": channel,
        "connection": connection,
        "instructions": catalog[channel]["instructions"],
    }


@webui_router.get("/webui/api/workstations/connect", dependencies=[Depends(require_permissions(Permission.API_READ))])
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


@webui_router.post("/webui/api/workstations/connect", dependencies=[Depends(require_permissions(Permission.API_WRITE))])
async def connect_workstation(payload: WorkstationConnectRequest, request: Request):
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
    log_security_event(
        action="webui.workstation.connect",
        actor=current_auth_context(request),
        resource=f"webui.workstation.{workstation}",
        details={"status": state["status"]},
    )
    return {
        "ok": True,
        "workstation": workstation,
        "connection": _sanitize_workstation_state(workstation, WORKSTATION_CONNECTIONS[workstation]),
    }


@webui_router.post("/webui/api/workstations/check", dependencies=[Depends(require_permissions(Permission.API_WRITE))])
async def check_workstation(payload: WorkstationActionRequest, request: Request):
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
    log_security_event(
        action="webui.workstation.check",
        actor=current_auth_context(request),
        resource=f"webui.workstation.{workstation}",
        details={"ok": health.get("ok", False)},
    )
    return {
        "ok": True,
        "workstation": workstation,
        "connection": _sanitize_workstation_state(workstation, state),
    }


@webui_router.post("/webui/api/chat", dependencies=[Depends(require_permissions(Permission.AGENT_EXECUTE))])
@webui_router.post("/webui/api/v3/chat", dependencies=[Depends(require_permissions(Permission.AGENT_EXECUTE))])
async def chat(message: ChatMessage, request: Request):
    """Process chat message.

    Modes:
    - ``direct`` — straight LLM call with tool-calling (web search/fetch).
    - ``fast|deliberate|deep|strategic|creative|critical`` — Ultra-Think reasoning.
    - ``?fallback=true`` — non-streaming Ultra-Think fallback.
    """
    is_fallback = request.query_params.get("fallback") == "true"
    mode_key = (message.thinking_mode or "deliberate").lower()

    # ── Direct LLM + tool-calling path ──────────────────────────────
    if mode_key == "direct":
        return await _direct_chat(message)

    # ── Legacy non-streaming fallback ───────────────────────────────
    if is_fallback:
        try:
            from ...features.ultra_think import ThinkingMode, create_ultra_think
            thinker = await create_ultra_think(config={"max_thoughts": 10})
            result = await asyncio.wait_for(
                thinker.think(problem=message.message, mode=ThinkingMode.FAST, timeout=20.0),
                timeout=25.0,
            )
            return JSONResponse({
                "success": True,
                "response": result.conclusion,
                "confidence": result.confidence,
                "execution_time": result.execution_time
            })
        except Exception as e:
            logger.error(f"Fallback chat error: {e}")
            return JSONResponse({"success": False, "error": str(e)}, status_code=500)

    # ── Streaming Ultra-Think path ──────────────────────────────────
    async def chat_generator():
        try:
            from ...features.ultra_think import ThinkingMode, create_ultra_think

            mode_map = {
                "fast": ThinkingMode.FAST,
                "deliberate": ThinkingMode.DELIBERATE,
                "deep": ThinkingMode.DEEP,
                "strategic": ThinkingMode.STRATEGIC,
                "creative": ThinkingMode.CREATIVE,
                "critical": ThinkingMode.CRITICAL,
            }
            thinking_mode = mode_map.get(mode_key, ThinkingMode.DELIBERATE)

            thinker = await create_ultra_think(
                config={"max_thoughts": 15, "default_mode": message.thinking_mode}
            )

            # 1. Start: Signal thinking
            yield json.dumps({"type": "status", "step": "thinking", "message": "Ultra-Think initializing..."}) + "\n"
            
            result = await asyncio.wait_for(
                thinker.think(problem=message.message, mode=thinking_mode, timeout=30.0),
                timeout=35.0,
            )

            # 2. Progress: Send reasoning steps
            for idx, step in enumerate(result.reasoning_steps):
                yield json.dumps({"type": "reasoning", "index": idx, "content": step}) + "\n"
                await asyncio.sleep(0.05) # Small UX delay

            # 3. Content: Stream the conclusion word by word
            words = result.conclusion.split(" ")
            current_text = ""
            for i, word in enumerate(words):
                current_text += (word + " ")
                yield json.dumps({
                    "type": "content", 
                    "delta": word + " ",
                    "is_final": i == len(words) - 1
                }) + "\n"
                # Control streaming speed for enterprise aesthetic
                await asyncio.sleep(0.02)

            # 4. Final: Send metadata
            yield json.dumps({
                "type": "final",
                "success": True,
                "confidence": result.confidence,
                "thinking_steps": len(result.reasoning_steps),
                "execution_time": result.execution_time,
            }) + "\n"

        except Exception as e:
            logger.error(f"Streaming error: {e}")
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(
        chat_generator(), 
        media_type="application/x-ndjson",
        headers={
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


async def _direct_chat(message: ChatMessage):
    """Direct LLM chat with tool-calling (web search / web fetch)."""
    import time as _time

    async def direct_generator():
        t0 = _time.monotonic()
        try:
            from ...llm.config import load_llm_config, JebatLLMConfig
            from ...llm.history import ChatHistoryStore
            from ...llm.tools import ToolRegistry, generate_with_tools

            config = load_llm_config()
            # Apply runtime overrides if set
            effective_provider = RUNTIME_OVERRIDES.get("provider") or config.provider
            effective_model = RUNTIME_OVERRIDES.get("model") or config.model
            config = JebatLLMConfig(
                provider=effective_provider,
                model=effective_model,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                ollama_host=config.ollama_host,
                fallback_providers=config.fallback_providers,
                history_path=config.history_path,
            )

            registry = ToolRegistry()
            registry.register_defaults()

            # Load conversation history for context
            session_id = message.user_id
            history_store = ChatHistoryStore(config.history_path)
            history_turns = history_store.load(session_id, limit=12)
            history_context = ""
            if history_turns:
                history_lines = [f"{t.role}: {t.content}" for t in history_turns]
                history_context = (
                    "\n\nConversation history:\n"
                    + "\n".join(history_lines)
                    + "\n\nCurrent message:\n"
                )

            prompt_with_history = history_context + message.message

            yield json.dumps({"type": "status", "step": "generating", "message": "Generating response..."}) + "\n"

            text, provider_used, tool_results = await asyncio.wait_for(
                generate_with_tools(
                    config=config,
                    prompt=prompt_with_history,
                    system_prompt=(
                        "You are JEBAT, an advanced AI assistant. "
                        "Answer clearly and helpfully. Use tools when you need current information."
                    ),
                    tool_registry=registry,
                ),
                timeout=120.0,
            )

            # Persist conversation turns
            history_store.append(session_id, "user", message.message)
            history_store.append(session_id, "assistant", text)

            # Report tool usage
            for tr in tool_results:
                yield json.dumps({
                    "type": "tool_use",
                    "tool": tr.tool_name,
                    "arguments": tr.arguments,
                    "success": bool(tr.result),
                    "error": tr.error or None,
                }) + "\n"

            # Stream the response word by word
            words = text.split(" ")
            for i, word in enumerate(words):
                yield json.dumps({
                    "type": "content",
                    "delta": word + " ",
                    "is_final": i == len(words) - 1,
                }) + "\n"
                await asyncio.sleep(0.015)

            elapsed = round(_time.monotonic() - t0, 3)
            yield json.dumps({
                "type": "final",
                "success": True,
                "provider": provider_used,
                "tools_used": len(tool_results),
                "execution_time": elapsed,
            }) + "\n"

        except Exception as e:
            logger.error(f"Direct chat error: {e}")
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(
        direct_generator(),
        media_type="application/x-ndjson",
        headers={
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@webui_router.post("/webui/api/think", dependencies=[Depends(require_permissions(Permission.AGENT_EXECUTE))])
async def think(request: ThinkRequest):
    """Run Ultra-Think session"""
    try:
        from ...features.ultra_think import ThinkingMode, create_ultra_think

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
        raise HTTPException(status_code=500, detail="think request failed")


@webui_router.get("/webui/api/memory/stats", dependencies=[Depends(require_permissions(Permission.MEMORY_READ))])
async def get_memory_stats():
    """Get memory system statistics"""
    try:
        from ...core.memory import MemoryManager

        manager = MemoryManager()
        stats = manager.get_memory_stats()
        return {"success": True, "stats": stats}
    except Exception as e:
        logger.error(f"Memory stats error: {e}")
        return {"success": False, "error": "failed to load memory stats", "stats": {}}


@webui_router.websocket("/webui/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    """WebSocket endpoint for real-time communication"""
    try:
        ensure_websocket_token(websocket)
    except Exception:
        await websocket.close(code=1008, reason="operator token required")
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
                "timestamp": datetime.utcnow().isoformat(),
            }
        )

        while True:
            data = await websocket.receive_text()
            message_data = json.loads(data)

            if message_data.get("type") == "chat":
                try:
                    from ...features.ultra_think import (
                        ThinkingMode,
                        create_ultra_think,
                    )

                    thinker = await create_ultra_think(config={"max_thoughts": 10})
                    thinking_mode = ThinkingMode(message_data.get("mode", "deliberate"))

                    result = await asyncio.wait_for(
                        thinker.think(
                            problem=message_data.get("message", ""),
                            mode=thinking_mode,
                            timeout=30.0,
                        ),
                        timeout=35.0,
                    )

                    await websocket.send_json(
                        {
                            "type": "chat_response",
                            "success": True,
                            "response": result.conclusion,
                            "confidence": result.confidence,
                            "thoughts": len(result.reasoning_steps),
                            "reasoning": result.reasoning_steps,
                            "timestamp": datetime.utcnow().isoformat(),
                        }
                    )
                except asyncio.TimeoutError:
                    await websocket.send_json(
                        {
                            "type": "chat_response",
                            "success": False,
                            "error": "Thinking timed out",
                            "timestamp": datetime.utcnow().isoformat(),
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
                        "timestamp": datetime.utcnow().isoformat(),
                    }
                )

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {user_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
    finally:
        if user_id in active_connections:
            del active_connections[user_id]


# ==================== HTML Generators ====================


def _get_home_html():
    return HTMLResponse(content=_home_html())


def _get_chat_html():
    return HTMLResponse(content=_chat_html())


def _get_dashboard_html():
    return HTMLResponse(content=_dashboard_html())


def _get_memory_html():
    return HTMLResponse(content=_memory_html())


def _get_agents_html():
    return HTMLResponse(content=_agents_html())


def _get_skills_html():
    return HTMLResponse(content=_skills_html())


def _get_doctor_html():
    return HTMLResponse(content=_doctor_html())


def _get_control_html():
    return HTMLResponse(content=_control_html())


def _get_channels_html():
    return HTMLResponse(content=_channels_html())


def _get_workstation_html():
    return HTMLResponse(content=_workstation_html())


def _get_integrations_html():
    return HTMLResponse(content=_integrations_html())


def _get_learning_html():
    return HTMLResponse(content=_learning_html())


def _get_setup_html():
    return HTMLResponse(content=_setup_html())


def _get_admin_html():
    return HTMLResponse(content=_home_html(initial_section="admin"))


def _console_meta() -> dict[str, Any]:
    jebat_gateway_template = REPO_ROOT / "integrations" / "jebat-gateway" / "jebat-gateway.template.json"
    jebat_gateway_data = json.loads(jebat_gateway_template.read_text()) if jebat_gateway_template.exists() else {}

    channel_dir = REPO_ROOT / "jebat" / "integrations" / "channels"
    available_channels = sorted(
        path.stem for path in channel_dir.glob("*.py") if path.stem != "__init__"
    )

    skill_root = REPO_ROOT / "jebat-tokguru"
    try:
        from ...llm.skills import build_skill_registry, summarize_skill

        registry = build_skill_registry(skill_root)
        all_skills = registry.get_all_skills()
        featured_names = [
            "jebat-agent",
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

    jebat_gateway_skill_path = (
        REPO_ROOT
        / "integrations"
        / "jebat-gateway"
        / "workspace"
        / "skills"
        / "jebat-agent"
        / "SKILL.md"
    )
    jebat_gateway_skill_excerpt = ""
    if jebat_gateway_skill_path.exists():
        jebat_gateway_skill_excerpt = "\n".join(
            line.strip()
            for line in jebat_gateway_skill_path.read_text().splitlines()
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
            {"name": "Jebat Gateway", "path": "~/.jebat", "state": "ready"},
            {"name": "VS Code", "path": "~/.config/Code/User", "state": "ready"},
            {"name": "VPS", "path": "jebat.online", "state": "live"},
        ],
        "integrations": [
            {"name": "Jebat Gateway Bundle", "path": "integrations/jebat-gateway", "state": "versioned"},
            {"name": "MCP Guide", "path": "docs/MCP_INTEGRATION_GUIDE.md", "state": "available"},
            {"name": "IDE Guide", "path": "docs/IDE_INTEGRATION_GUIDE.md", "state": "available"},
        ],
        "skills": {
            "count": len(all_skills),
            "top": top_skills,
            "jebat_gateway_excerpt": jebat_gateway_skill_excerpt,
        },
        "learning": {
            "modules": [
                "jebat/continuum/skill_learning.py",
                "jebat/cortex/intelligent_skill.py",
                "jebat/cortex/skill_recommender.py",
            ]
        },
    }


def _runtime_state() -> dict[str, Any]:
    from ...llm import list_provider_auth_status, load_llm_config, select_best_provider

    config = load_llm_config()
    catalog = _provider_model_catalog()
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
        },
        "providers": {"available": available, "catalog": catalog},
        "workspace": {"stations": meta["workstations"], "integrations": meta["integrations"]},
        "channels": meta["channels"],
        "channel_connections": CHANNEL_CONNECTIONS,
        "workstation_connections": WORKSTATION_CONNECTIONS,
        "timestamp": datetime.utcnow().isoformat(),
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
        {"id": "jebat-gateway", "label": "Jebat Gateway", "path": "~/.jebat", "supports_remote": False},
        {"id": "vscode", "label": "VS Code", "path": "~/.config/Code/User", "supports_remote": False},
        {"id": "vps", "label": "VPS", "path": "jebat.online", "supports_remote": True},
    ]


# HTML templates (simplified for reliability)
def _home_html(initial_section: str = "overview"):
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Console</title>
<style>
:root{--bg:#02070a;--bg2:#091116;--sidebar:#081015;--panel:rgba(10,20,24,.88);--panel-soft:rgba(11,18,22,.74);--line:#183039;--line-strong:#23505c;--text:#e7f8f5;--muted:#83a8a4;--accent:#6ef7c8;--accent-2:#17baff;--danger:#ff5f57;--ok:#6ef7c8;--warn:#f7b955;--mono:"JetBrains Mono","IBM Plex Mono","Cascadia Code","Fira Code","SFMono-Regular",Menlo,Monaco,Consolas,"Liberation Mono",monospace}
*{margin:0;padding:0;box-sizing:border-box}body{font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(circle at top left,rgba(23,186,255,.12),transparent 22%),radial-gradient(circle at top right,rgba(110,247,200,.10),transparent 20%),radial-gradient(circle at bottom,rgba(255,95,87,.08),transparent 18%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh;position:relative}
body:before{content:"";position:fixed;inset:0;pointer-events:none;background:linear-gradient(rgba(255,255,255,.018) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.018) 1px,transparent 1px);background-size:32px 32px;mask-image:linear-gradient(180deg,rgba(0,0,0,.42),transparent 78%)}
button,input,select{font:inherit}a{text-decoration:none;color:inherit}
.app{display:grid;grid-template-columns:310px 1fr;min-height:100vh}.sidebar{padding:22px 18px;border-right:1px solid var(--line);background:linear-gradient(180deg,rgba(5,14,18,.98),rgba(8,16,21,.96));position:sticky;top:0;height:100vh;overflow:auto;font-family:var(--mono);box-shadow:inset -1px 0 0 rgba(255,255,255,.02)}
.brand{display:flex;gap:14px;align-items:center;padding:8px 8px 18px}.brand-mark{width:54px;height:54px;border-radius:16px;background:linear-gradient(135deg,var(--accent),var(--accent-2));color:#041116;display:grid;place-items:center;font-weight:900;letter-spacing:.08em;box-shadow:0 0 40px rgba(23,186,255,.18)}.brand-copy small{display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.18em;font-size:10px}.brand-copy strong{display:block;font-size:23px;letter-spacing:.06em}
.brand-stack{padding:12px 10px 16px;border:1px solid var(--line);border-radius:18px;background:linear-gradient(180deg,rgba(255,255,255,.02),rgba(255,255,255,.01));margin-bottom:12px}.terminal-line{display:flex;justify-content:space-between;gap:10px;font-size:12px;color:var(--muted);padding-top:10px}.terminal-line strong{color:var(--accent);font-weight:700}.stack-tags{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.stack-tags span{padding:6px 9px;border-radius:999px;border:1px solid var(--line);background:rgba(255,255,255,.02);font-size:11px;color:var(--text)}
.sidebar-section{padding:14px 8px 8px}.sidebar-section label{display:block;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.18em;margin-bottom:10px}
.nav-list{display:grid;gap:6px}.nav-item{display:flex;align-items:center;justify-content:space-between;padding:11px 12px;border:1px solid transparent;border-radius:14px;color:var(--muted);cursor:pointer;transition:.18s ease;font-family:var(--mono);background:rgba(255,255,255,.012)}.nav-item:hover,.nav-item.active{background:linear-gradient(90deg,rgba(110,247,200,.08),rgba(23,186,255,.07));border-color:var(--line-strong);color:var(--text);transform:translateX(2px)}.nav-meta{font-size:11px;color:#9ee8ff;text-transform:uppercase;letter-spacing:.16em}
.mini-card{padding:14px;border-radius:16px;background:rgba(255,255,255,.03);border:1px solid var(--line);margin:8px 0;font-family:var(--mono)}.mini-card strong{display:block;font-size:16px}.mini-card span{display:block;color:var(--muted);font-size:13px;line-height:1.6;margin-top:6px}
.content{padding:22px 24px 28px;overflow:auto}.toolbar{display:flex;gap:14px;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;margin-bottom:18px}.status-strip,.hero,.grid-card,.wide-card,.table-card{background:var(--panel);border:1px solid var(--line);border-radius:24px;backdrop-filter:blur(14px)}
.status-strip{display:flex;gap:16px;flex-wrap:wrap;padding:16px 18px}.status-pill{display:inline-flex;align-items:center;gap:10px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;font-size:13px;color:var(--muted);font-family:var(--mono);background:rgba(255,255,255,.015)}.dot{width:10px;height:10px;border-radius:50%;background:var(--ok);box-shadow:0 0 18px rgba(110,247,200,.45)}
.hero{padding:30px;position:relative;overflow:hidden;margin-bottom:18px;background:linear-gradient(135deg,rgba(7,21,25,.94),rgba(9,16,22,.92))}.hero:before{content:"";position:absolute;inset:auto -8% -28% auto;width:420px;height:420px;background:radial-gradient(circle,rgba(23,186,255,.14),transparent 62%)}.hero:after{content:"";position:absolute;inset:0;pointer-events:none;background:linear-gradient(135deg,rgba(110,247,200,.04),transparent 36%,rgba(255,95,87,.04));mix-blend-mode:screen}.eyebrow{display:inline-flex;align-items:center;gap:10px;padding:8px 12px;background:rgba(110,247,200,.08);border:1px solid rgba(110,247,200,.24);border-radius:999px;color:#baffea;font-size:12px;text-transform:uppercase;letter-spacing:.16em;font-family:var(--mono)}.hero h1{font-size:clamp(34px,4.5vw,66px);line-height:.94;max-width:13ch;margin:18px 0 14px}.hero p{max-width:66ch;color:var(--muted);font-size:16px;line-height:1.78}.hero-actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:22px}
.btn{padding:12px 16px;border-radius:14px;font-weight:700;border:1px solid var(--line);background:rgba(255,255,255,.03);color:var(--text);cursor:pointer}.btn.primary{background:linear-gradient(135deg,var(--accent),var(--accent-2));color:#041116;border:none;box-shadow:0 12px 32px rgba(23,186,255,.18)}
.layout{display:grid;grid-template-columns:1.2fr .8fr;gap:18px}.stack{display:grid;gap:18px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.grid-card,.wide-card,.table-card{padding:22px}.card-label{display:inline-flex;padding:6px 10px;border:1px solid var(--line-strong);border-radius:999px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#ffc8c3;background:rgba(255,95,87,.06);margin-bottom:14px}.grid-card h3,.wide-card h3,.table-card h3{font-size:18px;margin-bottom:10px}.grid-card p,.wide-card p,.table-card p,.table-card li{color:var(--muted);line-height:1.65;font-size:14px}
.layout{display:grid;grid-template-columns:1.18fr .82fr;gap:18px}.stack{display:grid;gap:18px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;align-items:stretch}.grid-card,.wide-card,.table-card{padding:22px;position:relative;overflow:hidden}.grid-card{height:100%;display:flex;flex-direction:column}.grid-card:before,.wide-card:before,.table-card:before{content:"";position:absolute;inset:auto auto 0 0;width:120px;height:120px;background:radial-gradient(circle,rgba(23,186,255,.08),transparent 70%);pointer-events:none}.card-label{display:inline-flex;padding:6px 10px;border:1px solid var(--line-strong);border-radius:999px;font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:#baffea;background:rgba(110,247,200,.05);margin-bottom:14px;font-family:var(--mono)}.grid-card h3,.wide-card h3,.table-card h3{font-size:18px;margin-bottom:10px}.grid-card p,.wide-card p,.table-card p,.table-card li{color:var(--muted);line-height:1.68;font-size:14px}
.kv{display:grid;gap:12px}.kv-item{padding:14px;border:1px solid var(--line);border-radius:16px;background:rgba(255,255,255,.02)}.kv-item label{display:block;color:var(--muted);font-size:11px;letter-spacing:.14em;text-transform:uppercase;margin-bottom:8px}.kv-item strong{display:block;font-size:22px}
.control-form{display:grid;gap:12px}.control-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.control-grid.tight{grid-template-columns:repeat(3,minmax(0,1fr))}.input,.select{width:100%;padding:12px 14px;background:#0f1518;border:1px solid var(--line);border-radius:14px;color:var(--text)}
.provider-stack{display:grid;gap:18px}.provider-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.provider-card{padding:16px;border:1px solid var(--line);border-radius:18px;background:rgba(255,255,255,.02)}.provider-card.active{border-color:rgba(255,95,87,.42);background:linear-gradient(180deg,rgba(255,95,87,.08),rgba(255,255,255,.02))}.provider-card h4{font-size:16px;margin-bottom:8px}.provider-meta{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 12px}.chip{display:inline-flex;align-items:center;gap:8px;padding:6px 10px;border-radius:999px;border:1px solid var(--line);font-size:12px;color:var(--muted)}.chip.ok{color:#9ff0c4}.chip.warn{color:#ffd79d}.small-note{color:var(--muted);font-size:12px;line-height:1.6}.model-hint{padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.02);color:var(--muted);font-size:13px;line-height:1.6}
.list{list-style:none;display:grid;gap:10px;margin-top:12px}.list li{padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.02)}.list strong{display:block;color:var(--text)}
.table{display:grid;gap:10px}.row{display:grid;grid-template-columns:1.2fr .8fr .8fr;gap:12px;padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.02)}.row.head{background:transparent;border:none;padding:0;color:var(--muted);font-size:11px;letter-spacing:.14em;text-transform:uppercase}.toolbar-inline{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:14px}.ghost-btn{padding:10px 12px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.03);color:var(--text);cursor:pointer}.drawer-backdrop{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;align-items:flex-end;justify-content:flex-end;z-index:50}.drawer-backdrop.open{display:flex}.drawer{width:min(520px,100%);height:100%;background:#0d1215;border-left:1px solid var(--line);padding:24px;overflow:auto}.drawer h3{font-size:24px;margin-bottom:10px}.drawer pre{white-space:pre-wrap;color:var(--muted);line-height:1.7;background:rgba(255,255,255,.02);border:1px solid var(--line);border-radius:14px;padding:14px;margin-top:14px}.chat-shell{display:grid;grid-template-rows:1fr auto;min-height:70vh}.chat-log{display:grid;gap:12px;max-height:60vh;overflow:auto;padding-right:4px}.chat-entry{padding:14px 16px;border:1px solid var(--line);border-radius:16px;background:rgba(255,255,255,.02)}.chat-entry.user{background:rgba(255,95,87,.08);border-color:rgba(255,95,87,.18)}.chat-entry strong{display:block;margin-bottom:6px}.chat-compose{display:grid;gap:12px;margin-top:14px}.chat-compose textarea{min-height:120px;resize:vertical;padding:14px;background:#0f1518;border:1px solid var(--line);border-radius:14px;color:var(--text)}.chat-meta{display:flex;gap:12px;flex-wrap:wrap;color:var(--muted);font-size:12px}
.empty{color:var(--muted);padding:22px;border:1px dashed var(--line);border-radius:16px}
@media (max-width:1080px){.app{grid-template-columns:1fr}.sidebar{position:relative;height:auto;border-right:none;border-bottom:1px solid var(--line)}.layout,.grid,.control-grid,.control-grid.tight,.provider-grid{grid-template-columns:1fr}.content{padding:18px}}
</style>
</head>
<body>
<div class="app">
<aside class="sidebar">
<div class="brand-stack"><div class="brand"><div class="brand-mark">J</div><div class="brand-copy"><small>Jebat Agent × Jebat Gateway</small><strong>JEBATCore</strong></div></div><div class="terminal-line"><span>profile</span><strong>cyber-ops</strong></div><div class="terminal-line"><span>focus</span><strong>capture > control > execute</strong></div><div class="stack-tags"><span>jebat-agent</span><span>jebat-gateway</span><span>security</span></div></div>
<div class="sidebar-section">
<label>Navigation</label>
<input id="navFilter" class="input" style="margin-bottom:10px" placeholder="Filter menu">
<div class="nav-list" id="navList"></div>
</div>
<div class="sidebar-section">
<label>Runtime</label>
<div class="mini-card"><strong id="effectiveProvider">Loading</strong><span id="providerMeta">Checking provider path and live model selection.</span></div>
<div class="mini-card"><strong id="workspaceState">Workspace Ready</strong><span id="workspaceMeta">CLI, Jebat Gateway, VS Code, and VPS surfaces available.</span></div>
</div>
<div class="sidebar-section">
<label>Shell Shortcuts</label>
<div class="nav-list">
<a class="nav-item" href="#livechat" data-section="livechat"><span>Live chat</span><span class="nav-meta">run</span></a>
<a class="nav-item" href="#control" data-section="control"><span>Runtime</span><span class="nav-meta">route</span></a>
<a class="nav-item" href="#channels" data-section="channels"><span>Channels</span><span class="nav-meta">wire</span></a>
<a class="nav-item" href="#workstation" data-section="workstation"><span>Stations</span><span class="nav-meta">ops</span></a>
</div>
</div>
</aside>
<main class="content">
<div class="toolbar"><div class="status-strip" id="statusStrip"></div></div>
<section id="view"></section>
</main>
</div>
<div class="drawer-backdrop" id="drawerBackdrop"><aside class="drawer"><button class="ghost-btn" id="drawerClose" style="margin-bottom:14px">Close</button><div id="drawerContent"></div></aside></div>
<script>
const sections = [
  {id:'overview', label:'Infrastructure', meta:'bridge'},
  {id:'livechat', label:'Jebat Agent', meta:'terminal'},
  {id:'control', label:'Model Plane', meta:'routing'},
  {id:'doctor', label:'Telemetry', meta:'health'},
  {id:'channels', label:'Connectivity', meta:'adapters'},
  {id:'workstation', label:'Operator Surface', meta:'nodes'},
  {id:'admin', label:'Governance', meta:'iam', permission:'admin:users'},
  {id:'quickstart', label:'Implementation', meta:'npx'},
  {id:'integrations', label:'Artifacts', meta:'bundle'},
  {id:'agents', label:'Operator Cells', meta:'swarm'},
  {id:'skills', label:'Capability Matrix', meta:'toolkit'},
  {id:'learning', label:'Cognitive Loop', meta:'evolution'},
  {id:'setup', label:'Onboarding', meta:'provision'}
];
const initialSection = __INITIAL_SECTION__;
let consoleMeta = null;
let runtime = null;
let channelState = null;
let workstationState = null;
let sessionState = null;
let adminTokens = [];
let adminAudit = null;
const skillForgePrompts = {
  base: `Create a new AI skill for: [skill idea]

Goal:
- Make it practical and reusable
- Keep it concise
- Include clear trigger conditions
- Define the workflow step by step
- Include response defaults
- Add one short example usage

Output format:
1. Skill name
2. Description
3. When to use
4. Workflow
5. Response defaults
6. Example usage`,
  enhancer: `Enhance this skill draft.

Improve it by:
- removing fluff
- tightening trigger rules
- making the workflow more deterministic
- reducing overlap with general assistant behavior
- keeping only high-signal instructions
- improving the example so it matches real usage

Then return the improved final skill in the same structure.`,
  combined: `Create a new AI skill for: [skill idea]

Requirements:
- concise and practical
- clear trigger conditions
- step-by-step workflow
- response defaults
- one realistic example

Then self-enhance the result by:
- removing vague wording
- tightening trigger rules
- simplifying the workflow
- keeping only essential instructions

Return the final improved skill only.`
};
function buildSkillForgePrompt(idea){
  const cleanIdea = (idea || '').trim() || '[skill idea]';
  return `Create a new core AI skill for: ${cleanIdea}

Requirements:
- turn the idea into a practical reusable core skill
- keep it concise and high-signal
- define clear trigger conditions
- define the workflow step by step
- include response defaults
- include one realistic example usage

Then enhance the skill by:
- removing fluff
- tightening trigger rules
- making the workflow deterministic where useful
- reducing overlap with general assistant behavior
- improving the example so it matches real usage

Return the final improved skill only in this structure:
1. Skill name
2. Description
3. When to use
4. Workflow
5. Response defaults
6. Example usage`;
}
function openDrawer(title, body){
  document.getElementById('drawerContent').innerHTML = `<h3>${escapeHtml(title)}</h3>${body}`;
  document.getElementById('drawerBackdrop').classList.add('open');
}
function closeDrawer(){ document.getElementById('drawerBackdrop').classList.remove('open'); }
function escapeHtml(value){return String(value??'').replace(/[&<>"]/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));}
function copyToClipboard(text){navigator.clipboard.writeText(text).then(()=>alert('Copied: '+text)).catch(()=>prompt('Copy this:',text));}
function agentRole(name){
  if(name === 'JEBATCore') return 'Primary operator brain';
  if(name.includes('Builder')) return 'Implementation and delivery cell';
  if(name.includes('Security')) return 'Security review and hardening cell';
  if(name.includes('Research')) return 'Research and discovery cell';
  return 'Bundle-visible operator cell';
}
function skillMetaBlock(skill){
  return `<div class="mini-card" style="margin-top:14px"><strong>${escapeHtml(skill.category || 'skill')}</strong><span>Path: <code>${escapeHtml(skill.path || 'unknown')}</code></span></div>`;
}
function defaultWorkstationPayload(type){
  if(type === 'cli') return {workstation:'cli', path:'~/.local/bin/jebat-cli', notes:'local cli station', ssh_host:'', ssh_user:'', deploy_path:''};
  if(type === 'jebat-gateway') return {workstation:'jebat-gateway', path:'~/.jebat', notes:'local jebat-gateway runtime', ssh_host:'', ssh_user:'', deploy_path:''};
  if(type === 'vscode') return {workstation:'vscode', path:'~/.config/Code/User', notes:'local vscode profile', ssh_host:'', ssh_user:'', deploy_path:''};
  if(type === 'vps') return {workstation:'vps', path:'jebat.online', notes:'live production node', ssh_host:'jebat.online', ssh_user:'root', deploy_path:'/root/jebat-core'};
  return {workstation:type, path:'', notes:'', ssh_host:'', ssh_user:'', deploy_path:''};
}
function skillForgeDrawer(skill){
  return `<p>${escapeHtml(skill?.description || '')}</p>
  <div class="mini-card" style="margin-top:14px">
    <strong>Core Skill Enhancer</strong>
    <span>Give one simple idea. The shell expands it into a stronger core-skill prompt for JEBAT.</span>
    <textarea id="skillForgeIdeaDrawer" class="input" style="min-height:90px;margin-top:12px;resize:vertical" placeholder="Example: summarize product feedback into bug reports and feature requests"></textarea>
    <div class="toolbar-inline" style="margin-top:12px">
      <button class="btn primary" data-skillforge-generate="drawer">Enhance to core skill</button>
      <button class="ghost-btn" data-skillforge-send-generated="drawer">Send enhanced prompt</button>
      <button class="ghost-btn" data-skillforge-copy-generated="drawer">Copy enhanced prompt</button>
    </div>
    <pre id="skillForgeOutputDrawer" style="margin-top:12px">${escapeHtml(buildSkillForgePrompt(''))}</pre>
  </div>
  <div class="toolbar-inline" style="margin-top:14px">
    <button class="btn primary" data-skillforge-copy="combined">Use this prompt</button>
    <button class="ghost-btn" data-skillforge-copy="base">Copy base</button>
    <button class="ghost-btn" data-skillforge-copy="enhancer">Copy enhancer</button>
    <button class="ghost-btn" data-skillforge-open-chat="combined">Send to live chat</button>
  </div>
  <div class="provider-stack" style="margin-top:14px">
    <div class="mini-card"><strong>Base prompt</strong><pre>${escapeHtml(skillForgePrompts.base)}</pre></div>
    <div class="mini-card"><strong>Enhancer prompt</strong><pre>${escapeHtml(skillForgePrompts.enhancer)}</pre></div>
    <div class="mini-card"><strong>One-shot prompt</strong><pre>${escapeHtml(skillForgePrompts.combined)}</pre></div>
  </div>`;
}
function navMarkup(active){
  const filter = (document.getElementById('navFilter')?.value || '').toLowerCase();
  return visibleSections().filter(item => !filter || item.label.toLowerCase().includes(filter) || item.meta.toLowerCase().includes(filter)).map(item => `<a class="nav-item ${item.id===active?'active':''}" href="#${item.id}" data-section="${item.id}"><span>${item.label}</span><span class="nav-meta">${item.meta}</span></a>`).join('');
}
function setHash(section){history.replaceState(null,'',`#${section}`);}
function hasPermission(permission){ return !!sessionState?.permissions?.includes(permission); }
function visibleSections(){ return sections.filter(section => !section.permission || hasPermission(section.permission)); }
function currentSection(){
  const id = location.hash.replace('#','');
  const available = visibleSections();
  if(available.some(section => section.id === id)) return id;
  if(available.some(section => section.id === initialSection)) return initialSection;
  return 'overview';
}
function renderStatusStrip(){
  const pills = [
    ['Provider', runtime?.provider?.effective || 'unknown'],
    ['Model', runtime?.provider?.model || 'unknown'],
    ['Jebat Gateway Agents', String(consoleMeta?.['jebat-gateway']?.agent_names?.length || 0)],
    ['Skill Count', String(consoleMeta?.skills?.count || 0)],
    ['Channels', String(Object.keys(runtime?.channel_connections || {}).length)]
  ];
  document.getElementById('statusStrip').innerHTML = pills.map(([k,v]) => `<div class="status-pill"><i class="dot"></i><span>${escapeHtml(k)}: ${escapeHtml(v)}</span></div>`).join('');
  document.getElementById('effectiveProvider').textContent = runtime?.provider?.effective || 'Unknown';
  document.getElementById('providerMeta').textContent = `Configured ${runtime?.provider?.configured || 'unknown'} / model ${runtime?.provider?.model || 'unknown'}`;
  document.getElementById('workspaceMeta').textContent = `${(runtime?.workspace?.stations || []).length} workstations and ${(runtime?.workspace?.integrations || []).length} integration points detected.`;
}
function renderOverview(){
  return `<section class="hero"><div class="eyebrow">Cyber operations bridge</div><h1>Jebat Agent capture. Jebat Gateway control. One operator shell.</h1><p>JEBATCore is now the bridge between Jebat Agent-style capture and Jebat Gateway-style runtime control: provider routing, channel surfaces, workstation access, skill planes, and health posture in one cybersecurity-themed console.</p><div class="hero-actions"><button class="btn primary" data-section-jump="livechat">Launch Jebat Agent session</button><button class="btn" data-section-jump="control">Open model grid</button><button class="btn" data-section-jump="channels">Review channels</button></div></section>
  <section class="layout"><div class="stack"><div class="grid">
  <article class="grid-card"><div class="card-label">Message bus</div><h3>Channel fabric</h3><p>${(consoleMeta.channels||[]).length} adapters are visible in the repo and can be wired into Telegram, WhatsApp, Discord, or Slack without leaving the shell.</p></article>
  <article class="grid-card"><div class="card-label">Operator mesh</div><h3>Workstation access</h3><p>${(runtime.workspace.stations||[]).length} stations are staged across CLI, Jebat Gateway, VS Code, and the live VPS surface.</p></article>
  <article class="grid-card"><div class="card-label">Skill plane</div><h3>Hermes + TokGuru</h3><p>${consoleMeta.skills.count} skills are on deck, with Hermes imported as an explicit operating mode instead of hidden prompt state.</p></article>
  <article class="grid-card"><div class="card-label">Learning loop</div><h3>Adaptive modules</h3><p>${consoleMeta.learning.modules.length} improvement modules are already present for reasoning, recommendation, and skill evolution.</p></article>
  </div></div>
  <div class="stack">
    <article class="wide-card"><div class="card-label">Runtime lattice</div><h3>Live provider state</h3><div class="kv"><div class="kv-item"><label>Configured provider</label><strong>${escapeHtml(runtime.provider.configured)}</strong></div><div class="kv-item"><label>Effective provider</label><strong>${escapeHtml(runtime.provider.effective)}</strong></div><div class="kv-item"><label>Effective model</label><strong>${escapeHtml(runtime.provider.model)}</strong></div></div></article>
    <article class="wide-card"><div class="card-label">Jebat Gateway core</div><h3>Control pattern</h3><p>Primary model: ${escapeHtml(consoleMeta['jebat-gateway']?.primary_model || 'unknown')}</p><p>Fallbacks: ${escapeHtml((consoleMeta['jebat-gateway']?.fallback_models || []).join(', '))}</p></article>
  </div></section>`;
}
function renderLiveChat(){
  return `<section class="hero"><div class="eyebrow">Unified shell</div><h1>Live chat inside the control surface.</h1><p>This panel uses the same WebUI chat API directly, so it stays in the shell and avoids frame-policy conflicts from the edge layer.</p></section>
  <section class="wide-card chat-shell"><div class="chat-log" id="shellChatLog"><div class="chat-entry"><strong>JEBATCore</strong><div>Live operator channel open. Give me the task, context, and constraints.</div></div></div><form class="chat-compose" id="shellChatForm"><div class="control-grid"><select class="select" id="shellChatMode"><option value="fast">Fast</option><option value="deliberate" selected>Deliberate</option><option value="deep">Deep</option><option value="strategic">Strategic</option><option value="creative">Creative</option><option value="critical">Critical</option></select><div class="chat-meta"><span>Provider: ${escapeHtml(runtime.provider.effective)}</span><span>Model: ${escapeHtml(runtime.provider.model)}</span></div></div><textarea id="shellChatInput" placeholder="Describe the task, target state, or blocker..."></textarea><button class="btn primary" type="submit">Send in shell</button></form></section>`;
}
function renderDoctor(){
  const providerRows = (runtime.providers.available||[]).map(item => `<div class="row"><div>${escapeHtml(item.provider)}</div><div>${item.configured?'configured':'missing'}</div><div>${escapeHtml(item.notes)}</div></div>`).join('');
  return `<section class="hero"><div class="eyebrow">Signal integrity</div><h1>Run a pulse check before long operations.</h1><p>This view merges provider auth, model routing, and station readiness so you can spot weak links before they degrade a live session.</p></section>
  <section class="table-card"><div class="card-label">Runtime pulse</div><h3>Provider readiness</h3><div class="table"><div class="row head"><div>Provider</div><div>Status</div><div>Notes</div></div>${providerRows}</div></section>`;
}
function renderControl(){
  const selectedProvider = runtime.provider.effective;
  const selectedCatalog = runtime.providers.catalog?.[selectedProvider] || {models:[], supports_custom:false};
  const providerOptions = (runtime.providers.available||[]).map(item => `<option value="${escapeHtml(item.provider)}" ${item.provider===selectedProvider?'selected':''}>${escapeHtml(item.label || item.provider)}</option>`).join('');
  const modelOptions = (selectedCatalog.models || []).map(model => `<option value="${escapeHtml(model)}" ${model===runtime.provider.model?'selected':''}>${escapeHtml(model)}</option>`).join('');
  const providerCards = (runtime.providers.available||[]).map(item => {
    const active = item.provider === selectedProvider ? 'active' : '';
    const status = item.configured ? 'configured' : 'missing auth';
    const models = (item.models || []).slice(0, 3).join(', ') || 'No catalog';
    return `<article class="provider-card ${active}"><div class="card-label">${escapeHtml(item.label || item.provider)}</div><h4>${escapeHtml(item.provider)}</h4><div class="provider-meta"><span class="chip ${item.configured?'ok':'warn'}">${escapeHtml(status)}</span><span class="chip">${escapeHtml((item.models || []).length)} models</span></div><p class="small-note">${escapeHtml(item.notes || 'No provider notes')}</p><p class="small-note" style="margin-top:10px">Suggested: ${escapeHtml(models)}</p></article>`;
  }).join('');
  const fallbacks = (runtime.provider.fallbacks || []).map(item => `<span class="chip">${escapeHtml(item)}</span>`).join('') || '<span class="chip">none</span>';
  const authTargets = selectedProvider === 'ollama' ? 'OLLAMA_HOST' : ((runtime.providers.available || []).find(item => item.provider === selectedProvider)?.env_vars || []).join(', ');
  return `<section class="hero"><div class="eyebrow">Model lattice</div><h1>Route providers and models from one control grid.</h1><p>The shell keeps Jebat Agent fast and Jebat Gateway stable by showing the active provider path, filtered model choices, and fallback order in a single runtime panel.</p></section>
  <section class="layout"><div class="provider-stack"><article class="wide-card"><div class="card-label">Override rail</div><h3>Runtime control</h3><form class="control-form" id="runtimeForm"><div class="control-grid tight"><select class="select" id="runtimeProvider" name="provider">${providerOptions}</select><select class="select" id="runtimeModel" name="model">${modelOptions}</select><input class="input" id="runtimeCustomModel" type="text" placeholder="Custom model id"></div><div class="model-hint" id="runtimeModelHint">Choose a provider first. Model choices are filtered to that provider, and custom models are only enabled where the provider supports them.</div><div class="provider-meta"><span class="chip">Configured: ${escapeHtml(runtime.provider.configured)}</span><span class="chip">Effective: ${escapeHtml(runtime.provider.effective)}</span><span class="chip">Model: ${escapeHtml(runtime.provider.model)}</span></div><button class="btn primary" type="submit">Apply runtime override</button></form></article><article class="wide-card"><div class="card-label">Auth bridge</div><h3>Connect provider credentials</h3><form class="control-form" id="providerAuthForm"><div class="control-grid"><select class="select" id="authProvider" name="provider">${providerOptions}</select><input class="input" id="authSecret" name="secret" type="password" placeholder="API key or host"></div><div class="model-hint" id="providerAuthHint">Target env: ${escapeHtml(authTargets || 'n/a')}. For Ollama, enter the host such as <code>http://127.0.0.1:11434</code>.</div><button class="btn primary" type="submit">Save provider auth</button></form></article><article class="wide-card"><div class="card-label">Fallback rail</div><h3>Routing chain</h3><div class="provider-meta">${fallbacks}</div><p class="small-note">The shell override changes the active preference for this live console. Repo config and environment stay intact.</p></article></div>
  <article class="wide-card"><div class="card-label">Provider map</div><h3>Available provider tracks</h3><div class="provider-grid">${providerCards}</div></article></section>
  <section class="wide-card"><div class="card-label">Surface state</div><h3>Current stations</h3><ul class="list">${(runtime.workspace.stations||[]).map(item => `<li><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.path)} / ${escapeHtml(item.state)}</span></li>`).join('')}</ul></section>`;
}
function renderChannels(){
  const available = (channelState?.available || []).map(item => `<li><strong>${escapeHtml(item.label)}</strong><span>Required: ${escapeHtml(item.required.join(', '))}</span></li>`).join('');
  const connected = Object.entries(channelState?.connections || {}).map(([name, item]) => `<li><strong>${escapeHtml(name)}</strong><span>${escapeHtml(item.status)} / missing: ${escapeHtml((item.missing || []).join(', ') || 'none')}</span></li>`).join('') || '<li><strong>None</strong><span>No channels configured from this shell yet.</span></li>';
  return `<section class="hero"><div class="eyebrow">Message bus</div><h1>Wire external channels into the operator shell.</h1><p>The console reads real adapters from <code>jebat/integrations/channels</code> and overlays them with Jebat Gateway runtime declarations so channel wiring stays visible and grounded.</p></section>
  <section class="layout"><article class="wide-card"><div class="card-label">Channel bridge</div><h3>Store channel connection</h3><form class="control-form" id="channelForm"><div class="control-grid"><select class="select" name="channel">${(channelState?.available || []).map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label)}</option>`).join('')}</select><input class="input" name="field1" placeholder="Primary token / id"></div><div class="control-grid"><input class="input" name="field2" placeholder="Secondary value"><input class="input" name="field3" placeholder="Third value"></div><button class="btn primary" type="submit">Save channel intent</button></form><ul class="list" style="margin-top:14px">${available}</ul></article><article class="wide-card"><div class="card-label">Connection state</div><h3>Shell-known channel links</h3><ul class="list">${connected}</ul></article></section>`;
}
function renderWorkstation(){
  const cards = (workstationState?.available || []).map(item => {
    const saved = workstationState?.connections?.[item.id] || {};
    const label = item.id === 'vps' ? 'Create live link' : 'Create connection';
    const note = item.id === 'cli'
      ? 'Best for local terminal control.'
      : item.id === 'jebat-gateway'
      ? 'Best for dashboard and runtime control.'
      : item.id === 'vscode'
      ? 'Best for editor-driven workflows.'
      : 'Best for remote host operations.';
    return `<article class="grid-card"><div class="card-label">${escapeHtml(saved.status || 'ready')}</div><h3>${escapeHtml(item.label)}</h3><p>${escapeHtml(note)}</p><div class="mini-card" style="margin-top:14px"><strong>Default target</strong><span><code>${escapeHtml(item.path)}</code></span></div><div class="toolbar-inline" style="margin-top:14px"><button class="btn primary" data-workstation-create="${escapeHtml(item.id)}">${escapeHtml(label)}</button>${saved.path || saved.ssh_host ? `<button class="ghost-btn" data-workstation-copy="${escapeHtml(item.id === 'vps' ? `ssh ${(saved.ssh_user || 'root')}@${saved.ssh_host || saved.path}` : saved.path || item.path)}">Copy preset</button>` : ''}</div></article>`;
  }).join('');
  const connected = Object.entries(workstationState?.connections || {}).map(([name, item]) => {
    const remote = item.ssh_host ? ` / ${item.ssh_user || 'root'}@${item.ssh_host}` : '';
    const deploy = item.deploy_path ? ` / deploy ${item.deploy_path}` : '';
    const health = item.health?.detail ? ` / ${item.health.detail}` : '';
    const sshTarget = item.ssh_host ? `${item.ssh_user || 'root'}@${item.ssh_host}` : '';
    const connectCommand = name === 'CLI'
      ? (item.path || '~/.local/bin/jebat-cli')
      : name === 'Jebat Gateway'
      ? `jebat-gateway dashboard --no-open`
      : name === 'VS Code'
      ? `code ${item.path || '~/.config/Code/User'}`
      : sshTarget
      ? `ssh ${sshTarget}`
      : (item.path || '');
    const connectLink = name === 'VPS' && sshTarget
      ? `<a class="ghost-btn" href="ssh://${escapeHtml(sshTarget)}">Connect link</a>`
      : name === 'CLI'
      ? `<button class="ghost-btn" data-workstation-copy="${escapeHtml(connectCommand)}">Copy launch command</button>`
      : name === 'Jebat Gateway'
      ? `<a class="ghost-btn" href="#control" data-section-jump="control">Open control</a>`
      : name === 'VS Code'
      ? `<button class="ghost-btn" data-workstation-copy="${escapeHtml(connectCommand)}">Copy VS Code command</button>`
      : '';
    return `<li><strong>${escapeHtml(name)}</strong><span>${escapeHtml(item.status)} / ${escapeHtml(item.path || '')}${escapeHtml(remote)}${escapeHtml(deploy)}${escapeHtml(health)}</span><div style="margin-top:10px" class="toolbar-inline"><button class="ghost-btn" data-workstation-copy="${escapeHtml(connectCommand)}">Copy connect command</button>${connectLink}<button class="ghost-btn" data-workstation-check="${escapeHtml(name)}">Health check</button></div><pre style="margin-top:12px">${escapeHtml(connectCommand || 'Save a host or path to generate a connect command.')}</pre></li>`;
  }).join('') || '<li><strong>None</strong><span>No workstation connections stored from the shell yet.</span></li>';
  return `<section class="hero"><div class="eyebrow">Station mesh</div><h1>Align local and remote workstations in one shell.</h1><p>Track every operator surface JEBATCore is meant to use: local CLI, Jebat Gateway runtime, VS Code, and the live VPS deployment.</p></section><section class="layout"><div class="stack"><section class="grid">${cards}</section><article class="wide-card"><div class="card-label">Connect flow</div><h3>How to connect a station to JEBATCore</h3><ul class="list"><li><strong>1. Pick a station type</strong><span>Choose CLI, Jebat Gateway, VS Code, or VPS in the form.</span></li><li><strong>2. Save the real path or host</strong><span>Use a local path for CLI and VS Code, or an SSH host for VPS.</span></li><li><strong>3. Generate the connect command</strong><span>After save, the shell prints the exact command or link for that station.</span></li><li><strong>4. Run health check</strong><span>Use the health button to confirm the saved station is reachable.</span></li></ul></article></div><article class="wide-card"><div class="card-label">Station link</div><h3>Connect a workstation to JEBATCore</h3><p class="small-note">Recommended values: <code>~/.local/bin/jebat-cli</code> for CLI, <code>~/.jebat</code> for Jebat Gateway, <code>~/.config/Code/User</code> for VS Code, and your SSH host for VPS.</p><form class="control-form" id="workstationForm"><select class="select" id="workstationType" name="workstation">${(workstationState?.available || []).map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label)}</option>`).join('')}</select><input class="input" name="path" placeholder="Path or host, for example jebat.online or ~/.local/bin/jebat-cli"><input class="input" name="notes" placeholder="Notes, for example primary laptop or production node"><div class="control-grid" id="workstationRemoteFields" style="display:none"><input class="input" name="ssh_host" placeholder="SSH host, for example <JEBAT_MODEL_HOST>"><input class="input" name="ssh_user" placeholder="SSH user, for example root"></div><input class="input" id="workstationDeployPath" name="deploy_path" placeholder="Deploy path on remote host, for example /root/jebat-core" style="display:none"><button class="btn primary" type="submit">Save station link</button></form><ul class="list" style="margin-top:14px">${connected}</ul></article></section>`;
}
function renderQuickStart(){
  return `<section class="hero"><div class="eyebrow">One-Command Setup</div><h1>Get started with Jebat in 30 seconds.</h1><p>No manual configuration needed. Use the <code>npx jebat-agent</code> command for instant setup with sensible defaults.</p><div class="hero-actions"><button class="btn primary" onclick="copyToClipboard('npx jebat-agent')">Copy Command</button><a class="btn" href="https://github.com/nusabyte-my/jebat-core/blob/main/INTEGRATION_GUIDE.md" target="_blank" rel="noreferrer">Full Guide</a></div></section>
  <section class="layout">
  <article class="wide-card"><div class="card-label">Quick Commands</div><h3>Choose your setup</h3>
  <div style="display:grid;gap:12px;margin-top:16px">
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent</code><p style="margin-top:8px;color:var(--muted)">Interactive wizard (recommended)</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --quick</code><p style="margin-top:8px;color:var(--muted)">Minimal setup (gateway only)</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --full</code><p style="margin-top:8px;color:var(--muted)">Full workspace with skills</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --migrate</code><p style="margin-top:8px;color:var(--muted)">Migrate from OpenClaw/Hermes</p></div>
  </div></article>
  <article class="wide-card"><div class="card-label">IDE Integration</div><h3>Your editor, configured</h3>
  <div style="display:grid;gap:12px;margin-top:16px">
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --ide vscode</code><p style="margin-top:8px;color:var(--muted)">VS Code / Cursor</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --ide zed</code><p style="margin-top:8px;color:var(--muted)">Zed editor</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --ide claude</code><p style="margin-top:8px;color:var(--muted)">Claude Desktop</p></div>
  </div></article>
  <article class="wide-card"><div class="card-label">Messaging Channels</div><h3>Connect your apps</h3>
  <div style="display:grid;gap:12px;margin-top:16px">
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --channel telegram</code><p style="margin-top:8px;color:var(--muted)">Telegram bot</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --channel discord</code><p style="margin-top:8px;color:var(--muted)">Discord bot</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent --channel whatsapp</code><p style="margin-top:8px;color:var(--muted)">WhatsApp Business</p></div>
  </div></article>
  <article class="wide-card"><div class="card-label">Management</div><h3>Gateway & Agent commands</h3>
  <div style="display:grid;gap:12px;margin-top:16px">
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-gateway start</code><p style="margin-top:8px;color:var(--muted)">Start the gateway server</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-gateway status</code><p style="margin-top:8px;color:var(--muted)">Check gateway status</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent health</code><p style="margin-top:8px;color:var(--muted)">Check agent health</p></div>
  <div style="background:var(--bg-card);padding:16px;border-radius:8px"><code style="font-size:14px">npx jebat-agent skills</code><p style="margin-top:8px;color:var(--muted)">List available skills</p></div>
  </div></article>
  </section>`;
}
function renderAdmin(){
  const sessionRoles = (sessionState?.roles || []).map(role => `<span class="chip ok">${escapeHtml(role)}</span>`).join('') || '<span class="chip">none</span>';
  const sessionPermissions = (sessionState?.permissions || []).slice(0, 8).map(permission => `<span class="chip">${escapeHtml(permission)}</span>`).join('') || '<span class="chip">none</span>';
  const tokenRows = adminTokens.length
    ? adminTokens.map(token => {
        const roles = (token.roles || []).join(', ') || 'operator';
        const expires = token.expires_at || 'never';
        const status = token.revoked_at ? `revoked ${token.revoked_at}` : (token.last_used_at ? `active / last used ${token.last_used_at}` : 'active / unused');
        return `<li><strong>${escapeHtml(token.name || token.id)}</strong><span>${escapeHtml(roles)} / expires ${escapeHtml(expires)} / ${escapeHtml(status)}</span><div class="toolbar-inline" style="margin-top:10px"><button class="ghost-btn" data-admin-rotate="${escapeHtml(token.id)}" ${token.revoked_at ? 'disabled' : ''}>Rotate</button><button class="ghost-btn" data-admin-revoke="${escapeHtml(token.id)}" ${token.revoked_at ? 'disabled' : ''}>Revoke</button></div></li>`;
      }).join('')
    : '<li><strong>No managed tokens</strong><span>Create an operator token for platform, security, or support workflows.</span></li>';
  const auditBody = !hasPermission('admin:audit')
    ? '<div class="empty">Audit review requires the <code>admin:audit</code> permission.</div>'
    : adminAudit?.error
    ? `<div class="empty">${escapeHtml(adminAudit.error)}</div>`
    : (adminAudit?.events || []).length
    ? `<ul class="list">${adminAudit.events.slice(0, 20).map(event => `<li><strong>${escapeHtml(event.action || 'event')}</strong><span>${escapeHtml(event.timestamp || '')} / ${escapeHtml(event.actor?.subject || 'system')} / ${escapeHtml(event.resource || '')}</span></li>`).join('')}</ul>`
    : '<div class="empty">No audit events loaded yet.</div>';
  return `<section class="hero"><div class="eyebrow">Operator access</div><h1>Manage tokens, review audit events, and inspect the active session.</h1><p>This admin rail keeps token lifecycle and operator visibility inside the same secured WebUI shell. Managed tokens are hashed server-side and audited on create, rotate, revoke, bootstrap, and logout.</p><div class="hero-actions"><button class="btn primary" id="adminRefreshButton">Refresh admin state</button><button class="btn" id="logoutButton">Logout</button></div></section>
  <section class="layout"><div class="stack">
    <article class="wide-card"><div class="card-label">Session</div><h3>Current operator context</h3><div class="kv"><div class="kv-item"><label>Subject</label><strong>${escapeHtml(sessionState?.subject || 'unknown')}</strong></div><div class="kv-item"><label>Source</label><strong>${escapeHtml(sessionState?.source || 'unknown')}</strong></div><div class="kv-item"><label>Token</label><strong>${escapeHtml(sessionState?.token_id || 'unknown')}</strong></div></div><div class="provider-meta" style="margin-top:14px">${sessionRoles}</div><div class="provider-meta" style="margin-top:10px">${sessionPermissions}</div></article>
    <article class="wide-card"><div class="card-label">Create token</div><h3>Issue a managed operator token</h3><form class="control-form" id="adminTokenForm"><div class="control-grid"><input class="input" name="name" placeholder="Token name, for example SecOps On-Call"><input class="input" name="roles" placeholder="Roles, comma separated, for example operator,auditor"></div><div class="control-grid"><input class="input" name="expires_in_days" type="number" min="1" placeholder="Expires in days (optional)"><button class="btn primary" type="submit">Create token</button></div><p class="small-note">Built-in roles: <code>super_admin</code>, <code>admin</code>, <code>operator</code>, <code>developer</code>, <code>analyst</code>, <code>auditor</code>, <code>viewer</code>.</p></form></article>
  </div>
  <div class="stack">
    <article class="wide-card"><div class="card-label">Managed tokens</div><h3>Active access inventory</h3><ul class="list">${tokenRows}</ul></article>
    <article class="wide-card"><div class="card-label">Audit trail</div><h3>Recent auth-sensitive events</h3><div id="adminAuditPanel">${auditBody}</div></article>
  </div></section>`;
}
function renderIntegrations(){
  return `<section class="hero"><div class="eyebrow">Versioned connections</div><h1>Integration assets grounded in the repo.</h1><p>This is the repo-backed integration layer, not UI filler. It shows the Jebat Gateway bundle and the docs that support MCP and IDE workflows.</p></section><section class="grid">${(runtime.workspace.integrations||[]).map(item => `<article class="grid-card"><div class="card-label">${escapeHtml(item.state)}</div><h3>${escapeHtml(item.name)}</h3><p>${escapeHtml(item.path)}</p></article>`).join('')}</section>`;
}
function renderAgents(){
  return `<section class="hero"><div class="eyebrow">Cell topology</div><h1>Jebat Agent and Jebat Gateway roles as visible operator cells.</h1><p>The shell exposes the Jebat Gateway role map while keeping Jebat Agent visible as an explicit mode, not buried in prompt text or hidden routing.</p></section><section class="wide-card"><div class="toolbar-inline"><input id="agentFilter" class="input" placeholder="Search agents by name"><span class="status-pill"><i class="dot"></i><span>${(consoleMeta['jebat-gateway']?.agent_names||[]).length} agents</span></span></div><div class="grid" id="agentGrid">${(consoleMeta['jebat-gateway']?.agent_names||[]).map(name => `<article class="grid-card"><div class="card-label">Cell</div><h3>${escapeHtml(name)}</h3><p>${escapeHtml(agentRole(name))}</p><div class="mini-card" style="margin-top:14px"><strong>Runtime presence</strong><span>Visible in the Jebat Gateway bundle agent list and available to the shell runtime.</span></div></article>`).join('')}</div></section>`;
}
function renderSkills(){
  const skills = consoleMeta.skills.top || [];
  const coreSkill = skills.find(skill => skill.name === 'skill-forge');
  const otherSkills = skills.filter(skill => skill.name !== 'skill-forge');
  return `<section class="hero"><div class="eyebrow">Skill plane</div><h1>Jebat Agent skills, Jebat Gateway skills, and operator tooling in one plane.</h1><p>These cards are built from the live skill registry so the console shows the actual skill surfaces the runtime can route into, including webfetch, search, test, and the new skill-forge prompt generator with enhancer flow.</p></section>${coreSkill ? `<section class="wide-card"><div class="card-label">Core skill enhancer</div><h3>${escapeHtml(coreSkill.name)}</h3><p>${escapeHtml(coreSkill.description)}</p>${skillMetaBlock(coreSkill)}<div class="mini-card" style="margin-top:14px"><strong>Turn a simple idea into a core skill</strong><span>Type a rough idea and let JEBAT shape it into a stronger reusable skill prompt.</span></div><textarea id="skillForgeIdeaCard" class="input" style="min-height:108px;margin-top:14px;resize:vertical" placeholder="Describe a simple skill idea"></textarea><pre id="skillForgeOutputCard" style="margin-top:12px">${escapeHtml(buildSkillForgePrompt(''))}</pre><div class="toolbar-inline" style="margin-top:14px"><button class="btn primary" data-skillforge-generate="card">Enhance prompt</button><button class="ghost-btn" data-skillforge-send-generated="card">Use in chat</button><button class="ghost-btn" data-skillforge-copy-generated="card">Copy enhanced prompt</button></div></section>` : ''}<section class="wide-card"><div class="toolbar-inline"><input id="skillFilter" class="input" placeholder="Search skills by name or category"><span class="status-pill"><i class="dot"></i><span>${otherSkills.length} featured skills</span></span></div><div class="grid" id="skillGrid">${otherSkills.map(skill => `<article class="grid-card"><div class="card-label">${escapeHtml(skill.category)}</div><h3>${escapeHtml(skill.name)}</h3><p>${escapeHtml(skill.description)}</p>${skillMetaBlock(skill)}</article>`).join('')}</div></section>`;
}
function renderLearning(){
  return `<section class="hero"><div class="eyebrow">Learning loop</div><h1>Adaptive reasoning and skill evolution.</h1><p>Continuum and cortex modules stay visible here so the operator can see exactly where recommendation and improvement logic already exists in the repo.</p></section><section class="layout"><article class="wide-card"><div class="card-label">Adaptive modules</div><h3>Learning code paths</h3><ul class="list">${(consoleMeta.learning.modules||[]).map(item => `<li><strong>${escapeHtml(item.split('/').slice(-1)[0])}</strong><span>${escapeHtml(item)}</span></li>`).join('')}</ul></article><article class="wide-card"><div class="card-label">Hermes import</div><h3>Imported guidance</h3><p>${escapeHtml(consoleMeta.skills.jebat_gateway_excerpt || 'Unavailable')}</p></article></section>`;
}
function renderSetup(){
  return `<section class="hero"><div class="eyebrow">Boot sequence</div><h1>Connect channels and stations without guesswork.</h1><p>This page mirrors the versioned setup guide and gives you one clean operator reference for Telegram, WhatsApp, Discord, Slack, CLI, Jebat Gateway, VS Code, and VPS setup.</p><div class="hero-actions"><a class="btn primary" href="#channels">Open channels</a><a class="btn" href="#workstation">Open stations</a><a class="btn" href="https://github.com/nusabyte-my/jebat-core/blob/main/docs/SETUP_CHANNELS_AND_WORKSTATIONS.md" target="_blank" rel="noreferrer">Open repo guide</a></div></section>
  <section class="layout"><article class="wide-card"><div class="card-label">Channels</div><h3>Messaging setup</h3><ul class="list"><li><strong>Telegram</strong><span>Needs <code>bot_token</code> from <code>@BotFather</code>.</span></li><li><strong>WhatsApp</strong><span>Needs <code>phone_number_id</code>, <code>access_token</code>, <code>verify_token</code> from Meta.</span></li><li><strong>Discord</strong><span>Needs <code>bot_token</code>, <code>guild_id</code>.</span></li><li><strong>Slack</strong><span>Needs <code>bot_token</code>, <code>app_token</code>.</span></li></ul></article><article class="wide-card"><div class="card-label">Workstations</div><h3>Operator stations</h3><ul class="list"><li><strong>CLI</strong><span>Suggested path: <code>~/.local/bin/jebat-cli</code></span></li><li><strong>Jebat Gateway</strong><span>Suggested path: <code>~/.jebat</code></span></li><li><strong>VS Code</strong><span>Suggested path: <code>~/.config/Code/User</code></span></li><li><strong>VPS</strong><span>Suggested host: <code>jebat.online</code> or your SSH target.</span></li></ul></article></section>`;
}
function renderSection(section){
  const view = document.getElementById('view');
  document.getElementById('navList').innerHTML = navMarkup(section);
  const renderers = {overview:renderOverview,livechat:renderLiveChat,doctor:renderDoctor,control:renderControl,channels:renderChannels,workstation:renderWorkstation,admin:renderAdmin,quickstart:renderQuickStart,integrations:renderIntegrations,agents:renderAgents,skills:renderSkills,learning:renderLearning,setup:renderSetup};
  view.innerHTML = renderers[section] ? renderers[section]() : renderOverview();
  bindDynamicUI();
}
function bindDynamicUI(){
  document.querySelectorAll('[data-section]').forEach(btn => btn.onclick = async () => {
    const section = btn.dataset.section;
    setHash(section);
    if(section === 'admin' && hasPermission('admin:users')){ await refreshAdminState(hasPermission('admin:audit')); }
    renderSection(section);
  });
  document.querySelectorAll('[data-section-jump]').forEach(btn => btn.onclick = async () => {
    const section = btn.dataset.sectionJump;
    setHash(section);
    if(section === 'admin' && hasPermission('admin:users')){ await refreshAdminState(hasPermission('admin:audit')); }
    renderSection(section);
  });
  const navFilter = document.getElementById('navFilter');
  if(navFilter){navFilter.oninput = () => { document.getElementById('navList').innerHTML = navMarkup(currentSection()); bindDynamicUI(); }; }
  const form = document.getElementById('runtimeForm');
  const providerSelect = document.getElementById('runtimeProvider');
  const modelSelect = document.getElementById('runtimeModel');
  const customModelInput = document.getElementById('runtimeCustomModel');
  const modelHint = document.getElementById('runtimeModelHint');
  const providerAuthForm = document.getElementById('providerAuthForm');
  const authProvider = document.getElementById('authProvider');
  const authSecret = document.getElementById('authSecret');
  const providerAuthHint = document.getElementById('providerAuthHint');
  const adminTokenForm = document.getElementById('adminTokenForm');
  const adminRefreshButton = document.getElementById('adminRefreshButton');
  const logoutButton = document.getElementById('logoutButton');
  function syncRuntimeModelUI(){
    if(!providerSelect || !modelSelect || !customModelInput || !modelHint || !runtime) return;
    const provider = providerSelect.value;
    const catalog = runtime.providers.catalog?.[provider] || {models:[], supports_custom:false};
    const currentValue = runtime.provider.effective === provider ? runtime.provider.model : (catalog.models?.[0] || '');
    modelSelect.innerHTML = (catalog.models || []).map(model => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`).join('');
    if(catalog.models?.includes(currentValue)){ modelSelect.value = currentValue; }
    customModelInput.value = catalog.models?.includes(currentValue) ? '' : currentValue;
    customModelInput.style.display = catalog.supports_custom ? '' : 'none';
    modelHint.textContent = catalog.supports_custom
      ? `Showing curated ${provider} models. You can also enter a custom model id if your ${provider} runtime exposes one.`
      : `Model choices are locked to the ${provider} catalog so the selector only shows valid matches.`;
  }
  if(providerSelect){ providerSelect.onchange = syncRuntimeModelUI; syncRuntimeModelUI(); }
  function syncProviderAuthUI(){
    if(!authProvider || !authSecret || !providerAuthHint || !runtime) return;
    const provider = authProvider.value;
    const status = (runtime.providers.available || []).find(item => item.provider === provider);
    const targets = (status?.env_vars || []).join(', ') || 'n/a';
    authSecret.placeholder = provider === 'ollama' ? 'Ollama host' : 'API key';
    providerAuthHint.innerHTML = provider === 'ollama'
      ? 'Target env: <code>OLLAMA_HOST</code>. Enter the host such as <code>http://127.0.0.1:11434</code>.'
      : `Target env: <code>${escapeHtml(targets)}</code>. Save an API key for the selected provider.`;
  }
  if(authProvider){ authProvider.onchange = syncProviderAuthUI; syncProviderAuthUI(); }
  async function parseApiResponse(res){
    const text = await res.text();
    try { return JSON.parse(text); } catch { return {ok:false, error:text}; }
  }
  async function refreshAdminState(loadAudit = false){
    const tokenRes = await fetch('/webui/api/admin/tokens');
    const tokenData = await parseApiResponse(tokenRes);
    if(!tokenRes.ok){
      alert(tokenData.detail || tokenData.error || 'Failed to load admin tokens');
      return false;
    }
    adminTokens = tokenData.tokens || [];
    if(loadAudit && hasPermission('admin:audit')){
      const auditRes = await fetch('/webui/api/admin/audit?limit=50');
      const auditData = await parseApiResponse(auditRes);
      adminAudit = auditRes.ok ? auditData : {error: auditData.detail || auditData.error || 'Failed to load audit events'};
    }else if(!hasPermission('admin:audit')){
      adminAudit = {error:'Current session does not include admin:audit.'};
    }
    return true;
  }
  if(form){form.onsubmit = async (event) => { event.preventDefault(); const provider = providerSelect?.value || ''; const supportsCustom = !!(runtime?.providers?.catalog?.[provider]?.supports_custom); const selectedModel = supportsCustom && customModelInput?.value.trim() ? customModelInput.value.trim() : (modelSelect?.value || ''); const payload = {provider, model: selectedModel}; const res = await fetch('/webui/api/runtime', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)}); const data = await parseApiResponse(res); if(!res.ok){ alert(data.detail || data.error || 'Failed to update runtime'); return; } runtime = data; renderStatusStrip(); renderSection('control'); };}
  if(providerAuthForm){providerAuthForm.onsubmit = async (event) => { event.preventDefault(); const provider = authProvider?.value || ''; const secret = authSecret?.value || ''; const payload = provider === 'ollama' ? {provider, host: secret} : {provider, secret}; const res = await fetch('/webui/api/provider-auth', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)}); const data = await parseApiResponse(res); if(!res.ok){ alert(data.detail || data.error || 'Failed to save provider auth'); return; } runtime = data.runtime; authSecret.value = ''; renderStatusStrip(); renderSection('control'); };}
  if(adminRefreshButton){adminRefreshButton.onclick = async () => { if(await refreshAdminState(true)){ renderSection('admin'); } };}
  if(logoutButton){logoutButton.onclick = async () => { const res = await fetch('/webui/api/logout', {method:'POST'}); const data = await parseApiResponse(res); if(!res.ok){ alert(data.detail || data.error || 'Failed to logout'); return; } location.assign('/webui'); };}
  if(adminTokenForm){adminTokenForm.onsubmit = async (event) => {
    event.preventDefault();
    const fd = new FormData(adminTokenForm);
    const name = String(fd.get('name') || '').trim();
    const roles = String(fd.get('roles') || '').split(',').map(item => item.trim()).filter(Boolean);
    const expiresRaw = String(fd.get('expires_in_days') || '').trim();
    const payload = {name, roles: roles.length ? roles : ['operator'], expires_in_days: expiresRaw ? Number(expiresRaw) : null};
    const res = await fetch('/webui/api/admin/tokens', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
    const data = await parseApiResponse(res);
    if(!res.ok){ alert(data.detail || data.error || 'Failed to create token'); return; }
    adminTokenForm.reset();
    await refreshAdminState(hasPermission('admin:audit'));
    renderSection('admin');
    openDrawer('Managed token created', `<p>Store this token securely. It will not be shown again after this response.</p><pre>${escapeHtml(data.token || '')}</pre>`);
  };}
  document.querySelectorAll('[data-admin-rotate]').forEach(btn => btn.onclick = async () => {
    const tokenId = btn.dataset.adminRotate || '';
    if(!tokenId) return;
    const res = await fetch(`/webui/api/admin/tokens/${encodeURIComponent(tokenId)}/rotate`, {method:'POST'});
    const data = await parseApiResponse(res);
    if(!res.ok){ alert(data.detail || data.error || 'Failed to rotate token'); return; }
    await refreshAdminState(hasPermission('admin:audit'));
    renderSection('admin');
    openDrawer('Managed token rotated', `<p>The previous secret is no longer valid. Store the new token securely.</p><pre>${escapeHtml(data.token || '')}</pre>`);
  });
  document.querySelectorAll('[data-admin-revoke]').forEach(btn => btn.onclick = async () => {
    const tokenId = btn.dataset.adminRevoke || '';
    if(!tokenId) return;
    const res = await fetch(`/webui/api/admin/tokens/${encodeURIComponent(tokenId)}/revoke`, {method:'POST'});
    const data = await parseApiResponse(res);
    if(!res.ok){ alert(data.detail || data.error || 'Failed to revoke token'); return; }
    await refreshAdminState(hasPermission('admin:audit'));
    renderSection('admin');
  });
  const channelForm = document.getElementById('channelForm');
  if(channelForm){channelForm.onsubmit = async (event) => { event.preventDefault(); const fd = new FormData(channelForm); const channel = fd.get('channel'); const available = (channelState?.available || []).find(item => item.id === channel); const required = available?.required || []; const values = [fd.get('field1'), fd.get('field2'), fd.get('field3')]; const config = {}; required.forEach((key, idx) => config[key] = values[idx] || ''); const res = await fetch('/webui/api/channels/connect', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({channel, config})}); channelState = await fetch('/webui/api/channels/connect').then(r => r.json()); runtime = await fetch('/webui/api/runtime').then(r => r.json()); renderStatusStrip(); renderSection('channels'); };}
  const workstationForm = document.getElementById('workstationForm');
  const workstationType = document.getElementById('workstationType');
  const workstationRemoteFields = document.getElementById('workstationRemoteFields');
  const workstationDeployPath = document.getElementById('workstationDeployPath');
  function syncWorkstationFields(){
    if(!workstationType || !workstationRemoteFields || !workstationDeployPath || !workstationState) return;
    const selected = (workstationState.available || []).find(item => item.id === workstationType.value);
    const isRemote = !!selected?.supports_remote;
    workstationRemoteFields.style.display = isRemote ? '' : 'none';
    workstationDeployPath.style.display = isRemote ? '' : 'none';
  }
  if(workstationType){ workstationType.onchange = syncWorkstationFields; syncWorkstationFields(); }
  if(workstationForm){workstationForm.onsubmit = async (event) => { event.preventDefault(); const fd = new FormData(workstationForm); await fetch('/webui/api/workstations/connect', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({workstation: fd.get('workstation'), path: fd.get('path'), notes: fd.get('notes'), ssh_host: fd.get('ssh_host'), ssh_user: fd.get('ssh_user'), deploy_path: fd.get('deploy_path')})}); workstationState = await fetch('/webui/api/workstations/connect').then(r => r.json()); runtime = await fetch('/webui/api/runtime').then(r => r.json()); renderStatusStrip(); renderSection('workstation'); };}
  document.querySelectorAll('[data-workstation-create]').forEach(btn => btn.onclick = async () => {
    const payload = defaultWorkstationPayload(btn.dataset.workstationCreate || '');
    await fetch('/webui/api/workstations/connect', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
    workstationState = await fetch('/webui/api/workstations/connect').then(r => r.json());
    runtime = await fetch('/webui/api/runtime').then(r => r.json());
    renderStatusStrip();
    renderSection('workstation');
  });
  document.querySelectorAll('[data-workstation-copy]').forEach(btn => btn.onclick = async () => {
    const text = btn.dataset.workstationCopy || '';
    try{
      await navigator.clipboard.writeText(text);
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = 'Copy connect command'; }, 1200);
    }catch(e){
      openDrawer('Copy failed', `<p>Clipboard access failed. Copy the command below manually.</p><pre>${escapeHtml(text)}</pre>`);
    }
  });
  document.querySelectorAll('[data-workstation-check]').forEach(btn => btn.onclick = async () => { await fetch('/webui/api/workstations/check', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({workstation: btn.dataset.workstationCheck})}); workstationState = await fetch('/webui/api/workstations/connect').then(r => r.json()); renderSection('workstation'); });
  const shellChatForm = document.getElementById('shellChatForm');
  if(shellChatForm){shellChatForm.onsubmit = async (event) => { event.preventDefault(); const input = document.getElementById('shellChatInput'); const mode = document.getElementById('shellChatMode'); const log = document.getElementById('shellChatLog'); const message = input.value.trim(); if(!message) return; log.insertAdjacentHTML('beforeend', `<div class="chat-entry user"><strong>You</strong><div>${escapeHtml(message)}</div></div>`); input.value=''; log.scrollTop = log.scrollHeight; const res = await fetch('/webui/api/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({user_id:'shell_user', message, thinking_mode: mode.value})}); const data = await res.json(); log.insertAdjacentHTML('beforeend', `<div class="chat-entry"><strong>JEBATCore</strong><div>${escapeHtml(data.response || data.error || 'No response')}</div></div>`); log.scrollTop = log.scrollHeight; };}
  const agentFilter = document.getElementById('agentFilter');
  if(agentFilter){agentFilter.oninput = () => { const q = agentFilter.value.toLowerCase(); document.querySelectorAll('#agentGrid .grid-card').forEach(card => { card.style.display = card.textContent.toLowerCase().includes(q) ? '' : 'none'; }); };}
  document.querySelectorAll('[data-agent]').forEach(btn => btn.onclick = () => { const name = btn.dataset.agent; openDrawer(name, `<p>Jebat Gateway bundle agent visible in the runtime template.</p><pre>${escapeHtml(JSON.stringify(consoleMeta['jebat-gateway']?.agent_names || [], null, 2))}</pre>`); });
  const skillFilter = document.getElementById('skillFilter');
  if(skillFilter){skillFilter.oninput = () => { const q = skillFilter.value.toLowerCase(); document.querySelectorAll('#skillGrid .grid-card').forEach(card => { card.style.display = card.textContent.toLowerCase().includes(q) ? '' : 'none'; }); };}
  document.querySelectorAll('[data-skill]').forEach(btn => btn.onclick = () => {
    const name = btn.dataset.skill;
    const skill = (consoleMeta.skills.top || []).find(item => item.name === name);
    if(name === 'skill-forge'){
      openDrawer(name, skillForgeDrawer(skill));
      bindDynamicUI();
      return;
    }
    openDrawer(name, `<p>${escapeHtml(skill?.description || '')}</p><pre>${escapeHtml(JSON.stringify(skill || {}, null, 2))}</pre>`);
  });
  document.querySelectorAll('[data-skillforge-copy]').forEach(btn => btn.onclick = async () => {
    const key = btn.dataset.skillforgeCopy;
    const text = skillForgePrompts[key] || '';
    try{
      await navigator.clipboard.writeText(text);
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = key === 'combined' ? 'Use this prompt' : `Copy ${key}`; }, 1200);
    }catch(e){
      openDrawer('Copy failed', `<p>Clipboard access failed. Copy the prompt below manually.</p><pre>${escapeHtml(text)}</pre>`);
    }
  });
  document.querySelectorAll('[data-skillforge-open-chat]').forEach(btn => btn.onclick = () => {
    const key = btn.dataset.skillforgeOpenChat;
    const text = skillForgePrompts[key] || '';
    closeDrawer();
    setHash('livechat');
    renderSection('livechat');
    const input = document.getElementById('shellChatInput');
    if(input){
      input.value = text;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
  });
  function skillForgeElements(scope){
    if(scope === 'drawer'){
      return {
        idea: document.getElementById('skillForgeIdeaDrawer'),
        out: document.getElementById('skillForgeOutputDrawer'),
      };
    }
    return {
      idea: document.getElementById('skillForgeIdeaCard'),
      out: document.getElementById('skillForgeOutputCard'),
    };
  }
  function syncSkillForge(scope){
    const els = skillForgeElements(scope);
    if(!els.idea || !els.out) return '';
    const prompt = buildSkillForgePrompt(els.idea.value);
    els.out.textContent = prompt;
    return prompt;
  }
  document.querySelectorAll('[data-skillforge-generate]').forEach(btn => btn.onclick = () => {
    syncSkillForge(btn.dataset.skillforgeGenerate);
  });
  document.querySelectorAll('[data-skillforge-copy-generated]').forEach(btn => btn.onclick = async () => {
    const prompt = syncSkillForge(btn.dataset.skillforgeCopyGenerated);
    try{
      await navigator.clipboard.writeText(prompt);
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = 'Copy enhanced prompt'; }, 1200);
    }catch(e){
      openDrawer('Copy failed', `<p>Clipboard access failed. Copy the prompt below manually.</p><pre>${escapeHtml(prompt)}</pre>`);
    }
  });
  document.querySelectorAll('[data-skillforge-send-generated]').forEach(btn => btn.onclick = () => {
    const prompt = syncSkillForge(btn.dataset.skillforgeSendGenerated);
    closeDrawer();
    setHash('livechat');
    renderSection('livechat');
    const input = document.getElementById('shellChatInput');
    if(input){
      input.value = prompt;
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
  });
  const close = document.getElementById('drawerClose');
  if(close){close.onclick = closeDrawer;}
  const backdrop = document.getElementById('drawerBackdrop');
  if(backdrop){backdrop.onclick = (event) => { if(event.target === backdrop){ closeDrawer(); } };}
}
async function boot(){
  const [metaRes, runtimeRes, channelRes, workstationRes, sessionRes] = await Promise.all([fetch('/webui/api/console-meta'), fetch('/webui/api/runtime'), fetch('/webui/api/channels/connect'), fetch('/webui/api/workstations/connect'), fetch('/webui/api/session')]);
  consoleMeta = await metaRes.json();
  runtime = await runtimeRes.json();
  channelState = await channelRes.json();
  workstationState = await workstationRes.json();
  sessionState = await sessionRes.json();
  if(currentSection() === 'admin' && hasPermission('admin:users')){
    const tokenRes = await fetch('/webui/api/admin/tokens');
    adminTokens = tokenRes.ok ? ((await tokenRes.json()).tokens || []) : [];
    if(hasPermission('admin:audit')){
      const auditRes = await fetch('/webui/api/admin/audit?limit=50');
      adminAudit = auditRes.ok ? await auditRes.json() : {error:'Failed to load audit events'};
    }else{
      adminAudit = {error:'Current session does not include admin:audit.'};
    }
  }
  renderStatusStrip();
  renderSection(currentSection());
}
window.addEventListener('hashchange', async () => {
  if(currentSection() === 'admin' && hasPermission('admin:users')){
    const tokenRes = await fetch('/webui/api/admin/tokens');
    adminTokens = tokenRes.ok ? ((await tokenRes.json()).tokens || []) : [];
    if(hasPermission('admin:audit')){
      const auditRes = await fetch('/webui/api/admin/audit?limit=50');
      adminAudit = auditRes.ok ? await auditRes.json() : {error:'Failed to load audit events'};
    }else{
      adminAudit = {error:'Current session does not include admin:audit.'};
    }
  }
  renderSection(currentSection());
});
boot();
setInterval(async () => {
  try{
    runtime = await fetch('/webui/api/runtime').then(r => r.json());
    channelState = await fetch('/webui/api/channels/connect').then(r => r.json());
    workstationState = await fetch('/webui/api/workstations/connect').then(r => r.json());
    renderStatusStrip();
    renderSection(currentSection());
  }catch(e){console.error(e);}
}, 15000);
</script>
</body>
</html>""".replace("__INITIAL_SECTION__", json.dumps(initial_section))


def _chat_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Live Session</title>
<style>
:root{--bg:#06090b;--bg2:#0d1216;--panel:#10161a;--soft:#131b20;--line:#27333a;--text:#e6ecef;--muted:#8b9aa2;--accent:#ff5f57;--accent-2:#ff9d63;--agent:#172024;--user:#4a211d}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.14),transparent 24%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);height:100vh;display:flex;flex-direction:column}
.header{padding:18px 24px;background:rgba(10,14,17,.9);border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center}
.logo{display:flex;align-items:center;gap:14px}
.logo-icon{width:46px;height:46px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#912820);display:grid;place-items:center;font-weight:800}
.logo-copy small{display:block;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.14em}
.nav-btn{padding:10px 14px;background:rgba(255,255,255,.03);border:1px solid var(--line);border-radius:999px;color:var(--text);cursor:pointer;text-decoration:none}
.chat-container{flex:1;display:grid;grid-template-columns:310px 1fr;overflow:hidden}
.sidebar{background:rgba(14,19,23,.82);border-right:1px solid var(--line);padding:24px;overflow-y:auto}
.side-card{padding:18px;border:1px solid var(--line);border-radius:18px;background:rgba(255,255,255,.02);margin-bottom:18px}
.side-card h3{font-size:13px;letter-spacing:.14em;text-transform:uppercase;color:#ffb4a4;margin-bottom:14px}
.mode-select{display:flex;flex-wrap:wrap;gap:10px}
.mode-btn{padding:10px 12px;background:#12191d;border:1px solid var(--line);border-radius:12px;color:var(--text);cursor:pointer;font-size:13px}
.mode-btn.active{background:linear-gradient(135deg,var(--accent),#94352b);border-color:#b64839}
.chat-main{display:flex;flex-direction:column;min-width:0}
.messages{flex:1;overflow-y:auto;padding:24px 28px;display:flex;flex-direction:column;gap:18px}
.banner{padding:18px 20px;border:1px solid rgba(255,95,87,.22);background:linear-gradient(135deg,rgba(255,95,87,.12),rgba(255,157,99,.05));border-radius:20px}
.banner strong{display:block;font-size:18px;margin-bottom:6px}
.banner span{color:var(--muted);font-size:14px;line-height:1.6}
.message{display:flex;gap:14px;align-items:flex-start}
.message.user{flex-direction:row-reverse}
.avatar{width:42px;height:42px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#8b2b24);display:grid;place-items:center;font-weight:800;flex-shrink:0}
.content{max-width:min(820px,76%)}
.bubble{background:var(--agent);padding:16px 18px;border-radius:18px;border:1px solid var(--line);line-height:1.65}
.user .bubble{background:var(--user);border-color:#6d322b}
.meta{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-top:8px}
.steps{background:rgba(255,255,255,.02);border:1px solid var(--line);border-radius:16px;padding:16px;margin-top:12px}
.steps h4{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:#ffb4a4;margin-bottom:12px}
.step{display:flex;align-items:flex-start;gap:10px;margin-bottom:10px;font-size:13px;color:#cad3d8}
.step-num{width:22px;height:22px;background:#1e2b30;border:1px solid #3f5058;border-radius:50%;display:grid;place-items:center;font-size:11px;flex-shrink:0}
.input-area{padding:18px 24px;background:rgba(10,14,17,.9);border-top:1px solid var(--line)}
.input-container{display:flex;gap:12px;align-items:center}
.input-shell{flex:1;display:flex;align-items:center;gap:12px;padding:12px 14px;background:#10171b;border:1px solid var(--line);border-radius:18px}
.input-shell input{flex:1;background:transparent;border:none;color:var(--text);font-size:15px}
.input-shell input:focus{outline:none}
.send-btn{padding:14px 18px;background:linear-gradient(135deg,var(--accent),var(--accent-2));border:none;border-radius:14px;color:#121212;font-weight:800;cursor:pointer}
.send-btn:disabled{opacity:.5}
.typing{display:none;padding:14px 18px;background:#11181c;border:1px solid var(--line);border-radius:16px;width:fit-content;margin-left:56px}
.typing.show{display:block}
.dots{display:flex;gap:6px}
.dot{width:8px;height:8px;background:#8f9ea6;border-radius:50%;animation:typing 1.4s infinite}
.dot:nth-child(2){animation-delay:.2s}
.dot:nth-child(3){animation-delay:.4s}
.small{color:var(--muted);font-size:13px;line-height:1.6}
@keyframes typing{0%,60%,100%{transform:translateY(0)}30%{transform:translateY(-7px)}}
@media (max-width:960px){.chat-container{grid-template-columns:1fr}.sidebar{display:none}.content{max-width:88%}}
</style>
</head>
<body>
<header class="header">
<div class="logo"><div class="logo-icon">J</div><div class="logo-copy"><small>Interactive session</small><h2>JEBATCore Live Chat</h2></div></div>
<div style="display:flex;gap:10px;flex-wrap:wrap">
<a href="/webui" class="nav-btn">Overview</a>
<a href="/webui/dashboard" class="nav-btn">Board</a>
<a href="/webui/agents" class="nav-btn">Agents</a>
<a href="/webui/control" class="nav-btn">Control</a>
</div>
</header>
<div class="chat-container">
<aside class="sidebar">
<div class="side-card">
<h3>Thinking mode</h3>
<div class="mode-select">
<button class="mode-btn" data-mode="fast">⚡ Fast</button>
<button class="mode-btn active" data-mode="deliberate">🤔 Deliberate</button>
<button class="mode-btn" data-mode="deep">🧠 Deep</button>
<button class="mode-btn" data-mode="strategic">📈 Strategic</button>
<button class="mode-btn" data-mode="creative">🎨 Creative</button>
<button class="mode-btn" data-mode="critical">🔍 Critical</button>
</div>
</div>
<div class="side-card">
<h3>Operator notes</h3>
<p class="small">Use deliberate for general execution, strategic for planning, and critical when you want the model to challenge assumptions before moving.</p>
</div>
<div class="side-card">
<h3>Session posture</h3>
<p class="small">This interface is tuned for high-signal runs: low chrome, visible reasoning, confidence markers, and fast recovery when a provider falls back.</p>
</div>
</aside>
<main class="chat-main">
<div class="messages" id="messages">
<div class="banner"><strong>Operator channel open.</strong><span>Start with goal, constraints, and environment. JEBATCore will keep the reasoning trace visible when it matters.</span></div>
<div class="message">
<div class="avatar">J</div>
<div class="content">
<div class="bubble">Live session online. Give me the target task, the context that matters, and the bar for the result.</div>
<div class="meta"><span>Just now</span></div>
</div>
</div>
</div>
<div class="typing" id="typing"><div class="dots"><div class="dot"></div><div class="dot"></div><div class="dot"></div></div></div>
<div class="input-area">
<div class="input-container">
<div class="input-shell"><input type="text" id="input" placeholder="Describe the task, scope, or blocker..." autocomplete="off"></div>
<button class="send-btn" id="sendBtn">Send</button>
</div>
</div>
</main>
</div>
<script>
let mode='deliberate';
const userId='user_'+Math.random().toString(36).substr(2,9);
document.querySelectorAll('.mode-btn').forEach(btn=>{
btn.addEventListener('click',()=>{
document.querySelectorAll('.mode-btn').forEach(b=>b.classList.remove('active'));
btn.classList.add('active');
mode=btn.dataset.mode;
});
});
async function send(){
const input=document.getElementById('input');
const sendBtn=document.getElementById('sendBtn');
const msg=input.value.trim();
if(!msg)return;
addMessage(msg,'user');
input.value='';
sendBtn.disabled=true;
document.getElementById('typing').classList.add('show');
try{
const resp=await fetch('/webui/api/chat',{
method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({user_id:userId,message:msg,thinking_mode:mode})
});
const data=await resp.json();
document.getElementById('typing').classList.remove('show');
addMessage(data.response,'assistant',{confidence:data.confidence,thoughts:data.thinking_steps,reasoning:data.reasoning||[]});
}catch(e){
console.error(e);
document.getElementById('typing').classList.remove('show');
addMessage('Error processing message.','assistant');
}
sendBtn.disabled=false;
input.focus();
}
function addMessage(content,role,meta={}){
const div=document.createElement('div');
div.className='message '+role;
let metaHtml='';
if(meta.confidence!==undefined){
metaHtml+='<span>Confidence: '+(meta.confidence*100).toFixed(1)+'%</span>';
metaHtml+='<span>Thoughts: '+meta.thoughts+'</span>';
}
metaHtml+='<span>'+new Date().toLocaleTimeString()+'</span>';
let stepsHtml='';
if(meta.reasoning&&meta.reasoning.length>0){
stepsHtml='<div class="steps"><h4>Reasoning trace</h4>'+meta.reasoning.map((s,i)=>'<div class="step"><div class="step-num">'+(i+1)+'</div><div>'+s+'</div></div>').join('')+'</div>';
}
div.innerHTML='<div class="avatar">'+(role==='user'?'U':'J')+'</div><div class="content"><div class="bubble">'+content+'</div>'+stepsHtml+'<div class="meta">'+metaHtml+'</div></div>';
document.getElementById('messages').appendChild(div);
document.getElementById('messages').scrollTop=document.getElementById('messages').scrollHeight;
}
document.getElementById('sendBtn').addEventListener('click',send);
document.getElementById('input').addEventListener('keypress',e=>{if(e.key==='Enter')send();});
</script>
</body>
</html>"""


def _dashboard_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Systems Board</title>
<style>
:root{--bg:#05080a;--bg2:#0e1317;--panel:#11181c;--line:#273139;--text:#e6ecef;--muted:#8b9ba3;--accent:#ff5f57;--ok:#2ad18b}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(circle at top,rgba(255,95,87,.13),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.container{max-width:1320px;margin:0 auto;padding:24px}
.header{display:flex;justify-content:space-between;align-items:center;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.logo{display:flex;align-items:center;gap:14px}
.logo-icon{width:48px;height:48px;background:linear-gradient(135deg,var(--accent),#8c2a24);border-radius:14px;display:grid;place-items:center;font-weight:800}
.nav-btn{padding:10px 14px;background:rgba(255,255,255,.03);border:1px solid var(--line);border-radius:999px;color:var(--text);cursor:pointer;text-decoration:none}
.dashboard{padding:24px 0}
.intro{display:grid;grid-template-columns:1.15fr .85fr;gap:20px;margin-bottom:20px}
.hero,.ops-card,.component{background:rgba(15,20,24,.86);border:1px solid var(--line);border-radius:24px}
.hero{padding:28px}
.hero small{display:block;color:#ffb4a4;letter-spacing:.16em;text-transform:uppercase;font-size:11px;margin-bottom:12px}
.hero h1{font-size:42px;line-height:1;margin-bottom:14px}
.hero p{color:var(--muted);max-width:56ch;line-height:1.7}
.ops-card{padding:22px;display:grid;gap:14px}
.ops-row{display:flex;justify-content:space-between;gap:16px;border-bottom:1px solid rgba(255,255,255,.05);padding-bottom:12px}
.ops-row:last-child{border-bottom:none;padding-bottom:0}
.ops-row span{color:var(--muted);font-size:13px}
.ops-row strong{font-size:20px}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px;margin-bottom:24px}
.stat{background:rgba(15,20,24,.82);border:1px solid var(--line);border-radius:20px;padding:22px}
.stat h3{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.15em;margin-bottom:12px}
.stat-value{font-size:34px;font-weight:800;margin-bottom:6px}
.stat-label{color:var(--muted);font-size:13px;line-height:1.5}
.components{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
.component{padding:22px}
.comp-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}
.badge{padding:6px 12px;border-radius:999px;font-size:11px;font-weight:700;background:rgba(42,209,139,.14);color:var(--ok);letter-spacing:.12em;text-transform:uppercase}
.component p{color:var(--muted);line-height:1.65;font-size:14px}
@media (max-width:1080px){.intro,.components,.stats{grid-template-columns:1fr 1fr}}@media (max-width:760px){.intro,.components,.stats{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="container">
<header class="header">
<div class="logo"><div class="logo-icon">J</div><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Control surface</small><h2>JEBATCore Systems Board</h2></div></div>
<div style="display:flex;gap:10px;flex-wrap:wrap">
<a href="/webui" class="nav-btn">Overview</a>
<a href="/webui/chat" class="nav-btn">Chat</a>
<a href="/webui/doctor" class="nav-btn">Doctor</a>
<a href="/webui/control" class="nav-btn">Control</a>
</div>
</header>
<main class="dashboard">
<section class="intro">
<div class="hero"><small>Operations snapshot</small><h1>Know what is live before you trust the agent.</h1><p>The board is optimized for quick operational reads: system health, active connections, reasoning surface readiness, and memory plane status in one pass.</p></div>
<div class="ops-card">
<div class="ops-row"><span>Readiness</span><strong style="color:var(--ok)">Green</strong></div>
<div class="ops-row"><span>Exposure</span><strong>WebUI + API</strong></div>
<div class="ops-row"><span>Mode posture</span><strong>Capture-first</strong></div>
</div>
</section>
<div class="stats">
<div class="stat"><h3>SYSTEM STATUS</h3><div class="stat-value" style="color:#10b981">● Online</div><div class="stat-label">All systems operational</div></div>
<div class="stat"><h3>ACTIVE CONNECTIONS</h3><div class="stat-value" id="connections">0</div><div class="stat-label">WebSocket clients</div></div>
<div class="stat"><h3>THINKING MODES</h3><div class="stat-value">6</div><div class="stat-label">Fast, Deliberate, Deep, Strategic, Creative, Critical</div></div>
<div class="stat"><h3>MEMORY LAYERS</h3><div class="stat-value">5</div><div class="stat-label">M0 → M4 with heat scoring</div></div>
</div>
<h2 style="margin-bottom:20px">System Components</h2>
<div class="components">
<div class="component"><div class="comp-header"><h3>🔄 Ultra-Loop</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">Continuous processing: Perception → Cognition → Memory → Action → Learning</p><p style="color:#64748b;margin-top:10px;font-size:13px">Performance: 5 cycles/second</p></div>
<div class="component"><div class="comp-header"><h3>🤔 Ultra-Think</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">Deep reasoning with 6 thinking modes</p><p style="color:#64748b;margin-top:10px;font-size:13px">Performance: 8750+ thoughts/second</p></div>
<div class="component"><div class="comp-header"><h3>🧠 Memory Manager</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">5-layer memory with heat-based importance</p><p style="color:#64748b;margin-top:10px;font-size:13px">Layers: M0 Sensory, M1 Episodic, M2 Semantic, M3 Conceptual, M4 Procedural</p></div>
<div class="component"><div class="comp-header"><h3>💾 Cache Manager</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">3-tier smart cache: HOT/WARM/COLD</p><p style="color:#64748b;margin-top:10px;font-size:13px">Latency: HOT &lt;10ms, WARM &lt;100ms, COLD &lt;500ms</p></div>
<div class="component"><div class="comp-header"><h3>🎯 Decision Engine</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">Intelligent agent selection and routing</p><p style="color:#64748b;margin-top:10px;font-size:13px">Capabilities: Agent Selection, Routing, Priority</p></div>
<div class="component"><div class="comp-header"><h3>🤖 Agent Orchestrator</h3><span class="badge">OPERATIONAL</span></div><p style="color:#64748b">Multi-agent coordination</p><p style="color:#64748b;margin-top:10px;font-size:13px">Templates: Chat, Analyst, Creative, Task, Research</p></div>
</div>
</div>
</main>
<script>
async function update(){
try{
const resp=await fetch('/webui/api/status');
const data=await resp.json();
document.getElementById('connections').textContent=data.active_connections||0;
}catch(e){console.error(e);}
}
setInterval(update,5000);
update();
</script>
</body>
</html>"""


def _memory_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Memory Map</title>
<style>
:root{--bg:#05080a;--bg2:#0e1317;--panel:#11181c;--line:#273139;--text:#e6ecef;--muted:#8b9ba3;--accent:#ff5f57}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.13),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.container{max-width:1320px;margin:0 auto;padding:24px}
.header{display:flex;justify-content:space-between;align-items:center;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.logo{display:flex;align-items:center;gap:14px}
.logo-icon{width:48px;height:48px;background:linear-gradient(135deg,var(--accent),#8c2a24);border-radius:14px;display:grid;place-items:center;font-weight:800}
.nav-btn{padding:10px 14px;background:rgba(255,255,255,.03);border:1px solid var(--line);border-radius:999px;color:var(--text);cursor:pointer;text-decoration:none}
.explorer{padding:24px 0}
.intro{padding:24px;background:rgba(15,20,24,.86);border:1px solid var(--line);border-radius:24px;margin-bottom:22px}
.intro h1{font-size:38px;line-height:1;margin-bottom:14px}
.intro p{color:var(--muted);max-width:60ch;line-height:1.7}
.search{display:flex;gap:12px;margin-bottom:26px}
.search input{flex:1;padding:16px 18px;background:#11181c;border:1px solid var(--line);border-radius:16px;color:var(--text);font-size:15px}
.search input:focus{outline:none;border-color:#47545d}
.search-btn{padding:15px 18px;background:linear-gradient(135deg,var(--accent),#ff9b6a);border:none;border-radius:16px;color:#111;font-weight:800;cursor:pointer}
.layers{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.layer{background:rgba(15,20,24,.82);border:1px solid var(--line);border-radius:22px;padding:24px}
.layer-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:15px}
.layer-name{font-size:20px;font-weight:700}
.layer-desc{color:var(--muted);font-size:13px;margin-top:5px}
.pill{padding:6px 10px;border-radius:999px;border:1px solid rgba(255,255,255,.1);font-size:11px;text-transform:uppercase;letter-spacing:.13em;color:#ffc4bc}
@media (max-width:840px){.layers{grid-template-columns:1fr}.search{flex-direction:column}}
</style>
</head>
<body>
<div class="container">
<header class="header">
<div class="logo"><div class="logo-icon">J</div><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Retention layers</small><h2>JEBATCore Memory Map</h2></div></div>
<div style="display:flex;gap:10px;flex-wrap:wrap">
<a href="/webui" class="nav-btn">Overview</a>
<a href="/webui/dashboard" class="nav-btn">Board</a>
<a href="/webui/skills" class="nav-btn">Skills</a>
<a href="/webui/control" class="nav-btn">Control</a>
</div>
</header>
<main class="explorer">
<section class="intro"><h1>Memory map</h1><p>Inspect what JEBATCore keeps, what expires, and what becomes durable operator knowledge. The memory plane is split by retention horizon so context survives without becoming sludge.</p></section>
<div class="search">
<input type="text" id="query" placeholder="Search memories...">
<button class="search-btn" onclick="search()">Inspect</button>
</div>
<div class="layers">
<div class="layer"><div class="layer-header"><div><div class="layer-name">M0 / Sensory buffer</div><div class="layer-desc">0-30 second retention</div></div><span class="pill">volatile</span></div><p style="color:var(--muted)">Immediate inputs, active observations, and transient state while an interaction is still being processed.</p></div>
<div class="layer"><div class="layer-header"><div><div class="layer-name">M1 / Episodic recall</div><div class="layer-desc">Minutes to hours</div></div><span class="pill">recent</span></div><p style="color:var(--muted)">Recent runs, conversation turns, and short-lived context that may still matter to the current task chain.</p></div>
<div class="layer"><div class="layer-header"><div><div class="layer-name">M2 / Semantic store</div><div class="layer-desc">Days to weeks</div></div><span class="pill">knowledge</span></div><p style="color:var(--muted)">Facts, stable project context, and reusable knowledge that should survive across sessions.</p></div>
<div class="layer"><div class="layer-header"><div><div class="layer-name">M3 / Conceptual models</div><div class="layer-desc">Long horizon</div></div><span class="pill">models</span></div><p style="color:var(--muted)">Higher-level patterns, operating heuristics, and mental models the assistant can reuse as guidance.</p></div>
<div class="layer"><div class="layer-header"><div><div class="layer-name">M4 / Procedural memory</div><div class="layer-desc">Long horizon</div></div><span class="pill">skills</span></div><p style="color:var(--muted)">Skills, durable procedures, and execution habits that should stay available as the system evolves.</p></div>
</div>
</main>
<div>
<script>
async function search(){
const q=document.getElementById('query').value;
if(!q)return;
try{
const resp=await fetch('/webui/api/memory/stats');
const data=await resp.json();
alert('Memory stats: '+JSON.stringify(data.stats||{},null,2));
}catch(e){alert('Search: '+e.message);}
}
document.getElementById('query').addEventListener('keypress',e=>{if(e.key==='Enter')search();});
</script>
</body>
</html>"""


def _agents_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Agents</title>
<style>
:root{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57;--ok:#2ad18b}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.14),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.shell{max-width:1320px;margin:0 auto;padding:24px}
.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.brand{display:flex;align-items:center;gap:14px}.mark{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#8f2d26);display:grid;place-items:center;font-weight:800}
.nav{display:flex;gap:10px;flex-wrap:wrap}.nav a{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}
.hero{padding:26px;background:rgba(15,20,24,.86);border:1px solid var(--line);border-radius:24px;margin:22px 0}
.hero h1{font-size:42px;line-height:1;margin:10px 0 14px}.hero p{color:var(--muted);max-width:62ch;line-height:1.7}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.card{padding:22px;background:rgba(15,20,24,.82);border:1px solid var(--line);border-radius:22px}
.card small{display:inline-block;padding:6px 10px;border-radius:999px;border:1px solid rgba(255,255,255,.08);color:#ffb4a4;text-transform:uppercase;letter-spacing:.12em;font-size:11px;margin-bottom:12px}
.card h3{font-size:22px;margin-bottom:10px}.card p,.card li{color:var(--muted);line-height:1.65;font-size:14px}
.card ul{list-style:none;display:grid;gap:8px;margin-top:12px}
.status{margin-top:22px;display:flex;gap:16px;flex-wrap:wrap;color:var(--muted)}.status span{display:flex;align-items:center;gap:10px}.dot{width:10px;height:10px;border-radius:50%;background:var(--ok)}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="shell">
<header class="top">
<div class="brand"><div class="mark">J</div><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Jebat Agent + Jebat Gateway pattern</small><h2>Agent Surface</h2></div></div>
<nav class="nav"><a href="/webui/">Overview</a><a href="/webui/chat">Chat</a><a href="/webui/dashboard">Board</a><a href="/webui/skills">Skills</a><a href="/webui/doctor">Doctor</a><a href="/webui/control">Control</a></nav>
</header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Operator map</small><h1>Multi-agent roles, without losing the main thread.</h1><p>JEBATCore adopts the Jebat Agent habit of staying useful in the foreground while Jebat Gateway-style routing and role separation stay visible. Each role has a clear surface and a reason to exist.</p></section>
<section class="grid">
<article class="card"><small>Primary</small><h3>JEBAT Operator</h3><p>The main interactive agent for planning, coding, execution, and repo-aware support.</p><ul><li>Owns the working conversation</li><li>Chooses mode and provider</li><li>Keeps task context stable</li></ul></article>
<article class="card"><small>Hermes Mode</small><h3>Capture-first copilot</h3><p>Biases toward understanding project shape, constraints, and risks before editing anything.</p><ul><li>Repo capture</li><li>Planning before action</li><li>Skill-guided execution</li></ul></article>
<article class="card"><small>OpenClaw Pattern</small><h3>Control and channels</h3><p>Represents the gateway, channel, and routed session mindset used in OpenClaw.</p><ul><li>Provider failover</li><li>Channel awareness</li><li>Operational control surface</li></ul></article>
<article class="card"><small>Specialists</small><h3>Role-based workers</h3><p>Builder, research, security, and reasoning roles stay explicit so you can see what should act next.</p><ul><li>Builder for implementation</li><li>Security for defensive analysis</li><li>Research for context gathering</li></ul></article>
</section>
<div class="status"><span><i class="dot"></i>Operator online</span><span><i class="dot"></i>Hermes posture active</span><span><i class="dot"></i>Control plane available</span></div>
</div>
</body>
</html>"""


def _skills_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Skills</title>
<style>
:root{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.shell{max-width:1320px;margin:0 auto;padding:24px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.mark{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#8f2d26);display:grid;place-items:center;font-weight:800}.brand{display:flex;align-items:center;gap:14px}.nav{display:flex;gap:10px;flex-wrap:wrap}.nav a{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}
.hero,.skill{background:rgba(15,20,24,.84);border:1px solid var(--line);border-radius:22px}.hero{padding:24px;margin:22px 0}.hero h1{font-size:40px;margin:10px 0 14px}.hero p,.skill p,.skill li{color:var(--muted);line-height:1.7}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.skill{padding:22px}.tag{display:inline-block;padding:6px 10px;border-radius:999px;border:1px solid rgba(255,255,255,.1);color:#ffb4a4;text-transform:uppercase;letter-spacing:.12em;font-size:11px;margin-bottom:12px}.skill ul{list-style:none;display:grid;gap:8px;margin-top:12px}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="shell">
<header class="top"><div class="brand"><div class="mark">J</div><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Hermes-aligned toolkit</small><h2>Skills Menu</h2></div></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/chat">Chat</a><a href="/webui/agents">Agents</a><a href="/webui/dashboard">Board</a><a href="/webui/doctor">Doctor</a><a href="/webui/control">Control</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Menu surface</small><h1>Skills are visible, not hidden prompt magic.</h1><p>The console exposes the operating patterns behind the assistant so you know when you are in Jebat Agent capture mode, coding mode, project mode, or provider-health mode.</p></section>
<section class="grid">
<article class="skill"><div class="tag">Core</div><h3>Jebat Agent</h3><p>Capture-first behavior for repo understanding, planning, and practical execution.</p><ul><li>Project intake</li><li>Constraint mapping</li><li>Next-step bias</li></ul></article>
<article class="skill"><div class="tag">Routing</div><h3>Provider failover</h3><p>Moves through configured provider paths when quota or availability changes.</p><ul><li>OpenAI / Google / Anthropic aware</li><li>Local fallback path</li><li>Doctor integration</li></ul></article>
<article class="skill"><div class="tag">Workflow</div><h3>Project-aware chat</h3><p>Injects repo context and keeps working sessions grounded in the current codebase.</p><ul><li>Repo summary</li><li>Session history</li><li>Pinned skills</li></ul></article>
<article class="skill"><div class="tag">Control</div><h3>OpenClaw-style surface</h3><p>Aligns the UI around sessions, agents, control, and visibility instead of generic chatbot screens.</p><ul><li>Control page</li><li>Status board</li><li>Agent menu</li></ul></article>
</section>
</div>
</body>
</html>"""


def _doctor_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Doctor</title>
<style>
:root{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57;--ok:#2ad18b;--warn:#f7b955}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.shell{max-width:1200px;margin:0 auto;padding:24px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.nav{display:flex;gap:10px;flex-wrap:wrap}.nav a{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}
.hero,.panel{background:rgba(15,20,24,.84);border:1px solid var(--line);border-radius:22px}.hero{padding:24px;margin:22px 0}.hero h1{font-size:38px;margin:10px 0 14px}.hero p,.row span{color:var(--muted);line-height:1.7}
.panel{padding:22px}.row{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:14px 0;border-bottom:1px solid rgba(255,255,255,.05)}.row:last-child{border-bottom:none;padding-bottom:0}
.pill{padding:6px 10px;border-radius:999px;font-size:11px;text-transform:uppercase;letter-spacing:.12em}.ok{background:rgba(42,209,139,.14);color:var(--ok)}.warn{background:rgba(247,185,85,.12);color:var(--warn)}
</style>
</head>
<body>
<div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Readiness checks</small><h2>Doctor</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/chat">Chat</a><a href="/webui/dashboard">Board</a><a href="/webui/agents">Agents</a><a href="/webui/skills">Skills</a><a href="/webui/control">Control</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Health posture</small><h1>Operator checks before a live run.</h1><p>This page mirrors the CLI doctor mindset: provider readiness, routing posture, memory plane, and WebUI/API health in one scan.</p></section>
<section class="panel">
<div class="row"><div><strong>WebUI surface</strong><span style="display:block">Interactive console, menus, and operator navigation.</span></div><div class="pill ok">online</div></div>
<div class="row"><div><strong>API plane</strong><span style="display:block">Status, chat, health, and memory endpoints.</span></div><div class="pill ok">healthy</div></div>
<div class="row"><div><strong>Provider routing</strong><span style="display:block">Uses configured provider flow with fallback.</span></div><div class="pill warn">check via jebat-cli doctor --probe</div></div>
<div class="row"><div><strong>Hermes posture</strong><span style="display:block">Capture-first workflow available before edits.</span></div><div class="pill ok">ready</div></div>
</section>
</div>
</body>
</html>"""


def _control_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Control</title>
<style>
:root{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top right,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.shell{max-width:1320px;margin:0 auto;padding:24px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px;background:rgba(15,20,24,.9);border:1px solid var(--line);border-radius:22px}
.nav{display:flex;gap:10px;flex-wrap:wrap}.nav a{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}
.hero,.grid-card{background:rgba(15,20,24,.84);border:1px solid var(--line);border-radius:22px}.hero{padding:24px;margin:22px 0}.hero h1{font-size:40px;margin:10px 0 14px}.hero p,.grid-card p,.grid-card li{color:var(--muted);line-height:1.7}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}.grid-card{padding:22px}.grid-card ul{list-style:none;display:grid;gap:8px;margin-top:12px}.tag{display:inline-block;padding:6px 10px;border-radius:999px;border:1px solid rgba(255,255,255,.1);color:#ffb4a4;text-transform:uppercase;letter-spacing:.12em;font-size:11px;margin-bottom:12px}
@media (max-width:980px){.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">OpenClaw-aligned menu</small><h2>Control</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/chat">Chat</a><a href="/webui/dashboard">Board</a><a href="/webui/agents">Agents</a><a href="/webui/skills">Skills</a><a href="/webui/doctor">Doctor</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Control plane</small><h1>OpenClaw-style menus, adapted for JEBATCore.</h1><p>This page collects the control concepts users expect from OpenClaw: sessions, agents, routing, surface health, and operator visibility, but expressed inside the JEBATCore WebUI.</p></section>
<section class="grid">
<article class="grid-card"><div class="tag">Sessions</div><h3>Chat and project runs</h3><p>Use the live chat page as the primary session surface and the dashboard as the readiness board.</p><ul><li>Live chat</li><li>Project-aware flow</li><li>Reasoning visibility</li></ul></article>
<article class="grid-card"><div class="tag">Agents</div><h3>Hermes and role surfaces</h3><p>Use the agent page to understand which role should act: operator, builder, security, or research.</p><ul><li>Jebat Agent capture mode</li><li>Specialist roles</li><li>Routing visibility</li></ul></article>
<article class="grid-card"><div class="tag">Health</div><h3>Doctor and status checks</h3><p>Use the doctor page and CLI doctor command before long runs or when provider behavior looks degraded.</p><ul><li>Provider readiness</li><li>Fallback awareness</li><li>Surface health</li></ul></article>
</section>
</div>
</body>
</html>"""


def _channels_html():
    meta = _console_meta()
    available = "".join(
        f"<li><strong>{name.title()}</strong><span>Channel adapter discovered from jebat/integrations/channels.</span></li>"
        for name in meta["channels"]
    )
    configured = "".join(
        f"<li><strong>{name}</strong><span>Configured in OpenClaw template.</span></li>"
        for name in meta["jebat-gateway"]["channel_names"]
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>JEBATCore Channels</title>
<style>
:root{{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}}
*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}}
.shell{{max-width:1280px;margin:0 auto;padding:24px}}.top,.panel,.hero{{background:rgba(15,20,24,.88);border:1px solid var(--line);border-radius:22px}}.top{{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px}}
.nav{{display:flex;gap:10px;flex-wrap:wrap}}.nav a{{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}}.hero{{padding:24px;margin:22px 0}}.hero h1{{font-size:40px;margin:10px 0 14px}}.hero p,.panel p,.panel li,.panel span{{color:var(--muted);line-height:1.7}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}.panel{{padding:22px}}.panel ul{{list-style:none;display:grid;gap:10px;margin-top:14px}}.panel li{{padding:12px 14px;border:1px solid rgba(255,255,255,.06);border-radius:14px;background:rgba(255,255,255,.02)}}.panel strong{{display:block;color:var(--text)}}
@media (max-width:900px){{.grid{{grid-template-columns:1fr}}}}
</style></head><body><div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Channel plane</small><h2>Channels</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/control">Control</a><a href="/webui/workstation">Workstation</a><a href="/webui/integrations">Integrations</a><a href="/webui/learning">Learning</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Surface routing</small><h1>Operator channels and message surfaces.</h1><p>These entries are pulled from the repo’s channel adapters and OpenClaw template, so the menu reflects the actual surfaces you can wire into the runtime.</p></section>
<section class="grid">
<article class="panel"><h3>Available channel adapters</h3><ul>{available}</ul></article>
<article class="panel"><h3>OpenClaw configured channels</h3><ul>{configured or '<li><strong>None</strong><span>No configured channels found in the template.</span></li>'}</ul><p style="margin-top:14px">Gateway port: <strong style="color:var(--text)">{meta["jebat-gateway"]["gateway_port"]}</strong></p></article>
</section></div></body></html>"""


def _workstation_html():
    meta = _console_meta()
    cards = "".join(
        f"<li><strong>{item['name']}</strong><span>{item['path']} / {item['state']}</span></li>"
        for item in meta["workstations"]
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>JEBATCore Workstation</title>
<style>
:root{{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57;--ok:#2ad18b}}
*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}}
.shell{{max-width:1280px;margin:0 auto;padding:24px}}.top,.hero,.panel{{background:rgba(15,20,24,.88);border:1px solid var(--line);border-radius:22px}}.top{{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px}}
.nav{{display:flex;gap:10px;flex-wrap:wrap}}.nav a{{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}}.hero{{padding:24px;margin:22px 0}}.hero h1{{font-size:40px;margin:10px 0 14px}}.hero p,.panel li,.panel span{{color:var(--muted);line-height:1.7}}
.panel{{padding:22px}}.panel ul{{list-style:none;display:grid;gap:12px}}.panel li{{padding:14px 16px;border:1px solid rgba(255,255,255,.06);border-radius:14px;background:rgba(255,255,255,.02)}}.panel strong{{display:block;color:var(--text)}}
</style></head><body><div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Operator environment</small><h2>Workstation</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/channels">Channels</a><a href="/webui/integrations">Integrations</a><a href="/webui/doctor">Doctor</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Connection surface</small><h1>One console, multiple operating stations.</h1><p>JEBATCore now exposes the work surfaces you actually use: CLI, Jebat Gateway runtime, VS Code, and the live VPS deployment.</p></section>
<article class="panel"><ul>{cards}</ul></article></div></body></html>"""


def _integrations_html():
    meta = _console_meta()
    items = "".join(
        f"<li><strong>{item['name']}</strong><span>{item['path']} / {item['state']}</span></li>"
        for item in meta["integrations"]
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>JEBATCore Integrations</title>
<style>
:root{{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}}
*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top right,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}}
.shell{{max-width:1280px;margin:0 auto;padding:24px}}.top,.hero,.panel{{background:rgba(15,20,24,.88);border:1px solid var(--line);border-radius:22px}}.top{{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px}}
.nav{{display:flex;gap:10px;flex-wrap:wrap}}.nav a{{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}}.hero{{padding:24px;margin:22px 0}}.hero h1{{font-size:40px;margin:10px 0 14px}}.hero p,.panel p,.panel li,.panel span{{color:var(--muted);line-height:1.7}}
.panel{{padding:22px}}.panel ul{{list-style:none;display:grid;gap:12px}}.panel li{{padding:14px 16px;border:1px solid rgba(255,255,255,.06);border-radius:14px;background:rgba(255,255,255,.02)}}.panel strong{{display:block;color:var(--text)}}
</style></head><body><div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Versioned connections</small><h2>Integrations</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/channels">Channels</a><a href="/webui/workstation">Workstation</a><a href="/webui/control">Control</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Repo-grounded links</small><h1>Integration points that already exist in the repo.</h1><p>The page lists versioned integration assets, not aspirational ideas. That includes the Jebat Gateway bundle, MCP guide, and IDE integration docs already present in JEBATCore.</p></section>
<article class="panel"><ul>{items}</ul></article></div></body></html>"""


def _learning_html():
    meta = _console_meta()
    top_skills = "".join(
        f"<li><strong>{skill['name']}</strong><span>{skill['category']} / {skill['description']}</span></li>"
        for skill in meta["skills"]["top"]
    )
    learning_modules = "".join(
        f"<li><strong>{Path(module).name}</strong><span>{module}</span></li>"
        for module in meta["learning"]["modules"]
    )
    excerpt = meta["skills"]["jebat_gateway_excerpt"] or "OpenClaw Hermes skill excerpt unavailable."
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>JEBATCore Learning</title>
<style>
:root{{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}}
*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}}
.shell{{max-width:1280px;margin:0 auto;padding:24px}}.top,.hero,.grid-card{{background:rgba(15,20,24,.88);border:1px solid var(--line);border-radius:22px}}.top{{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px}}
.nav{{display:flex;gap:10px;flex-wrap:wrap}}.nav a{{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}}.hero{{padding:24px;margin:22px 0}}.hero h1{{font-size:40px;margin:10px 0 14px}}.hero p,.grid-card p,.grid-card li,.grid-card span,pre{{color:var(--muted);line-height:1.7}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}.grid-card{{padding:22px}}.grid-card ul{{list-style:none;display:grid;gap:12px;margin-top:12px}}.grid-card li{{padding:14px 16px;border:1px solid rgba(255,255,255,.06);border-radius:14px;background:rgba(255,255,255,.02)}}.grid-card strong{{display:block;color:var(--text)}}pre{{white-space:pre-wrap;background:rgba(255,255,255,.02);padding:16px;border-radius:14px;border:1px solid rgba(255,255,255,.05)}}
@media (max-width:900px){{.grid{{grid-template-columns:1fr}}}}
</style></head><body><div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Adaptive behavior</small><h2>Skill Learning</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/skills">Skills</a><a href="/webui/agents">Agents</a><a href="/webui/control">Control</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Learning plane</small><h1>Use repo skills, and keep making them better.</h1><p>This surface ties together TokGuru skills, the OpenClaw Hermes skill, and the continuum/cortex learning modules already present in the codebase.</p></section>
<section class="grid">
<article class="grid-card"><h3>Top loaded skills</h3><p>Detected from the TokGuru registry. Current count: <strong style="color:var(--text)">{meta["skills"]["count"]}</strong></p><ul>{top_skills}</ul></article>
<article class="grid-card"><h3>Learning modules</h3><p>These modules are already in the repo and form the basis for adaptive skill execution and recommendation.</p><ul>{learning_modules}</ul></article>
</section>
<section class="grid" style="margin-top:18px">
<article class="grid-card" style="grid-column:1/-1"><h3>OpenClaw Hermes skill excerpt</h3><pre>{excerpt}</pre></article>
</section></div></body></html>"""




def _chat_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Jebat Chat — AI Agent Interface</title>
    <style>
        :root {
            --bg: #0a0a0a;
            --surface: #141414;
            --surface-hover: #1a1a1a;
            --border: #222;
            --text: #e5e5e5;
            --text-secondary: #888;
            --accent: #3b82f6;
            --accent-hover: #2563eb;
            --user-bubble: #3b82f6;
            --ai-bubble: #1f1f1f;
            --success: #10b981;
            --warning: #f59e0b;
            --danger: #ef4444;
        }

        * { margin: 0; padding: 0; box-sizing: border-box; }

        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', Roboto, sans-serif;
            background: var(--bg);
            color: var(--text);
            height: 100vh;
            overflow: hidden;
        }

        /* Layout */
        .app {
            display: grid;
            grid-template-columns: 280px 1fr;
            height: 100vh;
        }

        /* Sidebar */
        .sidebar {
            background: var(--surface);
            border-right: 1px solid var(--border);
            display: flex;
            flex-direction: column;
            padding: 16px;
        }

        .sidebar-header {
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 12px;
            margin-bottom: 16px;
        }

        .logo {
            width: 32px;
            height: 32px;
            background: linear-gradient(135deg, var(--accent), #8b5cf6);
            border-radius: 8px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: bold;
            font-size: 18px;
        }

        .brand-text {
            font-size: 18px;
            font-weight: 600;
        }

        .new-chat-btn {
            background: var(--accent);
            color: white;
            border: none;
            padding: 12px;
            border-radius: 8px;
            font-size: 14px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            margin-bottom: 16px;
            transition: background 0.2s;
        }

        .new-chat-btn:hover {
            background: var(--accent-hover);
        }

        .mode-toggle {
            display: flex;
            background: var(--bg);
            border-radius: 8px;
            padding: 4px;
            margin-bottom: 16px;
        }

        .mode-btn {
            flex: 1;
            padding: 8px;
            border: none;
            background: transparent;
            color: var(--text-secondary);
            font-size: 13px;
            border-radius: 6px;
            cursor: pointer;
            transition: all 0.2s;
        }

        .mode-btn.active {
            background: var(--surface-hover);
            color: var(--text);
        }

        .conversations {
            flex: 1;
            overflow-y: auto;
        }

        .conv-item {
            padding: 12px;
            border-radius: 8px;
            cursor: pointer;
            margin-bottom: 4px;
            font-size: 14px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            transition: background 0.15s;
        }

        .conv-item:hover, .conv-item.active {
            background: var(--surface-hover);
        }

        .conv-item.active {
            border-left: 3px solid var(--accent);
        }

        /* Settings Panel */
        .settings-panel {
            border-top: 1px solid var(--border);
            padding-top: 16px;
            margin-top: 16px;
        }

        .settings-title {
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--text-secondary);
            margin-bottom: 12px;
        }

        .setting-group {
            margin-bottom: 12px;
        }

        .setting-label {
            font-size: 13px;
            margin-bottom: 6px;
            display: block;
        }

        .setting-select, .setting-input {
            width: 100%;
            background: var(--bg);
            border: 1px solid var(--border);
            color: var(--text);
            padding: 8px 12px;
            border-radius: 6px;
            font-size: 13px;
        }

        .byok-input {
            font-family: monospace;
            font-size: 12px;
        }

        .status-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            font-size: 12px;
            padding: 4px 8px;
            border-radius: 999px;
            background: rgba(16, 185, 129, 0.1);
            color: var(--success);
        }

        .status-badge::before {
            content: '';
            width: 6px;
            height: 6px;
            background: var(--success);
            border-radius: 50%;
        }

        /* Main Chat Area */
        .main {
            display: flex;
            flex-direction: column;
            height: 100vh;
        }

        .chat-header {
            padding: 16px 24px;
            border-bottom: 1px solid var(--border);
            display: flex;
            align-items: center;
            justify-content: space-between;
        }

        .chat-title {
            font-size: 16px;
            font-weight: 500;
        }

        .model-badge {
            font-size: 12px;
            padding: 4px 12px;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 999px;
            color: var(--text-secondary);
        }

        .chat-messages {
            flex: 1;
            overflow-y: auto;
            padding: 24px;
        }

        .message {
            margin-bottom: 24px;
            animation: fadeIn 0.3s ease;
        }

        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(8px); }
            to { opacity: 1; transform: translateY(0); }
        }

        .message-header {
            display: flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 8px;
        }

        .avatar {
            width: 28px;
            height: 28px;
            border-radius: 6px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 14px;
            font-weight: 600;
        }

        .avatar.user {
            background: var(--user-bubble);
            color: white;
        }

        .avatar.ai {
            background: #6366f1;
            color: white;
        }

        .avatar.system {
            background: var(--warning);
            color: black;
        }

        .message-role {
            font-size: 13px;
            font-weight: 500;
            color: var(--text-secondary);
        }

        .message-content {
            background: var(--ai-bubble);
            padding: 16px 20px;
            border-radius: 12px;
            line-height: 1.6;
            font-size: 15px;
            max-width: 80%;
        }

        .message.user .message-content {
            background: var(--user-bubble);
            color: white;
            margin-left: auto;
        }

        .llm-chat .message-content {
            border-left: 3px solid #8b5cf6;
        }

        /* LLM-to-LLM Chat */
        .llm-indicator {
            font-size: 11px;
            padding: 2px 8px;
            background: rgba(99, 102, 241, 0.1);
            color: #8b5cf6;
            border-radius: 999px;
            margin-left: 8px;
        }

        /* Input Area */
        .chat-input-area {
            padding: 16px 24px;
            border-top: 1px solid var(--border);
            background: var(--surface);
        }

        .input-container {
            display: flex;
            gap: 12px;
            align-items: flex-end;
        }

        .chat-input {
            flex: 1;
            background: var(--bg);
            border: 1px solid var(--border);
            color: var(--text);
            padding: 14px 18px;
            border-radius: 12px;
            font-size: 15px;
            resize: none;
            max-height: 200px;
            line-height: 1.5;
        }

        .chat-input:focus {
            outline: none;
            border-color: var(--accent);
        }

        .send-btn {
            background: var(--accent);
            color: white;
            border: none;
            width: 48px;
            height: 48px;
            border-radius: 12px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: background 0.2s;
        }

        .send-btn:hover {
            background: var(--accent-hover);
        }

        .send-btn:disabled {
            background: var(--border);
            cursor: not-allowed;
        }

        /* Typing Indicator */
        .typing-indicator {
            display: flex;
            gap: 4px;
            padding: 16px 20px;
        }

        .typing-dot {
            width: 8px;
            height: 8px;
            background: var(--text-secondary);
            border-radius: 50%;
            animation: typingBounce 1.4s infinite;
        }

        .typing-dot:nth-child(2) { animation-delay: 0.2s; }
        .typing-dot:nth-child(3) { animation-delay: 0.4s; }

        @keyframes typingBounce {
            0%, 60%, 100% { transform: translateY(0); }
            30% { transform: translateY(-8px); }
        }

        /* Welcome Screen */
        .welcome {
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            height: 100%;
            text-align: center;
            padding: 24px;
        }

        .welcome-logo {
            width: 64px;
            height: 64px;
            background: linear-gradient(135deg, var(--accent), #8b5cf6);
            border-radius: 16px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 32px;
            font-weight: bold;
            margin-bottom: 24px;
        }

        .welcome h1 {
            font-size: 28px;
            margin-bottom: 12px;
        }

        .welcome p {
            color: var(--text-secondary);
            max-width: 500px;
            line-height: 1.6;
        }

        .quick-actions {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 12px;
            margin-top: 32px;
            max-width: 600px;
            width: 100%;
        }

        .quick-action {
            background: var(--surface);
            border: 1px solid var(--border);
            padding: 16px;
            border-radius: 12px;
            text-align: left;
            cursor: pointer;
            transition: all 0.2s;
        }

        .quick-action:hover {
            border-color: var(--accent);
            background: var(--surface-hover);
        }

        .quick-action-icon {
            font-size: 24px;
            margin-bottom: 8px;
        }

        .quick-action-title {
            font-size: 14px;
            font-weight: 500;
            margin-bottom: 4px;
        }

        .quick-action-desc {
            font-size: 12px;
            color: var(--text-secondary);
        }

        /* Scrollbar */
        ::-webkit-scrollbar { width: 6px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
        ::-webkit-scrollbar-thumb:hover { background: var(--text-secondary); }

        /* Responsive */
        @media (max-width: 768px) {
            .app {
                grid-template-columns: 1fr;
            }
            .sidebar {
                display: none;
            }
        }
    </style>
</head>
<body>
    <div class="app">
        <!-- Sidebar -->
        <aside class="sidebar">
            <div class="sidebar-header">
                <div class="logo">J</div>
                <div class="brand-text">Jebat Chat</div>
            </div>

            <button class="new-chat-btn" onclick="newChat()">
                <span>+</span> New Chat
            </button>

            <div class="mode-toggle">
                <button class="mode-btn active" data-mode="chat" onclick="switchMode('chat')">Chat</button>
                <button class="mode-btn" data-mode="llm" onclick="switchMode('llm')">LLM ↔ LLM</button>
            </div>

            <div class="conversations" id="conversations">
                <div class="conv-item active">New Chat</div>
            </div>

            <div class="settings-panel">
                <div class="settings-title">Configuration</div>
                
                <div class="setting-group">
                    <label class="setting-label">Primary Model</label>
                    <select class="setting-select" id="primaryModel">
                        <option value="ollama/qwen2.5:14b">Qwen2.5 14B (Local)</option>
                        <option value="ollama/gemma4:latest">Gemma 4 (Local)</option>
                        <option value="ollama/hermes3:latest">Hermes3 (Local)</option>
                        <option value="ollama/phi3:latest">Phi-3 (Local)</option>
                        <option value="ollama/llama3.1:8b">Llama 3.1 8B (Local)</option>
                        <option value="openai/gpt-4o">GPT-4o (BYOK)</option>
                        <option value="anthropic/claude-sonnet-4-20250514">Claude 4 (BYOK)</option>
                    </select>
                </div>

                <div class="setting-group" id="llm2Group" style="display: none;">
                    <label class="setting-label">Second Model (LLM Chat)</label>
                    <select class="setting-select" id="secondaryModel">
                        <option value="ollama/hermes3:latest">Hermes3 (Local)</option>
                        <option value="ollama/phi3:latest">Phi-3 (Local)</option>
                        <option value="openai/gpt-4o">GPT-4o (BYOK)</option>
                        <option value="anthropic/claude-sonnet-4-20250514">Claude 4 (BYOK)</option>
                    </select>
                </div>

                <div class="setting-group">
                    <label class="setting-label">API Provider</label>
                    <select class="setting-select" id="apiProvider" onchange="toggleBYOK()">
                        <option value="local">Local Ollama (Free)</option>
                        <option value="openai">OpenAI (BYOK)</option>
                        <option value="anthropic">Anthropic (BYOK)</option>
                    </select>
                </div>

                <div class="setting-group" id="byokGroup" style="display: none;">
                    <label class="setting-label">API Key</label>
                    <input type="password" class="setting-input byok-input" id="apiKey" placeholder="sk-...">
                </div>

                <div style="margin-top: 12px;">
                    <span class="status-badge">Ollama Connected</span>
                </div>
            </div>
        </aside>

        <!-- Main Chat -->
        <main class="main">
            <div class="chat-header">
                <div class="chat-title" id="chatTitle">New Chat</div>
                <div class="model-badge" id="modelBadge">Qwen2.5 14B</div>
            </div>

            <div class="chat-messages" id="chatMessages">
                <div class="welcome" id="welcomeScreen">
                    <div class="welcome-logo">J</div>
                    <h1>What can I help with?</h1>
                    <p>Jebat Chat with local LLMs, LLM-to-LLM conversations, and BYOK support.</p>
                    
                    <div class="quick-actions">
                        <div class="quick-action" onclick="sendQuickAction('Explain how LLMs work in simple terms')">
                            <div class="quick-action-icon">💡</div>
                            <div class="quick-action-title">Explain a concept</div>
                            <div class="quick-action-desc">Break down complex topics</div>
                        </div>
                        <div class="quick-action" onclick="sendQuickAction('Write a Python function to sort a list')">
                            <div class="quick-action-icon">💻</div>
                            <div class="quick-action-title">Write code</div>
                            <div class="quick-action-desc">Generate or debug code</div>
                        </div>
                        <div class="quick-action" onclick="sendQuickAction('Start a conversation between two AI models')">
                            <div class="quick-action-icon">🤖</div>
                            <div class="quick-action-title">LLM vs LLM</div>
                            <div class="quick-action-desc">Watch models debate</div>
                        </div>
                        <div class="quick-action" onclick="sendQuickAction('Analyze this code and suggest improvements')">
                            <div class="quick-action-icon">🔍</div>
                            <div class="quick-action-title">Analyze & Review</div>
                            <div class="quick-action-desc">Deep dive analysis</div>
                        </div>
                    </div>
                </div>
            </div>

            <div class="chat-input-area">
                <div class="input-container">
                    <textarea class="chat-input" id="chatInput" placeholder="Message Jebat..." rows="1" onkeydown="handleKeyDown(event)"></textarea>
                    <button class="send-btn" id="sendBtn" onclick="sendMessage()">
                        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>
                        </svg>
                    </button>
                </div>
            </div>
        </main>
    </div>

    <script>
        // State
        let currentMode = 'chat'; // 'chat' or 'llm'
        let conversations = [];
        let currentConvId = null;
        let isStreaming = false;
        
        const OLLAMA_URL = window.location.origin.includes('jebat.online') 
            ? 'http://<JEBAT_MODEL_HOST>:11434' 
            : 'http://<JEBAT_MODEL_HOST>:11434';

        // Initialize
        document.addEventListener('DOMContentLoaded', () => {
            newChat();
            loadModels();
        });

        async function loadModels() {
            try {
                const res = await fetch(`${OLLAMA_URL}/api/tags`);
                const data = await res.json();
                console.log('Available models:', data.models);
            } catch (e) {
                console.log('Ollama connection test:', e.message);
            }
        }

        function newChat() {
            const id = Date.now();
            conversations.push({
                id,
                title: 'New Chat',
                messages: [],
                mode: currentMode
            });
            currentConvId = id;
            renderConversations();
            renderMessages();
            document.getElementById('welcomeScreen').style.display = 'flex';
        }

        function switchMode(mode) {
            currentMode = mode;
            document.querySelectorAll('.mode-btn').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.mode === mode);
            });
            document.getElementById('llm2Group').style.display = mode === 'llm' ? 'block' : 'none';
            
            if (mode === 'llm') {
                document.getElementById('chatInput').placeholder = 'Start a topic for LLM discussion...';
            } else {
                document.getElementById('chatInput').placeholder = 'Message Jebat...';
            }
        }

        function toggleBYOK() {
            const provider = document.getElementById('apiProvider').value;
            document.getElementById('byokGroup').style.display = provider !== 'local' ? 'block' : 'none';
        }

        function renderConversations() {
            const container = document.getElementById('conversations');
            container.innerHTML = conversations.map(conv => `
                <div class="conv-item ${conv.id === currentConvId ? 'active' : ''}" onclick="loadConversation(${conv.id})">
                    ${conv.title}
                </div>
            `).join('');
        }

        function loadConversation(id) {
            currentConvId = id;
            const conv = conversations.find(c => c.id === id);
            renderConversations();
            renderMessages();
            document.getElementById('welcomeScreen').style.display = conv.messages.length === 0 ? 'flex' : 'none';
        }

        function renderMessages() {
            const container = document.getElementById('chatMessages');
            const conv = conversations.find(c => c.id === currentConvId);
            
            if (!conv || conv.messages.length === 0) {
                document.getElementById('welcomeScreen').style.display = 'flex';
                return;
            }
            
            document.getElementById('welcomeScreen').style.display = 'none';
            
            container.innerHTML = conv.messages.map(msg => `
                <div class="message ${msg.role} ${msg.isLLMChat ? 'llm-chat' : ''}">
                    <div class="message-header">
                        <div class="avatar ${msg.role}">${msg.role === 'user' ? 'U' : msg.role === 'system' ? '⚙' : 'AI'}</div>
                        <span class="message-role">${msg.role === 'user' ? 'You' : msg.model || 'Jebat'}</span>
                        ${msg.isLLMChat ? `<span class="llm-indicator">${msg.model1} → ${msg.model2}</span>` : ''}
                    </div>
                    <div class="message-content">${msg.content}</div>
                </div>
            `).join('');
            
            container.scrollTop = container.scrollHeight;
        }

        async function sendMessage() {
            const input = document.getElementById('chatInput');
            const message = input.value.trim();
            if (!message || isStreaming) return;

            input.value = '';
            input.style.height = 'auto';
            
            const conv = conversations.find(c => c.id === currentConvId);
            if (conv.messages.length === 0) {
                conv.title = message.substring(0, 40) + (message.length > 40 ? '...' : '');
                renderConversations();
            }

            // Add user message
            conv.messages.push({ role: 'user', content: message });
            renderMessages();

            if (currentMode === 'llm') {
                await sendLLMToLLMChat(message, conv);
            } else {
                await sendNormalChat(message, conv);
            }
        }

        async function sendNormalChat(message, conv) {
            showTyping();
            isStreaming = true;
            updateSendButton(false);

            try {
                const model = document.getElementById('primaryModel').value;
                const provider = document.getElementById('apiProvider').value;
                
                let response;
                
                if (provider === 'local') {
                    response = await callOllama(model, message, conv);
                } else {
                    response = await callBYOK(provider, message, conv);
                }

                conv.messages.push({
                    role: 'assistant',
                    content: response,
                    model: model.split('/')[1] || model
                });
                
                renderMessages();
            } catch (error) {
                conv.messages.push({
                    role: 'system',
                    content: `Error: ${error.message}`
                });
                renderMessages();
            } finally {
                hideTyping();
                isStreaming = false;
                updateSendButton(true);
            }
        }

        async function sendLLMToLLMChat(topic, conv) {
            showTyping();
            isStreaming = true;
            updateSendButton(false);

            const model1 = document.getElementById('primaryModel').value;
            const model2 = document.getElementById('secondaryModel').value;
            
            try {
                // LLM 1 speaks first
                const prompt1 = `Another AI wants to discuss: "${topic}". Share your thoughts (keep it concise, 2-3 sentences).`;
                const response1 = await callOllama(model1, prompt1, conv);
                
                conv.messages.push({
                    role: 'assistant',
                    content: response1,
                    model: model1.split('/')[1],
                    isLLMChat: true,
                    model1: model1.split('/')[1],
                    model2: model2.split('/')[1]
                });
                
                renderMessages();
                await sleep(500);
                
                // LLM 2 responds
                const prompt2 = `Model A said: "${response1}". What's your perspective? (keep it concise, 2-3 sentences)`;
                const response2 = await callOllama(model2, prompt2, conv);
                
                conv.messages.push({
                    role: 'assistant',
                    content: response2,
                    model: model2.split('/')[1],
                    isLLMChat: true,
                    model1: model1.split('/')[1],
                    model2: model2.split('/')[1]
                });
                
                renderMessages();
                await sleep(500);
                
                // LLM 1 final response
                const prompt3 = `Model B responded: "${response2}". Any counterpoints? (keep it brief)`;
                const response3 = await callOllama(model1, prompt3, conv);
                
                conv.messages.push({
                    role: 'assistant',
                    content: response3,
                    model: model1.split('/')[1],
                    isLLMChat: true,
                    model1: model1.split('/')[1],
                    model2: model2.split('/')[1]
                });
                
                renderMessages();
            } catch (error) {
                conv.messages.push({
                    role: 'system',
                    content: `LLM Chat Error: ${error.message}`
                });
                renderMessages();
            } finally {
                hideTyping();
                isStreaming = false;
                updateSendButton(true);
            }
        }

        async function callOllama(model, message, conv) {
            const modelName = model.includes('/') ? model.split('/')[1] : model;
            
            const res = await fetch(`${OLLAMA_URL}/api/chat`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    model: modelName,
                    messages: [
                        { role: 'system', content: 'You are Jebat Agent, a helpful AI assistant. Be concise and direct.' },
                        ...conv.messages.filter(m => m.role !== 'system').map(m => ({ role: m.role, content: m.content }))
                    ],
                    stream: false
                })
            });

            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            
            const data = await res.json();
            return data.message?.content || 'No response';
        }

        async function callBYOK(provider, message, conv) {
            const apiKey = document.getElementById('apiKey').value;
            if (!apiKey) throw new Error('API key required');

            if (provider === 'openai') {
                const res = await fetch('https://api.openai.com/v1/chat/completions', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'Authorization': `Bearer ${apiKey}`
                    },
                    body: JSON.stringify({
                        model: 'gpt-4o',
                        messages: [
                            { role: 'system', content: 'You are Jebat Agent, a helpful AI assistant.' },
                            ...conv.messages.filter(m => m.role !== 'system').map(m => ({ role: m.role, content: m.content }))
                        ]
                    })
                });
                const data = await res.json();
                return data.choices[0]?.message?.content || 'No response';
            }
            
            throw new Error('Provider not implemented');
        }

        function showTyping() {
            const container = document.getElementById('chatMessages');
            const typing = document.createElement('div');
            typing.className = 'message';
            typing.id = 'typingIndicator';
            typing.innerHTML = `
                <div class="message-header">
                    <div class="avatar ai">AI</div>
                    <span class="message-role">Thinking...</span>
                </div>
                <div class="message-content">
                    <div class="typing-indicator">
                        <div class="typing-dot"></div>
                        <div class="typing-dot"></div>
                        <div class="typing-dot"></div>
                    </div>
                </div>
            `;
            container.appendChild(typing);
            container.scrollTop = container.scrollHeight;
        }

        function hideTyping() {
            const typing = document.getElementById('typingIndicator');
            if (typing) typing.remove();
        }

        function updateSendButton(enabled) {
            document.getElementById('sendBtn').disabled = !enabled;
        }

        function handleKeyDown(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        }

        function sendQuickAction(text) {
            document.getElementById('chatInput').value = text;
            sendMessage();
        }

        function sleep(ms) {
            return new Promise(resolve => setTimeout(resolve, ms));
        }

        // Auto-resize textarea
        document.getElementById('chatInput').addEventListener('input', function() {
            this.style.height = 'auto';
            this.style.height = Math.min(this.scrollHeight, 200) + 'px';
        });
    </script>
</body>
</html>
"""



def _setup_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JEBATCore Setup Guide</title>
<style>
:root{--bg:#06090b;--bg2:#10161a;--panel:#11181c;--line:#263138;--text:#e6ecef;--muted:#8a9aa2;--accent:#ff5f57}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,sans-serif;background:radial-gradient(circle at top left,rgba(255,95,87,.12),transparent 22%),linear-gradient(180deg,var(--bg),var(--bg2));color:var(--text);min-height:100vh}
.shell{max-width:1200px;margin:0 auto;padding:24px}.top,.hero,.panel{background:rgba(15,20,24,.88);border:1px solid var(--line);border-radius:22px}.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:18px 22px}
.nav{display:flex;gap:10px;flex-wrap:wrap}.nav a{padding:10px 14px;border:1px solid var(--line);border-radius:999px;color:var(--text);text-decoration:none;background:rgba(255,255,255,.03)}.hero{padding:24px;margin:22px 0}.hero h1{font-size:40px;margin:10px 0 14px}.hero p,.panel li,.panel span{color:var(--muted);line-height:1.7}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.panel{padding:22px}.panel ul{list-style:none;display:grid;gap:12px}.panel li{padding:14px 16px;border:1px solid rgba(255,255,255,.06);border-radius:14px;background:rgba(255,255,255,.02)}.panel strong{display:block;color:var(--text)}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="shell">
<header class="top"><div><small style="display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.14em;font-size:11px">Operator guide</small><h2>Setup</h2></div><nav class="nav"><a href="/webui/">Overview</a><a href="/webui/channels">Channels</a><a href="/webui/workstation">Workstation</a><a href="/webui/control">Control</a></nav></header>
<section class="hero"><small style="color:#ffb4a4;letter-spacing:.14em;text-transform:uppercase;font-size:11px">Easy setup</small><h1>Connect channels and workstations in one pass.</h1><p>Use this page when you need the shortest path to a working Telegram bot, WhatsApp integration, Discord/Slack channel, or an operator workstation entry.</p></section>
<section class="grid">
<article class="panel"><h3>Channels</h3><ul><li><strong>Telegram</strong><span>Needs `bot_token` from `@BotFather`.</span></li><li><strong>WhatsApp</strong><span>Needs `phone_number_id`, `access_token`, `verify_token` from Meta.</span></li><li><strong>Discord</strong><span>Needs `bot_token`, `guild_id`.</span></li><li><strong>Slack</strong><span>Needs `bot_token`, `app_token`.</span></li></ul></article>
<article class="panel"><h3>Workstations</h3><ul><li><strong>CLI</strong><span>`~/.local/bin/jebat-cli`</span></li><li><strong>OpenClaw</strong><span>`~/.openclaw`</span></li><li><strong>VS Code</strong><span>`~/.config/Code/User`</span></li><li><strong>VPS</strong><span>`jebat.online` or your SSH host</span></li></ul></article>
</section>
</div>
</body>
</html>"""
