# assets

Brand assets for JEBAT Desktop. Master art is vector; PNG is exported, never
the source.

## Avatar (wayang warrior with keris)

| File | Purpose |
|---|---|
| `avatar.svg` | Animated master. CSS states via `is-idle` / `is-listening` / `is-thinking` / `is-acting` / `is-waiting` / `is-error` on `.jebat-avatar`. Respects `prefers-reduced-motion`. |
| `avatar-1024.png` / `avatar-2048.png` | High-res exports of the master, for docs, store listings and social cards. |
| `avatar-states/avatar-<state>.svg` | Static per-state variants (animation frozen at the state's pose). |
| `avatar-states/avatar-<state>.png` | 1024px exports of each state, for sprite use or README/docs. |
| `tray-32.png` / `tray-64.png` | Tray-sized fallbacks. |

State semantics:

| State | Cue |
|---|---|
| idle | solid faint ring, keris upright, slow breath |
| listening | bright ring, sound arcs, keris lowered |
| thinking | dashed ring, orbit dots, keris upright, diamond pulsing |
| acting | thick ring, keris thrust forward, motion lines |
| waiting | bright solid ring, pause bars, keris horizontal |
| error | red dashed ring, desaturated bronze, crack across the face |

## App icon

| File | Purpose |
|---|---|
| `icon.svg` | Master icon (1024 viewBox, rounded-square plate). |
| `icons/jebat-1024.png` | Full-size export. |
| `icons/png/jebat-{16,24,32,48,64,128,256,512}.png` | Size ladder. |
| `icons/jebat.ico` | Windows (16-256). |
| `icons/jebat.icns` | macOS. |
| `icons/jebat.iconset/` | macOS iconset source, if `iconutil` is preferred. |

Regenerate:

```
for s in 16 24 32 48 64 128 256 512; do
  rsvg-convert -w $s -h $s icon.svg -o icons/png/jebat-$s.png
done
magick icons/png/jebat-{16,24,32,48,64,128,256}.png icons/jebat.ico
magick icons/jebat-1024.png icons/jebat.icns
```

## Color

Bronze `#C97A40` is the only accent. Canvas `#101112`. See
`../brand/BRAND.md` and `../brand/tokens.css`.
