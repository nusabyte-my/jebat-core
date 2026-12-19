"""Portable project identities for local and remote workspaces."""

import ntpath
import os
import re
from pathlib import Path, PureWindowsPath


def foreign_windows_root(value: str) -> bool:
    return os.name != "nt" and bool(re.match(r"^[A-Za-z]:[\\/]", value) or value.startswith("\\\\")) and ntpath.isabs(value)


def canonical_project_root(value: str) -> str:
    if foreign_windows_root(value):
        return ntpath.normpath(value).replace("\\", "/")
    return str(Path(value).expanduser().resolve())


def project_root_name(root: str) -> str:
    return (PureWindowsPath(root).name if foreign_windows_root(root) else Path(root).name) or "workspace"


def project_root_aliases(root: str) -> tuple[str, ...]:
    root = canonical_project_root(root)
    if not foreign_windows_root(root):
        return (root,)
    cwd = Path.cwd()
    return tuple(dict.fromkeys((root, str(cwd / root), str(cwd / root.replace("/", "\\")))))


def project_roots_match(left: str, right: str) -> bool:
    aliases = project_root_aliases(right)
    if foreign_windows_root(right):
        left = canonical_project_root(left) if foreign_windows_root(left) else left
        return left.casefold() in {alias.casefold() for alias in aliases}
    return canonical_project_root(left) == aliases[0]
