"""Domain logic for the meeting room board: validation, room state, and booking."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone
from typing import Any

import storage

ROOMS = ("Alder", "Birch", "Cedar")
CAPACITY = {"Alder": 4, "Birch": 6, "Cedar": 10}
"""Each room's fixed seating capacity, shown on the board next to its name (display only)."""
BOOKING_MINUTES = 30
MAX_NAME_LENGTH = 40

IST = timezone(timedelta(hours=5, minutes=30))
BUSINESS_START = time(9, 0)
BUSINESS_END = time(18, 0)
HORIZON = timedelta(hours=48)
MAX_BOOKINGS_PER_NAME = 3


@dataclass
class BookingResult:
    """The outcome of one booking attempt."""

    ok: bool
    message: str
    end: datetime | None = None
    """The new booking's end time (UTC, aware), if `ok`, else `None`; lets a page convert the
    time named in `message` to the visitor's own local time once its script has run."""
    bad_request: bool = False
    """`True` when the refusal is the new slot validation (AC-3/AC-4), telling `app.py` to answer
    400 instead of 200."""


@dataclass
class SlotOption:
    """One slot's dropdown row: its time, whether it can be chosen, and why not."""

    start: datetime
    end: datetime
    label: str
    disabled: bool
    reason: str | None


def validate_room(room: str) -> str | None:
    """`None` if `room` is one of the three rooms, else a refusal message."""
    if room not in ROOMS:
        return "unknown room"
    return None


def validate_name(name: str) -> str | None:
    """`None` if `name` is acceptable (not blank, 40 characters or fewer), else a refusal message."""
    if not name.strip():
        return "name required"
    if len(name) > MAX_NAME_LENGTH:
        return "name too long"
    return None


def _active(bookings: storage.Bookings, now: datetime) -> storage.Bookings:
    """`bookings` with any room whose booking has ended (inclusive) dropped back to free."""
    return {room: entry for room, entry in bookings.items() if datetime.fromisoformat(entry["end"]) > now}


def _minutes_remaining(end: datetime, now: datetime) -> int:
    """How many whole minutes remain until `end`, rounded up, never negative."""
    return max(0, math.ceil((end - now).total_seconds() / 60))


def _room_entries(
    room: str, bookings: storage.Bookings, reservations: storage.ReservationBookings
) -> list[dict[str, str]]:
    """Every stored entry for `room` -- the legacy one (0 or 1) plus its reservations -- unfiltered."""
    entries = list(reservations.get(room, []))
    legacy = bookings.get(room)
    if legacy is not None:
        entries.append(legacy)
    return entries


def _overlapping(
    room: str,
    start: datetime,
    end: datetime,
    bookings: storage.Bookings,
    reservations: storage.ReservationBookings,
    now: datetime,
) -> dict[str, str] | None:
    """The one non-expired entry for `room`, in either store, whose interval overlaps [start, end)."""
    for entry in _room_entries(room, bookings, reservations):
        entry_start = datetime.fromisoformat(entry["start"])
        entry_end = datetime.fromisoformat(entry["end"])
        if entry_end <= now:
            continue
        if entry_start < end and start < entry_end:
            return entry
    return None


def _name_count(
    name: str, bookings: storage.Bookings, reservations: storage.ReservationBookings, now: datetime
) -> int:
    """How many non-expired bookings, in either store across all three rooms, match `name` (case-insensitive)."""
    target = name.strip().lower()
    count = 0
    for room in ROOMS:
        for entry in _room_entries(room, bookings, reservations):
            if datetime.fromisoformat(entry["end"]) <= now:
                continue
            if entry["name"].strip().lower() == target:
                count += 1
    return count


def _prune_reservations(
    reservations: storage.ReservationBookings, now: datetime
) -> storage.ReservationBookings:
    """`reservations` with every room's expired (`end <= now`) entries dropped."""
    return {
        room: [e for e in entries if datetime.fromisoformat(e["end"]) > now]
        for room, entries in reservations.items()
    }


