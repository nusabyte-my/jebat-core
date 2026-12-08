---
name: site-slop-audit
description: "Audit an entire website for AI slop (looks-generated UI/UX, dead controls, lying numbers, template sameness). Evidence-first: score it, write the report, and suggest the ONE highest-leverage fix. Use when asked to audit, review, critique, or unslop a website, landing page, or web app."
category: creative
version: "0.1.0"
metadata:
  hermes:
    tags: [slop-audit, website-review, ai-generated-ui, detector, redline, substance-check]
    related_skills: [unslop-anything, unslop, jebat-creative, page-mascot]
---

# Site Slop Audit

You audit a whole website for AI slop and end with **one** suggested fix — the single change with the most leverage. Composed from three upstream methods (all vendored under `skills/`):

- **Detector** (`../unslop-anything/`): `node scripts/detect.js <dirs> --json` on code (33 rules: gradients, nested cards, emoji icons, dead controls, invented stats…), or the tells checklists (`reference/tells.md`, `reference/web.md`) against live HTML when no code is available.
- **Redline pass** (`../unslop/`): craft over chrome, one bright element, deliberate copy — judge whether the site looks like *itself* or every other generated app.
- **Substance check** (adapted from fabriziosalmi/brutal-coding-tool's repo-audit rubric to live sites): claims vs evidence — every statistic traced to a source, every button pressed (even mentally) to prove it works, every "trusted by" counted.

## Procedure

1. **Inventory.** Homepage + the pages holding the main action (max ~6). Live-fetch each; if a repo is provided, run the detector on its source too.
2. **Detect.** Score out of 24 per screen (unslop-anything `reference/report.md` format). List every hit with file/line or URL + selector.
3. **Redline.** One pass per screen: spacing, color, icons, copy, type, layout. Is there one bright element? Would this screen belong to any product?
4. **Substance.** Verify the three lies: numbers nobody measured, controls that do nothing, copy that shouts ("Unlock your potential").
5. **Report.** Rank blockers (broken/slow/lying) above visuals. Honest states only: mark what you estimated vs measured.
6. **ONE fix.** Suggest exactly one change — the highest-leverage single fix — with the file/screen and the expected effect. More available on request, never unasked.

Rules: no edits without the keeper's go-ahead (audit first, treat later). Quote the canon of evidence: URL, selector, or file:line for every finding.
