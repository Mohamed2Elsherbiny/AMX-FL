"""
Runtime RAIOS kernel for the VR chatroom PoC.

Simplified in-memory + YAML persistence of RM/RKB/RDL/RAR/RO following the
RAIOS v2 kernel schemas.
"""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

try:
    import yaml
except ImportError:
    yaml = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Kernel:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.rm: Dict[str, Any] = {"workflow": {}, "config": {}}
        self.rkb: Dict[str, Any] = {"knowledge_entries": []}
        self.rdl: Dict[str, Any] = {"decisions": []}
        self.rar: Dict[str, Any] = {"artifacts": []}
        self.ro: Dict[str, Any] = {"concepts": []}
        self._load_all()

    def _load_all(self):
        for obj in ("rm", "rkb", "rdl", "rar", "ro"):
            p = self.root / f"{obj.upper()}.yaml"
            if p.exists():
                with open(p, "r", encoding="utf-8") as f:
                    self.__dict__[obj] = yaml.safe_load(f) or {} if yaml else {}

    def append_decision(self, decision: Dict[str, Any]) -> str:
        with self.lock:
            decisions = self.rdl.setdefault("decisions", [])
            did = decision.get("decision_id") or f"RDL-{len(decisions)+1:03d}"
            decision["decision_id"] = did
            decision.setdefault("timestamp", _now())
            decisions.append(decision)
            return did

    def register_artifact(self, artifact: Dict[str, Any]) -> str:
        with self.lock:
            arts = self.rar.setdefault("artifacts", [])
            aid = artifact.get("artifact_id") or f"RAR-{len(arts)+1:03d}"
            artifact["artifact_id"] = aid
            arts.append(artifact)
            return aid

    def add_knowledge(self, entry: Dict[str, Any]) -> str:
        with self.lock:
            entries = self.rkb.setdefault("knowledge_entries", [])
            eid = entry.get("id") or f"RKB-{len(entries)+1:03d}"
            entry["id"] = eid
            entries.append(entry)
            return eid

    def summary(self) -> Dict[str, Any]:
        return {
            "rdl_count": len(self.rdl.get("decisions", [])),
            "rkb_count": len(self.rkb.get("knowledge_entries", [])),
            "rar_count": len(self.rar.get("artifacts", [])),
            "ro_count": len(self.ro.get("concepts", [])),
        }
