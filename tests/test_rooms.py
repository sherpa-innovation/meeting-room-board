"""Tests for rooms.py's new future-slot-booking behaviour.

rooms.py has no direct test file yet (its existing behaviour was only covered indirectly through
tests/test_app.py, the frozen acceptance-test file). This file adds direct coverage for the new
slot-window, overlap-across-both-stores, and global-cap logic this requirement adds.

Every pure function here is called with an explicit `now`, so these tests are deterministic
regardless of the wall-clock time they happen to run at. `FIXED_NOW` is a Tuesday 10:00 IST,
matching the worked example in DESIGN_REVIEW.md/LLD.md's own § Test cases table.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

import rooms
import storage

# A Tuesday, 10:00 IST (04:30 UTC). IST has no DST, so this is exact and stable.
FIXED_NOW = datetime(2026, 1, 6, 4, 30, tzinfo=UTC)


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the app's storage at a fresh, per-test temporary directory."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def _reservation(name: str, start: datetime, end: datetime) -> dict[str, str]:
    """One reservation entry in the shape `reservations.json` stores."""
    return {"name": name, "start": start.isoformat(), "end": end.isoformat()}


# -- available_slots ---------------------------------------------------------------------------


def test_available_slots_spans_the_window_and_stays_inside_9am_6pm_ist() -> None:
    """Checks AC-1 and AC-16 (EC-6, EC-7)."""
    slots = rooms.available_slots(FIXED_NOW)

    starts_ist = [start.astimezone(rooms.IST) for start, _ in slots]
    days = {start.date() for start in starts_ist}
    assert days == {date(2026, 1, 6), date(2026, 1, 7), date(2026, 1, 8)}

    for start_utc, end_utc in slots:
        start_time = start_utc.astimezone(rooms.IST).time()
        end_time = end_utc.astimezone(rooms.IST).time()
        assert rooms.BUSINESS_START <= start_time
        assert end_time <= rooms.BUSINESS_END

    assert starts_ist[0].strftime("%H:%M") == "10:00"

    thursday_starts = sorted(s.strftime("%H:%M") for s in starts_ist if s.date() == date(2026, 1, 8))
    assert thursday_starts[-1] == "09:30"
    assert "10:00" not in thursday_starts


def test_available_slots_offers_1730_but_never_1800_or_later() -> None:
    """Checks AC-16 (EC-4, EC-5)."""
    slots = rooms.available_slots(FIXED_NOW)
    wednesday = [
        start.astimezone(rooms.IST)
        for start, _ in slots
        if start.astimezone(rooms.IST).date() == date(2026, 1, 7)
    ]
    wednesday_clocks = {start.strftime("%H:%M") for start in wednesday}

    assert "17:30" in wednesday_clocks
    assert all(clock < "18:00" for clock in wednesday_clocks)

    last_slot = next(
        (start, end)
        for start, end in slots
        if start.astimezone(rooms.IST).date() == date(2026, 1, 7)
        and start.astimezone(rooms.IST).strftime("%H:%M") == "17:30"
    )
    assert last_slot[1].astimezone(rooms.IST).strftime("%H:%M") == "18:00"


def test_available_slots_excludes_anything_at_or_after_the_48_hour_horizon() -> None:
    """Checks AC-1 (EC-7)."""
    horizon_end = FIXED_NOW + rooms.HORIZON
    slots = rooms.available_slots(FIXED_NOW)

    assert all(FIXED_NOW <= start < horizon_end for start, _ in slots)

    last_start = max(start for start, _ in slots)
    last_start_ist = last_start.astimezone(rooms.IST)
    assert last_start_ist.strftime("%H:%M") == "09:30"
    assert last_start_ist.date() == date(2026, 1, 8)


# -- parse_slot ---------------------------------------------------------------------------------


def test_parse_slot_accepts_an_aligned_aware_iso_datetime() -> None:
    """Checks AC-4."""
    parsed = rooms.parse_slot("2026-01-05T09:00:00+00:00")
    assert parsed == datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    ["", "not-a-date", "2026-01-05T09:10:00+00:00", "2026-01-05T09:00:00"],
)
def test_parse_slot_rejects_blank_malformed_misaligned_and_naive_values(value: str) -> None:
    """Checks AC-4 (EC-2, EC-3)."""
    assert rooms.parse_slot(value) is None


# -- slots_for ------------------------------------------------------------------------------------


def test_slots_for_disables_a_slot_overlapping_a_stored_legacy_booking_as_full() -> None:
    """Checks AC-2 and AC-6 (EC-8)."""
    start = FIXED_NOW
    end = start + timedelta(minutes=30)
    storage.save({"Alder": {"name": "Pat", "start": start.isoformat(), "end": end.isoformat()}})

    options = rooms.slots_for("Alder", "Dana", now=FIXED_NOW)

    booked = next(o for o in options if o.start == start)
    assert booked.disabled is True and booked.reason == "full"
    assert "full" in booked.label.lower()

    other = next(o for o in options if o.start == end)
    assert other.disabled is False and other.reason is None


def test_slots_for_disables_a_slot_overlapping_a_stored_reservation_as_full() -> None:
    """Checks AC-2, AC-6 and AC-7 (EC-8)."""
    start = FIXED_NOW
    end = start + timedelta(minutes=30)
    storage.save_reservations({"Alder": [_reservation("Pat", start, end)]})

    options = rooms.slots_for("Alder", "Dana", now=FIXED_NOW)

    booked = next(o for o in options if o.start == start)
    assert booked.disabled is True and booked.reason == "full"


def test_slots_for_scans_every_entry_in_a_rooms_list_not_just_the_first() -> None:
    """Checks AC-6: a room's list holds two live entries, and the slot overlapping only the
    second (later) one is still disabled as full, proving the check scans every booking in the
    room's list rather than stopping at a single existing entry."""
    first_start = FIXED_NOW
    first_end = first_start + timedelta(minutes=30)
    second_start = FIXED_NOW + timedelta(hours=1)
    second_end = second_start + timedelta(minutes=30)
    storage.save_reservations({"Alder": [
        _reservation("Pat", first_start, first_end),
        _reservation("Lee", second_start, second_end),
    ]})

    options = rooms.slots_for("Alder", "Dana", now=FIXED_NOW)

    untouched_gap = next(o for o in options if o.start == first_end)
    assert untouched_gap.disabled is False and untouched_gap.reason is None

    second_booked = next(o for o in options if o.start == second_start)
    assert second_booked.disabled is True and second_booked.reason == "full"


