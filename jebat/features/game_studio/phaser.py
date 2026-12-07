"""The Phaser adapter: a GameSpec in, a playable web project out.

The MVP from the plan's section 6: Phaser 2D runtime, no build step. A built
project is four files:

  index.html   the page, dark and quiet, one canvas
  logic.js     the game's rules in pure JavaScript -- entities, movement,
               collisions, objectives -- deterministic per scene seed and
               runnable under node with no Phaser at all
  game.js      the Phaser scene: draws logic.js's state and feeds it input
  manifest.json the spec digest, engine, and file list

Splitting logic from rendering is what makes a generated game testable: the
tests run logic.js under node, replay input, and check the objective --
no browser, no screenshots. Phaser itself is loaded from a vendored file if
one exists, else a CDN URL the caller names (the network is the caller's
problem, not the adapter's).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jebat.features.game_studio.spec import GameSpec, validate_spec

DEFAULT_PHASER_URL = "https://cdn.jsdelivr.net/npm/phaser@3/dist/phaser.min.js"

# The palette the page and the HUD use when a spec says nothing prettier.
_INK = "#e8e2d8"
_PAPER = "#14110e"
_ACCENT = "#c97a40"

_LOGic_JS = r"""// Jebat game logic -- pure, deterministic, no Phaser.
// Generated from a GameSpec; edit the spec, not this file.
const SPEC = __SPEC__;

// entity id -> its own sprite (data URI), from image_gen.entity_sprites; a kind
// whose entities are not listed falls back to SPRITES_BY_KIND, then to the drawn rect.
const SPRITES = __SPRITES__;
const SPRITES_BY_KIND = __SPRITES_BY_KIND__;

