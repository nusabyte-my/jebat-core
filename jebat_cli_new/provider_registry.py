"""Provider configuration and its persisted registry.

Extracted from jebat.py, which had grown into CLI, REPL, tools, agent and
provider registry at once. The registry reads its file path from the
jebat module at call time, so --profile (which rebinds the home after
import) keeps working.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


def _provider_file():
    """The live providers file: --profile rebinds it after import."""
    from jebat_cli_new import jebat as _j

    return _j.PROVIDER_FILE


@dataclass
class ProviderConfig:
    id: str
    name: str
    api_base: str
    model: str
    api_key: Optional[str] = None
    kind: str = "ollama"
    auth_method: str = "key"
    auth_ref: Optional[str] = None
    active: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)


class ProviderRegistry:
    def __init__(self):
        self.configs: Dict[str, ProviderConfig] = {}
        self.active_id: str = ""
        self._load()

    def _load(self):
        path = _provider_file()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    data = {item.get("id", str(i)): item for i, item in enumerate(data) if isinstance(item, dict)}
                elif isinstance(data, dict) and "providers" in data:
                    # v7.2 hybrid format: {"active": "id", "providers": [...]}
                    data = {item.get("id", str(i)): item for i, item in enumerate(data["providers"]) if isinstance(item, dict)}
                for key, cfg in data.items():
                    if not isinstance(cfg, dict):
                        continue
                    known = {f for f in ProviderConfig.__dataclass_fields__}
                    self.configs[key] = ProviderConfig(**{k: v for k, v in cfg.items() if k in known})
                    if cfg.get("active"):
                        self.active_id = key
            except Exception:
                pass
        if not self.active_id and self.configs:
            self.active_id = list(self.configs.keys())[0]

    def save(self):
        path = _provider_file()
        data = {}
        for key, cfg in self.configs.items():
            data[key] = {
                "id": cfg.id, "name": cfg.name, "api_base": cfg.api_base,
                "model": cfg.model, "api_key": cfg.api_key, "kind": cfg.kind,
                "auth_method": getattr(cfg, "auth_method", "key"),
                "auth_ref": getattr(cfg, "auth_ref", None),
                "active": key == self.active_id,
            }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def get_active(self):
        return self.configs.get(self.active_id)

    def list_all(self):
        return list(self.configs.values())

    def register(self, key, cfg):
        self.configs[key] = cfg
        self.save()

    def use(self, key):
        if key in self.configs:
            self.active_id = key
            self.save()
            return True
        return False
