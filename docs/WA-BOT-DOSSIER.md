# WA-Bot — Complete Dossier (the old bot, fully mapped)

**Date:** 2026-12-01 · **Source:** `/home/humm1ngb1rd/jebatcore/wa-bot/` (read in full: main.py 316 ln, engine.py 396 ln, store.py 399 ln, brand.py, README, requirements, compose wiring)
**Purpose:** everything the old bot knows and does, in one place — the base to port into Warkah.

---

## 1. What it is

A FastAPI conversational engine (`:8086`) that sits *behind* a WhatsApp gateway (`wa-router` → `wa-meta`/`wa-baileys`) and answers every inbound message. Outward brand: **Prodigy Home Tuition — "AI-Powered SPM & IGCSE Tuition Malaysia"** — but the framework is multi-tenant: all brand strings live in one file (`app/brand.py`).

Contract (identical to what our warkah gateway serves):

```
POST /api/v1/webhook  {"backend","event":"message","from","name","text","message_id","timestamp"}
→ 200 {"replies": ["..."]}        (always 200; [] = silence)
```

## 2. The pipeline (engine.process_message, exact order)

1. **Trim** input to 1000 chars; empty → silence.
2. **Per-chat asyncio.Lock** — no race on concurrent messages from one phone.
3. **Persist** inbound message + upsert chat row (SQLite WAL).
4. **Handoff check**: if `handoff=1` (staff mode), stay silent unless the user types `*bot`.
5. **Commands** (Malay, work with or without `*`, checked before everything):
   - `*menu` / `*help` — branded menu (6 numbered options)
   - `*daftar` — starts the 4-turn intake state machine
   - `*bayar` / `*fees` — payment details (bank/account from brand.py)
   - `*manual` / `*admin` — human handoff (`handoff=1`, state cleared)
   - `*bot` — reactivates automation
   - `cancel` / `batal` — aborts an in-flight intake
6. **Intake state machine** (per-chat `state` JSON): `waiting_name` → `waiting_subject` → `waiting_level` → `students` row (status `pending`), state cleared, exact confirmation reply.
7. **Rule engine**: active rules ordered by priority ASC; match types `exact` / `contains` / `starts`, case-insensitive; first hit wins.
8. **AI fallback** (OpenAI `gpt-4o-mini`, 10s timeout, Malaysian bilingual concierge persona) → on missing key/timeout: default greeting + `*menu` hint.
9. Every outbound reply passes `_sanitize_reply` (strips ADMIN_TOKEN / OPENAI_API_KEY if echoed) and is persisted.

## 3. Data (SQLite WAL, `./data/wa-bot.db`)

| Table | Key columns |
|---|---|
| `chats` | phone (unique), name, state (JSON), handoff, created/updated |
| `messages` | phone, direction in/out, text, backend, created_at |
| `rules` | match, match_type, reply, priority, active |
| `students` | parent_phone, name, subject, level, status, created_at |

Seeded on fresh start (rules table empty): `harga`, `trial`, `jadual|schedule`, `hi|hello|hai` — priority 200, Prodigy copy.

## 4. Admin API (X-Admin-Token header, 401 otherwise)

`GET /health` (public: status + ai bool) · rules list/create/delete · students list · chats list (with last message) · chat message history `?limit=100` · stats (messages_in/out, active_chats, students, handoffs_flagged).

## 5. Config

`PORT=8086` · `BOT_DB_PATH` · `ADMIN_TOKEN` (default `dev-admin-token` — rotate!) · `OPENAI_API_KEY` (optional) · `AI_MODEL=gpt-4o-mini` · `LOG_LEVEL`.

Docker wiring (`docker-compose.wa-hybrid.yml`): `wa-bot` on the `wa-net` network; `wa-router` env `BOT_URL=http://wa-bot:8086`, health-probes `/health`, falls back meta→baileys.

## 6. What's good (port as-is)

- The **webhook contract** — same shape our warkah gateway already speaks.
- **Per-chat lock** — correct concurrency model for one phone.
- **Handoff ↔ bot toggle** (`*manual`/`*bot`) — human-in-the-loop at chat level; Warkah lacks this today.
- **Intake state machine** — 4-turn registration is exactly the "vertical template" pattern the strategy doc wants.
- **Priority rule engine** — cheap, inspectable, operator-editable auto-replies (admin CRUD already built).
- **Reply sanitization** (token redaction) and the **always-200-with-replies** degrade contract.
- **Message persistence + admin history/stats** — chat CRM for free.

## 7. What's weak (don't port)

- **No auth on the webhook** — anyone who can reach :8086 can impersonate inbound messages.
- **SQLite row-per-chat state** — fine at this scale; but keep chat state in the channel layer, not the engine.
- **Single OpenAI fallback, string-built prompts** — replaced by Warkah's NIM+Groq chain and the pencil loop.
- **Brand copy hardcoded in Python** — for Warkah, brand = data file per deployment (template spawn, `jebat agent create`).
- **No verdicts/evidence** — replies have no receipts; Warkah's ledger is the differentiator.

## 8. Port plan into Warkah (the synthesis)

```
WA gateway (warkah, baileys rc14)
   │ /api/wa/webhook → gate (admin/co-admin/LID)
   ▼
channel "bot skills" layer (new, per-deployment brand data file):
   commands (*menu/*manual/*bot/*daftar/…)
   + handoff toggle + per-chat lock + chat state
   + priority rules (per-deployment JSON, admin CRUD)
   ▼  (only unmatched, directive-shaped text)
warkah mission loop (NIM + gates + ledger + Penyerang/Phase2-4)
   ▼ verdict reply back to the chat
```

Keep the old bot's *conversational furniture* (commands, intake, rules, handoff, history) as a channel skill layer in front of the engine; real work falls through to governed missions with receipts. Intake completion can itself fire a mission ("record the lead in the ledger, draft the confirmation").
