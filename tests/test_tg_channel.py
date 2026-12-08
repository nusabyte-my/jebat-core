"""Telegram channel tests: pairing gate, code consumption, refusal posture.

Isolated via WARKAH_TG_PAIR_FILE -> temp path (never the operator's real
~/.warkah/tg-pair.json). Sends are not tested against the network: the
token is unset, so _api returns a local error — that IS the contract.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_PAIR = Path(tempfile.mkdtemp(prefix="tg-ch-test-")) / "tg-pair.json"
os.environ["WARKAH_TG_PAIR_FILE"] = str(_PAIR)
os.environ.pop("WARKAH_TG_TOKEN", None)

from jebat.harness.tg_channel import TelegramChannel  # noqa: E402


def _reset(state: dict | None = None) -> None:
    """Each test owns its pair-file state (sorted order otherwise leaks)."""
    if state is None:
        _PAIR.unlink(missing_ok=True)
    else:
        _PAIR.write_text(json.dumps(state))

def _ch() -> TelegramChannel:
    return TelegramChannel(pair_file=_PAIR)


def test_unpaired_refuses_with_instruction():
    _reset()
    ch = _ch()
    r = ch.gate_inbound(12345, "run a mission")
    assert r["action"] == "refuse"
    assert "not paired" in r["reply"]
    assert "tg-pair" in r["reply"]


def test_pair_code_roundtrip():
    _reset()
    ch = _ch()
    minted = ch.mint_pair_code()
    code = minted["code"]
    assert len(code) == 6
    # wrong code refused
    r = ch.gate_inbound(999, f"/start wrongcode")
    assert r["action"] == "refuse"
    # right code pairs the chat
    r = ch.gate_inbound(999, f"/start {code}")
    assert r["action"] == "paired", r
    # pairing persisted
    rec = json.loads(_PAIR.read_text())
    assert rec["admin"] == "999"
    assert "pending_code" not in rec
    assert rec.get("paired_at")


def test_admin_instruction_runs():
    _reset({"admin": "999", "paired_at": "x"})
    ch = _ch()
    r = ch.gate_inbound(999, "verify the ledger chain")
    assert r["action"] == "run"
    assert r["initiator"] == "channel"
    assert r["task"] == "verify the ledger chain"
    assert r["chat_id"] == "999"


def _unused_admin():
    _PAIR.write_text(json.dumps({"admin": "999", "paired_at": "x"}))
    ch = _ch()
    r = ch.gate_inbound(999, "verify the ledger chain")
    assert r["action"] == "run"
    assert r["initiator"] == "channel"
    assert r["task"] == "verify the ledger chain"
    assert r["chat_id"] == "999"


def test_non_admin_refused_zero_disclosure():
    _reset({"admin": "999"})
    ch = _ch()
    r = ch.gate_inbound(12345, "delete everything")
    assert r["action"] == "refuse"
    assert r["reply"] == "Not authorized."


def _unused_nonadmin():
    _PAIR.write_text(json.dumps({"admin": "999"}))
    ch = _ch()
    r = ch.gate_inbound(12345, "delete everything")
    assert r["action"] == "refuse"
    assert r["reply"] == "Not authorized."


def test_unknown_command_and_limits():
    _reset({"admin": "999"})
    ch = _ch()
    assert ch.gate_inbound(999, "/launch")["action"] == "refuse"
    assert ch.gate_inbound(999, "")["action"] == "refuse"
    assert ch.gate_inbound(999, "x" * 501)["action"] == "refuse"


def _unknowns():
    _PAIR.write_text(json.dumps({"admin": "999"}))
    ch = _ch()
    assert ch.gate_inbound(999, "/launch")[ "action"] == "refuse"
    assert ch.gate_inbound(999, "")["action"] == "refuse"
    assert ch.gate_inbound(999, "x" * 501)["action"] == "refuse"


def test_status_shape():
    _reset()
    ch = _ch()
    st = ch.status()
    assert st["telegram"] == "unpaired"
    ch.mint_pair_code()
    assert ch.status()["telegram"] == "pending"
    _reset({"admin": "999", "paired_at": "y"})
    st = ch.status()
    assert st["telegram"] == "paired"
    assert st["admin_chat"] != "999"
    assert st["paired_at"] == "y"


def _status_old():
    _PAIR.unlink(missing_ok=True)
    ch = _ch()
    st = ch.status()
    assert st["telegram"] == "unpaired"
    ch.mint_pair_code()
    assert ch.status()["telegram"] == "pending"
    _PAIR.write_text(json.dumps({"admin": "999", "paired_at": "y"}))
    st = ch.status()
    assert st["telegram"] == "paired" and st["admin_chat"].endswith("…999") is False  # masked
    assert st["paired_at"] == "y"


def test_send_without_token_local_error():
    _reset({"admin": "999"})
    ch = _ch()
    r = ch.send(999, "hello")
    assert r["ok"] is False and "TOKEN" in r.get("error", "")


def test_repair_keeps_admin():
    # minting a NEW code keeps the existing admin (re-pair flow)
    _PAIR.write_text(json.dumps({"admin": "999", "paired_at": "y"}))
    ch = _ch()
    minted = ch.mint_pair_code()
    rec = json.loads(_PAIR.read_text())
    assert rec["admin"] == "999" and rec["pending_code"] == minted["code"]


def test_expired_code_refused_and_cleared():
    # a minted code older than PAIR_EXPIRY_S is refused and cleared
    _reset({"pending_code": "abc123", "created": "2000-01-01T00:00:00"})
    ch = _ch()
    r = ch.consume_pair_code(999, "/start abc123")
    assert r["action"] == "refuse"
    assert "expired" in r["reply"]
    rec = json.loads(_PAIR.read_text())
    assert "pending_code" not in rec


def test_fresh_code_still_pairs():
    _reset()
    ch = _ch()
    minted = ch.mint_pair_code()
    code = minted["code"]
    r = ch.consume_pair_code(999, f"/start {code}")
    assert r["action"] == "paired", r
    assert json.loads(_PAIR.read_text())["admin"] == "999"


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
