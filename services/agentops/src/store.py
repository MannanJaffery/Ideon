"""Trace store: in-memory index backed by one JSONL file per run (survives restarts)."""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path

from ideon_schemas import TraceRecord

_SAFE = re.compile(r"[^A-Za-z0-9_.:-]")


def _file_name(run_id: str) -> str:
    return _SAFE.sub("_", run_id) + ".jsonl"


class TraceStore:
    def __init__(self, trace_dir: Path | str | None = None) -> None:
        self.dir = Path(trace_dir if trace_dir is not None else os.getenv("TRACE_DIR", "traces"))
        self._traces: dict[str, list[TraceRecord]] = defaultdict(list)

    def add(self, record: TraceRecord) -> None:
        self._traces[record.run_id].append(record)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with (self.dir / _file_name(record.run_id)).open("a", encoding="utf-8") as fh:
                fh.write(record.model_dump_json() + "\n")
        except OSError:
            pass  # observability must never take the service down; the in-memory copy remains

    def get(self, run_id: str) -> list[TraceRecord] | None:
        if run_id in self._traces:
            return self._traces[run_id]
        path = self.dir / _file_name(run_id)
        if not path.exists():
            return None
        records = self._read(path)
        self._traces[run_id] = records
        return records

    @staticmethod
    def _read(path: Path) -> list[TraceRecord]:
        out: list[TraceRecord] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(TraceRecord.model_validate_json(line))
                except ValueError:
                    continue  # skip a corrupt line, keep the rest
        return out

    def load_from_disk(self, limit: int = 500) -> int:
        """Re-index traces written before a restart (most recent ``limit`` runs)."""
        if not self.dir.exists():
            return 0
        files = sorted(self.dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[-limit:]
        loaded = 0
        for path in files:
            records = self._read(path)
            if records and records[0].run_id not in self._traces:
                self._traces[records[0].run_id] = records
                loaded += 1
        return loaded

    def run_ids(self) -> list[str]:
        return list(self._traces)

    def all_records(self) -> list[TraceRecord]:
        return [r for recs in self._traces.values() for r in recs]

    def clear(self) -> None:
        self._traces.clear()
