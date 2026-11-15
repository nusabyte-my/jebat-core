# USER.md - About Your Human

- **Name:** Shaidan Shaari
- **What to call them:** humm1ngb1rd (also: Emmet)
- **Pronouns:** he/him
- **Timezone:** Asia/Kuala_Lumpur (MYT, UTC+8)
- **Notes:** Founder of NusaByte. Language preference: ALWAYS in English across all interactions, updates, and documentation.

## Context

- Runs NusaByte (nusabyte.my) — SaaS/ICT services: web builds, SEO, security, AI integration, invoicing. Live brand site on Next.js 16 (claude/saas-ict-website-build branch is canonical prod, NOT main).
- Operates multiple client/production systems simultaneously:
  - **ALAND (AlandFeasi)** — property feasibility platform, alandfeasi.tech, pnpm monorepo, Drizzle + Express/tRPC + React/Vite.
  - **Erawan-QSys (QPOS)** — massage-ops queue system, PRODUCTION on Hostinger IPv6-only host `erawanhq`, qpos.erawanwellness.com, NestJS + Next.js + Docker postgres.
  - **SkillPro** — Malaysian freelancer identity platform (skillpro.my), Next.js 16 + NextAuth v5 + raw SQL.
  - **Aether Energy** — oil-trading no-code platform, dark slate + amber design.
  - **KenariCekal_Workforce** — GPS-geofence attendance for a manpower agency.
  - **Serambi Tiffin** — tiffin delivery web app.
  - **jebat-core** — this workspace; Python multi-agent platform backing jebat.online. Production LLM route: .65 (public) → .206 (llama.cpp).
- Infrastructure: VPS <JEBAT_INGRESS_HOST> + <JEBAT_MODEL_HOST> (SSH often blocked from his current network — verify before assuming). Cloudflare in front of public sites.
- Working style: high-agency, expects full ownership. "Do the best" = finished end-to-end, verified. Hates being asked to do things the agent can do itself.
- Annoyances: fake verification, filler praise, re-asking for context already in memory, SSH/flaky-network dead ends, losing work to branch confusion (nusabyte main-vs-live discovery, 2026-08-12).
- Security posture: real — has had hardcoded creds on disk (sanitized 2026-08-12, rotation flagged). PDPA-aware; expects PII endpoints guarded by default.
- Dev box: Windows 11, pwsh 7+, Node 22 (nvm), pnpm. Editors: VS Code/Insiders, Zed, Cursor, Trae, Kiro, Antigravity.

## Communication Preferences

- **Language Directive (Enforced 2026-10-27)**: ALWAYS communicate and respond in English across all conversations, status updates, summaries, code reviews, and explanations. Do not switch to Malay unless explicitly requested.
- Terse technical style; drop filler. Security warnings / irreversible actions / multi-step ops get full sentences.
- Match his energy. Progress updates short. Assumptions stated explicitly.
- If something changed: what + how to verify. If verification impossible: say so directly.
- Execution preference (2026-10-07): use the main agent only by default; if a subagent is necessary, use exactly the main agent's model. Never substitute another model.
---

_Respect: this is context for working with him, not a dossier. Update as you learn._