def test_slots_for_disables_every_slot_as_limit_reached_once_a_name_holds_3_bookings() -> None:
    """Checks AC-2 and AC-5 (EC-9)."""
    base = FIXED_NOW
    reservations = [
        _reservation("Dana", base + timedelta(minutes=30 * i), base + timedelta(minutes=30 * (i + 1)))
        for i in range(3)
    ]
    storage.save_reservations({"Alder": reservations})

    options = rooms.slots_for("Cedar", "Dana", now=FIXED_NOW)

    assert options
    assert all(o.disabled and o.reason == "limit reached" for o in options)


def test_slots_for_matches_the_name_cap_case_insensitively() -> None:
    """Checks AC-5 (EC-9)."""
    base = FIXED_NOW
    reservations = [
        _reservation("Dana", base + timedelta(minutes=30 * i), base + timedelta(minutes=30 * (i + 1)))
        for i in range(3)
    ]
    storage.save_reservations({"Alder": reservations})

    options = rooms.slots_for("Cedar", "DANA", now=FIXED_NOW)

    assert all(o.disabled and o.reason == "limit reached" for o in options)


def test_slots_for_prefers_full_over_limit_reached_when_both_apply() -> None:
    """Checks AC-15 (EC-10)."""
    base = FIXED_NOW
    storage.save({"Alder": {"name": "Pat", "start": base.isoformat(),
                             "end": (base + timedelta(minutes=30)).isoformat()}})
    reservations = [
        _reservation("Dana", base + timedelta(minutes=30 * i), base + timedelta(minutes=30 * (i + 1)))
        for i in range(3)
    ]
    storage.save_reservations({"Birch": reservations})

    options = rooms.slots_for("Alder", "Dana", now=FIXED_NOW)

    booked = next(o for o in options if o.start == base)
    assert booked.disabled is True and booked.reason == "full"


def test_slots_for_with_a_blank_name_disables_only_for_fullness() -> None:
    """Checks AC-18 (EC-12)."""
    base = FIXED_NOW
    storage.save({"Alder": {"name": "Pat", "start": base.isoformat(),
                             "end": (base + timedelta(minutes=30)).isoformat()}})

    options = rooms.slots_for("Alder", "", now=FIXED_NOW)

    disabled = [o for o in options if o.disabled]
    assert disabled
    assert all(o.reason == "full" for o in disabled)
    assert not any(o.reason == "limit reached" for o in options)


# -- upcoming_for -----------------------------------------------------------------------------


def test_upcoming_for_is_empty_for_an_untouched_room() -> None:
    """Checks AC-8 (EC-13)."""
    assert rooms.upcoming_for("Alder", now=FIXED_NOW) == []


