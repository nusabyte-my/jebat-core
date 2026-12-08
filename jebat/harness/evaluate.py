"""Machine-verifiable gate evaluation. Deterministic checks first, LLM judge second."""
import json
import re


def check_gate(gate, result_text, llm=None):
    name = gate.get("name", "unnamed")
    kind = gate.get("type", "contains")
    if kind == "contains":
        passed = gate.get("value", "") in result_text
        return {"name": name, "passed": passed, "reason": f"contains '{gate.get('value')}'"}
    if kind == "regex":
        passed = bool(re.search(gate.get("pattern", ""), result_text))
        return {"name": name, "passed": passed, "reason": "regex match"}
    if kind == "not_contains":
        passed = gate.get("value", "") not in result_text
        return {"name": name, "passed": passed, "reason": f"absence of '{gate.get('value')}'"}
    if kind == "llm" and llm:
        try:
            out = llm.chat(
                'You are a strict evaluator. Output ONLY JSON with passed (bool) and reason (str).',
                f"Gate: {gate.get('description','')}\n\nResult:\n{result_text[:3000]}",
                max_tokens=120,
            )
        except Exception as exc:  # noqa: BLE001 — a judge outage fails the gate
            # Conservative: Hakim cannot judge -> gate not passed -> the
            # circuit breaker sees the failure. Never raise past the loop.
            return {"name": name, "passed": False, "reason": f"judge error: {exc}"}
        # Judge output parse: try each {..} object (non-greedy, last
        # wins — judges sometimes emit prose then JSON then more prose;
        # NIM reasoning can leak thinking around the object).
        m = re.search(r"\{.*?\}", out["text"], re.S)
        candidates = re.findall(r"\{.*?\}", out["text"], re.S)
        for cand in ([m.group(0)] if m else []) + candidates:
            try:
                d = json.loads(cand)
                if "passed" in d:
                    return {"name": name, "passed": bool(d.get("passed")),
                            "reason": d.get("reason", "")}
            except Exception:
                continue
        return {"name": name, "passed": False, "reason": "judge returned unparseable output"}
    return {"name": name, "passed": False, "reason": f"unknown gate type: {kind}"}
