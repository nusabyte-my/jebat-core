# JEBAT Harness Doctrines

Versioned mission + criteria templates — missions become citable, replayable
artifacts instead of ad-hoc prompts. Each doctrine is a directory:

```
doctrines/<name>/
  mission.md          template with a FACTS block to fill
  eval_criteria.json  gates (deterministic-first), breaker, role_timeout_s
  README.md           when to use, contract shape, provenance (run ids)
```

## Using a doctrine

```bash
cp doctrines/seed-decision/mission.md ~/nusabyte/pencak-workspace/mission.md
cp doctrines/seed-decision/eval_criteria.json ~/nusabyte/pencak-workspace/eval_criteria.json
# fill the FACTS block, then:
jebat harness run
```

## Index

| Doctrine | Purpose | First proven |
|---|---|---|
| `seed-decision` | Go/no-go infra decisions with committed verdict + risks + owner/time next step | 2026-11-29, run ef1e64a1 (PASS, verdict WAIT) |

## Rules

- Gates are deterministic-first; the `llm` gate judges structure, never taste.
- A doctrine change is a repo commit — the diff is the version history.
- Record the run_id of every provenance claim in the README.
