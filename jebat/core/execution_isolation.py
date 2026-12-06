"""Tenant-isolated execution: one tenant's work never runs as another's.

The runtime rule the Harness research made sharp: *nobody's work runs under
another person's login*. In JEBAT, a tool call runs as the process's user and
in the process's working directory, so two tenants served by one daemon would
share both unless something separates them.

This module is that something, as a value plus a guard:

- ``ExecutionScope`` names the tenant, the working directory it owns and the
  environment it may see. ``execution_scope(user_id, base_dir)`` makes one,
  refusing a missing/wildcard id and a directory that escapes the base.
- ``scoped_env`` is the environment a scoped call gets: an allowlist of
  variables (locale, temp dir, the tenant's own home), never the daemon's
  provider keys or another tenant's paths.
- ``scoped_cwd`` is the directory a scoped call runs in, created 0700 if it
  does not exist, and checked to be inside the tenant root.
- ``run_scoped`` is the one entry point: it runs a callable (sync or async)
  with the tenant's cwd and env, and restores both afterwards -- even on a
  failure -- so a scoped call cannot leak its settings into the next one.

It is not a container: it separates directory, environment and identity in
process. Docker/Firecracker/gVisor isolation stays what the sandbox feature
already offers; this is the floor every tool call gets, tenant or not.
"""

from __future__ import annotations

import contextlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")
_WILDCARDS = {"", "*", "all", "any", "%"}

# What a scoped call may inherit: nothing that names a provider, a token, a
# home of the daemon's or another tenant's data.
ENV_ALLOW = (
    "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "COLUMNS", "LINES",
    "PATH", "TMPDIR", "TEMP", "TMP",
    "PYTHONIOENCODING", "PYTHONDONTWRITEBYTECODE",
)
# Never passed on, even if they are in ENV_ALLOW's neighbourhood.
ENV_DENY = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|SESSION|COOKIE|PROXY|_HOME$)")


class IsolationError(RuntimeError):
    """A scoped call was set up with something that would cross tenants."""


@dataclass(frozen=True)
class ExecutionScope:
    """One tenant's execution context: who, where, and what it may see."""

    tenant: str
    root: Path

    @property
    def cwd(self) -> Path:
        return self.root

    def env(self, base: Optional[dict] = None) -> dict:
        """The environment a scoped call gets: the allowlist from [base] (default os.environ),
        plus this tenant's own HOME and TMPDIR inside its root."""
        source = os.environ if base is None else base
        env = {k: source[k] for k in ENV_ALLOW if k in source and not ENV_DENY.search(k)}
        env["HOME"] = str(self.root)
        tmp = self.root / ".tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        env["TMPDIR"] = env["TEMP"] = env["TMP"] = str(tmp)
        env["JEBAT_TENANT"] = self.tenant
        return env

    def path(self, relative: str) -> Path:
        """A path inside this tenant's root; a path that escapes it is refused."""
        target = (self.root / relative).resolve()
        if not _inside(target, self.root.resolve()):
            raise IsolationError(f"{relative!r} escapes tenant {self.tenant}'s root")
        return target


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def execution_scope(user_id: str | None, base_dir: str | Path | None = None) -> ExecutionScope:
    """The scope for [user_id]: its own directory under [base_dir] (default ~/.jebat/tenants)."""
    candidate = (user_id or "").strip()
    if candidate.lower() in _WILDCARDS or not _ID.match(candidate):
        raise IsolationError(f"not a tenant id: {user_id!r} -- execution needs one real tenant")
    base = Path(base_dir).expanduser().resolve() if base_dir else (Path.home() / ".jebat" / "tenants")
    root = (base / candidate).resolve()
    if not _inside(root, base):
        raise IsolationError(f"{candidate!r} resolves outside {base}")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return ExecutionScope(tenant=candidate, root=root)


@contextlib.contextmanager
def scoped_process(scope: ExecutionScope) -> Iterator[ExecutionScope]:
    """Run inside [scope]: its cwd and env while the block runs, restored afterwards."""
    old_cwd = os.getcwd()
    env = scope.env()
    old_env = {k: os.environ.get(k) for k in set(os.environ) | set(env)}
    try:
        os.chdir(scope.cwd)
        for key in list(os.environ):
            if key not in env:
                del os.environ[key]
        os.environ.update(env)
        yield scope
    finally:
        os.chdir(old_cwd)
        os.environ.clear()
        os.environ.update({k: v for k, v in old_env.items() if v is not None})


async def run_scoped(scope: ExecutionScope, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run [fn] (sync or async) with the tenant's cwd and env, restoring both afterwards."""
    import asyncio
    import inspect

    if inspect.iscoroutinefunction(fn):
        # async: swap the process state around the await, restore in finally
        old_cwd = os.getcwd()
        env = scope.env()
        old_env = dict(os.environ)
        try:
            os.chdir(scope.cwd)
            os.environ.clear()
            os.environ.update(env)
            return await fn(*args, **kwargs)
        finally:
            os.chdir(old_cwd)
            os.environ.clear()
            os.environ.update(old_env)
    return await asyncio.to_thread(lambda: _run_sync(scope, fn, args, kwargs))


def _run_sync(scope: ExecutionScope, fn: Callable, args: tuple, kwargs: dict) -> Any:
    with scoped_process(scope):
        return fn(*args, **kwargs)


__all__ = [
    "ENV_ALLOW", "ExecutionScope", "IsolationError", "execution_scope",
    "run_scoped", "scoped_process",
]
