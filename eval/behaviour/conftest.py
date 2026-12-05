"""Behaviour tests reuse the orchestrator's in-process fake of every downstream service (World/engine)."""

import pytest

from services.orchestrator.tests.conftest import engine, world  # noqa: F401  (pytest fixtures)


@pytest.fixture(autouse=True)
def _canned_evidence_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scripted evidence is canned for the scenario, not tailored to each idea text: count all of it."""
    monkeypatch.setenv("EVIDENCE_MIN_SHARED", "0")


@pytest.fixture(autouse=True)
def _isolated_llm_state() -> None:
    """The Groq client caches identical calls and cools down rate-limited models; tests must not leak it."""
    from services.agents.src import llm

    llm.clear_cache()
    llm._COOLDOWN.clear()  # noqa: SLF001
