"""M13 Trace replay CLI: re-run a stored trace using recorded tool outputs without an LLM."""

from __future__ import annotations

import argparse
from pathlib import Path

from ideon_schemas import TraceRecord


def replay_trace_file(trace_path: Path) -> list[dict[str, object]]:
    records = [
        TraceRecord.model_validate_json(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [
        {
            "step_id": r.step_id,
            "agent": r.agent,
            "kind": r.kind.value,
            "tool": r.tool,
            "replayed_output": r.output,
            "cost_usd": r.cost_usd,
        }
        for r in records
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay a recorded Ideon run")
    parser.add_argument("trace_file", type=Path)
    args = parser.parse_args()
    steps = replay_trace_file(args.trace_file)
    print(f"Replayed {len(steps)} recorded steps from {args.trace_file}")