def _current_entry(
    room: str, bookings: storage.Bookings, reservations: storage.ReservationBookings, now: datetime
) -> dict[str, str] | None:
    """The one entry (legacy or reservation) for `room` whose interval covers `now`, if any."""
    for entry in _room_entries(room, bookings, reservations):
        start = datetime.fromisoformat(entry["start"])
        end = datetime.fromisoformat(entry["end"])
        if start <= now < end:
            return entry
    return None


def _upcoming_entries(
    room: str, bookings: storage.Bookings, reservations: storage.ReservationBookings, now: datetime
) -> list[dict[str, str]]:
    """That room's non-expired entries (legacy, if active, plus reservations), sorted by start."""
    entries = [
        {"name": e["name"], "start": e["start"], "end": e["end"]}
        for e in _room_entries(room, bookings, reservations)
        if datetime.fromisoformat(e["end"]) > now
    ]
    entries.sort(key=lambda e: datetime.fromisoformat(e["start"]))
    return entries


def available_slots(now: datetime) -> list[tuple[datetime, datetime]]:
    """Every clock-aligned 30-minute (start, end) UTC pair whose IST interval sits in 9am-6pm and
    whose start is within the 48-hour horizon from `now`."""
    horizon_end = now + HORIZON
    first_day = now.astimezone(IST).date()
    last_day = horizon_end.astimezone(IST).date()
    slots: list[tuple[datetime, datetime]] = []
    day = first_day
    while day <= last_day:
        slot_start_ist = datetime.combine(day, BUSINESS_START, tzinfo=IST)
        day_end_ist = datetime.combine(day, BUSINESS_END, tzinfo=IST)
        while slot_start_ist + timedelta(minutes=BOOKING_MINUTES) <= day_end_ist:
            slot_end_ist = slot_start_ist + timedelta(minutes=BOOKING_MINUTES)
            start_utc = slot_start_ist.astimezone(UTC)
            end_utc = slot_end_ist.astimezone(UTC)
            if now <= start_utc < horizon_end:
                slots.append((start_utc, end_utc))
            slot_start_ist += timedelta(minutes=BOOKING_MINUTES)
        day += timedelta(days=1)
    return slots


def parse_slot(value: str) -> datetime | None:
    """The parsed, UTC-aware start of `value` if it is an aligned ISO datetime, else `None`."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    parsed = parsed.astimezone(UTC)
    if parsed.second or parsed.microsecond or parsed.minute not in (0, 30):
        return None
    return parsed


def slots_for(room: str, name: str, now: datetime | None = None) -> list[SlotOption]:
    """Every slot offered for `room`, disabled/labelled for the candidate `name` (AC-2, AC-15, AC-18)."""
    now = now or datetime.now(UTC)
    bookings = storage.load()
    reservations = storage.load_reservations()
    name_given = bool(name.strip())
    at_cap = name_given and _name_count(name, bookings, reservations, now) >= MAX_BOOKINGS_PER_NAME
    options = []
    for start, end in available_slots(now):
        clock = start.astimezone(IST).strftime("%H:%M")
        if _overlapping(room, start, end, bookings, reservations, now) is not None:
            options.append(SlotOption(start, end, f"{clock} (full)", True, "full"))
        elif at_cap:
            options.append(SlotOption(start, end, f"{clock} (limit reached)", True, "limit reached"))
        else:
            options.append(SlotOption(start, end, clock, False, None))
    return options


def upcoming_for(room: str, now: datetime | None = None) -> list[dict[str, str]]:
    """That room's non-expired bookings (legacy entry, if active, plus reservations), sorted by start."""
    now = now or datetime.now(UTC)
    bookings = storage.load()
    reservations = storage.load_reservations()
    return _upcoming_entries(room, bookings, reservations, now)


