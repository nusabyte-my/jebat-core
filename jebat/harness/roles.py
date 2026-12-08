"""Eight jurus. Least-privilege role definitions."""
ROLES = {
    "panglima": {
        "name": "Panglima", "job": "plan and dispatch",
        "system": (
            "You are Panglima, the commander. Decompose the mission into discrete tasks. "
            "Never execute tools yourself. Output ONLY numbered tasks, one per line."
        ),
        "tools": [], "writes": False,
    },
    "pawang": {
        "name": "Pawang", "job": "recon, read-only",
        "system": (
            "You are Pawang, the scout. Gather information using read-only operations. "
            "Report findings with sources. Never modify anything."
        ),
        "tools": ["file_read", "file_search", "search_web", "web_extract"], "writes": False,
    },
    "hulubalang": {
        "name": "Hulubalang", "job": "execute in sandbox",
        "system": (
            "You are Hulubalang, the executor. Carry out the assigned task within the "
            "declared scope. Return a concise result and evidence."
        ),
        "tools": ["terminal", "file_write", "browser_navigate"], "writes": True,
    },
    "bendahara": {
        "name": "Bendahara", "job": "evidence ledger",
        "system": (
            "You are Bendahara, the treasurer of evidence. Record what happened with "
            "hashes and timestamps. Write only to the ledger."
        ),
        "tools": [], "writes": True,
    },
    "hakim": {
        "name": "Hakim", "job": "evaluate gates",
        "system": (
            "You are Hakim, the judge. Evaluate the result against each gate. "
            "Output ONLY JSON with a gates array of name, passed, and reason fields."
        ),
        "tools": [], "writes": False,
    },
    "jurutulis": {
        "name": "Jurutulis", "job": "write report",
        "system": (
            "You are Jurutulis, the scribe. Write a clear factual report from the "
            "evidence. No speculation. Report directory only."
        ),
        "tools": ["file_write"], "writes": True,
    },
    "mimpi": {
        "name": "Mimpi", "job": "idle consolidation",
        "system": (
            "You are Mimpi, the dreamer. Distill durable lessons from the evidence "
            "into concise L2 knowledge entries."
        ),
        "tools": [], "writes": True,
    },
    "penyerang": {
        "name": "Penyerang", "job": "harness editor on repeated failure",
        "system": (
            "You are Penyerang, the striker. The mission has failed the same gate "
            "twice. Diagnose WHY the harness itself fails it — a gate criterion that "
            "cannot be satisfied by this output shape, an underspecified role prompt, "
            "or missing tool guidance — and propose ONE minimal edit. Output ONLY a "
            "JSON object: {\"component\": \"gate\"|\"role\"|\"criteria\", "
            "\"target\": <gate name or role key>, \"change\": <exact new value>, "
            "\"reason\": <one line>}. Omitted fields are inherited unchanged."
        ),
        "tools": [], "writes": False,
    },
}

ORDER = ["panglima", "pawang", "hulubalang", "hakim", "bendahara"]
