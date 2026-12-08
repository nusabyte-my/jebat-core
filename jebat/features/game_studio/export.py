"""Build & publish: a built project becomes a release you can hand out.

The plan's Release skill pack (section 4): asset-license-audit,
web-export, release-notes, rollback, remix, publish. This module is the
deterministic half:

  export_project(spec, project_dir, out_dir, version)
      audits the assets' licenses, writes release notes from the spec,
      hashes every file, and packs the project plus its spec (so it can be
      remixed) into one archive with a manifest.

Two properties it takes seriously:

  reproducible  the same project and version produce the same manifest and
                the same zip bytes -- entries get a fixed timestamp and no
                clock ever enters the manifest, so a release can be checked
                by its hash.
  honest audit  a sprite with no recorded license is a finding, not a
                pass; the Phaser CDN is an external dependency and is
                flagged as one. Findings never block the export -- they are
                what the person decides on.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jebat.features.game_studio.spec import GameSpec, validate_spec

# Every archive entry gets this timestamp so the bytes depend on the content alone.
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)


@dataclass
class Finding:
    """One audit result: a missing license, an external dependency, an empty asset."""

    rule: str
    severity: str  # "warn" or "info"
    evidence: str
    fix: str

    def to_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "severity": self.severity, "evidence": self.evidence, "fix": self.fix}


@dataclass
class Release:
    """One exported release: the archive, its manifest, its notes and its audit."""

    name: str
    version: str
    archive: Path
    manifest: dict[str, Any] = field(default_factory=dict)
    notes: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def archive_sha256(self) -> str:
        return hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "archive": str(self.archive),
            "archiveSha256": self.archive_sha256,
            "manifest": self.manifest,
            "notes": self.notes,
            "findings": [f.to_dict() for f in self.findings],
        }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def audit_assets(spec: GameSpec, licenses: dict[str, str], project_dir: Path) -> list[Finding]:
    """Check every asset the spec references has a recorded license."""
    findings: list[Finding] = []
    sprites = sorted({e.sprite for s in spec.scenes for e in s.entities if e.sprite})
    for sprite in sprites:
        if sprite not in licenses:
            findings.append(
                Finding(
                    rule="asset-license",
                    severity="warn",
                    evidence=f"{sprite} is used but has no recorded license",
                    fix=f"add {sprite!r} to LICENSES.json with its license and source",
                )
            )
    index = project_dir / "index.html"
    if index.exists() and "cdn.jsdelivr.net" in index.read_text():
        findings.append(
            Finding(
                rule="external-dependency",
                severity="info",
                evidence="the game loads Phaser from a CDN at runtime",
                fix="vendor phaser.min.js beside index.html for an offline release",
            )
        )
    if not sprites:
        findings.append(
            Finding(
                rule="asset-license",
                severity="info",
                evidence="the spec references no sprite assets",
                fix="nothing to do; add sprites to a scene to give them licenses",
            )
        )
    return findings


def release_notes(spec: GameSpec, version: str, engine: str) -> str:
    """The notes for a release, written from the spec -- what it is, how to play, how it was checked."""
    run = (
        "open `index.html` in a browser (no build step)"
        if engine == "phaser"
        else "run `godot --path .` with Godot 4 installed"
    )
    lines = [
        f"# {spec.title or spec.id} -- {version}",
        "",
        spec.coreLoop,
        "",
        "## At a glance",
        "",
        f"- Engine: {engine}",
        f"- Genre: {spec.genre}",
        f"- Platforms: {', '.join(spec.targetPlatform)}",
        f"- Spec digest: `{spec.digest()}`",
        "",
        "## How to play",
        "",
        f"- {run}",
        *[f"- {c.action}: {', '.join(c.keys)}" for c in spec.controls],
        "",
        "## Goals",
        "",
        *[f"- {o.description} ({o.kind})" for o in spec.objectives],
        "",
        "## How it was checked",
        "",
        *[f"- {t.check} [{t.runner}]" for t in spec.acceptanceTests],
        "",
        "## Art",
        "",
        "`sprites/` holds one PNG per entity -- `sprites/<entity>.<kind>.png`, named by the"
        " entity's own sprite field -- plus the kind-level sheet (`sprites/<kind>.png`). An"
        " entity with no authored art falls back to its kind's glyph and palette colour, so"
        " every entity is drawn and the bytes are deterministic (rebuilt by exporting again)."
        "",
        "## Remix",
        "",
        "`spec.json` is included in this archive: edit it and rebuild with the Jebat game studio.",
        "",
    ]
    return "\n".join(lines)


def export_project(
    spec: GameSpec | dict[str, Any],
    project_dir: str | Path,
    out_dir: str | Path,
    version: str = "0.1.0",
    licenses: dict[str, str] | None = None,
) -> Release:
    """Audit, note, hash and pack one project into a release archive.

    [licenses] maps an asset reference to its license; one not given is read
    from a LICENSES.json in the project directory, if present.
    """
    if not isinstance(spec, GameSpec):
        spec = validate_spec(spec)
    project = Path(project_dir)
    if not project.is_dir():
        raise ValueError(f"no project directory at {project}")
    source_files = sorted(p for p in project.iterdir() if p.is_file())
    if not source_files:
        raise ValueError(f"{project} is empty")

    if licenses is None:
        license_file = project / "LICENSES.json"
        licenses = json.loads(license_file.read_text()) if license_file.exists() else {}

    from jebat.features.game_studio.image_gen import entity_sprites

    findings = audit_assets(spec, licenses, project)
    notes = release_notes(spec, version, spec.engine)

    files: list[dict[str, Any]] = []
    for path in source_files:
        data = path.read_bytes()
        files.append({"name": path.name, "sha256": _sha256(data), "bytes": len(data)})
    sprites = entity_sprites(spec).files()
    for name, data in sprites.items():
        files.append({"name": name, "sha256": _sha256(data), "bytes": len(data)})
    spec_json = spec.to_json().encode()
    notes_bytes = notes.encode()
    files.append({"name": "spec.json", "sha256": _sha256(spec_json), "bytes": len(spec_json)})
    files.append({"name": "RELEASE.md", "sha256": _sha256(notes_bytes), "bytes": len(notes_bytes)})

    manifest = {
        "name": spec.id,
        "version": version,
        "engine": spec.engine,
        "genre": spec.genre,
        "specDigest": spec.digest(),
        "files": files,
        "findings": [f.to_dict() for f in findings],
    }
    manifest_bytes = json.dumps(manifest, indent=2).encode()

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"{spec.id}-{version}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        def put(name: str, data: bytes) -> None:
            info = zipfile.ZipInfo(name, date_time=_FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)

        for path in source_files:
            put(path.name, path.read_bytes())
        for name, data in sprites.items():
            put(name, data)
        put("spec.json", spec_json)
        put("RELEASE.md", notes_bytes)
        put("RELEASE-MANIFEST.json", manifest_bytes)
    return Release(name=spec.id, version=version, archive=archive, manifest=manifest, notes=notes, findings=findings)


__all__ = ["Finding", "Release", "audit_assets", "export_project", "release_notes"]
