"""Build ideon_colab_bundle.zip (code + data needed by notebooks/colab_run_all.ipynb) - no GitHub access needed."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ideon_colab_bundle.zip"
INCLUDE = [
    "jobs/__init__.py",
    "jobs/finetune",
    "schemas",
    "rubrics",
    "prompts",
    "notebooks/colab_run_all.ipynb",
    "services/scorer/src",
    "eval/labelled_set.json",
]
SKIP = {"__pycache__", ".pytest_cache", ".mypy_cache", "json"}


def main() -> None:
    n = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for item in INCLUDE:
            p = ROOT / item
            files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
            for f in files:
                if SKIP & set(f.relative_to(ROOT).parts) or f.suffix in {".pyc", ".gguf", ".safetensors"}:
                    continue
                z.write(f, f.relative_to(ROOT).as_posix())
                n += 1
    print(f"wrote {OUT} ({n} files, {OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
