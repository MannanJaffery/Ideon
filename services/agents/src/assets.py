"""Locate repo-level prompts/ and rubrics/ (IDEON_ASSETS_DIR overrides; walks up from this file)."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _default_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "prompts").is_dir():
            return parent
    return Path.cwd()


def assets_root() -> Path:
    env = os.getenv("IDEON_ASSETS_DIR")
    return Path(env) if env else _default_root()


def load_prompt(name: str) -> str:
    """Prompt text from prompts/<name>.md (e.g. ``ideator_v1``)."""
    path = assets_root() / "prompts" / f"{name}.md"
    return path.read_text(encoding="utf-8")


def prompt_sha(name: str) -> str:
    return hashlib.sha256(load_prompt(name).encode("utf-8")).hexdigest()[:12]