def board_status(now: datetime | None = None) -> dict[str, Any]:
    """The current state of all three rooms, self-cleaning any expired entry in either store."""
    now = now or datetime.now(UTC)
    with storage.locked():
        stored = storage.load()
        active = _active(stored, now)
        if active != stored:
            storage.save(active)
        reservations = storage.load_reservations()
        pruned_reservations = _prune_reservations(reservations, now)
        if pruned_reservations != reservations:
            storage.save_reservations(pruned_reservations)

    room_list = []
    ends = []
    for room in ROOMS:
        current = _current_entry(room, active, pruned_reservations, now)
        upcoming = _upcoming_entries(room, active, pruned_reservations, now)
        if current is None:
            room_list.append(
                {
                    "name": room,
                    "status": "Free",
                    "booked_by": None,
                    "minutes_remaining": None,
                    "upcoming": upcoming,
                }
            )
        else:
            end = datetime.fromisoformat(current["end"])
            ends.append(end)
            room_list.append(
                {
                    "name": room,
                    "status": "Busy",
                    "booked_by": current["name"],
                    "minutes_remaining": _minutes_remaining(end, now),
                    "upcoming": upcoming,
                }
            )

    any_room_free = any(r["status"] == "Free" for r in room_list)
    next_free_at = min(ends).isoformat() if not any_room_free and ends else None
    return {"rooms": room_list, "any_room_free": any_room_free, "next_free_at": next_free_at}


def book(room: str, name: str, slot: str | None = None, now: datetime | None = None) -> BookingResult:
    """Book `room` for `name`: now, for BOOKING_MINUTES, if `slot` is None; else the given slot."""
    now = now or datetime.now(UTC)
    room_error = validate_room(room)
    if room_error:
        return BookingResult(False, room_error)
    name_error = validate_name(name)
    if name_error:
        return BookingResult(False, name_error)
    if slot is None:
        return _book_legacy(room, name, now)
    return _book_windowed(room, name, slot, now)


def _book_legacy(room: str, name: str, now: datetime) -> BookingResult:
    """Today's immediate-booking path: start now for BOOKING_MINUTES; its overlap check now also
    scans reservations.json."""
    end = now + timedelta(minutes=BOOKING_MINUTES)
    with storage.locked():
        stored = storage.load()
        reservations = storage.load_reservations()
        conflict = _overlapping(room, now, end, stored, reservations, now)
        if conflict is not None:
            conflict_end = datetime.fromisoformat(conflict["end"])
            remaining = _minutes_remaining(conflict_end, now)
            message = f"{room} is taken by {conflict['name']} for {remaining} more minute(s)"
            return BookingResult(False, message)

        active = _active(stored, now)
        active[room] = {"name": name, "start": now.isoformat(), "end": end.isoformat()}
        storage.save(active)
        message = f"Booked {room} for {name} until {end.strftime('%H:%M')} UTC"
        return BookingResult(True, message, end=end)


def _book_windowed(room: str, name: str, slot: str, now: datetime) -> BookingResult:
    """The new path: parse, validate the window, the overlap, and the global cap, then store."""
    start = parse_slot(slot)
    if start is None:
        return BookingResult(False, "invalid slot", bad_request=True)
    end = start + timedelta(minutes=BOOKING_MINUTES)
    if (start, end) not in available_slots(now):
        return BookingResult(False, "slot not available", bad_request=True)

    with storage.locked():
        bookings = storage.load()
        reservations = storage.load_reservations()
        if _overlapping(room, start, end, bookings, reservations, now) is not None:
            return BookingResult(False, f"{room} is full for that slot", bad_request=True)
        if _name_count(name, bookings, reservations, now) >= MAX_BOOKINGS_PER_NAME:
            return BookingResult(False, "limit reached: at most 3 bookings per name", bad_request=True)

        pruned = _prune_reservations(reservations, now)
        pruned[room] = pruned.get(room, []) + [
            {"name": name, "start": start.isoformat(), "end": end.isoformat()}
        ]
        storage.save_reservations(pruned)
        clock = start.astimezone(IST).strftime("%H:%M")
        message = f"Booked {room} for {name} at {clock} IST"
        return BookingResult(True, message, end=end)
