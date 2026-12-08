"""Ghidra environment discovery — find Ghidra install and JDK."""

from __future__ import annotations

import glob as _glob
import logging
import os
import re
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def _java_exe(java_home: str) -> Path | None:
    """Locate the java executable inside *java_home* (Windows or POSIX)."""
    for name in ("java.exe", "java"):
        candidate = Path(java_home) / "bin" / name
        if candidate.exists():
            return candidate
    return None


def _java_version(java_home: str) -> int | None:
    """Return the major version of the JDK at *java_home*, or None on failure."""
    java_bin = _java_exe(java_home)
    if java_bin is None:
        return None
    try:
        result = subprocess.run(
            [str(java_bin), "-version"],
            capture_output=True, text=True, timeout=10,
        )
        # `java -version` prints to stderr, e.g. 'openjdk version "21.0.2"'
        output = result.stderr or result.stdout
        match = re.search(r'"(\d+)', output)
        return int(match.group(1)) if match else None
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError, OSError):
        return None


def ghidra_required_java(ghidra_dir: str | None = None) -> int:
    """Minimum JDK major version required by the Ghidra installation.

    Read from ``Ghidra/application.properties`` (``application.java.min``).
    Falls back to 21 when the property is absent or unreadable.
    """
    install = Path(ghidra_dir or os.environ.get("GHIDRA_INSTALL_DIR", ""))
    props = install / "Ghidra" / "application.properties"
    if not props.is_file():
        return 21
    try:
        for line in props.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().startswith("application.java.min="):
                value = line.split("=", 1)[1].strip()
                if value.isdigit():
                    return int(value)
    except OSError:
        pass
    return 21


def find_java_home(min_version: int | None = None) -> str | None:
    """Auto-detect a JDK installation suitable for Ghidra.

    When *min_version* is omitted, the requirement is read from the detected
    Ghidra installation (``application.java.min``) and falls back to 21.

    Checks in order:
      1. ``JAVA_HOME`` environment variable (if it points to a sufficient JDK)
      2. macOS: ``/usr/libexec/java_home -v 21+``
      3. Homebrew: ``brew --prefix openjdk@21``
      4. Homebrew: ``brew --prefix openjdk``
      5. Windows: ``<ProgramFiles>/Java/jdk/*``
    """
    if min_version is None:
        min_version = ghidra_required_java(find_ghidra_install())

    # 1. Existing JAVA_HOME — only if version is sufficient
    env_java = os.environ.get("JAVA_HOME")
    if env_java and Path(env_java).is_dir():
        ver = _java_version(env_java)
        if ver is not None and ver >= min_version:
            return env_java
        logger.debug("JAVA_HOME=%s is JDK %s, need %d+", env_java, ver, min_version)

    # 2. macOS java_home utility
    try:
        result = subprocess.run(
            ["/usr/libexec/java_home", "-v", f"{min_version}+"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            java_home = result.stdout.strip()
            if java_home and Path(java_home).is_dir():
                ver = _java_version(java_home)
                if ver is not None and ver >= min_version:
                    return java_home
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # 3-4. Homebrew openjdk
    for pkg in [f"openjdk@{min_version}", "openjdk"]:
        try:
            result = subprocess.run(
                ["brew", "--prefix", pkg],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                prefix = Path(result.stdout.strip())
                # Homebrew JDK layout: <prefix>/libexec/openjdk.jdk/Contents/Home
                jdk_home = prefix / "libexec" / "openjdk.jdk" / "Contents" / "Home"
                if jdk_home.is_dir():
                    return str(jdk_home)
                # Fallback: prefix itself might be JAVA_HOME
                if _java_exe(str(prefix)):
                    return str(prefix)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    # 5. Windows: JAVA_HOME itself, or the JDK layout under Program Files
    for base in (
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    ):
        java_root = Path(base) / "Java" / "jdk"
        if not java_root.is_dir():
            continue
        for candidate in sorted(java_root.iterdir(), reverse=True):
            if not _java_exe(str(candidate)):
                continue
            ver = _java_version(str(candidate))
            if ver is not None and ver >= min_version:
                return str(candidate)

    return None


def _is_ghidra_install(path: Path) -> bool:
    """True when *path* looks like a Ghidra installation (POSIX or Windows)."""
    if not path.is_dir():
        return False
    support = path / "support"
    for name in ("analyzeHeadless", "analyzeHeadless.bat"):
        if (support / name).exists():
            return True
    return False


def find_ghidra_install() -> str | None:
    """Auto-detect Ghidra installation directory.

    Checks in order:
      1. ``GHIDRA_INSTALL_DIR`` environment variable
      2. Homebrew: ``brew --prefix ghidra`` → ``<prefix>/libexec``
      3. Common paths: ``/opt/ghidra*``, ``/Applications/ghidra*``
      4. Windows: ``C:/ghidra*``, ``C:/tools/ghidra*``, ``<ProgramFiles>/ghidra*``,
         and a ``ghidra_*`` directory beside this package

    Returns the path as a string, or ``None`` if not found.
    """
    # 1. Environment variable
    env_dir = os.environ.get("GHIDRA_INSTALL_DIR")
    if env_dir and Path(env_dir).is_dir():
        return env_dir

    # 2. Homebrew
    try:
        result = subprocess.run(
            ["brew", "--prefix", "ghidra"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            prefix = Path(result.stdout.strip())
            libexec = prefix / "libexec"
            if libexec.is_dir():
                return str(libexec)
            if prefix.is_dir():
                return str(prefix)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # 3. Common POSIX paths
    for pattern in ["/opt/ghidra*", "/Applications/ghidra*", "/Applications/Ghidra*"]:
        for candidate in sorted(_glob.glob(pattern), reverse=True):
            p = Path(candidate)
            if _is_ghidra_install(p):
                return str(p)

    # 4. Windows paths
    windows_patterns = [
        r"C:\ghidra*",
        r"C:\tools\ghidra*",
        r"C:\Program Files\ghidra*",
        r"C:\Program Files\Ghidra*",
        r"C:\Users\*\ghidra*",
    ]
    for pattern in windows_patterns:
        for candidate in sorted(_glob.glob(pattern), reverse=True):
            p = Path(candidate)
            if _is_ghidra_install(p):
                return str(p)

    return None
