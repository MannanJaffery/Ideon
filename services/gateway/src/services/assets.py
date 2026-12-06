"""Locate the repo-level prompts/ and rubrics/ directories (IDEON_ASSETS_DIR overrides)."""

from __future__ import annotations

import os
from pathlib import Path


def assets_root() -> Path:
    env = os.getenv("IDEON_ASSETS_DIR")
    if env:
        return Path(env)
    parents = Path(__file__).resolve().parents
    return parents[4] if len(parents) > 4 else parents[-1]