def test_upcoming_for_lists_every_non_expired_entry_sorted_by_start() -> None:
    """Checks AC-9 and AC-17 (EC-14)."""
    base = FIXED_NOW
    storage.save({"Alder": {"name": "Pat", "start": (base - timedelta(minutes=10)).isoformat(),
                             "end": (base + timedelta(minutes=20)).isoformat()}})
    storage.save_reservations({"Alder": [
        _reservation("Sam", base + timedelta(hours=2), base + timedelta(hours=2, minutes=30)),
        _reservation("Lee", base + timedelta(hours=1), base + timedelta(hours=1, minutes=30)),
    ]})

    entries = rooms.upcoming_for("Alder", now=base)

    assert [e["name"] for e in entries] == ["Pat", "Lee", "Sam"]


# -- book (windowed path) ----------------------------------------------------------------------


def test_book_with_a_valid_future_slot_succeeds_and_writes_to_reservations() -> None:
    """Checks AC-3, AC-6 and AC-7."""
    result = rooms.book("Alder", "Dana", slot=FIXED_NOW.isoformat(), now=FIXED_NOW)

    assert result.ok is True and result.bad_request is False
    assert storage.load_reservations()["Alder"][0]["name"] == "Dana"
    assert storage.load() == {}


def test_book_rejects_a_blank_slot_as_bad_request() -> None:
    """Checks AC-4 (EC-2)."""
    result = rooms.book("Alder", "Dana", slot="", now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert storage.load_reservations() == {}
    assert storage.load() == {}


def test_book_rejects_an_unparseable_slot_as_bad_request() -> None:
    """Checks AC-4 (EC-3)."""
    result = rooms.book("Alder", "Dana", slot="not-a-date", now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert storage.load_reservations() == {}


def test_book_rejects_a_slot_starting_at_1800_ist_as_bad_request() -> None:
    """Checks AC-3 and AC-16 (EC-5)."""
    start_1800 = datetime(2026, 1, 6, 18, 0, tzinfo=rooms.IST)
    result = rooms.book("Alder", "Dana", slot=start_1800.isoformat(), now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert storage.load_reservations() == {}


def test_book_rejects_a_slot_starting_before_0900_ist_as_bad_request() -> None:
    """Checks AC-3 and AC-16 (EC-6): `available_slots` never generates a slot starting before
    9:00 IST, but `book`'s own windowed membership check must independently reject one too, in
    case its business-hours logic ever diverges from `available_slots`'s."""
    start_0830 = datetime(2026, 1, 7, 8, 30, tzinfo=rooms.IST)
    result = rooms.book("Alder", "Dana", slot=start_0830.isoformat(), now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert storage.load_reservations() == {}


def test_book_rejects_a_slot_at_or_after_the_48_hour_horizon() -> None:
    """Checks AC-3 and AC-1 (EC-7)."""
    beyond = FIXED_NOW + rooms.HORIZON
    result = rooms.book("Alder", "Dana", slot=beyond.isoformat(), now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert storage.load_reservations() == {}


def test_book_rejects_a_slot_overlapping_an_existing_booking() -> None:
    """Checks AC-3 and AC-6 (EC-8)."""
    start = FIXED_NOW
    end = start + timedelta(minutes=30)
    storage.save({"Alder": {"name": "Pat", "start": start.isoformat(), "end": end.isoformat()}})

    result = rooms.book("Alder", "Dana", slot=start.isoformat(), now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert "alder" in result.message.lower()
    assert storage.load_reservations() == {}

    other_result = rooms.book("Alder", "Sam", slot=end.isoformat(), now=FIXED_NOW)
    assert other_result.ok is True


def test_book_rejects_a_slot_overlapping_only_the_second_entry_in_a_rooms_list() -> None:
    """Checks AC-6 and AC-7: with two live entries already stored for one room, a candidate slot
    overlapping only the second (later) entry is still refused as full, and a non-overlapping
    slot between the two still succeeds — proving `book`'s own overlap check, not just
    `slots_for`'s, scans every booking in the room's list rather than a single existing entry."""
    first_start = FIXED_NOW
    first_end = first_start + timedelta(minutes=30)
    second_start = FIXED_NOW + timedelta(hours=1)
    second_end = second_start + timedelta(minutes=30)
    storage.save_reservations({"Alder": [
        _reservation("Pat", first_start, first_end),
        _reservation("Lee", second_start, second_end),
    ]})

    blocked = rooms.book("Alder", "Dana", slot=second_start.isoformat(), now=FIXED_NOW)
    assert blocked.ok is False and blocked.bad_request is True
    assert "alder" in blocked.message.lower()

    gap = rooms.book("Alder", "Sam", slot=first_end.isoformat(), now=FIXED_NOW)
    assert gap.ok is True


def test_book_rejects_an_otherwise_free_slot_once_the_name_is_at_the_cap() -> None:
    """Checks AC-3 and AC-5 (EC-9)."""
    base = FIXED_NOW
    reservations = [
        _reservation("Dana", base + timedelta(minutes=30 * i), base + timedelta(minutes=30 * (i + 1)))
        for i in range(3)
    ]
    storage.save_reservations({"Birch": reservations})

    result = rooms.book("Cedar", "Dana", slot=base.isoformat(), now=FIXED_NOW)

    assert result.ok is False and result.bad_request is True
    assert "limit" in result.message.lower()
    assert storage.load_reservations().get("Cedar") is None


# -- book (legacy path, unchanged shape except the dual-store overlap scan) --------------------


def test_legacy_booking_without_a_slot_still_books_immediately_when_free() -> None:
    """Checks AC-4 (amended), EC-1."""
    result = rooms.book("Alder", "Sam", now=FIXED_NOW)

    assert result.ok is True and result.bad_request is False
    assert storage.load()["Alder"]["name"] == "Sam"
    assert storage.load_reservations() == {}


def test_legacy_booking_without_a_slot_is_refused_by_an_overlapping_reservation() -> None:
    """Checks AC-6 and AC-7 (EC-1a)."""
    end = FIXED_NOW + timedelta(minutes=30)
    storage.save_reservations({"Alder": [_reservation("Pat", FIXED_NOW, end)]})

    result = rooms.book("Alder", "Sam", now=FIXED_NOW)

    assert result.ok is False and result.bad_request is False
    assert "pat" in result.message.lower()
    assert storage.load() == {}


# -- board_status -----------------------------------------------------------------------------


def test_board_status_prunes_expired_reservations_and_keeps_live_ones() -> None:
    """Checks AC-8, AC-9, AC-17 and EC-15."""
    now = FIXED_NOW
    expired = _reservation("Old", now - timedelta(hours=1), now - timedelta(minutes=30))
    live = _reservation("New", now + timedelta(minutes=30), now + timedelta(minutes=60))
    storage.save_reservations({"Alder": [expired, live]})

    status = rooms.board_status(now=now)

    alder = next(r for r in status["rooms"] if r["name"] == "Alder")
    assert [e["name"] for e in alder["upcoming"]] == ["New"]
    assert [e["name"] for e in storage.load_reservations()["Alder"]] == ["New"]


def test_a_successful_windowed_booking_prunes_an_expired_reservation_in_that_room() -> None:
    """Checks AC-7 and EC-15."""
    now = FIXED_NOW
    expired = _reservation("Old", now - timedelta(hours=2), now - timedelta(hours=1))
    storage.save_reservations({"Alder": [expired]})

    slot = now + timedelta(hours=1)
    result = rooms.book("Alder", "Dana", slot=slot.isoformat(), now=now)

    assert result.ok is True
    assert [e["name"] for e in storage.load_reservations()["Alder"]] == ["Dana"]


def test_board_status_excludes_a_future_not_yet_started_reservation_from_busy() -> None:
    """Checks AC-9."""
    now = FIXED_NOW
    future = _reservation("Dana", now + timedelta(minutes=30), now + timedelta(minutes=60))
    storage.save_reservations({"Alder": [future]})

    status = rooms.board_status(now=now)

    alder = next(r for r in status["rooms"] if r["name"] == "Alder")
    assert alder["status"] == "Free" and alder["booked_by"] is None and alder["minutes_remaining"] is None
    assert [e["name"] for e in alder["upcoming"]] == ["Dana"]


def test_board_status_treats_an_in_progress_reservation_as_busy() -> None:
    """Checks AC-9."""
    now = FIXED_NOW
    current = _reservation("Dana", now - timedelta(minutes=10), now + timedelta(minutes=20))
    storage.save_reservations({"Alder": [current]})

    status = rooms.board_status(now=now)

    alder = next(r for r in status["rooms"] if r["name"] == "Alder")
    assert alder["status"] == "Busy" and alder["booked_by"] == "Dana"
    assert alder["minutes_remaining"] == 20


# -- DESIGN_REVIEW.md Not tested ------------------------------------------------------------


def test_a_non_list_reservations_entry_raises_type_error_not_handled() -> None:
    """Checks NT-3 (DESIGN_REVIEW.md): a hand-edited `reservations.json` whose per-room value
    isn't a list is not guarded against by the approved LLD, which accepts this as an open gap
    rather than adding a shape guard. This records that documented behaviour rather than hiding
    it: if a future change adds the guard LLD.md's own § Open questions suggests, this test is
    the one that should change alongside it.
    """
    storage.save_reservations({"Alder": "oops"})

    with pytest.raises(TypeError):
        rooms.board_status(now=FIXED_NOW)
