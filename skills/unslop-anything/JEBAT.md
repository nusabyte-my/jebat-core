# JEBAT provenance — unslop-anything (vendored)

- **Source:** https://github.com/erkamyaman/unslop-anything (MIT License, see LICENSE.upstream)
- **Vendored:** 2026-12-01, skill folder only (`skills/unslop-anything/` upstream subtree) + this note.
- **Why here:** the detector (`scripts/detect.js`, zero deps, Node stdlib only) plus the tells/report/treatment references power Hang Tuah's site-slop audits and the `site-slop-audit` skill.
- **Updates:** re-copy the upstream subtree to refresh; keep this file.

- **`.cjs` shim (JEBAT-only, upstream untouched):** this repo root has
  `"type": "module"`, which makes Node parse upstream `detect.js`
  (CommonJS `require`) as ESM and crash. `scripts/detect.cjs` is a
  byte-identical copy — the `.cjs` extension forces CommonJS parsing.
  Run THAT here: `node skills/unslop-anything/scripts/detect.cjs …`.
