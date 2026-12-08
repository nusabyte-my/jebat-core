"""Authorized assessment: a signed scope record, and the gate that enforces it.

Active security testing (a port scan that touches a real host, a request sent
to a live service) is only allowed inside a scope a person signed. This module
is that contract:

- `Scope` is one authorization: who owns the asset, what may be tested, which
  methods are allowed, the window, the rate limit, exclusions, an emergency
  contact and an expiry.
- `create_scope` signs it with this machine's E2EE identity (Ed25519) and
  writes it to `~/.jebat/scopes/<id>.json`. `load_scope` verifies the
  signature and the window before returning it -- an unsigned, edited,
  expired or not-yet-valid record is refused by name.
- `require_scope(target, method)` is the one gate every active tool calls
  before it touches the network: the target must match the record (host
  exactly, or a subdomain of it), the method must be allowed, the window must
  be open, and the target must not be excluded. Deny by default.

The scope gate answers "may this run at all"; it does not replace the target
validation each tool already does (SSRF checks, private ranges).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

METHODS = ("passive", "active", "intrusive")
WINDOW_MAX_S = 30 * 24 * 3600


class ScopeRefused(Exception):
    """The action is not covered by a signed, open scope. Names why."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


@dataclass
class Scope:
    id: str
    owner: str
    asset: str                      # the host or domain authorized, e.g. "jebat.online"
    methods: tuple = ("passive",)
    not_before: float = 0.0
    not_after: float = 0.0
    rate_limit: str = ""            # e.g. "5 req/s", free text the tool reads
    exclusions: tuple = ()          # hosts/paths explicitly out
    emergency_contact: str = ""
    note: str = ""
    signed_by: str = ""             # base64 Ed25519 public key of this machine
    signature: str = ""             # base64 over the canonical record
    created_at: float = field(default_factory=time.time)

    def unsigned(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("signature")
        return d

    def canonical(self) -> bytes:
        """The bytes signed: sorted keys, no signature, compact JSON."""
        return json.dumps(self.unsigned(), sort_keys=True, separators=(",", ":")).encode()

    def digest(self) -> str:
        return hashlib.sha256(self.canonical()).hexdigest()

    def covers(self, target: str, method: str = "passive", now: Optional[float] = None) -> Optional[str]:
        """None when the scope covers this target and method, else why not."""
        now = time.time() if now is None else now
        if method not in METHODS:
            return f"unknown method {method!r} (have: {', '.join(METHODS)})"
        if method not in self.methods:
            return f"method {method!r} is not allowed by scope {self.id} (allows: {', '.join(self.methods)})"
        if now < self.not_before:
            return f"scope {self.id} is not valid before {time.strftime('%Y-%m-%d %H:%M', time.localtime(self.not_before))}"
        if now > self.not_after:
            return f"scope {self.id} expired at {time.strftime('%Y-%m-%d %H:%M', time.localtime(self.not_after))}"
        host = _host(target)
        if not host:
            return f"not a target: {target!r}"
        if not (host == self.asset or host.endswith("." + self.asset)):
            return f"{host} is not covered by scope {self.id} (asset: {self.asset})"
        for excluded in self.exclusions:
            excluded = str(excluded).strip()
            if excluded and (host == excluded or host.endswith("." + excluded)):
                return f"{host} is excluded by scope {self.id}"
        return None


def _host(target: str) -> str:
    t = (target or "").strip()
    if "://" not in t:
        t = "https://" + t
    try:
        return (urlparse(t).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def scopes_dir() -> Path:
    return Path.home() / ".jebat" / "scopes"


SCOPE_KEY = Path.home() / ".jebat" / "scope-signing.key"


def _identity():
    """This machine's scope-signing identity: an Ed25519 key, minted once and kept 0600.

    Separate from every provider credential on purpose: it only says "this
    machine authorized this", and losing it only means old scopes stop
    verifying.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if SCOPE_KEY.exists():
        key = serialization.load_pem_private_key(SCOPE_KEY.read_bytes(), password=None)
        return key
    key = Ed25519PrivateKey.generate()
    SCOPE_KEY.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    SCOPE_KEY.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    SCOPE_KEY.chmod(0o600)
    return key


def _public(key) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _sign(key, data: bytes) -> bytes:
    return key.sign(data)


def _verify(pub: bytes, data: bytes, signature: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(signature, data)
        return True
    except (InvalidSignature, ValueError):
        return False


def create_scope(
    asset: str,
    owner: str,
    methods: tuple = ("passive",),
    hours: float = 24,
    rate_limit: str = "",
    exclusions: tuple = (),
    emergency_contact: str = "",
    note: str = "",
) -> Scope:
    """Sign and store a scope for [asset], valid now for [hours] (at most 30 days)."""
    import base64

    host = _host(asset)
    if not host:
        raise ValueError(f"not an asset: {asset!r}")
    bad = [m for m in methods if m not in METHODS]
    if bad:
        raise ValueError(f"unknown method(s): {', '.join(bad)} (have: {', '.join(METHODS)})")
    window = min(max(float(hours), 1 / 60), WINDOW_MAX_S / 3600)
    identity = _identity()
    scope = Scope(
        id=uuid.uuid4().hex[:16],
        owner=owner.strip(),
        asset=host,
        methods=tuple(methods),
        not_before=time.time(),
        not_after=time.time() + window * 3600,
        rate_limit=rate_limit,
        exclusions=tuple(exclusions),
        emergency_contact=emergency_contact,
        note=note,
        signed_by=base64.b64encode(_public(identity)).decode(),
    )
    scope.signature = base64.b64encode(_sign(identity, scope.canonical())).decode()
    path = scopes_dir() / f"{scope.id}.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(asdict(scope), indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)
    return scope


def _scope_from_dict(data: dict[str, Any]) -> Scope:
    kept = {k: v for k, v in data.items() if k in Scope.__dataclass_fields__}
    for key in ("methods", "exclusions"):
        if key in kept:
            kept[key] = tuple(kept[key])
    return Scope(**kept)


def load_scope(scope_id: str) -> Scope:
    """Read and verify one stored scope. Raises ScopeRefused for anything not provable."""
    import base64

    path = scopes_dir() / f"{scope_id}.json"
    try:
        scope = _scope_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise ScopeRefused(f"no scope {scope_id} (harness sec scope new ... creates one)") from None
    except (OSError, ValueError) as e:
        raise ScopeRefused(f"scope {scope_id} cannot be read ({type(e).__name__})") from e
    if not scope.signed_by or not scope.signature:
        raise ScopeRefused(f"scope {scope_id} is unsigned")
    try:
        ok = _verify(base64.b64decode(scope.signed_by), scope.canonical(), base64.b64decode(scope.signature))
    except ValueError:
        ok = False
    if not ok:
        raise ScopeRefused(f"scope {scope_id}'s signature does not match its content (edited?)")
    return scope


def require_scope(target: str, method: str = "passive", scope_id: str = "") -> Scope:
    """The open scope that authorizes [target] for [method], or ScopeRefused.

    With [scope_id] only that record is considered; otherwise every stored
    scope is tried and the first one that covers the target is used.
    """
    if scope_id:
        candidates = [scope_id]
    else:
        try:
            candidates = sorted(p.stem for p in scopes_dir().glob("*.json"))
        except OSError:
            candidates = []
    if not candidates:
        raise ScopeRefused(
            f"no signed scope authorizes {target!r}; create one first "
            f"(harness sec scope new --asset {_host(target) or target} --owner <name>)"
        )
    reasons = []
    for candidate in candidates:
        try:
            scope = load_scope(candidate)
        except ScopeRefused as e:
            reasons.append(str(e))
            continue
        why = scope.covers(target, method)
        if why is None:
            return scope
        reasons.append(why)
    raise ScopeRefused(reasons[0] if len(reasons) == 1 else "; ".join(reasons[:3]))


def list_scopes(now: Optional[float] = None) -> list[dict[str, Any]]:
    """Every stored scope with a one-word state: open, expired, not-yet, or invalid."""
    now = time.time() if now is None else now
    out = []
    try:
        paths = sorted(scopes_dir().glob("*.json"))
    except OSError:
        paths = []
    for path in paths:
        try:
            scope = load_scope(path.stem)
            state = "open" if scope.not_before <= now <= scope.not_after else (
                "expired" if now > scope.not_after else "not-yet")
            out.append({"id": scope.id, "asset": scope.asset, "owner": scope.owner,
                        "methods": list(scope.methods), "state": state,
                        "not_after": scope.not_after})
        except ScopeRefused as e:
            out.append({"id": path.stem, "state": "invalid", "why": e.why})
    return out


def revoke_scope(scope_id: str) -> bool:
    """Delete a scope: from now on it authorizes nothing."""
    path = scopes_dir() / f"{scope_id}.json"
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


__all__ = [
    "METHODS", "Scope", "ScopeRefused", "create_scope", "list_scopes",
    "load_scope", "require_scope", "revoke_scope", "scopes_dir",
]
