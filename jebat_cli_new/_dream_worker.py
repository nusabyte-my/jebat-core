"""Run a due consolidation without holding the console or its terminal open."""

if __name__ == "__main__":
    import sys
    from pathlib import Path

    # -I excludes the current project, which may not be the CLI's own checkout.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from jebat_cli_new.jebat import _run_dream

    raise SystemExit(0 if _run_dream(None, automatic=True) else 1)
