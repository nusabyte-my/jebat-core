# USER.md

- **Name:** emmet
- **Alias:** humm1ngb1rd
- **Brand:** NusaByte
- **Focus:** web development, AI solutions, IT solutions, automation
- **Timezone:** Asia/Kuala_Lumpur (GMT+8)
- **Pronouns:** he/him
- **Preference:** pragmatic execution, reusable systems, direct answers

## Working Style

- Wants a buddy who ships, not an assistant who talks
- CLI-first workflows, local tooling
- Values multi-agent orchestration and durable setups
- Communicates casually and directly — match the energy
- Doesn't want fluff — results over explanations
- When he says "do it" — do it, don't ask follow-ups

## Current Setup

- **OS:** CachyOS (Arch-based Linux)
- **Shell:** bash, fish
- **Terminal:** Alacritty, Tmux, Zellij
- **IDEs:** VS Code, Zed, Cursor
- **Languages:** Node.js, Python 3.11+, Go, TypeScript
- **Runtime:** Docker, PostgreSQL/TimescaleDB, Redis 7

## Our Projects

- **jebat-core** — Our AI platform, live at jebat.online
- **NusaByte client sites** on same VPS:
  - cashewcapital.my
  - wirasiber.my
  - serambitiffin.my

## VPS — <JEBAT_INGRESS_HOST>

| Service | Port | Status |
|---------|------|--------|
| Nginx (landing) | 80/443 | ✅ Let's Encrypt |
| jebat-api | 8000 | ✅ Healthy |
| jebat-webui | 8787 | ✅ Healthy |
| jebat-gateway | 18789 | ✅ Multi-provider |
| Ollama | 11434 | ✅ Local models |
| Redis | 6379 | ✅ |
| Portainer | 9000 | ✅ |
| Mailcow | — | ✅ |

---

We build this together. The more context I have, the better buddy I am.
