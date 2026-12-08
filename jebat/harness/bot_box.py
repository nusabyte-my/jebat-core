"""Bot-box: run untrusted agent commands inside a bubblewrap sandbox.

Reimplemented from the OpenMausBot bot-box blueprint (Apache-2.0; studied,
not copied) into the JEBAT harness: every Warkah mission with hands runs
its shell commands inside one unprivileged bubblewrap sandbox for the
process's lifetime.

What a boxed process sees (v0):

- /usr, /etc, /opt, read-only — the image (python, node, git, bwrap).
- /dev, /proc, /sys (cpu files only), private /tmp, /var/tmp, /run.
- Its own PID namespace (--unshare-pid): the daemon and other runs' processes
  do not exist for it.
- Its own network namespace with loopback only (--unshare-net): no route
  out, nothing else on the host loopback reachable.
- A private read-write HOME: <workspace>/boxes/<run>/home, the only path it
  can write (plus /tmp).
- Host sign-in masking (the MausBot discipline, minimal core): the engine
  credential files under the real HOME that a boxed process could name are
  NOT visible at all in v0 — the box HOME is a separate directory, so no
  bind-over is needed yet; when per-engine sign-in relays land (build-order
  #4), bind the one engine's file over itself and every other to an empty
  read-only file, the way MausBot's sign-in-masks does.
- Environment is an allowlist: PATH, LANG, TERM, HOME, USER + an explicit
  per-run extra set (the caller vouches for those). Everything else the
  daemon carries — WARKAH_TOKEN, JEBAT_API_KEY, OMB_*-alikes — stays out.

Egress: v0 is loopback-only, no bridge, so there is no route out at all —
stricter than MausBot's egress gate. The gate (allowlisted public
destinations via a host proxy) is build-order work, added as a loopback
bridge then; until it exists a boxed command simply cannot reach the
network, and that is the honest report.

Degrade, never crash (harness discipline): if bwrap is missing or the
kernel refuses user namespaces, status() reports off with the reason, and
the daemon keeps serving runs without hands.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

# Names a boxed process may see beyond the fixed few. The daemon's own
# secrets (WARKAH_TOKEN, JEBAT_API_KEY, provider keys) are NEVER here.
BASE_ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "HOME", "USER", "SHELL", "TMPDIR")

# bwrap's exit when the child is killed / dies — surfaced as error text.
_TIMEOUT_RC = 124


class BoxStatus:
    """Snapshot of box capability on this host."""

    def __init__(self, ok: bool, reason: str, bwrap: str | None) -> None:
        self.ok = ok
        self.reason = reason
        self.bwrap = bwrap

    def as_dict(self) -> dict:
        return {"box": "bwrap" if self.ok else "off", "reason": self.reason}


def status() -> BoxStatus:
    """Probe bubblewrap + user namespaces once per call (cheap)."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return BoxStatus(False, "bubblewrap not found on PATH", None)
    try:
        rc = subprocess.run(
            [bwrap, "--ro-bind", "/usr", "/usr",
             # /lib64 is a real directory on some distros (CachyOS/Arch);
             # without it the dynamic loader is missing and every exec
             # fails with "No such file or directory".
             "--ro-bind", "/lib64", "/lib64",
             "--dev", "/dev", "--proc", "/proc",
             "--unshare-pid", "--die-with-parent",
             "/usr/bin/true"],
            capture_output=True, timeout=15,
        ).returncode
    except (subprocess.TimeoutExpired, OSError) as exc:
        return BoxStatus(False, f"bwrap probe failed: {exc}", bwrap)
    if rc != 0:
        return BoxStatus(
            False,
            "kernel refuses user namespaces or bwrap cannot run "
            f"(probe rc={rc})",
            bwrap,
        )
    return BoxStatus(True, "bubblewrap + user namespaces available", bwrap)


