"""Background jobs: run a long command detached and collect it later.

A blocking terminal call freezes the turn until the command exits. A job
runs in its own process group with output captured to a file, so the
agent can start it, keep working, and read or stop it later:

    job_start(command)  -> job id
    job_list()          -> every job in this process with its status
    job_output(id)      -> captured stdout+stderr so far
    job_stop(id)        -> terminate the process group

Jobs live in the process that started them; a new CLI session starts with
no jobs. Output files live under ~/.jebat/jobs so a job's output survives
even if the agent forgets its id (job_list rescans them).
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional


def _jobs_dir() -> Path:
    from jebat_cli_new import jebat as _j

    d = _j._JEBAT_HOME / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


class _Job:
    def __init__(self, job_id: str, command: str, proc: subprocess.Popen, out_path: Path,
                 master_fd: Optional[int] = None, pty: bool = False):
        self.id = job_id
        self.command = command
        self.proc = proc
        self.out_path = out_path
        self.started = time.time()
        self.pty = pty
        self.master_fd = master_fd
        self._reader: Optional[Any] = None

    def write_stdin(self, text: str) -> str:
        """Send bytes to a PTY job's stdin. Plain jobs have no open stdin."""
        if not self.pty or self.master_fd is None:
            return "job has no stdin (start it with pty=True)"
        try:
            os.write(self.master_fd, text.encode("utf-8", errors="replace"))
        except OSError as exc:
            return f"write failed: {exc}"
        return f"wrote {len(text)} byte(s) to {self.id}"

    def status(self) -> str:
        code = self.proc.poll()
        return "running" if code is None else (f"exited({code})" if code else "done")

    def as_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "command": self.command, "status": self.status(),
                "output": str(self.out_path)}


_JOBS: Dict[str, _Job] = {}


def _start_pty(command: str, workdir: str | None, out_path: Path) -> tuple[subprocess.Popen, int]:
    """Run the command under a pty so interactive programs behave normally."""
    import pty as _pty
    import threading

    master_fd, slave_fd = _pty.openpty()
    proc = subprocess.Popen(
        command, shell=True, cwd=workdir, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
        start_new_session=True,
    )
    os.close(slave_fd)

    def _pump() -> None:
        try:
            with open(out_path, "ab", buffering=0) as out:
                while True:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    out.write(chunk)
        finally:
            try:
                os.close(master_fd)
            except OSError:
                pass

    threading.Thread(target=_pump, name=f"job-pty-{proc.pid}", daemon=True).start()
    return proc, master_fd


def start(command: str | list[str], workdir: str | None = None, label: str = "", pty: bool = False,
          *, stdin=subprocess.DEVNULL) -> str:
    """Start a shell command or direct argument vector. Returns the job id.

    ``pty=True`` runs it under a pseudo-terminal (dev servers, REPLs, prompts)
    and streams its output to the same log file; use ``write_stdin`` to type
    into it.
    """
    shell = isinstance(command, str)
    if pty and not shell:
        raise ValueError("PTY jobs require a shell command")
    job_id = f"job-{uuid.uuid4().hex[:6]}"
    out_path = _jobs_dir() / f"{job_id}.log"
    if pty:
        try:
            proc, master_fd = _start_pty(command, workdir, out_path)
        except (OSError, ImportError):
            pty = False
    if not pty:
        out = open(out_path, "wb")
        try:
            proc = subprocess.Popen(
                command, shell=shell, cwd=workdir, stdout=out, stderr=subprocess.STDOUT,
                stdin=stdin, start_new_session=True,
            )
        finally:
            out.close()  # the child owns the handle now
        master_fd = None
    display = command if shell else label or subprocess.list2cmdline(command)
    _JOBS[job_id] = _Job(job_id, display, proc, out_path, master_fd=master_fd, pty=pty)
    return job_id


def write_stdin(job_id: str, text: str) -> str:
    """Write to a PTY job's stdin (``text`` is a string; append \\n yourself)."""
    job = _JOBS.get(job_id)
    if job is None:
        return f"No such job: {job_id}"
    return job.write_stdin(text)


def get(job_id: str) -> _Job | None:
    if job_id in _JOBS:
        return _JOBS[job_id]
    # An id from an earlier process: adopt the log file read-only.
    matches = list(_jobs_dir().glob(f"{job_id}*.log"))
    if not matches:
        return None
    job = _Job(job_id, "(from a previous session)", subprocess.Popen.__new__(subprocess.Popen), matches[0])
    job.proc = None  # type: ignore[assignment]
    return job


def output(job_id: str, tail: int = 4000) -> str:
    job = get(job_id)
    if job is None:
        return f"No such job: {job_id}"
    try:
        text = job.out_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Cannot read job output: {exc}"
    status = job.status() if job.proc is not None else "unknown (previous session)"
    body = text[-tail:] if len(text) > tail else text
    return f"[{job_id} {status}]\n{body or '(no output yet)'}"


def stop(job_id: str) -> str:
    job = _JOBS.get(job_id)
    if job is None:
        return f"No running job named {job_id}"
    if job.proc.poll() is not None:
        return f"{job_id} already {job.status()}"
    try:
        # The job leads its own process group: signal the whole tree.
        os.killpg(os.getpgid(job.proc.pid), signal.SIGTERM)
        job.proc.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired, OSError):
        try:
            job.proc.kill()
        except OSError:
            pass
    return f"{job_id} stopped ({job.status()})"


def list_jobs() -> str:
    if not _JOBS:
        return "No background jobs in this session."
    lines = []
    for job in _JOBS.values():
        age = int(time.time() - job.started)
        lines.append(f"{job.id}  {job.status():12s} {age:4d}s  {job.command[:70]}")
    return "\n".join(lines)
