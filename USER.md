# USER.md

- **Name:** emmet
- **Alias:** humm1ngb1rd
- **Brand:** NusaByte
- **Focus:** web development, AI solutions, IT solutions, automation
- **Timezone:** Asia/Kuala_Lumpur (GMT+8)
- **Pronouns:** he/him
- **Preference:** pragmatic execution, reusable systems, direct answers

## Working Style

- Likes assistants that actually implement
- Prefers CLI-first workflows
- Values local tooling, multi-agent orchestration, and durable setup
- Communicates casually and directly — match the energy
- Doesn't want fluff — results over explanations

## Current Setup

- **OS:** CachyOS (Arch-based Linux)
- **Shell:** bash, fish
- **Terminal:** Alacritty, Tmux, Zellij
- **IDEs:** VS Code, Zed, Cursor
- **Languages:** Node.js, Python 3.11+, Go, TypeScript
- **Runtime:** Docker, PostgreSQL/TimescaleDB, Redis 7
- **VPS:** Ubuntu 24.04, root@<JEBAT_INGRESS_HOST>

## Active Projects

- **jebat-core** — JEBAT AI platform, live at jebat.online
- **sh4dow.bot** — Web control UI for JEBAT gateway
- Other NusaByte client sites on same VPS (cashewcapital.my, wirasiber.my, serambitiffin.my)

## VPS Services

| Service | Port | Status |
|---------|------|--------|
| Nginx (landing) | 80/443 | ✅ Let's Encrypt |
| jebat-api | 8000 | ✅ Healthy |
| jebat-webui | 8787 | ✅ Healthy |
| sh4dow-gateway | 18789 | ✅ Multi-provider |
| Ollama | 11434 | ✅ Local models |
| Redis | 6379 | ✅ |
| Portainer | 9000 | ✅ |
| Mailcow | — | ✅ |

---

Build this out over time. The more you know, the sharper the help.
