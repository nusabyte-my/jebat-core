---
name: pixel-sprites
description: "Find and extract 16x16 game sprites from the 1.4M Pixel Art Atlas (CC0) by subject or caption. Streaming lookup — no giant download. Use when a game, mascot, or pixel-art task needs real sprite references, placeholders, or training examples."
category: creative
version: "0.1.0"
metadata:
  hermes:
    tags: [pixel-art, sprites, game-assets, atlas, cc0]
    related_skills: [create-game-assets, procedural-gen, page-mascot, image]
---

# Pixel Sprites (Atlas 1.4M)

1,409,404 synthetic game sprites, native 16x16 with transparency, each with
an English caption across 6,194 subjects. Released CC0-1.0 by Angais
([dataset page](https://huggingface.co/datasets/Angais/pixel-art-atlas-1.4m)).
Generated with Krea 2 Turbo + a pixel art LoRA — treat captions as
approximate labels (image-caption agreement was NOT systematically
reviewed). Check the image before trusting the caption for scoring.

## Look up sprites (no download)

Stream and filter — nothing large ever lands on disk:

```python
from datasets import load_dataset

rows = load_dataset("Angais/pixel-art-atlas-1.4m", split="train", streaming=True)
want = [r for r, row in enumerate(rows) if "slime" in row["subject"].lower()]
# stop after enough hits; each row: image (RGBA PIL), caption, subject, row_id
```

Filter on `subject` for categories (slime, sword, potion…), on `caption`
for descriptions. Keep hit lists small (dozens, not thousands).

## Extract to PNG

```python
example = next(iter(rows))  # a filtered row
example["image"].save("slime.png")  # native 16x16 RGBA
```

Upscale with nearest-neighbour only (`resize((128,128), Image.NEAREST)`).
Bilinear filtering destroys pixel art — never use it.

## Compact NumPy form (bulk work)

`tokens.npy` holds 256 palette indices per row (row-major, 0 = transparent);
`palette.npy` holds the RGB colours; `captions.json` / `objects.json` are
parallel caption/subject lists. Memory-map, never load whole:

```python
import numpy as np
from PIL import Image
tokens = np.load("tokens.npy", mmap_mode="r", allow_pickle=False)
palette = np.load("palette.npy", allow_pickle=False)
pixels = tokens[i].reshape(16, 16)
rgba = np.dstack((palette[pixels], (pixels != 0).astype("uint8") * 255))
Image.fromarray(rgba).save("example.png")
```

## Rules

- CC0 covers the sprites/captions as released — not third-party trademarks
  that may appear in them. Check before commercial use.
- Captions are approximate. Look at the sprite; quote the pixels, not the caption.
- 16x16 native. No smoothing, ever.
