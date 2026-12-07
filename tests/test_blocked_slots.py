"""Blocked slots: shown on the board, block booking over them, and make a room Blocked while they last."""

from __future__ import annotations

from datetime import datetime

import pytest

import rooms

IST = rooms.OFFICE_TZ


@pytest.fixture
def data(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A temporary data folder and one blocked slot on Alder, 09:30 to 10:00 office time."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(rooms, "BLOCKED", {"Alder": (("09:30", "10:00", "Team stand-up"),)})


def test_a_room_is_blocked_while_its_slot_lasts(data: None) -> None:
    """At 09:45 Alder is Blocked by the stand-up with 15 minutes left; Birch stays free."""
    status = rooms.board_status(datetime(2026, 12, 8, 9, 45, tzinfo=IST))
    alder = next(r for r in status["rooms"] if r["name"] == "Alder")
    assert alder["status"] == "Blocked" and alder["booked_by"] == "Team stand-up"
    assert alder["minutes_remaining"] == 15
    assert next(r for r in status["rooms"] if r["name"] == "Birch")["status"] == "Free"
    assert status["today"] == "Tuesday 8 December 2026"


def test_a_booking_over_a_blocked_slot_is_refused(data: None) -> None:
    """At 09:10 a 30-minute booking would run into the stand-up, so it is refused, naming it."""
    result = rooms.book("Alder", "Dana", datetime(2026, 12, 8, 9, 10, tzinfo=IST))
    assert not result.ok and "Team stand-up" in result.message


def test_a_booking_clear_of_blocked_slots_goes_through(data: None) -> None:
    """At 10:00 the stand-up is over and Alder can be booked."""
    assert rooms.book("Alder", "Dana", datetime(2026, 12, 8, 10, 0, tzinfo=IST)).ok


def test_the_schedule_lists_the_day_s_blocked_slots(data: None) -> None:
    """Each room's status carries its blocked slots for the day."""
    status = rooms.board_status(datetime(2026, 12, 8, 8, 0, tzinfo=IST))
    alder = next(r for r in status["rooms"] if r["name"] == "Alder")
    assert [s["label"] for s in alder["schedule"]] == ["Team stand-up"]
