"""Input hygiene helpers shared by gateway request models."""

from __future__ import annotations

import re
import unicodedata

_CONTROL_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WS_RX = re.compile(r"[ \t]+")
EMAIL_RX = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
ID_RX = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def clean_text(value: str, *, multiline: bool = False) -> str:
    """NFKC-normalise, strip control characters and collapse runs of blanks."""
    text = unicodedata.normalize("NFKC", value)
    text = _CONTROL_RX.sub("", text)
    if multiline:
        text = "\n".join(_WS_RX.sub(" ", line).strip() for line in text.splitlines())
        text = re.sub(r"\n{3,}", "\n\n", text)
    else:
        text = _WS_RX.sub(" ", text.replace("\r", " ").replace("\n", " "))
    return text.strip()


def clean_list(values: list[str], *, max_items: int = 30, max_len: int = 60) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = clean_text(raw)[:max_len]
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out[:max_items]
