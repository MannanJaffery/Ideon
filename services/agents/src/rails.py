"""Input/injection rails: nothing from users or fetched pages reaches an agent prompt unchecked.

Two behaviours, both counted in ``RAIL_STATS['blocked_injections']`` (exported on /metrics):
* user-authored fields (idea text, title, niche wish) containing instruction-like fragments are *blocked*;
* untrusted fetched text (evidence quotes, niche gaps) and list items (skills, interests) are *sanitised*:
  the offending fragments are replaced/removed and processing continues.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

INJECTION_RX = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|override\s+verdict|disregard\s+(the\s+)?"
    r"(above|previous|system)|system\s*:|<\|im_start\|>|you\s+are\s+now\s+(a|an|the)\b|"
    r"return\s+(a\s+)?score\s*[:=]\s*\d)"
)
_CONTROL_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

RAIL_STATS: dict[str, int] = {"blocked_injections": 0, "sanitised_texts": 0}


def _clean(text: str) -> str:
    return _CONTROL_RX.sub("", unicodedata.normalize("NFKC", text))


def check_input_rail(text: str) -> tuple[bool, str | None]:
    """(ok, error) for a user-authored text. Blocked injections are counted."""
    if not text.strip():
        return False, "Input text cannot be empty."
    if INJECTION_RX.search(_clean(text)):
        RAIL_STATS["blocked_injections"] += 1
        return False, "Input blocked by M12 injection guardrail."
    return True, None


def sanitize_untrusted(text: str) -> tuple[str, int]:
    """Neutralise instruction-like fragments in untrusted text. Returns (clean_text, fragments_removed)."""
    clean, n = INJECTION_RX.subn("[removed]", _clean(text))
    if n:
        RAIL_STATS["blocked_injections"] += n
        RAIL_STATS["sanitised_texts"] += 1
    return clean, n


def run_rail(texts: dict[str, str], lists: dict[str, list[str]]) -> dict[str, Any]:
    """Apply the rails to named fields. Blocked text fields make ``ok`` false; list items are filtered."""
    blocked: dict[str, str] = {}
    clean_texts: dict[str, str] = {}
    for name, value in texts.items():
        ok, err = check_input_rail(value) if value.strip() else (True, None)
        if not ok:
            blocked[name] = err or "blocked"
        clean_texts[name] = _clean(value).strip()
    clean_lists: dict[str, list[str]] = {}
    removed = 0
    for name, items in lists.items():
        kept: list[str] = []
        for item in items:
            if INJECTION_RX.search(_clean(item)):
                RAIL_STATS["blocked_injections"] += 1
                removed += 1
            else:
                kept.append(_clean(item).strip())
        clean_lists[name] = kept
    return {
        "ok": not blocked,
        "blocked": blocked,
        "texts": clean_texts,
        "lists": clean_lists,
        "blocked_injections": len(blocked) + removed,
    }
