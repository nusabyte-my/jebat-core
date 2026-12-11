"""Bots: SOUL/MEMORY files, schedules, triggers and intake queue."""

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JEBAT_WORKBENCH_HOME", str(tmp_path / "wb"))
    return tmp_path


def test_create_writes_soul_and_memory(home):
    from jebat.workbench import bots

    bot = bots.create("Review Bot")
    assert bot["slug"] == "review-bot"
    assert "Review Bot" in bot["soul"]
    assert (home / "wb" / "bots" / "review-bot" / "SOUL.md").is_file()
    with pytest.raises(bots.BotError):
        bots.create("Review Bot")


def test_remember_appends_and_feeds_prompt(home):
    from jebat.workbench import bots

    bots.create("Ops Bot")
    bots.remember("ops-bot", "restart nginx after vhost edits")
    assert "restart nginx" in bots.system_prompt("ops-bot")
    assert "extra context" in bots.system_prompt("ops-bot", extra="extra context")
    with pytest.raises(bots.BotError):
        bots.remember("ops-bot", "  ")


def test_schedule_due_and_mark_ran(home):
    from jebat.workbench import bots

    bots.create("Sched Bot")
    bots.set_schedule("sched-bot", "1h", "check the queue")
    config = bots.load("sched-bot")["schedule"]
    assert config["every"] == "1h"
    # force it due
    from jebat.workbench.bots import _bot_dir, _config, _save_config

    raw = _config("sched-bot")
    raw["schedule"]["next_at"] = 0
    _save_config("sched-bot", raw)
    assert [b["slug"] for b in bots.due_scheduled()] == ["sched-bot"]
    bots.mark_ran("sched-bot")
    assert bots.due_scheduled() == []
    with pytest.raises(bots.BotError):
        bots.set_schedule("sched-bot", "7m", "x")


def test_triggers_and_intake(home):
    from jebat.workbench import bots

    bots.create("Slack Bot")
    assert bots.intake("slack-bot", "slack", "app_mention", {})["queued"] == 0
    bots.add_trigger("slack-bot", "slack", "app_mention", "answer it")
    assert bots.intake("slack-bot", "slack", "app_mention", {"text": "hi"})["queued"] == 1
    items = bots.drain("slack-bot")
    assert items[0]["event"] == "app_mention"
    assert bots.drain("slack-bot") == []
    with pytest.raises(bots.BotError):
        bots.add_trigger("slack-bot", "carrier-pigeon", "*")


def test_run_due_executes_and_reschedules(home):
    from jebat.workbench import bots
    from jebat.workbench.bots import _config, _save_config

    bots.create("Auto Bot")
    bots.set_schedule("auto-bot", "15m", "triage the queue")
    raw = _config("auto-bot")
    raw["schedule"]["next_at"] = 0
    _save_config("auto-bot", raw)

    prompts = []
    outcomes = bots.run_due(lambda p: (prompts.append(p), "nothing pending")[1])
    assert outcomes[0]["status"] == "completed"
    assert "# Auto Bot" in prompts[0] and "triage the queue" in prompts[0]
    assert "nothing pending" in bots.load("auto-bot")["memory"]
    assert bots.due_scheduled() == []


def test_run_due_isolates_a_failing_bot(home):
    from jebat.workbench import bots
    from jebat.workbench.bots import _config, _save_config

    bots.create("Bad Bot")
    bots.set_schedule("bad-bot", "1h", "go")
    raw = _config("bad-bot")
    raw["schedule"]["next_at"] = 0
    _save_config("bad-bot", raw)

    def boom(_prompt):
        raise RuntimeError("model down")

    outcomes = bots.run_due(boom)
    assert outcomes[0]["status"] == "failed"
    assert "model down" in outcomes[0]["error"]
    assert bots.due_scheduled() == []  # still rescheduled, no hot loop


def test_work_drains_the_queue(home):
    from jebat.workbench import bots

    bots.create("Slack Bot")
    bots.add_trigger("slack-bot", "slack", "app_mention", "answer it")
    bots.intake("slack-bot", "slack", "app_mention", {"text": "hi"})
    outcomes = bots.work("slack-bot", lambda p: "answered: " + p[-60:])
    assert outcomes[0]["status"] == "completed"
    assert bots.drain("slack-bot") == []
