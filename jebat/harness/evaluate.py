"""Machine-verifiable gate evaluation. Deterministic checks first, LLM judge second."""
import json
import re


def check_gate(gate, result_text, llm=None, findings=None, findings_error="", coverage=None):
    """Evaluate one gate. Deterministic kinds first, the LLM judge last.

    [findings] (a list of finding dicts, e.g. scanner output) enables the
    structured kinds, which judge the evidence itself instead of the prose:
      findings_max_severity  no finding above {severity}
      findings_absent        no finding whose {field} matches {pattern}
      findings_min_count     at least {count} findings
    A structured gate with no findings supplied fails: absence of evidence
    is never a pass. [findings_error] (why the source failed) is reported.

    [coverage] (a CoverageGraph summary dict) enables the coverage kinds:
      coverage_min_assets      at least {count} assets recorded
      coverage_untested_layers at most {max} of {layers} untested (default: all)
    Without [coverage], the gate loads it from its own {target} and {db}.
    """
    name = gate.get("name", "unnamed")
    kind = gate.get("type", "contains")
    if kind in ("findings_max_severity", "findings_absent", "findings_min_count"):
        if findings is None:
            reason = "no findings supplied for a structured gate"
            if findings_error:
                reason += f": {findings_error}"
            return {"name": name, "passed": False, "reason": reason}
        return _check_findings_gate(gate, list(findings))
    if kind in _COVERAGE_KINDS:
        summary = coverage if coverage is not None else _load_coverage(gate)
        if summary is None:
            return {"name": name, "passed": False,
                    "reason": "no coverage recorded for the target"}
        return _check_coverage_gate(gate, summary)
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


_SEVERITY_ORDER = ("info", "low", "medium", "high", "critical")
_COVERAGE_KINDS = ("coverage_min_assets", "coverage_untested_layers")


def _load_coverage(gate):
    """Read the gate's target coverage graph, or None when nothing is recorded.

    A gate never creates the database: a missing file means no evidence.
    """
    from pathlib import Path

    target = str(gate.get("target", "")).strip()
    if not target:
        return None
    try:
        from jebat.features.pentest.coverage import CoverageGraph, default_db
    except Exception:  # noqa: BLE001 - harness can run without the pentest feature
        return None
    path = Path(gate.get("db") or default_db(target))
    if not path.exists():
        return None
    graph = CoverageGraph(path)
    try:
        return graph.summary(target)
    finally:
        graph.close()


def _check_coverage_gate(gate, summary):
    name = gate.get("name", "unnamed")
    kind = gate.get("type")
    if kind == "coverage_min_assets":
        want = int(gate.get("count", 1))
        have = int(summary.get("assets", 0))
        return {"name": name, "passed": have >= want,
                "reason": f"{have} asset(s) >= {want}" if have >= want
                          else f"only {have} asset(s), need {want}"}
    if kind == "coverage_untested_layers":
        limit = int(gate.get("max", 0))
        layers = gate.get("layers")
        if layers:
            tested = set(summary.get("tested_layers") or [])
            untested = [layer for layer in layers if layer not in tested]
        else:
            untested = list(summary.get("untested_layers") or [])
        return {"name": name, "passed": len(untested) <= limit,
                "reason": (f"{len(untested)} untested layer(s) <= {limit}"
                           if len(untested) <= limit else
                           f"untested: {', '.join(untested) or '?'} (max {limit})")}
    return {"name": name, "passed": False, "reason": f"unknown coverage gate: {kind}"}


def _severity_rank(value) -> int:
    sev = str(value or "info").lower()
    return _SEVERITY_ORDER.index(sev) if sev in _SEVERITY_ORDER else 0


def _check_findings_gate(gate, findings):
    import fnmatch

    name = gate.get("name", "unnamed")
    kind = gate.get("type")
    if kind == "findings_max_severity":
        ceiling = _severity_rank(gate.get("severity", "high"))
        offenders = [f for f in findings if _severity_rank(f.get("severity")) > ceiling]
        if offenders:
            example = offenders[0].get("rule") or offenders[0].get("type") or "?"
            reason = (f"{len(offenders)} finding(s) above {gate.get('severity', 'high')} "
                      f"(e.g. {example})")
        else:
            reason = f"no finding above {gate.get('severity', 'high')}"
        return {"name": name, "passed": not offenders, "reason": reason}
    if kind == "findings_absent":
        field_name = gate.get("field", "rule")
        pattern = gate.get("pattern", "*")
        hits = [f for f in findings if fnmatch.fnmatch(str(f.get(field_name, "")), pattern)]
        return {"name": name, "passed": not hits,
                "reason": f"no {field_name} matching {pattern!r}" + (f"; {len(hits)} hit(s)" if hits else "")}
    if kind == "findings_min_count":
        want = int(gate.get("count", 1))
        return {"name": name, "passed": len(findings) >= want,
                "reason": f"{len(findings)} finding(s) >= {want}" if len(findings) >= want
                          else f"only {len(findings)} finding(s), need {want}"}
    return {"name": name, "passed": False, "reason": f"unknown structured gate: {kind}"}
