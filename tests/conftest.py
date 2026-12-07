"""Shared test set-up: no blocked slots unless a test sets them, so a test's result never depends on the clock."""

from __future__ import annotations

import pytest

import rooms


@pytest.fixture(autouse=True)
def no_blocked_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts with no blocked slots; a test about them sets its own."""
    monkeypatch.setattr(rooms, "BLOCKED", {})
