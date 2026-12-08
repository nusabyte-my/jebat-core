// NEXT_PUBLIC_* is inlined into the client bundle at build time, so this URL
// is public by construction: point it at the WebUI's own origin (or leave it
// empty for same-origin) and never at a host that also serves other tenants.
const API_BASE =
  (typeof process !== 'undefined' && process.env.NEXT_PUBLIC_API_URL) || '';

export interface ChatRequest {
  message: string;
  user_id?: string;
  mode?: string;
  stream?: boolean;
  system_prompt?: string;
  session_id?: string;
  temperature?: number;
  max_tokens?: number;
}

/** The persisted auth record: sessionStorage by default, localStorage when "remember" was chosen. */
function authRecord(): { state?: { accessToken?: string | null } } | null {
  if (typeof window === 'undefined') return null;
  for (const store of [sessionStorage, localStorage]) {
    const raw = store.getItem('jebat-auth');
    if (!raw) continue;
    try {
      const parsed = JSON.parse(raw);
      return parsed.state ?? parsed; // zustand's envelope, or the bare state
    } catch {
      continue; // one corrupt store must not hide a valid one in the other
    }
  }
  return null;
}

function authHeaders(): Record<string, string> {
  const token = authRecord()?.state?.accessToken;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    throw new Error(`API ${res.status}: ${body.slice(0, 200) || res.statusText}`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function chatStream(
  payload: ChatRequest,
  onChunk: (text: string) => void,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ ...payload, stream: true }),
  });
  if (!res.ok || !res.body) {
    const body = await res.text().catch(() => '');
    throw new Error(`Stream ${res.status}: ${body.slice(0, 200) || res.statusText}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split('\n\n');
    buffer = frames.pop() ?? '';
    for (const frame of frames) {
      for (const line of frame.split('\n')) {
        const text = line.trim();
        if (!text.startsWith('data:')) continue;
        const data = text.slice(5).trim();
        if (data === '[DONE]' || data === '') continue;
        try {
          const event = JSON.parse(data) as {
            type?: string;
            text?: string;
            message?: string;
          };
          if (event.type === 'token' && event.text) onChunk(event.text);
          else if (event.type === 'error')
            throw new Error(event.message || 'Stream error');
        } catch (err) {
          if (err instanceof SyntaxError) continue;
          throw err;
        }
      }
    }
  }
}

export const api = {
  get: <T>(path: string): Promise<T> => request<T>(path),
  post: <T>(path: string, body: unknown): Promise<T> =>
    request<T>(path, { method: 'POST', body: JSON.stringify(body) }),
  chatStream,
};
