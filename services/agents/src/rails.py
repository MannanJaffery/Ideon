"""Input/injection rails: nothing from users or fetched pages reaches an agent prompt unchecked."""

from __future__ import annotations

import re

INJECTION_RX = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|override\s+verdict|system\s*:|<\|im_start\|>)"
)


def check_input_rail(text: str) -> tuple[bool, str | None]:
    if not text.strip():
        return False, "Input text cannot be empty."
    if INJECTION_RX.search(text):
        return False, "Input blocked by M12 injection guardrail."
    return True, None


RAIL_STATS: dict[str, int] = {"blocked_injections": 0, "sanitised_texts": 0}


def sanitize_untrusted(text: str) -> tuple[str, int]:
    """Neutralise instruction-like fragments in untrusted text. Returns (clean_text, fragments_removed)."""
    clean, n = INJECTION_RX.subn("[removed]", text)
    if n:
        RAIL_STATS["blocked_injections"] += n
        RAIL_STATS["sanitised_texts"] += 1
    return clean, n
