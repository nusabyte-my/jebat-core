"""Laksamana's fleet: bounded parallel subagents (fan-out/fan-in).

Hang Tuah decomposes; named specialists answer in parallel; Hang Tuah
synthesizes. Max 3 concurrent (matches the daemon's global backpressure).
Each subagent is ONE LLM call wearing its codename hat — no pipelines
inside pipelines. Failures degrade to "(agent unavailable)" lines, never
silence, never a blocked fan-in.
"""
from __future__ import annotations

import concurrent.futures

MAX_SUBAGENTS = 3


def hat_prompt(codename: str, domain: str) -> str:
    return (
        f"You are {codename}, {domain} specialist in Laksamana Hang Tuah's "
        f"fleet. Answer narrowly inside your domain, straightforward and "
        f"confident, in English. State findings as facts with any evidence "
        f"at hand; mark anything unverified as such. No headers, no mission "
        f"jargon — your words go straight into the Laksamana's reply."
    )


def fanout(engine, assignments: list[dict],
           timeout: int = 120) -> list[dict]:
    """Run up to MAX_SUBAGENTS specialist calls in parallel.
    assignments: [{agent, domain, task}]. Returns [{agent, text, ok}]."""
    jobs = (assignments or [])[:MAX_SUBAGENTS]
    if not jobs:
        return []

    def _one(job: dict) -> dict:
        agent = str(job.get("agent", "specialist"))
        try:
            out = engine.llm.chat(
                hat_prompt(agent, str(job.get("domain", "general"))),
                str(job.get("task", "")), temperature=0.3,
                max_tokens=400, timeout=timeout)
            text = (out.get("text") or "").strip()
            if not text:
                raise RuntimeError("empty subagent reply")
            engine.ledger.record(
                "Fleet", f"agent.{agent}",
                {"task": str(job.get("task", ""))[:120]},
                {"len": len(text)}, metadata={"initiator": "channel"})
            return {"agent": agent, "text": text, "ok": True}
        except Exception as exc:  # noqa: BLE001 — one silent agent must not sink the fleet
            return {"agent": agent,
                    "text": f"({agent} unavailable: {exc})", "ok": False}

    with concurrent.futures.ThreadPoolExecutor(
            max_workers=MAX_SUBAGENTS) as pool:
        return list(pool.map(_one, jobs))


FLEET = {
    "hang lekiu": ("Hang Lekiu", "jebat-centrix-cyber", "exposure audit / hardening / defense"),
    "hang jebat": ("Hang Jebat", "jebat-centrix-pentest", "authorized pentest / PoC / retest"),
    "datuk maharaja lela": ("Datuk Maharaja Lela", "jebat-centrix-bugbounty", "bug bounty programs / disclosures"),
    "hang kasturi": ("Hang Kasturi", "jebat-centrix-ctf", "CTF practice / writeups"),
    "tun biajid": ("Tun Biajid", "jebat-centrix-seo-cybersec", "SEO spam / hack recovery / site integrity"),
    "tun fatimah": ("Tun Fatimah", "jebat-centrix-social", "posts / calendar / engagement"),
    "walinong sari": ("Walinong Sari", "jebat-centrix-seo", "crawl / schema / keywords / Search Console"),
    "cik siti wan kembang": ("Cik Siti Wan Kembang", "jebat-centrix-cmo", "offers / funnels / campaign copy"),
    "megat terawis": ("Megat Terawis", "jebat-centrix-framework", "MCP tools / SDK / CLI / operators"),
    "tun perak": ("Tun Perak", "jebat-centrix-db", "migrations / indexes / Ghost DB / Postgres"),
    "hang lekir": ("Hang Lekir", "jebat-centrix-fullstack", "web features / client apps / deploys"),
    "panglima hitam": ("Panglima Hitam", "jebat-centrix-ops", "infra ops / containers / uptime / backups"),
    "puteri saadong": ("Puteri Saadong", "jebat-centrix-support", "inbound messages / support triage"),
    "tun seri lanang": ("Tun Seri Lanang", "jebat-centrix-docs", "runbooks / reports / BM-EN docs"),
    "bentara": ("Bentara", "jebat-centrix-analytics", "KPIs / metric rollups / dashboards"),
    "nakhoda ragam": ("Nakhoda Ragam", "jebat-centrix-sales", "leads / outreach / proposals"),
    "srikandi": ("Srikandi", "jebat-centrix-media", "image/video/audio assets"),
    "tun saban": ("Tun Saban", "jebat-centrix-legal", "policy / ToS / PDPA / compliance"),
    "hang tuah": ("Hang Tuah", "jebat-centrix-orchestrator", "multi-domain or unclear"),
}


def fleet_domain(name: str) -> str:
    """Domain for a codename or slug; 'general specialist' when unknown."""
    key = (name or "").strip().lower()
    for low, (_proper, slug, domain) in FLEET.items():
        if key in (low, slug.lower()):
            return domain
    return "general specialist"


