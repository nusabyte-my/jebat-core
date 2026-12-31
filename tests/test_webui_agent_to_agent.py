"""Agent-to-agent setting + handoff route contract tests."""

import pytest

from jebat.services.webui import webui_server as webui


@pytest.mark.asyncio
async def test_agent_to_agent_settings_roundtrip(monkeypatch):
    async def ensure_state():
        return None

    monkeypatch.setattr(webui, "_ensure_connection_state", ensure_state)
    monkeypatch.setattr(webui, "_persist_agent_to_agent", lambda: None)
    monkeypatch.setattr(webui, "AGENT_TO_AGENT_SETTINGS", {
        "enabled": False, "harness": "jebat", "peer_agent_profile_id": None, "max_rounds": 1,
    })

    payload = await webui.get_agent_to_agent_settings()
    assert payload["enabled"] is False
    ids = {item["id"] for item in payload["harnesses"]}
    assert {"jebat", "hermes", "openclaw", "deepseek", "muse"} <= ids

    updated = await webui.update_agent_to_agent_settings(
        webui.AgentToAgentSettingsRequest(enabled=True, harness="openclaw", max_rounds=2)
    )
    assert updated["enabled"] is True
    assert updated["harness"] == "openclaw"
    assert updated["max_rounds"] == 2


@pytest.mark.asyncio
async def test_agent_to_agent_handoff_queries_peer(monkeypatch):
    async def ensure_state():
        return None

    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return "HANDOFF @Reviewer: check the release notes", "llamacpp", type("Cfg", (), {"model": "m"})()
        return "Peer review complete", "llamacpp", type("Cfg", (), {"model": "m"})()

    monkeypatch.setattr(webui, "_ensure_connection_state", ensure_state)
    monkeypatch.setattr(webui, "_persist_conversations", lambda: None)
    monkeypatch.setattr("jebat.llm.generate_chat_reply", fake_generate)
    monkeypatch.setattr(webui, "RUNTIME_OVERRIDES", {"provider": "llamacpp", "model": "m"})
    monkeypatch.setattr(webui, "CHAT_CONVERSATIONS", {})
    monkeypatch.setattr(webui, "AGENT_PROFILES", {
        "p1": {"id": "p1", "user_id": "webui", "name": "Author", "agent_type": "conversational", "description": ""},
        "p2": {"id": "p2", "user_id": "webui", "name": "Reviewer", "agent_type": "analytical", "description": "Review things"},
    })
    monkeypatch.setattr(webui, "AGENT_TO_AGENT_SETTINGS", {
        "enabled": True, "harness": "jebat", "peer_agent_profile_id": None, "max_rounds": 1,
    })

    result = await webui.chat(webui.ChatMessage(
        user_id="webui", message="Ship it", agent_profile_id="p1",
        agent_to_agent=True, harness="jebat",
    ))

    assert result["success"] is True
    assert "Peer review complete" in result["response"]
    assert len(calls) == 2
    assert "HANDOFF" in calls[0]["system_prompt_override"]
    assert calls[1]["prompt"] == "check the release notes"
    assert "Reviewer" in calls[1]["system_prompt_override"]


@pytest.mark.asyncio
async def test_external_harness_reply_and_auto_peer(monkeypatch):
    calls = []

    async def fake_harness(harness_id, prompt, timeout=180.0):
        calls.append((harness_id, prompt))
        return "Hermes peer answer"

    async def fake_generate(**kwargs):
        return "HANDOFF @auto: audit the security findings", "llamacpp", type("Cfg", (), {"model": "m"})()

    monkeypatch.setattr(webui, "_harness_available", lambda spec: True)
    monkeypatch.setattr(webui, "_run_harness_prompt", fake_harness)
    monkeypatch.setattr("jebat.llm.generate_chat_reply", fake_generate)
    monkeypatch.setattr(webui, "RUNTIME_OVERRIDES", {"provider": "llamacpp", "model": "m"})
    monkeypatch.setattr(webui, "AGENT_PROFILES", {
        "p1": {"id": "p1", "user_id": "webui", "name": "Author", "agent_type": "conversational", "description": ""},
        "p2": {"id": "p2", "user_id": "webui", "name": "Sec Auditor", "agent_type": "analytical",
               "description": "security audit", "capabilities": ["security", "audit"]},
    })
    result = await webui._run_a2a_handoffs(
        response_text="HANDOFF @auto: audit the security findings",
        message=webui.ChatMessage(user_id="webui", message="go", agent_to_agent=True, harness="hermes"),
        user_id="webui", primary_profile_id="p1",
        config={"enabled": True, "harness": "hermes", "max_rounds": 1},
    )
    assert "Hermes peer answer" in result
    assert calls and calls[0][0] == "hermes"
    assert "Sec Auditor" in result
