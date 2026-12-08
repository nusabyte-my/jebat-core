"""JEBAT Sandbox — Docker isolation for code_exec and terminal commands.

Safety-critical code runs inside a disposable Docker container:
  - No host filesystem access (except mounted project dir)
  - Network isolation (no internet by default)
  - Resource limits (CPU, memory, timeout)
  - Auto-destroy after execution

This is the TukangBesi forge — dangerous work happens in containment.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class SandboxResult:
    """Result from sandboxed execution."""
    stdout: str = ""
    stderr: str = ""
    exit_code: int = -1
    timed_out: bool = False
    container_id: str = ""
    duration_ms: int = 0
    files_created: list[str] = field(default_factory=list)


# ── Docker Container Sandbox ─────────────────────────────────────────────

DEFAULT_DOCKER_IMAGE = "python:3.11-slim"
DEFAULT_TIMEOUT = 60  # seconds
DEFAULT_MEMORY_LIMIT = "512m"
DEFAULT_CPU_LIMIT = 1.0


def check_docker_available() -> bool:
    """Check if Docker daemon is running and accessible."""
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def sandbox_exec_python(
    code: str,
    timeout: int = DEFAULT_TIMEOUT,
    memory: str = DEFAULT_MEMORY_LIMIT,
    cpu: float = DEFAULT_CPU_LIMIT,
    mount_dir: str | None = None,
    network: bool = False,
    docker_image: str = DEFAULT_DOCKER_IMAGE,
    env_vars: dict[str, str] | None = None,
) -> SandboxResult:
    """Execute Python code inside a Docker sandbox.

    Args:
        code: Python code to execute
        timeout: Max execution time in seconds
        memory: Docker memory limit (e.g. '512m', '1g')
        cpu: CPU limit as float (1.0 = 1 core)
        mount_dir: Host directory to mount as /workspace (read-only by default)
        network: Allow network access inside container
        docker_image: Docker image to use
        env_vars: Environment variables to pass into container

    Returns:
        SandboxResult with stdout, stderr, exit_code
    """
    if not check_docker_available():
        return SandboxResult(
            stderr="Docker not available. Install Docker or run without sandbox.",
            exit_code=-1,
        )

    # Write code to temp file
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", prefix="jebat_sandbox_",
        delete=False, dir=mount_dir or tempfile.gettempdir(),
    ) as f:
        f.write(code)
        script_path = f.name

    script_name = os.path.basename(script_path)
    mount_host = mount_dir or tempfile.gettempdir()

    # Build docker run command
    cmd = [
        "docker", "run",
        "--rm",  # Auto-remove container after execution
        f"--memory={memory}",
        f"--cpus={cpu}",
        f"--stop-timeout={timeout}",
        "--name", f"jebat_sandbox_{int(time.time())}",
    ]

    # Mount directory
    if mount_dir:
        cmd.extend(["-v", f"{mount_host}:/workspace:ro"])
    else:
        cmd.extend(["-v", f"{mount_host}:/tmp:ro"])

    # Network isolation
    if not network:
        cmd.append("--network=none")

    # Environment variables
    if env_vars:
        for key, value in env_vars.items():
            cmd.extend(["-e", f"{key}={value}"])

    # The actual execution
    cmd.extend([docker_image, "python", f"/workspace/{script_name}" if mount_dir else f"/tmp/{script_name}"])

    start_time = time.time()
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout + 15,  # Extra time for container startup
        )
        duration_ms = int((time.time() - start_time) * 1000)

        # Clean up temp file
        try:
            os.unlink(script_path)
        except OSError:
            pass

        return SandboxResult(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.returncode,
            timed_out=False,
            duration_ms=duration_ms,
        )
    except subprocess.TimeoutExpired as e:
        duration_ms = int((time.time() - start_time) * 1000)
        # Kill the container
        container_name = f"jebat_sandbox_{int(start_time)}"
        subprocess.run(["docker", "kill", container_name], capture_output=True, timeout=5)

        # Clean up temp file
        try:
            os.unlink(script_path)
        except OSError:
            pass

        return SandboxResult(
            stdout=e.stdout or "",
            stderr=e.stderr or "",
            exit_code=-1,
            timed_out=True,
            duration_ms=duration_ms,
        )


def sandbox_exec_command(
    command: str,
    timeout: int = DEFAULT_TIMEOUT,
    memory: str = DEFAULT_MEMORY_LIMIT,
    mount_dir: str | None = None,
    network: bool = False,
    docker_image: str = "alpine:latest",
) -> SandboxResult:
    """Execute a shell command inside a Docker sandbox.

    Args:
        command: Shell command to execute
        timeout: Max execution time in seconds
        memory: Docker memory limit
        mount_dir: Host directory to mount as /workspace
        network: Allow network access
        docker_image: Docker image (default: alpine for fast startup)

    Returns:
        SandboxResult with stdout, stderr, exit_code
    """
    if not check_docker_available():
        return SandboxResult(
            stderr="Docker not available.",
            exit_code=-1,
        )

    cmd = [
        "docker", "run",
        "--rm",
        f"--memory={memory}",
        f"--stop-timeout={timeout}",
    ]

    if mount_dir:
        cmd.extend(["-v", f"{mount_dir}:/workspace"])
    if not network:
        cmd.append("--network=none")

    cmd.extend([docker_image, "sh", "-c", command])

    start_time = time.time()
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout + 15,
        )
        duration_ms = int((time.time() - start_time) * 1000)

        return SandboxResult(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.returncode,
            timed_out=False,
            duration_ms=duration_ms,
        )
    except subprocess.TimeoutExpired as e:
        duration_ms = int((time.time() - start_time) * 1000)
        return SandboxResult(
            stdout=e.stdout or "",
            stderr=e.stderr or "",
            exit_code=-1,
            timed_out=True,
            duration_ms=duration_ms,
        )


def sandbox_build_image(
    dockerfile_path: str,
    tag: str = "jebat-sandbox:latest",
) -> dict[str, Any]:
    """Build a custom sandbox Docker image from a Dockerfile.

    Args:
        dockerfile_path: Path to Dockerfile
        tag: Image tag

    Returns:
        Dict with build status and image ID
    """
    if not check_docker_available():
        return {"status": "error", "message": "Docker not available"}

    cmd = [
        "docker", "build",
        "-t", tag,
        "-f", dockerfile_path,
        os.path.dirname(dockerfile_path) or ".",
    ]

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=300,
        )
        if result.returncode == 0:
            # Extract image ID from output
            image_id = ""
            for line in result.stdout.splitlines():
                if "Successfully built" in line:
                    image_id = line.split()[-1]
            return {"status": "built", "image_id": image_id, "tag": tag}
        else:
            return {"status": "error", "message": result.stderr[-500:]}
    except subprocess.TimeoutExpired:
        return {"status": "error", "message": "Build timed out (5min limit)"}


# ── Sandbox Registry ─────────────────────────────────────────────────────

SANDBOX_TOOLS: dict[str, dict[str, Any]] = {
    "sandbox_exec_python": {
        "description": "Execute Python code in a Docker sandbox (isolated, resource-limited)",
        "safety": "auto",
        "handler": sandbox_exec_python,
        "parameters": {
            "code": {"type": "string", "description": "Python code to execute"},
            "timeout": {"type": "integer", "description": "Max execution time (seconds)", "default": 60},
            "memory": {"type": "string", "description": "Memory limit (e.g. '512m')", "default": "512m"},
            "network": {"type": "boolean", "description": "Allow network access", "default": False},
        },
    },
    "sandbox_exec_command": {
        "description": "Execute shell command in a Docker sandbox (isolated, resource-limited)",
        "safety": "auto",
        "handler": sandbox_exec_command,
        "parameters": {
            "command": {"type": "string", "description": "Shell command to execute"},
            "timeout": {"type": "integer", "description": "Max execution time (seconds)", "default": 60},
            "network": {"type": "boolean", "description": "Allow network access", "default": False},
        },
    },
    "sandbox_build_image": {
        "description": "Build a custom sandbox Docker image from a Dockerfile",
        "safety": "confirm",
        "handler": sandbox_build_image,
        "parameters": {
            "dockerfile_path": {"type": "string", "description": "Path to Dockerfile"},
            "tag": {"type": "string", "description": "Image tag", "default": "jebat-sandbox:latest"},
        },
    },
    "check_docker_available": {
        "description": "Check if Docker daemon is running and accessible",
        "safety": "auto",
        "handler": check_docker_available,
        "parameters": {},
    },
}


def list_sandbox_tools() -> list[dict[str, str]]:
    """List all sandbox tools."""
    return [
        {"name": name, "description": info["description"], "safety": info["safety"]}
        for name, info in SANDBOX_TOOLS.items()
    ]


# ── Tool Registration ────────────────────────────────────────────────────

from jebat.tools import register_tool  # noqa: E402 (intentional late import for tool wiring)

# sandbox_run: execute Python code in a Docker container
register_tool(
    "sandbox_run",
    handler=sandbox_exec_python,
    safety_tier="confirm",
    description="Execute Python code in an isolated Docker sandbox with resource limits, optional network access, and configurable timeout/image",
    schema={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python code to execute inside the sandbox"},
            "timeout": {"type": "integer", "description": "Max execution time in seconds", "default": 60},
            "image": {"type": "string", "description": "Docker image to use", "default": "python:3.11-slim"},
            "network": {"type": "boolean", "description": "Allow network access inside container", "default": False},
        },
        "required": ["code"],
    },
)

# sandbox_check: verify Docker daemon is available
register_tool(
    "sandbox_check",
    handler=check_docker_available,
    description="Check if the Docker daemon is running and accessible on this system",
    schema={
        "type": "object",
        "properties": {},
        "required": [],
    },
)

# sandbox_cleanup: remove old sandbox containers
def _cleanup_containers(max_age_hours: int = 24) -> dict[str, Any]:
    """Remove sandbox containers older than the specified age."""
    if not check_docker_available():
        return {"status": "error", "message": "Docker not available", "removed": 0}
    try:
        result = subprocess.run(
            [
                "docker", "container", "prune",
                "--filter", f"until={max_age_hours}h",
                "--filter", "label=jebat-sandbox",
                "--force",
            ],
            capture_output=True, text=True, timeout=30,
        )
        return {"status": "ok", "removed": result.stdout.strip(), "stderr": result.stderr.strip()}
    except subprocess.TimeoutExpired:
        return {"status": "error", "message": "Cleanup timed out", "removed": 0}

register_tool(
    "sandbox_cleanup",
    handler=_cleanup_containers,
    description="Remove old JEBAT sandbox Docker containers to free up disk space",
    schema={
        "type": "object",
        "properties": {
            "max_age_hours": {"type": "integer", "description": "Maximum age of containers to keep, in hours", "default": 24},
        },
        "required": [],
    },
)

# ── Per-agent persistent sandbox ─────────────────────────────────────────
#
# One small Docker "VM" per agent: a long-lived container named
# jebat-agent-<id>. Packages the agent installs survive between calls, so
# each agent keeps its own toolset. Reset recreates it from the image.

def agent_sandbox_exec(
    agent_id: str,
    code: str | None = None,
    shell: str | None = None,
    image: str = DEFAULT_DOCKER_IMAGE,
    network: bool = False,
    memory: str = DEFAULT_MEMORY_LIMIT,
    cpu: float = DEFAULT_CPU_LIMIT,
    timeout: int = DEFAULT_TIMEOUT,
    reset: bool = False,
    snapshot: bool = False,
) -> SandboxResult:
    """Run code or a shell command in this agent's own persistent container.

    snapshot=True keeps the container's state as an image after the run, so a
    recreated container starts with everything the agent installed before.
    """
    name = f"jebat-agent-{agent_id}"
    snap_image = f"jebat-agent-{agent_id}:snap"
    if not check_docker_available():
        return SandboxResult(stderr="Docker not available.", exit_code=-1)

    if reset:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)

    running = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", name],
        capture_output=True, text=True, timeout=20,
    ).stdout.strip()
    if running != "true":
        # A stopped leftover container would block `docker run --name`.
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
        # Resume from the last snapshot when one exists.
        has_snap = subprocess.run(
            ["docker", "image", "inspect", snap_image],
            capture_output=True, timeout=20,
        ).returncode == 0
        cmd = [
            "docker", "run", "-d", "--name", name,
            f"--memory={memory}", f"--cpus={cpu}", "--label", "jebat-sandbox",
        ]
        if not network:
            cmd.append("--network=none")
        cmd.extend([snap_image if has_snap else image, "sleep", "infinity"])
        created = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if created.returncode != 0:
            return SandboxResult(stderr=created.stderr.strip() or "docker run failed", exit_code=created.returncode)

    if code:
        with tempfile.NamedTemporaryFile("w", suffix=".py", prefix="jebat_agent_", delete=False) as f:
            f.write(code)
            path = f.name
        try:
            subprocess.run(["docker", "cp", path, f"{name}:/tmp/agent_task.py"], capture_output=True, timeout=30)
        finally:
            os.unlink(path)
        cmd = ["docker", "exec", name, "python", "/tmp/agent_task.py"]
    elif shell:
        cmd = ["docker", "exec", name, "sh", "-lc", shell]
    else:
        cmd = ["docker", "exec", name, "sh", "-lc", "uname -a && python --version && pip list 2>/dev/null | head -20"]

    start_time = time.time()
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if snapshot:
            subprocess.run(["docker", "commit", name, snap_image], capture_output=True, timeout=120)
        return SandboxResult(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.returncode,
            timed_out=False,
            container_id=name,
            duration_ms=int((time.time() - start_time) * 1000),
        )
    except subprocess.TimeoutExpired:
        return SandboxResult(
            stderr=f"timed out after {timeout}s",
            exit_code=-1,
            timed_out=True,
            container_id=name,
            duration_ms=int((time.time() - start_time) * 1000),
        )


def _agent_sandbox_tool(**kwargs: Any) -> str:
    """Tool-facing wrapper: readable output instead of a dataclass repr."""
    result = agent_sandbox_exec(**kwargs)
    if result.exit_code == 0:
        return result.stdout or "(no output)"
    parts = [f"exit {result.exit_code}"]
    if result.stdout:
        parts.append(result.stdout)
    if result.stderr:
        parts.append(result.stderr)
    return "\n".join(parts)


register_tool(
    "agent_sandbox",
    handler=_agent_sandbox_tool,
    safety_tier="confirm",
    description="Run Python code or a shell command inside this agent's own persistent Docker sandbox (one container per agent, keeps installed packages between calls)",
    schema={
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "description": "Agent id (jebat, lekir, lekiu, sari)"},
            "code": {"type": "string", "description": "Python code to run"},
            "shell": {"type": "string", "description": "Shell command to run instead of code"},
            "image": {"type": "string", "description": "Docker image", "default": "python:3.11-slim"},
            "network": {"type": "boolean", "description": "Allow network access", "default": False},
            "memory": {"type": "string", "description": "Memory limit", "default": "512m"},
            "cpu": {"type": "number", "description": "CPU limit", "default": 1.0},
            "timeout": {"type": "integer", "description": "Max run time in seconds", "default": 60},
            "reset": {"type": "boolean", "description": "Recreate the container from the image", "default": False},
        },
        "required": ["agent_id"],
    },
)


# ── Video creation ───────────────────────────────────────────────────────
#
# Turns a list of frame images into an mp4 on the host with ffmpeg, so an
# agent can "create a video" from anything that can render frames (PIL,
# matplotlib, canvas screenshots...). The desktop app plays the returned
# path through media_data_url.

def video_make(
    frames: list[str],
    fps: int = 10,
    out_path: str | None = None,
    loop_last: int = 0,
) -> str:
    """Encode base64 frames (png/jpg, raw or data URL) into an mp4. Returns the path."""
    import base64
    import shutil

    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed")
    if not frames:
        raise ValueError("frames is empty")
    fps = max(1, min(60, int(fps)))

    workdir = tempfile.mkdtemp(prefix="jebat_video_")
    try:
        for i, frame in enumerate(frames):
            data = frame.split(",", 1)[1] if frame.startswith("data:") else frame
            raw = base64.b64decode(data)
            # One extension for every frame: ffmpeg probes the content, and a
            # mixed set breaks the %05d sequence input.
            with open(os.path.join(workdir, f"frame_{i:05d}.png"), "wb") as f:
                f.write(raw)
        if loop_last:
            last = sorted(os.listdir(workdir))[-1]
            for j in range(int(loop_last)):
                shutil.copy(os.path.join(workdir, last), os.path.join(workdir, f"frame_{len(frames) + j:05d}.png"))
        out = out_path or os.path.join(tempfile.gettempdir(), f"jebat_video_{int(time.time())}.mp4")
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-framerate", str(fps), "-start_number", "0",
            "-i", os.path.join(workdir, "frame_%05d.png"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            out,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "ffmpeg failed")
        return out
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


register_tool(
    "video_make",
    handler=video_make,
    description="Create an mp4 video from a list of frame images (base64 png/jpg). Returns the file path; the desktop app can play it inline",
    schema={
        "type": "object",
        "properties": {
            "frames": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Frame images as base64 (raw or data URL), in order",
            },
            "fps": {"type": "integer", "description": "Frames per second", "default": 10},
            "out_path": {"type": "string", "description": "Optional output path"},
            "loop_last": {"type": "integer", "description": "Extra repeats of the last frame", "default": 0},
        },
        "required": ["frames"],
    },
)
