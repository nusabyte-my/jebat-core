"""OpenAI-compatible client. Defaults to local Inkling on :8082."""
import json
import os
import urllib.request
from .config import LLM_BASE, MODEL


class LLM:
    # Primary model first; later entries are fallbacks on connection failure.
    FALLBACKS = {
        "qwen35heresy:latest": ["http://127.0.0.1:11434/v1", "http://127.0.0.1:8082/v1"],
        "inkling-2-mini": ["http://127.0.0.1:8082/v1", "http://127.0.0.1:11434/v1"],
    }

    def __init__(self, base=None, model=None, api_key=None):
        self.base = (base or LLM_BASE).rstrip("/")
        self.model = model or MODEL
        self.key = api_key or os.environ.get("PENCAK_API_KEY", "local")

    def _bases(self) -> list[str]:
        chain = self.FALLBACKS.get(self.model, [self.base])
        bases = [b.rstrip("/") for b in chain]
        if self.base not in bases:
            bases.insert(0, self.base)
        return bases

    def chat(self, system, user, temperature=0.2, max_tokens=600, history=None, timeout=None):
        msgs = [{"role": "system", "content": system}]
        for m in (history or [])[-12:]:
            role = m.get("role")
            content = m.get("content") or ""
            if role in ("user", "assistant") and content.strip():
                msgs.append({"role": role, "content": content[:2000]})
        msgs.append({"role": "user", "content": user})

        last_error: Exception | None = None
        for base in self._bases():
            payload = {
                "model": self.model,
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            req = urllib.request.Request(
                f"{base}/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout or 300) as r:
                    out = json.loads(r.read())
            except urllib.error.HTTPError as ex:
                detail = ex.read().decode(errors="ignore")[:300]
                raise RuntimeError(f"LLM HTTP {ex.code} from {base}: {detail}") from ex
            except (urllib.error.URLError, OSError) as ex:
                last_error = ex
                continue  # try the next endpoint in the chain
            try:
                message = out["choices"][0]["message"]
                content = message.get("content")
                reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
            except (KeyError, IndexError, TypeError) as ex:
                raise RuntimeError(f"LLM returned no choices: {str(out)[:300]}") from ex

            # Reasoning-only turns burn the whole budget in the reasoning
            # channel; retry with a bigger budget before giving up.
            if not (content or "").strip() and reasoning.strip() and max_tokens < 2400:
                return self.chat(system, user, temperature=temperature, max_tokens=2400, history=history)
            if content is None:
                content = reasoning or ""
            usage = out.get("usage", {})
            return {"text": content, "tokens": usage.get("completion_tokens", 0), "model": self.model}
        raise RuntimeError(f"LLM unreachable from all endpoints: {last_error}")

    def chat_stream(self, system, user, temperature=0.2, max_tokens=600, history=None, on_delta=None):
        """Streamed chat. Yields text deltas via on_delta; returns full text.
        Falls back across endpoints on connection failure; retries with a
        bigger budget when a reasoning-only stream produced no content."""
        msgs = [{"role": "system", "content": system}]
        for m in (history or [])[-12:]:
            role = m.get("role")
            content = m.get("content") or ""
            if role in ("user", "assistant") and content.strip():
                msgs.append({"role": role, "content": content[:2000]})
        msgs.append({"role": "user", "content": user})

        last_error: Exception | None = None
        for base in self._bases():
            payload = {
                "model": self.model,
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            }
            req = urllib.request.Request(
                f"{base}/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
            )
            full = []
            saw_reasoning_only = True
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    for raw in r:
                        line = raw.decode("utf-8", errors="ignore").strip()
                        if not line.startswith("data:"):
                            continue
                        body = line[5:].strip()
                        if body == "[DONE]":
                            break
                        try:
                            chunk = json.loads(body)
                        except json.JSONDecodeError:
                            continue
                        delta = (chunk.get("choices") or [{}])[0].get("delta", {}) or {}
                        piece = delta.get("content") or ""
                        reasoning_piece = delta.get("reasoning_content") or delta.get("reasoning") or ""
                        if piece:
                            saw_reasoning_only = False
                            full.append(piece)
                            if on_delta:
                                on_delta(piece)
                        elif reasoning_piece and saw_reasoning_only:
                            # keep reasoning-only marker, do not emit
                            pass
            except urllib.error.HTTPError as ex:
                detail = ex.read().decode(errors="ignore")[:300]
                raise RuntimeError(f"LLM HTTP {ex.code} from {base}: {detail}") from ex
            except (urllib.error.URLError, OSError) as ex:
                last_error = ex
                continue

            text = "".join(full)
            if not text.strip() and saw_reasoning_only and max_tokens < 2400:
                return self.chat_stream(system, user, temperature=temperature,
                                        max_tokens=2400, history=history, on_delta=on_delta)
            return {"text": text, "tokens": 0, "model": self.model}
        raise RuntimeError(f"LLM unreachable from all endpoints: {last_error}")