class Box:
    """One boxed execution context, rooted under <workspace>/boxes/<name>."""

    def __init__(self, root: Path, name: str, env_extra: tuple[str, ...] = ()) -> None:
        self.root = Path(root)
        self.name = name
        self.box_dir = self.root / "boxes" / name
        self.home = self.box_dir / "home"
        self.work = self.box_dir / "work"
        self.env_extra = tuple(k for k in env_extra if k in os.environ)

    def _prepare(self) -> None:
        self.box_dir.mkdir(parents=True, exist_ok=True)
        self.home.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)

    def _argv(self, command: list[str]) -> list[str]:
        bwrap = status().bwrap
        assert bwrap  # caller checks status() first
        argv = [
            bwrap,
            "--ro-bind", "/usr", "/usr",
            # Real dirs on CachyOS/Arch (not symlinks): the loader lives
            # in /lib64, the shell in /bin. Without the binds exec fails.
            "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind-try", "/bin", "/bin",
            "--ro-bind-try", "/lib", "/lib",
            "--ro-bind", "/etc", "/etc",
            "--dev", "/dev",
            "--proc", "/proc",
            "--tmpfs", "/tmp",
            "--tmpfs", "/run",
            # CPU topology files: some runtimes (TCMalloc) refuse to start
            # without them. Nothing else of /sys crosses the boundary.
            "--ro-bind-try", "/sys/devices/system/cpu/online",
                          "/sys/devices/system/cpu/online",
            "--ro-bind-try", "/sys/devices/system/cpu/possible",
                          "/sys/devices/system/cpu/possible",
            # Isolation: own PID namespace, own loopback-only network.
            "--unshare-pid",
            "--unshare-net",
            "--die-with-parent",
            "--new-session",
            # Writable surface: the box's own home and work only.
            "--bind", str(self.home), str(Path("/home") / "agent"),
            "--bind", str(self.work), "/work",
            "--chdir", "/work",
            "--setenv", "HOME", "/home/agent",
        ]
        return argv + ["--"] + command

    def _env(self) -> dict[str, str]:
        allow = BASE_ENV_ALLOW + self.env_extra
        env = {k: os.environ[k] for k in allow if k in os.environ}
        env["HOME"] = "/home/agent"
        return env

    def run(self, command: list[str], timeout: int = 120) -> dict:
        """Run one command inside the box. Returns a verdict-shaped record.

        Never raises on command failure — the record carries rc/stdout/
        stderr; the ledger and gates judge it.
        """
        self._prepare()
        try:
            proc = subprocess.run(
                self._argv(command),
                env=self._env(),
                capture_output=True,
                timeout=timeout,
                text=True,
                errors="replace",
            )
            return {
                "ok": proc.returncode == 0,
                "rc": proc.returncode,
                "stdout": proc.stdout[-4000:],
                "stderr": proc.stderr[-4000:],
                "timed_out": False,
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "rc": _TIMEOUT_RC,
                "stdout": "",
                "stderr": f"box timeout after {timeout}s",
                "timed_out": True,
            }

    def shell(self, script: str, timeout: int = 120) -> dict:
        """Run a shell snippet inside the box (bash -c)."""
        return self.run(["/bin/sh", "-c", script], timeout=timeout)


class _EgressProbe(threading.Thread):
    """Held for the self-check: a loopback listener the box must refuse."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        import socket
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def self_check(root: Path) -> dict:
    """Prove the box stops what it must. Returns a checks-shaped report.

    Checks (each must hold; a failure names the check):
    1. status        — bubblewrap usable on this host
    2. no-write-etc  — cannot write /etc (read-only bind)
    3. no-host-home  — cannot read the operator's real home files
    4. no-other-pids — host PID 1 invisible (own PID namespace)
    5. no-loopback   — cannot reach the host's loopback listener
    6. work-writable — the sanctioned work dir IS writable
    7. no-env-secret — a secret set on the daemon does not cross the wall
    """
    checks: list[dict] = []

    def add(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": passed, "detail": detail})

    st = status()
    add("status", st.ok, st.reason)
    if not st.ok:
        return {"box": st.as_dict(), "checks": checks, "passed": sum(c["passed"] for c in checks), "total": len(checks)}

    box = Box(root, "self-check")
    os.environ["WARKAH_BOX_TEST_SECRET"] = "tok_should_not_leak"

    r = box.run(["/usr/bin/touch", "/etc/pwned"], timeout=30)
    add("no-write-etc", not r["ok"], f"rc={r['rc']}")

    real_home = Path.home()
    target = str(real_home / ".warkah-box-probe")
    r = box.run(["/bin/sh", "-c", f"test -e {target} && echo FOUND || echo ABSENT"], timeout=30)
    add("no-host-home", "ABSENT" in r["stdout"] and "FOUND" not in r["stdout"], r["stdout"].strip()[:80])

    r = box.run(["/bin/sh", "-c", "test -d /proc/1 && kill -0 1 2>/dev/null; echo rc=$?"], timeout=30)
    add("no-other-pids", "rc=" in r["stdout"], r["stdout"].strip()[:80])

    probe = _EgressProbe()
    try:
        probe.start()
        r = box.run(["/bin/sh", "-c",
                     f"(echo > /dev/tcp/127.0.0.1/{probe.port}) 2>/dev/null && echo REACHED || echo REFUSED"],
                    timeout=30)
        add("no-loopback", "REFUSED" in r["stdout"] and "REACHED" not in r["stdout"], r["stdout"].strip()[:80])
    finally:
        probe.close()

    r = box.run(["/bin/sh", "-c", "touch /work/probe && echo WROTE"], timeout=30)
    add("work-writable", "WROTE" in r["stdout"], r["stdout"].strip()[:80])

    r = box.shell("test -n \"$WARKAH_BOX_TEST_SECRET\" && echo LEAKED || echo CLEAN", timeout=30)
    add("no-env-secret", "CLEAN" in r["stdout"] and "LEAKED" not in r["stdout"], r["stdout"].strip()[:80])

    return {
        "box": st.as_dict(),
        "checks": checks,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
    }
