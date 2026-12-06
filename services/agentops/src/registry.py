"""Prompt + rubric registry: name, version and sha256 of every prompts/*.md and rubrics/*.yaml."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


@lru_cache(maxsize=1)
def _default_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "prompts").is_dir() or (parent / "rubrics").is_dir():
            return parent
    return Path.cwd()


def assets_root() -> Path:
    env = os.getenv("IDEON_ASSETS_DIR")
    return Path(env) if env else _default_root()


def bundle_hash(paths: list[Path]) -> str:
    """12-hex digest over (file name + bytes) of the sorted files; the gateway uses the same algorithm."""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12] if paths else "none"


def _entry(name: str, version: str, path: Path) -> dict[str, Any]:
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"name": name, "version": version, "sha": sha256[:12], "sha256": sha256, "file": path.name}


def prompt_files(root: Path | None = None) -> list[Path]:
    return sorted(((root or assets_root()) / "prompts").glob("*.md"))


def rubric_files(root: Path | None = None) -> list[Path]:
    return sorted(((root or assets_root()) / "rubrics").glob("*.yaml"))


def _rubric_version(path: Path) -> str:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        version = raw.get("version")
    except (OSError, yaml.YAMLError):
        version = None
    if version is None:
        return "unversioned"
    return f"v{version}" if isinstance(version, int) else str(version)


def build_registry(root: Path | None = None) -> dict[str, Any]:
    prompts = []
    for path in prompt_files(root):
        name, sep, ver = path.stem.rpartition("_v")
        prompts.append(_entry(name if sep else path.stem, f"v{ver}" if sep else "unversioned", path))
    rubrics = [_entry(path.stem, _rubric_version(path), path) for path in rubric_files(root)]
    return {
        "prompts": prompts,
        "rubrics": rubrics,
        "bundle": {
            "prompts": bundle_hash(prompt_files(root)),
            "rubrics": bundle_hash(rubric_files(root)),
        },
    }