function mulberry32(a) {
  return function () {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

const WIDTH = 960, HEIGHT = 540, GROUND = 440, DT = 1 / 60;

function spawn(sceneId) {
  const scene = SPEC.scenes.find((s) => s.id === sceneId) || SPEC.scenes[0];
  const rng = mulberry32((scene.seed || 1) >>> 0);
  const state = {
    sceneId: scene.id, genre: SPEC.genre, tick: 0, score: 0, won: false,
    entities: [], player: null,
  };
  for (let i = 0; i < 12; i++) {
    state.entities.push({ id: "tile-" + i, kind: "tile", x: i * 80, y: GROUND, w: 80, h: 100 });
  }
  const player = { id: "player", kind: "player", x: 40, y: GROUND - 48, w: 32, h: 48, vy: 0, onGround: true };
  state.player = player;
  state.entities.push(player);
  const authored = (scene.entities || []).filter((e) => e.kind === "item");
  const count = Math.max(authored.length, 5);
  // The seed moves the level: item heights and enemy placement are drawn
  // from it, so a seed sweep is a real sweep and not the same run renamed.
  for (let i = 0; i < count; i++) {
    state.entities.push({
      id: "item-" + i, kind: "item",
      x: 160 + i * 130, y: GROUND - 80 - Math.floor(rng() * 3) * 60,
      w: 20, h: 20, collected: false,
    });
  }
  state.entities.push({ id: "goal", kind: "goal", x: 900, y: GROUND - 140, w: 24, h: 140 });
  for (let i = 0; i < 3; i++) {
    state.entities.push({
      id: "enemy-" + i, kind: "enemy", x: 300 + i * 220 + Math.floor(rng() * 80), y: GROUND - 32,
      w: 28, h: 32, dir: rng() < 0.5 ? 1 : -1,
    });
  }
  return state;
}

function overlaps(a, b) {
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

function step(state, input) {
  if (state.won) return state;
  input = input || {};
  state.tick += 1;
  if (state.iframes > 0) state.iframes -= 1;
  const p = state.player;
  const speed = 4;
  if (input.left) p.x -= speed;
  if (input.right) p.x += speed;
  p.x = Math.max(0, Math.min(WIDTH - p.w, p.x));

  const genre = state.genre;
  if (genre === "platformer" || genre === "shooter") {
    if (input.jump && p.onGround) { p.vy = -11; p.onGround = false; play("jump"); }
    p.vy += 0.55;
    p.y += p.vy;
    p.onGround = false;
    for (const e of state.entities) {
      if (e.kind !== "tile") continue;
      if (overlaps(p, e) && p.vy >= 0 && p.y + p.h - p.vy <= e.y + 8) {
        p.y = e.y - p.h; p.vy = 0; p.onGround = true;
      }
    }
    if (p.y > HEIGHT) { p.x = 40; p.y = GROUND - 48; p.vy = 0; }
    if (genre === "shooter" && input.fire && state.tick % 6 === 0) {
      state.shots = (state.shots || []).concat([{ x: p.x + p.w, y: p.y + 20, w: 12, h: 4 }]);
    }
  } else if (genre === "strategy") {
    // hex-ish grid: the player claims a tile per turn
    if (input.right && state.tick % 12 === 0) state.score += 5;
  } else if (genre === "tower-defense") {
    if (input.jump && state.tick % 30 === 0) state.score += 5;
  } else if (genre === "simulation") {
    if (input.jump && state.tick % 40 === 0) state.score += 3;
  } else if (genre === "puzzle") {
    if (input.jump && state.tick % 15 === 0) state.score += 5;
  } else if (genre === "idle") {
    state.score += Math.floor(state.tick / 60) + 1;
  } else if (genre === "rpg") {
    if (input.jump && state.tick % 20 === 0) state.score += 5;
  }

  for (const shot of state.shots || []) shot.x += 10;
  state.shots = (state.shots || []).filter((s) => s.x < WIDTH);

  for (const e of state.entities) {
    if (e.kind === "item" && !e.collected && overlaps(p, e)) {
      e.collected = true; state.score += 10; play("coin");
    } else if (e.kind === "goal" && overlaps(p, e)) {
      state.touchedGoal = true;
    } else if (e.kind === "enemy") {
      e.x += e.dir * 1.5;
      if (e.x < 120 || e.x > WIDTH - 140) e.dir *= -1;
      if (overlaps(p, e)) {
        // A hit only costs in the action genres, and costs once: after it the
        // player is briefly invulnerable, or a wandering enemy could pin them
        // forever and a seed sweep would measure luck instead of design.
        if ((state.genre === "platformer" || state.genre === "shooter") && (state.iframes || 0) <= 0) {
          state.score = Math.max(0, state.score - 10);
          p.x = Math.max(0, p.x - 40);
          state.iframes = 45;
          play("hit");
        }
      }
    }
  }
  if (objectivesMet(state) && !state.won) { state.won = true; play("win"); }
  return state;
}

function objectivesMet(state) {
  const objs = SPEC.objectives || [];
  if (!objs.length) return !!state.touchedGoal;
  return objs.every((o) => {
    if (o.kind === "collect") return state.entities.every((e) => e.kind !== "item" || e.collected);
    if (o.kind === "score") return state.score >= 50;
    if (o.kind === "survive") return state.tick >= 1800;
    if (o.kind === "defeat") return state.tick >= 600;
    if (o.kind === "puzzle") return state.score >= 40;
    return !!state.touchedGoal;
  });
}

const SFX = __SFX__;
let audioCtx = null;
function play(name) {
  if (typeof window === "undefined" || !SFX[name]) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const bytes = Uint8Array.from(atob(SFX[name]), (c) => c.charCodeAt(0));
    audioCtx.decodeAudioData(bytes.buffer.slice(0)).then((buffer) => {
      const src = audioCtx.createBufferSource();
      src.buffer = buffer;
      src.connect(audioCtx.destination);
      src.start();
    }).catch(() => {});
  } catch (e) { /* sound is feedback, never a failure */ }
}

const api = { SPEC, SPRITES, SPRITES_BY_KIND, WIDTH, HEIGHT, spawn, step, objectivesMet, play, SFX };
if (typeof module !== "undefined" && module.exports) module.exports = api;
if (typeof window !== "undefined") window.JebatLogic = api;
"""

_GAME_JS = r"""// Jebat Phaser scene -- draws logic.js's state, feeds it the keyboard.
const LOGIC = window.JebatLogic;

class MainScene extends Phaser.Scene {
  constructor() { super("main"); }
  create() {
    const first = LOGIC.SPEC.scenes[0];
    this.state = LOGIC.spawn(first.id);
    this.g = this.add.graphics();
    this.hud = this.add.text(16, 16, "", {
      fontFamily: "monospace", fontSize: "16px", color: "__INK__",
    });
    // One texture per entity (and per kind, for the unlisted ones), loaded from
    // the data-URI sprites embedded in logic.js -- no asset server, no fetch.
    const urls = { ...LOGIC.SPRITES_BY_KIND, ...LOGIC.SPRITES };
    for (const [key, url] of Object.entries(urls)) this.textures.addBase64(key, url);
    this.cursors = this.input.keyboard.createCursorKeys();
    this.keys = this.input.keyboard.addKeys("W,A,S,D,SPACE");
  }
  update() {
    const input = {
      left: this.cursors.left.isDown || this.keys.A.isDown,
      right: this.cursors.right.isDown || this.keys.D.isDown,
      jump: this.cursors.up.isDown || this.keys.W.isDown || this.keys.SPACE.isDown,
    };
    LOGIC.step(this.state, input);
    this.draw();
  }
  draw() {
    const s = this.state, g = this.g;
    g.clear();
    for (const e of s.entities) {
      if (e.kind === "item" && e.collected) continue;
      const key = LOGIC.SPRITES[e.id] || LOGIC.SPRITES_BY_KIND[e.kind];
      // id's own sprite first, then the kind's, then the drawn rectangle.
      if (key && this.textures.exists(key)) {
        this.add.image(e.x + e.w / 2, e.y + e.h / 2, key).setDisplaySize(e.w, e.h).setDepth(1);
        continue;
      }
      if (e.kind === "tile") g.fillStyle(0x3b342c, 1);
      else if (e.kind === "item") g.fillStyle(0xd9a441, 1);
      else if (e.kind === "enemy") g.fillStyle(0xb8453f, 1);
      else if (e.kind === "goal") g.fillStyle(0x6fa86f, 1);
      else if (e.kind === "player") g.fillStyle(0xe8e2d8, 1);
      else continue;
      g.fillRect(e.x, e.y, e.w, e.h);
    }
    const objective = (LOGIC.SPEC.objectives[0] || {}).description || "reach the goal";
    this.hud.setText(
      `${LOGIC.SPEC.title || LOGIC.SPEC.id}  |  score ${s.score}  |  ${objective}` +
      (s.won ? "  |  WON" : "")
    );
  }
}

new Phaser.Game({
  type: Phaser.AUTO, width: LOGIC.WIDTH, height: LOGIC.HEIGHT,
  backgroundColor: "__PAPER__", parent: "game", scene: MainScene,
});
"""

_INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  html, body { margin: 0; height: 100%; background: __PAPER__; color: __INK__; }
  body { display: grid; place-items: center; font-family: ui-monospace, monospace; }
  #game { box-shadow: 0 0 0 1px #2a251f; }
  canvas { display: block; }
</style>
</head>
<body>
<div id="game"></div>
<script src="__PHASER__"></script>
<script src="logic.js"></script>
<script src="game.js"></script>
</body>
</html>
"""


@dataclass
class GeneratedProject:
    """An engine project in memory: file name -> text, plus its identity."""

    engine: str
    digest: str
    files: dict[str, str] = field(default_factory=dict)

    def write(self, out_dir: str | Path) -> Path:
        root = Path(out_dir)
        root.mkdir(parents=True, exist_ok=True)
        for name, text in self.files.items():
            (root / name).write_text(text, encoding="utf-8")
        return root


def _palette(spec: GameSpec) -> tuple[str, str, str]:
    """(paper, ink, accent) from the artBible's palette, when it names hex colors."""
    paper, ink, accent = _PAPER, _INK, _ACCENT
    raw = " ".join(str(v) for v in spec.artBible.values())
    hexes = re.findall(r"#[0-9a-fA-F]{6}\b", raw)
    if hexes:
        accent = hexes[0].lower()
    return paper, ink, accent


def _data_uri(png: bytes) -> str:
    """A PNG as a data URI, so a generated game needs no asset server."""
    import base64

    return "data:image/png;base64," + base64.b64encode(png).decode()


def build_phaser_project(spec: GameSpec | dict[str, Any], phaser_url: str = DEFAULT_PHASER_URL) -> GeneratedProject:
    """Compile a spec into a playable Phaser project (no build step)."""
    if not isinstance(spec, GameSpec):
        spec = validate_spec(spec)
    paper, ink, _accent = _palette(spec)
    spec_json = json.dumps(spec.model_dump(), indent=None)


    import base64

    from jebat.features.game_studio.image_gen import entity_sprites
    from jebat.features.game_studio.sound import sfx_kit

    kit = {name: base64.b64encode(data).decode() for name, data in sfx_kit().items()}
    art = entity_sprites(spec)
    sprites = {e.entity_id: _data_uri(e.png) for e in art.entities}
    sprites_by_kind = {kind: _data_uri(data) for kind, data in art.by_kind.items()}
    logic = (
        _LOGic_JS.replace("__SPEC__", spec_json)
        .replace("__SFX__", json.dumps(kit))
        .replace("__SPRITES__", json.dumps(sprites))
        .replace("__SPRITES_BY_KIND__", json.dumps(sprites_by_kind))
    )
    game = _GAME_JS.replace("__INK__", ink).replace("__PAPER__", paper)
    title = spec.title or spec.id
    index = (
        _INDEX_HTML.replace("__TITLE__", title)
        .replace("__PAPER__", paper)
        .replace("__INK__", ink)
        .replace("__PHASER__", phaser_url)
    )
    manifest = json.dumps(
        {
            "engine": "phaser",
            "specId": spec.id,
            "specDigest": spec.digest(),
            "genre": spec.genre,
            "files": ["index.html", "logic.js", "game.js"],
        },
        indent=2,
    )
    return GeneratedProject(
        engine="phaser",
        digest=spec.digest(),
        files={
            "index.html": index,
            "logic.js": logic,
            "game.js": game,
            "manifest.json": manifest,
        },
    )


def write_phaser_project(
    spec: GameSpec | dict[str, Any],
    out_dir: str | Path,
    phaser_url: str = DEFAULT_PHASER_URL,
) -> Path:
    """Build the project and write it to [out_dir]."""
    return build_phaser_project(spec, phaser_url=phaser_url).write(out_dir)


__all__ = ["DEFAULT_PHASER_URL", "GeneratedProject", "build_phaser_project", "write_phaser_project"]
