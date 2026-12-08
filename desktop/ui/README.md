# ui

SolidJS frontend (Balai UI). Vite + TypeScript, tokens imported from
`../brand/tokens.css`.

## Run

```
npm install
npm run dev        # http://localhost:5173
npm run build      # -> dist/  (consumed by src-tauri)
npm run typecheck
```

## Structure

| File | Purpose |
|---|---|
| `src/App.tsx` | Balai layout: rail, conversation canvas, context panel |
| `src/Avatar.tsx` | wayang avatar, states `idle/listening/thinking/acting/waiting/error` |
| `src/mock.ts` | typed mock data (agents, channels, messages, memory, ledger) |
| `src/styles.css` | layout and components; imports the brand tokens |

The mock data is the contract the Rust side will fill from
`jebat --mode rpc` responses (`prompt`, `models`, `skills`, `tools`).
