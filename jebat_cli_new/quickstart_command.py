"""`jebat quickstart` — a guided first-run: provider, model, profile, first prompt.

Ten lines of output, no network required: it shows what is configured, what
is missing, and the exact command to fix each gap. It never writes config on
your behalf; every fix is one copyable command.
"""
from __future__ import annotations

from typing import List


def quickstart_command(args: List[str]) -> int:
    as_json = "--json" in args
    if as_json:
        from jebat_cli_new import cli_json

        try:
            from jebat_cli_new.provider_registry import ProviderRegistry

            registry = ProviderRegistry()
            cfg = registry.get_active()
            provider = getattr(cfg, "kind", "") or ""
            model = getattr(cfg, "model", "") or ""
        except Exception:
            provider = model = ""
        payload = {
            "ok": True,
            "provider": provider or None,
            "model": model or None,
            "fix": None if provider else "jebat provider add <name>",
            "steps": [
                "jebat provider list",
                "jebat model list",
                "jebat quickstart",
                "jebat pair --tailscale",
            ],
        }
        return cli_json.emit(payload, as_json=True)
    print("JEBAT quickstart\n")
    print("  1. Provider   — pick one:")
    print("       jebat provider list            list configured providers")
    print("       jebat provider add <name>      add a provider")
    print("       jebat provider test            health-check every provider")
    print()
    print("  2. Model      — choose the default model:")
    print("       jebat model list               models for the active provider")
    print("       jebat model set <id>           make it the default")
    print("       jebat --set-role role=model    per-role model (smol/slow/plan/vision/task/advisor)")
    print()
    print("  3. Profile    — isolate credentials and sessions:")
    print("       jebat --profile work           use a named profile")
    print()
    print("  4. Start      — your first prompt:")
    print("       jebat 'explain this repo'      one-shot answer and exit")
    print("       jebat                          interactive REPL (/help for commands)")
    print("       jebat workbench worktree ...  parallel work in an isolated worktree")
    print("       jebat studio build \"...\"      game dev tooling: prompt to playable project")
    print("       jebat cyber cve <keyword>     cybersecurity quick menu (/cyber in the REPL)")
    print()
    print("  5. Remote     — reach the WebUI from another device:")
    print("       jebat service install --start  persistent systemd --user WebUI")
    print("       jebat pair --tailscale         one-time pairing URL for your tailnet")
    print()
    print("  Tips: / for commands · @ for files · ! for shell · Ctrl+O tool cards")
    print("        /context shows what fills the window · /remember saves a project fact")
    print("        /swarm <task> fans work out to parallel jobs · /stop cancels it")
    try:
        from jebat_cli_new.provider_registry import ProviderRegistry

        registry = ProviderRegistry()
        cfg = registry.get_active()
        provider = getattr(cfg, "kind", "") or ""
        if provider:
            print(f"\n  Active provider: {provider}")
        else:
            print("\n  No provider configured yet — run `jebat provider list`.")
    except Exception:
        print("\n  Run `jebat provider list` to see what is configured.")
    return 0
