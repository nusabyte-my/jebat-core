"""The Pencak loop: plan -> dispatch -> execute -> gate -> record -> iterate."""
import asyncio
import json
import time
import uuid
from .config import ensure_workspace, role_timeout
from .ledger import Ledger
from .bus import Bus
from .memory import Memory
from .llm import LLM
from .mcp import MCPBridge
from .policy import tier_policy
from .roles import ROLES, ORDER
from .evaluate import check_gate


def _load_findings(source) -> tuple[list | None, str]:
    """Findings for the structured gates, from a declared mission source.

    [source] is either a list of finding dicts or a tool spec:
        {"tool": "pentest_secrets", "args": {"path": "."}}
    Tools are imported lazily so the harness never depends on the pentest
    stack at import time. Returns (findings, error): findings is None on any
    failure, which makes a structured gate fail rather than pass.
    """
    if isinstance(source, list):
        return source, ""
    if not isinstance(source, dict) or not source.get("tool"):
        return None, f"invalid findings_source: {source!r}"
    try:
        from jebat.features.pentest import pentest_tools

        fn = getattr(pentest_tools, source["tool"], None)
        if fn is None:
            return None, f"unknown tool: {source['tool']}"
        out = asyncio.run(fn(**(source.get("args") or {})))
    except Exception as exc:  # noqa: BLE001 - evidence, not control flow
        return None, f"{source['tool']} failed: {type(exc).__name__}: {exc}"
    if not isinstance(out, dict):
        return None, f"{source['tool']} returned {type(out).__name__}, not a dict"
    if out.get("error"):
        return None, f"{source['tool']}: {out['error']}"
    # Tools report both a count ("findings": 2) and the rows ("items"):
    # the gates need the rows, so a list wins over a number.
    findings = out.get("findings") if isinstance(out.get("findings"), list) else None
    if findings is None and isinstance(out.get("items"), list):
        findings = out["items"]
    if not isinstance(findings, list):
        return None, f"{source['tool']} returned no findings list"
    return findings, ""


