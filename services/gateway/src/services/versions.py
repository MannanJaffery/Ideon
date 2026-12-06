"""Version bundle (engine, rubrics, prompts) used to key verdict caches.

Values are read from the verdict service (`/health`) and the AgentOps registry (`/registry`); when AgentOps is
unreachable the prompt/rubric bundle hash is computed from local files, never hard-coded.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import settings
from .assets import assets_root

_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class VersionBundle:
    engine: str
    rubrics: str
    prompts: str


_cached: tuple[float, VersionBundle] | None = None


def _hash_files(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12] if paths else "none"


def local_bundle_hashes() -> tuple[str, str]:
    """(rubrics_hash, prompts_hash) computed from the local prompts/ and rubrics/ directories."""
    root = assets_root()
    prompts = _hash_files(list((root / "prompts").glob("*.md")))
    rubrics = _hash_files(list((root / "rubrics").glob("*.yaml")))
    return rubrics, prompts


async def fetch_version_bundle(force: bool = False) -> VersionBundle:
    global _cached
    now = time.monotonic()
    if not force and _cached is not None and now - _cached[0] < _TTL_SECONDS:
        return _cached[1]

    engine = "unknown"
    rubrics, prompts = "", ""
    async with httpx.AsyncClient(timeout=2.0) as client:
        try:
            resp = await client.get(f"{settings.verdict_url}/health")
            if resp.status_code == 200:
                engine = str(resp.json().get("version", engine))
        except (httpx.HTTPError, ValueError):
            pass
        try:
            resp = await client.get(f"{settings.agentops_url}/registry")
            if resp.status_code == 200:
                bundle = resp.json().get("bundle", {})
                rubrics = str(bundle.get("rubrics", ""))
                prompts = str(bundle.get("prompts", ""))
        except (httpx.HTTPError, ValueError):
            pass
    if not rubrics or not prompts:
        local_rubrics, local_prompts = local_bundle_hashes()
        rubrics, prompts = rubrics or local_rubrics, prompts or local_prompts

    bundle_obj = VersionBundle(engine=engine, rubrics=rubrics, prompts=prompts)
    _cached = (now, bundle_obj)
    return bundle_obj


def reset_cache() -> None:
    global _cached
    _cached = None
