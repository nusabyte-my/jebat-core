---
name: jebat-security
description: "Jebat Security — agentic reverse engineer for binary analysis. Use when asked to reverse engineer, decompile, disassemble, analyse or deobfuscate a binary (ELF/PE/Mach-O), recover function names, types or symbols from a stripped binary, triage a suspicious executable, or understand how a shipped program works internally. Runs a five-phase Ghidra pipeline: triage, call-graph-ordered LLM analysis, cleanup, semantic synthesis, Ghidra writeback."
category: security
version: "0.2.2"
license: Apache-2.0
metadata:
  hermes:
    tags: [reverse-engineering, binary-analysis, decompilation, ghidra, deobfuscation, security, malware-triage]
    related_skills: [reverse-engineer-anything, cybersecurity, pentest, osint]
---

# Jebat Security

NusaByte's fork of [`kong-re`](https://github.com/amruth-sn/kong) (Apache-2.0) — "Kong: The Agentic Reverse Engineer" by Amruth Niranjan. The full upstream pipeline is preserved; the CLI, package name, config paths, and Ghidra type category are rebranded.

**Use this for binary analysis. Use `reverse-engineer-anything` (REA) for evidence-backed teardown of shipped artifacts, version diffs, and passive runtime observation.** They overlap; Jebat Security is the decompilation-and-rename engine, REA is the evidence ledger.

---

## When to Use

- **Stripped binary, no symbols** — recover `FUN_00401a30` → `parse_http_header` with struct layouts, parameter names, and calling conventions written back into Ghidra.
- **Suspicious executable** — point it at a downloaded binary and get a structured assessment of what it does, including code that should not be there.
- **Obfuscated binary** — the agentic deobfuscation pipeline detects and removes control-flow flattening, bogus control flow, instruction substitution, string encryption, and VM protection from the decompiler output.
- **NativeAOT / managed boundary** — .NET assemblies are handled execution-free; `.NET NativeAOT` PE/ELF goes through native Ghidra analysis.

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | Managed with [uv](https://github.com/astral-sh/uv) |
| Ghidra | The NSA reverse-engineering framework; auto-detected, or set `GHIDRA_INSTALL_DIR` |
| JDK 21+ | Required by Ghidra; auto-detected, or set `JAVA_HOME` |
| LLM API key | At least one of `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` |

Ghidra runs **in-process** via PyGhidra + JPype — no server, no RPC, no subprocess overhead.

---

## Usage

```bash
# 1. First-run setup wizard (provider + model choice)
jebat-security setup

# 2. Analyze a stripped binary with the configured default provider
jebat-security analyze ./path/to/stripped_binary

# 3. Specific provider / model override
jebat-security analyze ./binary --provider openai --model gpt-4o-mini

# 4. Binary metadata only, no analysis
jebat-security info ./binary

# 5. Score analysis output against ground-truth source
jebat-security eval ./analysis.json ./source.c
```

From source (inside this repo):

```bash
cd jebat-security
uv venv && uv pip install -e .
uv run jebat-security setup
uv run jebat-security analyze ./path/to/stripped_binary
```

### Environment Variables

| Variable | Required | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | At least one | Anthropic API key (Claude) |
| `OPENAI_API_KEY` | At least one | OpenAI API key (GPT-4o) |
| `GHIDRA_INSTALL_DIR` | No | Path to Ghidra installation (auto-detected if unset) |
| `JAVA_HOME` | No | Path to JDK (auto-detected if unset) |
| `JEBAT_SECURITY_CONFIG_DIR` | No | Override config directory (default: `~/.config/jebat-security`) |

---

## Pipeline

```
              ┌──────────────────────┐
              │       Triage         │
              │  enumerate, classify,│
              │  build call graph,   │
              │  match signatures    │
              └──────────┬───────────┘
                         ▼
        ┌────────────┬───┴────┬────────────┐
        ▼            ▼        ▼            ▼
   ┌─────────┐  ┌─────────┐ ┌─────┐       ...
   │ Analyze │  │ Analyze │ │ ... │
   │ (leaf)  │  │ (next)  │ └─────┘
   └────┬────┘  └────┬────┘
        └──────┬──────┘
               ▼
        ┌──────────────────┐
        │     Cleanup      │  normalize, dedupe
        └────────┬─────────┘
                 ▼
        ┌──────────────────┐
        │    Synthesis     │  unify names, build structs, deobfuscate
        └────────┬─────────┘
                 ▼
        ┌──────────────────┐
        │      Export      │  analysis.json + Ghidra writeback
        └──────────────────┘
```

- **Triage** — enumerate functions, classify by size, build the call graph, detect source language, match known stdlib/crypto signatures (matched functions skip LLM inference entirely).
- **Analysis** — bottom-up from the call graph, so leaf functions are named first and callers inherit resolved callee context. Each prompt carries decompilation + xrefs + string refs + caller/callee signatures, not raw decompiler output.
- **Cleanup** — unify struct types, retry failed signature applications.
- **Synthesis** — one global pass over the most-connected functions: unify naming conventions, synthesize struct definitions from field-access patterns.
- **Export** — `analysis.json` plus Ghidra writeback of recovered names, types, and signatures.

---

## Output

```
jebat_security_output_{binary_name}/
├── analysis.json         # recovered function names, types, parameters
└── events.log            # pipeline execution trace
```

Recovered structs land in the Ghidra type category `/jebat_security`.

---

## Architecture Confidence

| | C | C++ | Go | Rust |
|---|---|---|---|---|
| x86 / x86-64 | High | High | Medium | Medium |
| ARM (32-bit) | High | High | Medium | Low |
| AArch64 | High | High | Medium | Low |
| MIPS | Medium | Medium | Low | Low |
| PowerPC | Medium | Medium | Low | Low |

Binary size scales **up** with function count, LLM cost, and time — and **down** with confidence. Large binaries mean long runs and partial recovery.

---

## Upstream Attribution

Jebat Security is a fork of [amruth-sn/kong](https://github.com/amruth-sn/kong) by Amruth Niranjan, Apache-2.0. Upstream `LICENSE`, `BENCHMARKS.md`, and `assets/` are preserved in this directory. Upstream issues: [amruth-sn/kong](https://github.com/amruth-sn/kong/issues). Jebat Security issues: [nusabyte-my/jebat-core](https://github.com/nusabyte-my/jebat-core/issues).