class Engine:
    def __init__(self, root=None, llm=None, mcp=None, auto_confirm=False,
                 policy=None, context_policy=None, tools=None):
        self.root = ensure_workspace(root)
        self.llm = llm or LLM()
        self.mcp = mcp or MCPBridge()
        # CEL boundary: always installed. A caller may pass its own
        # policy; default is the shipped fail-closed one.
        self.mcp.set_policy(policy or tier_policy())
        self.ledger = Ledger(self.root)
        self.memory = Memory(self.root)
        self.bus = Bus()
        # Swappable seams (see seams.py): context assembly and tool calls.
        # `llm` above is the model adapter; the defaults reproduce the
        # original hard-wired behavior exactly.
        from .seams import ContextPolicy, ToolExecutor

        self.context_policy = context_policy or ContextPolicy()
        self.tool_executor = tools or ToolExecutor()
        self.auto_confirm = auto_confirm
        self.initiator = "person"  # per-run: who asked for this work
        self.circuit = 0
        self.run_id = None
        # Bendahara's per-run account: token totals and cost.
        self.tokens_spent = 0
        self.token_budget = 0
        self.prompt_tokens_spent = 0
        self.cost_usd = 0.0
        self.usage_unpriced = False
        self._role_timeout = None
        self._harness_domain = None
        self._adopted_edit = None
        # Run-scoped role prompt overrides (Penyerang probes). Kept per
        # engine, never written back to the global ROLES table: an edit
        # adopted in one run must not leak into the next.
        self.role_overrides: dict[str, str] = {}

    def mission(self):
        return (self.root / "mission.md").read_text()

    def criteria(self):
        return json.loads((self.root / "eval_criteria.json").read_text())

    def _record(self, actor, action, inp, out, parent=None, extra=None):
        # Initiator stamp on every ledger row: who asked for this work.
        # This is the CopilotKit unattended-drift marker, chained in.
        # extra: additional metadata keys (Phase 4 domain, verdict...).
        meta = {"run_id": self.run_id, "initiator": self.initiator}
        if extra:
            meta.update(extra)
        return self.ledger.record(actor, action, inp, out, parent, meta)

    def _record_usage(self, role_name, out):
        """Per-call token usage on the role row, priced with the shared table.

        The ledger keeps hashes of inputs/outputs, so usage rides in metadata:
        a run's spend stays auditable and joins to its run.verdict row.
        """
        from .usage import estimate_cost
        prompt = int(out.get("prompt_tokens") or 0)
        completion = int(out.get("tokens") or 0)
        model = str(out.get("model") or "")
        usd, priced = estimate_cost(model, prompt, completion)
        return {"usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                          "model": model, "cost_usd": round(usd, 6),
                          "priced": priced}}

    def _role(self, key, task, context):
        role = ROLES[key]
        sys = self.context_policy.system_prompt(self, key, role)
        user = self.context_policy.user_prompt(task, context)
        last_exc: Exception | None = None
        # One retry with backoff: transient ollama hiccups must not burn an
        # iteration. Degrade only on the second failure.
        for attempt in (1, 2):
            try:
                out = self.llm.chat(sys, user, timeout=self._role_timeout)
                self.tokens_spent += int(out.get("tokens", 0) or 0)
                self.prompt_tokens_spent += int(out.get("prompt_tokens", 0) or 0)
                from .usage import estimate_cost
                _usd, _priced = estimate_cost(str(out.get("model") or ""),
                                              int(out.get("prompt_tokens", 0) or 0),
                                              int(out.get("tokens", 0) or 0))
                self.cost_usd += _usd
                self.usage_unpriced = self.usage_unpriced or not _priced
                if self.token_budget and self.tokens_spent > self.token_budget:
                    raise RuntimeError(
                        f"token budget exceeded: {self.tokens_spent} > {self.token_budget}")
                break
            except Exception as exc:  # noqa: BLE001 — a role failure is evidence, not a crash
                last_exc = exc
                self.bus.emit("agent.retry", agent=role["name"], attempt=attempt, error=str(exc)[:120])
                if attempt == 1:
                    time.sleep(2)
        if last_exc is not None:
            # Degrade, don't die: the failure text flows into the iteration
            # results, the gates judge it, the circuit breaker opens on
            # repeated failure, and Jurutulis still writes a report.
            self.bus.emit("agent.error", agent=role["name"], error=str(last_exc)[:200])
            self.memory.add_l3(f"role {role['name']} failed: {last_exc}")
            return {
                "role": role["name"],
                "text": f"[{role['name']} unavailable: {last_exc}]",
                "tokens": 0,
                "error": str(last_exc),
            }
        return {"role": role["name"], "text": out["text"], "tokens": out["tokens"],
                "prompt_tokens": out.get("prompt_tokens", 0), "model": out.get("model", "")}

    def _dispatch(self, tool, args, parent_id=None):
        """Role tool call through the ToolExecutor seam (the MCP bridge by
        default), tier-gated through the CEL boundary; the decision is
        ledgered with the initiator stamp and the run's domain."""
        return self.tool_executor.call(self, tool, args, parent_id=parent_id)

    def _record_verdict(self, verdict: str, root_id=None):
        """One Bendahara row per run carrying the FINAL verdict — the
        Phase-4 correlation joins tool rows to this by run_id."""
        return self._record(
            "Bendahara", "run.verdict",
            {"run_id": self.run_id}, {"verdict": verdict},
            parent=root_id,
            extra={"verdict": verdict,
                   "domain": self._harness_domain or "",
                   "tokens": getattr(self, "tokens_spent", 0),
                   "prompt_tokens": getattr(self, "prompt_tokens_spent", 0),
                   "completion_tokens": getattr(self, "tokens_spent", 0),
                   "cost_usd": round(getattr(self, "cost_usd", 0.0), 6),
                   "usage_unpriced": getattr(self, "usage_unpriced", False)})

    def _penyerang(self, failed_gates, mission, result_text):
        """Harness² Propose: one minimal component diff for the
        repeated failure. Returns a parsed edit dict or None.

        The domain's EXPERIENCE.md rides in the prompt: lessons from past
        adopted edits of the same mission shape steer this proposal
        (harnessing-level recursion read side, not just the write side).
        """
        prompt = (
            f"The mission failed these gates TWICE: {failed_gates}.\n"
            f"MISSION (truncated): {mission[:400]}\n"
            f"LAST RESULT (truncated): {result_text[:600]}\n"
        )
        if self._harness_domain:
            from . import harness_library
            past = harness_library.experience(self.memory.root,
                                              self._harness_domain)
            if past:
                prompt += f"PAST HARNESS LESSONS for {self._harness_domain}:\n{past[:1500]}\n"
        prompt += "Propose ONE minimal harness edit as JSON."
        out = self._role("penyerang", prompt, "")
        try:
            import re as _re
            m = _re.search(r"\{.*\}", out["text"], _re.S)
            edit = json.loads(m.group(0))
            if edit.get("component") in ("gate", "role", "criteria") and edit.get("change"):
                self._record("Penyerang", "harness.propose", prompt, edit)
                return edit
        except (AttributeError, ValueError):
            pass
        self.bus.emit("agent.error", agent="Penyerang",
                      error="no valid edit proposed")
        return None

    def _apply_harness_edit(self, edit, gates, mission, plan):
        """Harness² Probe: apply the edit for the REMAINDER of this run
        only (run-scoped — the workspace file is never touched), then
        return the (possibly) modified gates and task list so the next
        iteration runs under the probe harness."""
        comp, target, change = edit["component"], edit.get("target"), edit["change"]
        self.memory.add_l3(f"penyerang probe: {comp} {target} -> {str(change)[:120]}")
        if comp == "gate":
            # Replace one gate's contract with the proposed change.
            new_gates = []
            for g in gates:
                if g.get("name") == target:
                    if isinstance(change, dict):
                        merged = {**g, **change}
                        new_gates.append(merged)
                    else:
                        new_gates.append({"name": target, "type": "contains",
                                          "value": str(change)})
                else:
                    new_gates.append(g)
            return new_gates, self._plan_tasks(plan, mission)
        if comp == "criteria":
            # Whole-criteria replacement (run-scoped copy).
            if isinstance(change, dict) and "gates" in change:
                return list(change["gates"]), self._plan_tasks(plan, mission)
            return gates, self._plan_tasks(plan, mission)
        if comp == "role":
            # Role prompt override for the rest of the run, held on this
            # engine only (the global ROLES table is never mutated).
            if target in ROLES:
                self.role_overrides[target] = str(change)
            return gates, self._plan_tasks(plan, mission)
        return gates, self._plan_tasks(plan, mission)

    def _plan_tasks(self, plan, mission):
        tasks = [x.strip() for x in plan.splitlines()
                 if x.strip() and x.strip()[0].isdigit()]
        return tasks or [mission]

    def run(self, task=None, max_iterations=3, initiator="person",
            mission_class=None, token_budget=0):
        """mission_class: 'structured' (default — workspace criteria
        gates judge the output) or 'freeform' (chat-shaped text: no
        gates, advisory verdict — a greeting is not a mission failure).
        token_budget: max total LLM tokens for the run; 0 = unlimited.
        Overspend stops the loop and reports verdict BUDGET honestly."""
        self.run_id = str(uuid.uuid4())[:8]
        self.initiator = initiator if initiator in ("person", "routine", "channel") else "person"
        self.circuit = 0  # breaker state is per-run, never leaks into the next run
        self.tokens_spent = 0
        self.prompt_tokens_spent = 0
        self.cost_usd = 0.0
        self.usage_unpriced = False
        self.token_budget = int(token_budget or 0)
        mission = task or self.mission()
        crit = self.criteria()
        if mission_class == "freeform":
            # Freeform channel chat: no gate-shaped criteria apply.
            gates = []
            breaker = 3
            self._role_timeout = 300
            self.bus.emit("gate.warning",
                          reason="freeform mission — advisory verdict")
        else:
            gates = crit.get("gates", [])
            breaker = crit.get("circuit_breaker", 3)
            self._role_timeout = role_timeout(crit)
        # Optional evidence for the structured findings_* gates: a mission can
        # point at a pentest run whose findings are fetched once per run and
        # judged against the gates. A failed fetch is recorded as evidence and
        # leaves findings None, so a structured gate can never pass on it.
        self._findings_source = crit.get("findings_source") if not mission_class == "freeform" else None
        max_iterations = max(1, int(max_iterations or 1))
        # Harness² harnessing-level state: the domain key and the
        # Penyerang edit adopted this run, if any. The domain is
        # computed UNCONDITIONALLY (Phase 4: every tool row carries it,
        # plain runs included) from the pre-edit gate-set signature.
        self._adopted_edit: dict | None = None
        if gates:
            from . import harness_library
            self._harness_domain: str | None = harness_library.domain_key(
                [g.get("name", "") for g in gates])
        else:
            self._harness_domain = None
        self.bus.emit("turn.started", run_id=self.run_id, task=mission[:200])
        root_ev = self._record("pencak", "run.start", {"task": mission}, {"run_id": self.run_id})
        self._findings, self._findings_error = None, ""
        if self._findings_source:
            self._findings, self._findings_error = _load_findings(self._findings_source)
            self._record("Pawang", "findings.load", self._findings_source,
                         {"count": None if self._findings is None else len(self._findings),
                          "error": self._findings_error}, parent=root_ev["id"])
        if not gates:
            self.bus.emit("gate.warning", reason="no gates defined — verdict is advisory only")
        else:
            # Harness² retrieval-by-construction: if this domain's gates
            # failed before and an edit was adopted, pre-apply it — the
            # improvement harness carried into the next run of the shape.
            from . import harness_library
            prior = harness_library.retrieve(self.memory.root,
                                             self._harness_domain)
            if prior:
                # Plan text is only used for probe task extraction;
                # the real Panglima call happens below. Pass "" — no
                # extra LLM spend for the same input.
                gates, _probe = self._apply_harness_edit(prior, gates, mission, "")
                self._adopted_edit = prior  # counts as in-run adoption
                self.bus.emit("harness.preapply", domain=self._harness_domain)

        # 1. PLAN — Panglima decomposes, never executes.
        self.bus.emit("agent.thinking", agent="Panglima", delta="planning")
        plan_out = self._role("panglima", mission, "")
        plan = plan_out["text"]
        self._record("Panglima", "plan", mission, plan, parent=root_ev["id"],
                     extra=self._record_usage("Panglima", plan_out))
        self.bus.emit("agent.done", agent="Panglima", result=plan[:300])

        tasks = [x.strip() for x in plan.splitlines() if x.strip() and x.strip()[0].isdigit()]
        if not tasks:
            tasks = [mission]

        results = []
        all_passed = False
        for iteration in range(max_iterations):
            self.bus.emit("iteration.started", n=iteration + 1, of=max_iterations)

            # 2. EXECUTE — Pawang (recon) then Hulubalang (act).
            # The mission must travel with the plan; sub-agents need the actual problem.
            instruction = "MISSION:\n" + mission + "\n\nPLAN TASKS:\n" + "\n".join(tasks)
            iteration_results = []  # gates judge THIS iteration, not accumulated history
            for key in ("pawang", "hulubalang"):
                context = "MISSION:\n" + mission + "\n---\n" + "\n---\n".join(iteration_results)
                out = self._role(key, instruction, context)
                iteration_results.append(f"[{out['role']}] {out['text']}")
                self._record(out["role"], "execute", instruction, out["text"], parent=root_ev["id"],
                             extra=self._record_usage(out["role"], out))
                self.bus.emit("agent.done", agent=out["role"], result=out["text"][:200])

            results.extend(iteration_results)
            # Gates judge the EXECUTOR's output (the final answer),
            # not the concatenation of every role in the iteration —
            # the quality contract demands exactly ONE VERDICT block,
            # which two role outputs can never satisfy together.
            result_text = iteration_results[-1] if len(iteration_results) > 1 else "\n".join(iteration_results)

            # 3. GATE — Hakim judges every gate.
            verdicts = []
            needs_findings = any(g.get("type", "").startswith("findings_") for g in gates)
            if needs_findings and self._findings_source is None:
                # Not an error, but the operator must know the structured
                # gates are judging nothing: they will all fail.
                self.bus.emit("gate.warning",
                              reason="findings_* gates without findings_source will fail")
            needs_coverage = any(g.get("type", "").startswith("coverage_") for g in gates)
            if needs_coverage and not any(g.get("target") or g.get("db") for g in gates):
                # Same idea: a coverage gate with no target/db cannot read a
                # graph, so it fails instead of passing on absence.
                self.bus.emit("gate.warning",
                              reason="coverage_* gates need a target (or db) to read the coverage graph")
            for gate in gates:
                v = check_gate(gate, result_text, llm=self.llm if gate.get("type") == "llm" else None,
                               findings=self._findings, findings_error=self._findings_error)
                verdicts.append(v)
                self._record("Hakim", "gate." + v["name"], gate, v, parent=root_ev["id"])
                self.bus.emit("gate.evaluated", gate=v["name"], passed=v["passed"], reason=v["reason"])

            # With no gates the run is advisory, not a failure.
            all_passed = all(v["passed"] for v in verdicts)

            # 4. RECORD — Bendahara records, then promote memory only on pass.
            self._record("Bendahara", "verdict", {"iteration": iteration + 1}, {"gates": verdicts}, parent=root_ev["id"])
            if all_passed:
                promoted = self.memory.promote("mission", result_text[:1500], True)
                if promoted:
                    self.bus.emit("memory.promoted", layer="L2", path="L2/mission.md")
                break

            # 5. ITERATE — circuit breaker on repeated failure.
            self.circuit += 1
            self.memory.add_l3(f"iteration {iteration+1} failed gates: {[v['name'] for v in verdicts if not v['passed']]}")
            self.bus.emit("agent.failed", iteration=iteration + 1, circuit=self.circuit, max=breaker)

            # 5b. PENYERANG — harness edit on the SECOND failure of the
            # same gate (Harness² task-level recursion, run-scoped).
            # Propose one minimal component diff; apply it as a probe;
            # the next iteration's gate verdicts contrast-decide. The
            # edit lives only in this run's memory — never persisted.
            if (self.circuit >= 2 and gates
                    and iteration + 1 < max_iterations):
                failed_names = [v["name"] for v in verdicts if not v["passed"]]
                # Domain key: the FULL gate-set signature, captured
                # BEFORE the edit mutates gates — identical expression
                # to the retrieval side (write/read symmetry).
                full_gate_names = [g.get("name", "") for g in gates]
                edit = self._penyerang(failed_names, mission, result_text)
                if edit:
                    self.bus.emit("harness.edit", component=edit["component"],
                                  target=edit.get("target"))
                    gates, tasks = self._apply_harness_edit(edit, gates, mission, plan)
                    # Track the adoption for the L2 library write on PASS.
                    from . import harness_library
                    self._harness_domain = harness_library.domain_key(full_gate_names)
                    self._adopted_edit = edit
            if self.circuit >= breaker:
                self.bus.emit("circuit.open", limit=breaker)
                break

        # 6. REPORT — Jurutulis writes the final report.
        report = self._role(
            "jurutulis",
            "Write the final report for the MISSION below, using the RESULTS. State the answer clearly.",
            "MISSION:\n" + mission + "\n\nRESULTS:\n" + "\n".join(results),
        )["text"]
        iterations_run = iteration + 1
        # Verdict: BUDGET when the token ceiling stopped the run; PASS/
        # FAIL as usual; freeform runs label ADVISORY (no gates).
        budget_hit = (self.token_budget and self.tokens_spent > self.token_budget)
        if budget_hit:
            verdict_label = "BUDGET"
        elif mission_class == "freeform":
            verdict_label = "ADVISORY"
        elif all_passed:
            verdict_label = "PASS"
        else:
            verdict_label = "FAIL"
        # Phase 4: one Bendahara verdict row per run — the correlation
        # joins tool rows to this by run_id.
        self._record_verdict(verdict_label, root_id=root_ev["id"])
        # Deterministic gate table after the prose: machine-diffable, zero
        # tokens, survives even when Jurutulis degraded.
        gate_rows = "\n".join(
            f"| {v['name']} | {'PASS' if v['passed'] else 'FAIL'} | {v.get('reason','')} |"
            for v in verdicts
        ) or "| (none defined) | - | advisory verdict |"
        report_block = (
            f"{report}\n\n"
            f"## Gates\n\n| Gate | Result | Reason |\n|---|---|---|\n{gate_rows}\n\n"
            f"Tokens: {self.tokens_spent}"
            + (f" (budget {self.token_budget})" if self.token_budget else "")
            + "\n"
        )
        rp = self.root / "reports" / f"{self.run_id}.md"
        rp.write_text(
            f"# Pencak run {self.run_id}\n\n"
            f"**Verdict: {verdict_label}** "
            f"({iterations_run} iteration(s))\n\n{report_block}\n"
        )
        self._record("Jurutulis", "report", results, {"path": str(rp)}, parent=root_ev["id"])

        # 7. DREAM — Mimpi consolidates on success; on a PASS that
        # adopted a Penyerang edit, the L2 harness library records the
        # diff + lesson for the domain (harnessing-level recursion).
        if all_passed:
            lesson = self._role("mimpi", "Extract one durable lesson.", result_text)["text"]
            self.memory.promote("lesson", lesson, True)
            self.memory.add_l3(f"run {self.run_id} passed all gates")
            if self._adopted_edit and self._harness_domain:
                from . import harness_library
                rec = harness_library.record(
                    self.memory.root, self._harness_domain,
                    self._adopted_edit, lesson, self.run_id)
                if rec:
                    self.bus.emit("harness.adopted", domain=rec["domain"],
                                  path=rec["path"])
            # Phase 4: promote the domain's winning tool subset from
            # ledger correlation — the curated guidance for the next
            # run of this shape.
            if self._harness_domain:
                from . import tool_stats
                stats = tool_stats.correlate(self.ledger.path)
                dom_stats = stats.get(self._harness_domain, {})
                subset = tool_stats.winning_subset(dom_stats)
                if subset:
                    tool_stats.promote(self.memory.root, self._harness_domain,
                                       subset, f"correlation after {self.run_id}")
                    self.bus.emit("harness.tools", domain=self._harness_domain,
                                  tools=subset)

        self.bus.emit("turn.finished", run_id=self.run_id, verdict=verdict_label, report=str(rp))
        return {
            "run_id": self.run_id,
            "verdict": verdict_label,
            "iterations": iterations_run,
            "gates": verdicts,
            "tokens": self.tokens_spent,
            "prompt_tokens": self.prompt_tokens_spent,
            "cost_usd": round(self.cost_usd, 6),
            "usage_unpriced": self.usage_unpriced,
            "report": str(rp),
            "report_text": report,
            "ledger": str(self.ledger.path),
        }
