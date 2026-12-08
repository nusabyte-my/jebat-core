"""Build & publish: the audit, the notes, and a byte-reproducible release."""

import json
import zipfile

import pytest

from jebat.features.game_studio.export import export_project
from jebat.features.game_studio.phaser import write_phaser_project
from jebat.features.game_studio.spec import compile_spec

pytestmark = pytest.mark.unit


def _project(tmp_path):
    spec = compile_spec("a jump platformer with coins")
    write_phaser_project(spec, tmp_path / "game")
    return spec, tmp_path / "game"


def test_a_release_is_reproducible(tmp_path) -> None:
    spec, project = _project(tmp_path)
    a = export_project(spec, project, tmp_path / "rel-a")
    b = export_project(spec, project, tmp_path / "rel-b")
    assert a.archive_sha256 == b.archive_sha256  # same bytes, no clock in the manifest
    assert a.manifest == b.manifest
    names = zipfile.ZipFile(a.archive).namelist()
    assert len(names) == len(set(names))  # no shadowed entries
    assert {"spec.json", "RELEASE.md", "RELEASE-MANIFEST.json"} <= set(names)


def test_the_spec_travels_for_remixing(tmp_path) -> None:
    spec, project = _project(tmp_path)
    r = export_project(spec, project, tmp_path / "rel")
    with zipfile.ZipFile(r.archive) as zf:
        embedded = json.loads(zf.read("spec.json"))
    assert embedded["id"] == spec.id and embedded["version"] == spec.version


def test_the_audit_is_honest(tmp_path) -> None:
    spec, project = _project(tmp_path)
    r = export_project(spec, project, tmp_path / "rel")
    rules = {(f.rule, f.severity) for f in r.findings}
    assert ("external-dependency", "info") in rules  # the CDN is named, not hidden
    # a sprite with no license is a warning, not a pass
    spec.scenes[0].entities[0].sprite = "hero.png"
    r2 = export_project(spec, project, tmp_path / "rel-2")
    assert any(f.rule == "asset-license" and f.severity == "warn" for f in r2.findings)
    # with the license recorded, the warning is gone
    r3 = export_project(spec, project, tmp_path / "rel-3", licenses={"hero.png": "CC0"})
    assert not any(f.rule == "asset-license" and f.severity == "warn" for f in r3.findings)


def test_notes_come_from_the_spec(tmp_path) -> None:
    spec, project = _project(tmp_path)
    r = export_project(spec, project, tmp_path / "rel", version="1.2.3")
    assert "# " in r.notes and "1.2.3" in r.notes
    assert spec.coreLoop in r.notes
    assert spec.digest() in r.notes


def test_empty_or_missing_project_is_refused(tmp_path) -> None:
    spec = compile_spec("a platformer")
    with pytest.raises(ValueError, match="no project directory"):
        export_project(spec, tmp_path / "nope", tmp_path / "rel")
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="empty"):
        export_project(spec, tmp_path / "empty", tmp_path / "rel")


def test_a_release_carries_its_sprites(tmp_path) -> None:
    spec, project = _project(tmp_path)
    r = export_project(spec, project, tmp_path / "rel")
    names = zipfile.ZipFile(r.archive).namelist()
    sprite_names = {n for n in names if n.startswith("sprites/")}
    assert sprite_names  # the art travels with the release
    assert all(n in {f["name"] for f in r.manifest["files"]} for n in sprite_names)
    # and the notes say where the art came from
    assert "sprites/" in r.notes
