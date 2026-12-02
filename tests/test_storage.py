"""Tests for storage.py: the bookings file's load/save behavior.

tests/test_app.py already covers storage indirectly through the WSGI app; this file adds the
one case that only makes sense to check against storage.py directly (a stored file that is
valid JSON but not the mapping the app expects).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import storage


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_a_bookings_file_holding_non_mapping_json_falls_back_to_empty(tmp_path: Path) -> None:
    """A bookings.json that parses but isn't a JSON object degrades to "no bookings", not a crash."""
    (tmp_path / "bookings.json").write_text(json.dumps(["not", "a", "mapping"]))

    assert storage.load() == {}


def test_an_unreadable_bookings_file_is_logged_before_falling_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """HLD.md requires the fallback to a corrupt file be logged, not silent (AC-10's "no crash")."""
    (tmp_path / "bookings.json").write_text("not valid json {{{")

    with caplog.at_level("WARNING"):
        result = storage.load()

    assert result == {}
    assert "bookings" in caplog.text.lower()
