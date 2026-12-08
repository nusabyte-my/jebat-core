"""Append-only, hash-chained evidence ledger."""
import hashlib
import json
import os
import time
from pathlib import Path


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Ledger:
    def __init__(self, root):
        self.path = Path(root) / "state" / "ledger.ndjson"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.last = self._last_hash()

    def _last_hash(self):
        if not self.path.exists():
            return "0" * 64
        lines = [x for x in self.path.read_text().splitlines() if x.strip()]
        return json.loads(lines[-1]).get("hash", "0" * 64) if lines else "0" * 64

    def record(self, actor, action, input_data, output_data, parent_id=None, metadata=None):
        eid = sha(f"{time.time_ns()}{actor}{action}")[:16]
        rec = {
            "id": eid,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "actor": actor,
            "action": action,
            "input_hash": sha(canonical(input_data)),
            "output_hash": sha(canonical(output_data)),
            "parent_id": parent_id,
            "prev_hash": self.last,
            "metadata": metadata or {},
        }
        rec["hash"] = sha(canonical(rec))
        with self.path.open("a") as f:
            f.write(canonical(rec) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.last = rec["hash"]
        return rec

    def trace(self, eid):
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if eid in (r["id"], r.get("parent_id"), r.get("metadata", {}).get("run_id")):
                out.append(r)
        return out

    def tail(self, n=20):
        if not self.path.exists():
            return []
        lines = [x for x in self.path.read_text().splitlines() if x.strip()]
        return [json.loads(x) for x in lines[-n:]]

    def verify(self):
        """Walk the chain, return (ok, broken_index)."""
        if not self.path.exists():
            return True, -1
        prev = "0" * 64
        for i, line in enumerate(self.path.read_text().splitlines()):
            if not line.strip():
                continue
            r = json.loads(line)
            h = r.pop("hash")
            if r.get("prev_hash") != prev or sha(canonical(r)) != h:
                return False, i
            prev = h
        return True, -1
