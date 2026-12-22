"""
JEBAT Features Package

Advanced capabilities and features.
Modules are imported lazily to avoid pulling in
heavy dependencies (SQLAlchemy, Redis, etc.) at
package import time.
"""

__all__ = ["UltraLoop", "UltraThink", "ThinkingMode"]

_LAZY = {
    "UltraThink": (".ultra_think", "UltraThink"),
    "ThinkingMode": (".ultra_think", "ThinkingMode"),
}


def __getattr__(name):
    """PEP 562: resolve heavy features on first access, not on import.

    Importing jebat.features used to pull ultra_think (and SQLAlchemy with
    it) even when a caller only wanted one light constant from a
    submodule, costing ~200 ms on every CLI start.
    """
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    module, attr = target
    return getattr(import_module(module, __name__), attr)

def UltraLoop(*args, **kwargs):
    from .ultra_loop import UltraLoop as _UltraLoop
    return _UltraLoop(*args, **kwargs)

