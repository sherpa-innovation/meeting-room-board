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


def reservations_file(tmp_path: Path) -> Path:
    """Where the app stores its future-slot reservations, under the test's `DATA_DIR`."""
    return tmp_path / "reservations.json"


def test_reservations_round_trip_through_save_and_load() -> None:
    """Checks AC-7."""
    payload = {
        "Alder": [
            {"name": "Dana", "start": "2026-01-05T09:00:00+00:00", "end": "2026-01-05T09:30:00+00:00"},
        ]
    }

    storage.save_reservations(payload)

    assert storage.load_reservations() == payload


def test_a_missing_reservations_file_falls_back_to_empty(tmp_path: Path) -> None:
    """Checks AC-7."""
    assert not reservations_file(tmp_path).exists()

    assert storage.load_reservations() == {}


def test_a_reservations_file_holding_non_mapping_json_falls_back_to_empty(tmp_path: Path) -> None:
    """Checks AC-7."""
    reservations_file(tmp_path).write_text(json.dumps(["not", "a", "mapping"]))

    assert storage.load_reservations() == {}


def test_an_unreadable_reservations_file_is_logged_before_falling_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Checks AC-7 and CLAUDE.md's "never a stack trace" rule."""
    reservations_file(tmp_path).write_text("not valid json {{{")

    with caplog.at_level("WARNING"):
        result = storage.load_reservations()

    assert result == {}
    assert "reservations" in caplog.text.lower()
