"""Machine-readable output helpers for the CLI.

2027 trend: a CLI's next user is an agent. `--json` turns the answer into an
API: one line on stdout, nothing on stderr, fixed error codes, and a `fix`
field naming the exact next command.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict


def emit(payload: Dict[str, Any], *, as_json: bool) -> int:
    """Print *payload* as pretty JSON when *as_json*, else nothing.

    Returns the exit code: 0 on success, 2 for an error object.
    """
    if not as_json:
        return 0
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(line + "\n")
    sys.stdout.flush()
    return 0 if payload.get("ok") else 2


def error(code: str, message: str, fix: str | None = None) -> Dict[str, Any]:
    """The error shape every --json command uses."""
    payload: Dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if fix:
        payload["error"]["fix"] = fix
    return payload
