"""Three-layer memory: L1 pointer index, L2 topics, L3 append-only log."""
import time
from pathlib import Path


class Memory:
    def __init__(self, root):
        self.root = Path(root) / "memory"
        self.root.mkdir(parents=True, exist_ok=True)
        self.l1 = self.root / "L1.md"
        self.l2 = self.root / "L2"
        self.l2.mkdir(exist_ok=True)
        self.l3 = self.root / "L3.log"

    def read_l1(self):
        if not self.l1.exists():
            return ""
        return self.l1.read_text()[:2048]

    def add_l3(self, text):
        with self.l3.open("a") as f:
            f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {text}\n")

    def read_l3(self, tail=4000):
        if not self.l3.exists():
            return ""
        return self.l3.read_text()[-tail:]

    def promote(self, topic, text, gate_passed):
        """Only promote to L2/L1 after a gate passes."""
        if not gate_passed:
            return False
        safe = "".join(c for c in topic if c.isalnum() or c in "-_")[:48]
        p = self.l2 / f"{safe}.md"
        with p.open("a") as f:
            f.write(f"\n\n## {time.strftime('%Y-%m-%d %H:%M')}\n{text}\n")
        ptr = f"- {safe} -> L2/{safe}.md"
        lines = [x for x in self.read_l1().splitlines() if x.strip()]
        if ptr not in lines:
            lines.append(ptr)
            self.l1.write_text("\n".join(lines)[:2048])
        return True
