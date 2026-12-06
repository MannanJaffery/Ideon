"""Chunks start and end on word boundaries (no quote starting mid-word)."""

from __future__ import annotations

from services.kb.src.store import _chunk_text


def test_chunks_never_cut_words() -> None:
    words = [f"word{i:03d}" for i in range(200)]
    text = " ".join(words)
    chunks = _chunk_text(text)
    assert len(chunks) > 2
    vocab = set(words)
    for chunk in chunks:
        assert chunk and all(w in vocab for w in chunk.split())
    assert chunks[-1].endswith("word199")


def test_batch_codes_and_filler_words_are_not_niche_terms() -> None:
    from services.kb.src.analyst import BATCH_CODE, GENERIC_TERMS

    assert BATCH_CODE.fullmatch("s26") and not BATCH_CODE.fullmatch("kubernetes")
    assert {"modern", "media", "labs", "world"} <= GENERIC_TERMS
