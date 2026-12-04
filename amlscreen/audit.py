"""Hash-chained audit log.

Every screening decision, case opening and reviewer decision is appended as one
JSON line that carries the SHA-256 of the previous line. Editing or deleting
any earlier line breaks the chain and `verify` reports where.

This makes tampering *evident*, not impossible: someone with write access can
rewrite the whole file. In production the head hash would be anchored
somewhere the operator cannot edit (WORM storage, a separate system).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def _hash(prev: str, body: dict) -> str:
    blob = prev + json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def append(self, event: str, actor: str, data: dict, now: str | None = None) -> dict:
        body = {
            "ts": now or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            "actor": actor,
            "data": data,
        }
        prev = self._last_hash()
        record = {**body, "prev": prev, "hash": _hash(prev, body)}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def records(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        for n, rec in enumerate(self.records(), start=1):
            body = {k: rec[k] for k in ("ts", "event", "actor", "data")}
            if rec.get("prev") != prev:
                return False, f"line {n}: previous-hash link broken"
            if rec.get("hash") != _hash(prev, body):
                return False, f"line {n}: content does not match its hash"
            prev = rec["hash"]
        return True, f"{len(self.records())} records, chain intact"