def resolve_agent(name: str) -> tuple[str, str, str]:
    """(proper codename, slug, domain) for a codename or slug.
    Raises with the roster on unknown names — never invent agents."""
    key = (name or "").strip().lower()
    for low, (proper, slug, domain) in FLEET.items():
        if key in (low, slug.lower()):
            return proper, slug, domain
    known = ", ".join(sorted(v[0] for v in FLEET.values()))
    raise RuntimeError(f"unknown agent {name!r:.60}; I command: {known}")


def dispatch_brief(agent: str, brief: str, origin: str = "warkah") -> dict:
    """File a REAL task brief on the fleet bus. The named agent's own
    runtime picks it up; its answer lands in the queue's outbox/.
    Raises when the agent is unknown or its queue is absent."""
    import os as _os
    import time as _time
    proper, slug, _domain = resolve_agent(agent)
    brief = (brief or "").strip()
    if not brief:
        raise RuntimeError("empty brief — say what the fleet should do")
    root = _os.environ.get("WARKAH_AGENT_BUS", "/srv/agent-bus/tasks")
    inbox = _os.path.join(root, slug, "inbox")
    if not _os.path.isdir(inbox):
        raise RuntimeError(f"bus queue missing: {slug}/inbox")
    fname = (f"TASK-{_time.strftime('%Y%m%d-%H%M%S')}-"
             f"{int((_time.time() % 1) * 1000000):06d}-warkah.md")
    body = (
        f"# {fname}\n\nTo: {proper} ({slug})\n"
        f"From: Hang Tuah (warkah orchestrator), on the keeper's behalf\n"
        f"Origin: {origin}\n\n## Brief\n\n{brief[:2000]}\n\n## Rules\n"
        "DRAFT/advisory only unless the brief says otherwise. No destructive "
        "ops, publishes, or deploys without explicit approval. "
        "Report back to outbox/ as result.\n")
    with open(_os.path.join(inbox, fname), "w", encoding="utf-8") as f:
        f.write(body)
    return {"codename": proper, "slug": slug, "file": fname,
            "note": f"Brief filed in {slug}/inbox. Their answer lands in "
                    f"{slug}/outbox — ask me to check it."}


def read_outbox(agent: str, limit: int = 3) -> dict:
    """Read an agent's answered work. Returns newest outbox files first.
    Empty outbox is not an error — the fleet simply hasn't answered yet."""
    import os as _os
    proper, slug, _domain = resolve_agent(agent)
    root = _os.environ.get("WARKAH_AGENT_BUS", "/srv/agent-bus/tasks")
    outbox = _os.path.join(root, slug, "outbox")
    if not _os.path.isdir(outbox):
        raise RuntimeError(f"bus queue missing: {slug}/outbox")
    files = sorted(
        (f for f in _os.listdir(outbox)
         if _os.path.isfile(_os.path.join(outbox, f))),
        key=lambda f: _os.path.getmtime(_os.path.join(outbox, f)),
        reverse=True)[:max(1, limit)]
    if not files:
        return {"codename": proper, "slug": slug, "answers": [],
                "note": f"{proper} has not answered yet — their sails "
                        "haven't returned."}
    answers = []
    for fname in files:
        try:
            with open(_os.path.join(outbox, fname),
                      encoding="utf-8") as f:
                answers.append({"file": fname,
                                "content": f.read()[:3000]})
        except OSError:
            continue
    return {"codename": proper, "slug": slug, "answers": answers}


def watch_outbox(deliver, record, slug: str, codename: str,
                 timeout_min: int = 20, interval_s: int = 30,
                 since: float | None = None) -> None:
    """Block-until-answer (run in a thread): deliver the first outbox file
    written at/after `since` (the dispatch moment — nothing before it
    counts, nothing after it is missed). Silent on timeout — the keeper
    can still ask manually. deliver() and record() are daemon-supplied."""
    import threading as _th
    import time as _t

    t0 = since if since is not None else _t.time()

    def _watch() -> None:
        import os as _o
        root = _o.environ.get("WARKAH_AGENT_BUS", "/srv/agent-bus/tasks")
        outbox = _o.path.join(root, slug, "outbox")
        deadline = t0 + max(1, timeout_min) * 60
        while _t.time() < deadline:
            _t.sleep(interval_s)
            try:
                files = _o.listdir(outbox)
            except OSError:
                continue
            fresh = sorted(
                (f for f in files
                 if _o.path.isfile(_o.path.join(outbox, f))
                 and _o.path.getmtime(_o.path.join(outbox, f)) >= t0),
                key=lambda f: _o.path.getmtime(_o.path.join(outbox, f)))
            if not fresh:
                continue
            try:
                with open(_o.path.join(outbox, fresh[-1]),
                          encoding="utf-8") as f:
                    content = f.read()[:3000]
            except OSError:
                continue
            if content.strip():
                record(fresh[-1], len(content))
                deliver(f"Answer from {codename}:\n\n{content}")
                return
        record("(timeout)", 0)

    _th.Thread(target=_watch, daemon=True,
               name=f"warkah-watch-{slug}").start()
