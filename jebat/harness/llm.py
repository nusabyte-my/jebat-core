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

    # Remote inference chain (operator choice 2026-12-01: NIM primary,
    # Groq fallback, drop local). Each entry: (base, model, key_env).
    # Real NIM verified live 2026-12-01 with the operator's key
    # (nemotron-3.5-super-vl-120b-a12b answered '42' in 1.3s — the
    # multimodal super model; Groq llama-3.3-70b as fallback).
    # 9router's nemotron copy is retired from the chain.
    REMOTE_CHAIN = [
        ("https://integrate.api.nvidia.com/v1",
         "nvidia/nemotron-3.5-super-vl-120b-a12b",
         "NVIDIA_NIM_API_KEY"),
        ("https://api.groq.com/openai/v1",
         "llama-3.3-70b-versatile",
         "GROQ_API_KEY"),
    ]

    def __init__(self, base=None, model=None, api_key=None):
        self.base = (base or LLM_BASE).rstrip("/")
        self.model = model or MODEL
        self.key = api_key or os.environ.get("PENCAK_API_KEY", "local")
        # NIM reasoning models burn ~2k tokens thinking before the
        # answer; the old 600 cap truncated every reply to null.
        self.max_tokens_floor = 2000

    def _remote_targets(self) -> list[tuple[str, str, str]]:
        """Live (base, model, key) triples: remote chain entries whose
        key exists in the environment. Empty when no remote keys set —
        the local chain applies."""
        out = []
        for base, model, key_env in self.REMOTE_CHAIN:
            key = os.environ.get(key_env, "")
            if key:
                out.append((base, model, key))
        return out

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

        # Remote inference first (operator choice: NIM -> Groq, no local).
        # Each target carries its own model id and key; a target with no
        # key in env is skipped. Remote failure falls back to the local
        # chain only as a last resort.
        max_tokens = max(max_tokens, self.max_tokens_floor)
        targets: list[tuple[str, str, str]] = [
            *[(b, m, k) for (b, m, k) in self._remote_targets()],
            *[(b, self.model, self.key) for b in self._bases()],
        ]
        last_error: Exception | None = None
        for base, model, key in targets:
            payload = {
                "model": model,
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            req = urllib.request.Request(
                f"{base}/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout or 300) as r:
                    raw = r.read().decode(errors="replace").lstrip()
                    # Providers append SSE junk/extra objects after the
                    # completion; parse the FIRST complete JSON object.
                    out, _ = json.JSONDecoder().raw_decode(raw)
            except urllib.error.HTTPError as ex:
                detail = ex.read().decode(errors="ignore")[:300]
                last_error = RuntimeError(f"LLM HTTP {ex.code} from {base}: {detail}")
                continue  # remote chain: try the next provider
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as ex:
                last_error = ex
                continue  # try the next endpoint in the chain
            except ValueError as ex:
                last_error = ex
                continue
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
            # NIM reasoning models sometimes paste their thinking into
            # content instead of the reasoning field. Strip a leading
            # meta-thinking block so role outputs stay clean: cut
            # everything before the LAST line that starts a real answer
            # (heuristic: last occurrence of a known section keyword).
            if content and len(content) > 400 and "thinking process" in content[:200].lower():
                import re as _re
                markers = ["VERDICT:", "RISKS:", "NEXT:", "# ", "\n\n"]
                cut = -1
                for mk in ("VERDICT:", "RISKS:"):
                    idx = content.rfind(mk)
                    if idx > cut:
                        cut = idx
                if cut > 0:
                    content = content[cut:].lstrip()
            usage = out.get("usage", {})
            return {"text": content, "tokens": usage.get("completion_tokens", 0),
                    "prompt_tokens": usage.get("prompt_tokens", 0), "model": model}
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
            return {"text": text, "tokens": 0, "prompt_tokens": 0, "model": self.model}
        raise RuntimeError(f"LLM unreachable from all endpoints: {last_error}")
