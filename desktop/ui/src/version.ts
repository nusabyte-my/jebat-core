/**
 * Version strip shown at the top of the app.
 *
 * Two facts, one line: the desktop build, and the MCP server it is paired
 * with (so an update on jebat.online is visible without opening settings).
 */

import { createSignal } from "solid-js";
import { appVersion, mcpPairing, type McpPairing } from "./bridge";

export const [appVer, setAppVer] = createSignal("");
export const [pairingInfo, setPairingInfo] = createSignal<McpPairing | null>(null);

export function versionLine(): string {
  const p = pairingInfo();
  const own = appVer() ? `v${appVer()}` : "";
  if (!p) return own;
  const server = `${p.server_name} ${p.server_version}`;
  return own ? `${own} · mcp ${server}` : `mcp ${server}`;
}

/** Re-read both facts from the shell (on boot, and after pairing changes). */
export async function refreshVersion(): Promise<void> {
  try {
    setAppVer(await appVersion());
  } catch {
    /* shell not ready */
  }
  try {
    setPairingInfo(await mcpPairing());
  } catch {
    /* not paired */
  }
}
