# JEBAT provenance — pixel-sprites (reference skill, no vendored data)

- **Source:** https://huggingface.co/datasets/Angais/pixel-art-atlas-1.4m (CC0-1.0, 1.4M synthetic 16x16 sprites + English captions, 6,194 subjects)
- **Vendored:** nothing (dataset is gigabytes; this skill is know-how + streaming patterns only).
- **Why here:** sprite lookup for game work, mascots, and pixel-art tasks. Pairs with `create-game-assets` and `procedural-gen` skills.
- **Cost note:** streaming reads are free; bulk `tokens.npy` work needs disk + RAM on the executing host.
