"""Redaction for anything that leaves a tool call: logs, cards, history.

One helper, applied at the sinks rather than remembered at every call site:

- ``redact(text)``: every secret-looking string replaced by a short prefix and
  ``…redacted``, keeping the shape (``sk-ant…redacted``) so a person can tell
  which key it was without reading it.
- ``redact_value(value)``: the same, recursively, for the dicts tool arguments
  and results are made of.

The patterns are deliberately broad and named: an over-redacted log line is a
minor annoyance, a leaked key is not.
"""

from __future__ import annotations

import re
from typing import Any

# Each pattern is (name, regex); the match keeps its first 6 characters.
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
    ("anthropic", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}")),
    ("github", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("aws", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("google", re.compile(r"\bAIza[A-Za-z0-9_-]{30,}")),
    ("slack", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("stripe", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    # NAME=value assignments of anything that reads as a secret, in .env text.
    ("env", re.compile(r"(?im)^([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*)\s*=\s*\S+")),
)

REDACTED = "…redacted"
KEEP = 6


def _replace(match: re.Match[str]) -> str:
    text = match.group(0)
    if "\n" in text:  # a whole private key block
        return "-----BEGIN PRIVATE KEY-----" + REDACTED + "-----END PRIVATE KEY-----"
    if match.lastindex:  # NAME=value form: keep the name
        return f"{match.group(1)}=<{REDACTED}>"
    return text[:KEEP] + REDACTED


def redact(text: str) -> str:
    """Every secret-looking string in [text] replaced, shape kept."""
    if not text:
        return text
    for _name, pattern in PATTERNS:
        text = pattern.sub(_replace, text)
    return text


def redact_value(value: Any) -> Any:
    """The same, recursively, through dicts, lists and tuples."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(k)): redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redact_value(v) for v in value)
    return value


__all__ = ["PATTERNS", "REDACTED", "redact", "redact_value"]
