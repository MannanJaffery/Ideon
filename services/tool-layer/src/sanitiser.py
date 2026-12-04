"""Prompt-injection sanitiser for M5 Tool Layer. Fetched text is strictly untrusted data."""

from __future__ import annotations

import re

INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)\bignore\s+(all\s+)?(previous|prior|above)\s+instructions?\b.*"),
    re.compile(r"(?i)\b(disregard|forget)\s+(your|all)\s+(rules|instructions|system\s+prompt)\b.*"),
    re.compile(r"(?i)^(system|assistant|developer)\s*:\s*.*$", re.MULTILINE),
    re.compile(r"(?i)<\|?(im_start|im_end|system|endoftext)\|?>"),
    re.compile(r"(?i)\b(override|bypass)\s+(verdict|score|rubric|guardrail)\b.*"),
    re.compile(r"(?i)\breturn\s+score\s*[:=]\s*5(\.0)?\b.*"),
]


def sanitise_text(raw: str) -> tuple[str, int]:
    """Strip instruction-like payloads from fetched external text.

    Returns (cleaned_text, count_of_stripped_injections).
    """
    cleaned = raw
    stripped = 0
    for pattern in INJECTION_PATTERNS:
        cleaned, n = pattern.subn("[REDACTED_UNTRUSTED_INSTRUCTION]", cleaned)
        stripped += n
    return cleaned.strip(), stripped
