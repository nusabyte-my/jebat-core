export type AgentState =
  | "idle"
  | "listening"
  | "thinking"
  | "acting"
  | "waiting"
  | "error";

export interface Agent {
  id: string;
  name: string;
  role: string;
  state: AgentState;
  model: string;
}

export interface Channel {
  id: string;
  name: string;
  kind: "telegram" | "whatsapp" | "discord" | "email";
  unread: number;
}

export interface ToolCall {
  id: string;
  tool: string;
  arg: string;
  verdict: "PASS" | "FAIL" | "ADVISORY" | "GATED";
  sandbox: "bwrap" | "docker" | "seatbelt" | "appcontainer" | "microvm";
  ms: number;
  /** Start of the tool's real output, when the runtime reported it. */
  out?: string;
}

export interface Handshake {
  from: string;
  to: string;
  task: string;
  status: "requested" | "pending" | "accepted" | "working" | "done" | "declined" | "error";
  note?: string;
  /** When the specialist started and finished, for the elapsed time on the card. */
  since?: number;
  doneAt?: number;
  /** Tail of the specialist's output while it works, streamed into the card. */
  live?: string;
  /** When the last streamed delta arrived - a long silence means a retry is likely. */
  liveAt?: number;
}

export interface Message {
  id: string;
  agentId: string;
  role: "user" | "agent";
  text: string;
  tools?: ToolCall[];
  handshake?: Handshake;
  /** Text is still arriving from the runtime; the final reply replaces it. */
  streaming?: boolean;
  /** Model that answered (from the runtime reply), shown as a chip. */
  model?: string;
  provider?: string;
}

export interface MemoryTrace {
  id: string;
  text: string;
  strength: number;
}

export interface LedgerEntry {
  seq: number;
  hash: string;
  what: string;
}

export const agents: Agent[] = [
  { id: "jebat", name: "JEBAT", role: "Panglima", state: "acting", model: "fiq/claude-opus-4.8" },
  { id: "lekir", name: "Hang Lekir", role: "Fullstack", state: "thinking", model: "gpt-codex" },
  { id: "lekiu", name: "Hang Lekiu", role: "Exposure audit", state: "idle", model: "local/qwen3" },
  { id: "sari", name: "Walinong Sari", role: "SEO", state: "waiting", model: "gemini-2.5-pro" },
];

export const channels: Channel[] = [
  { id: "tg", name: "Telegram", kind: "telegram", unread: 2 },
  { id: "wa", name: "WhatsApp", kind: "whatsapp", unread: 0 },
  { id: "dc", name: "Discord", kind: "discord", unread: 5 },
  { id: "em", name: "Email", kind: "email", unread: 1 },
];

export const messages: Message[] = [
  {
    id: "m1",
    agentId: "jebat",
    role: "user",
    text: "find how voucher redemption payments are recorded, then fix the refund path",
  },
  {
    id: "m2",
    agentId: "jebat",
    role: "agent",
    text: "grepped the payments and vouchers services. redemption is written in payments.service.ts, and the refund adjustment restores balance through VouchersService.restore(). patching the refund path now.",
    tools: [
      { id: "t1", tool: "grep", arg: "voucher redeem", verdict: "PASS", sandbox: "bwrap", ms: 41 },
      { id: "t2", tool: "read_file", arg: "apps/api/src/payments/payments.service.ts", verdict: "PASS", sandbox: "bwrap", ms: 12 },
      { id: "t3", tool: "apply_patch", arg: "payments.service.ts", verdict: "GATED", sandbox: "bwrap", ms: 0 },
    ],
  },
];

export const memory: MemoryTrace[] = [
  { id: "mem-114", text: "voucher refunds restore balance via VouchersService.restore()", strength: 0.82 },
  { id: "mem-097", text: "SQL Accounting imports live in apps/api/src/reports", strength: 0.61 },
  { id: "mem-052", text: "Jack prefers bronze over lime in app chrome", strength: 0.44 },
];

export const ledger: LedgerEntry[] = [
  { seq: 1041, hash: "9c1f…e02a", what: "grep voucher redeem" },
  { seq: 1042, hash: "4be7…71c9", what: "read payments.service.ts" },
  { seq: 1043, hash: "a8d2…3f14", what: "apply_patch (gated)" },
];
