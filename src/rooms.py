"""Domain logic for the meeting room board: the fixed rooms, input validation, each room's
current state, and the booking transaction that keeps the stored file consistent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import storage

ROOMS: tuple[str, ...] = ("Alder", "Birch", "Cedar")
BOOKING_MINUTES = 30
MAX_NAME_LENGTH = 40


@dataclass(frozen=True)
class RoomState:
    """One room's current status, ready for display or for the JSON API."""

    name: str
    status: str
    booked_by: str | None
    minutes_remaining: int | None
    end: datetime | None


@dataclass(frozen=True)
class BoardState:
    """The whole board's current status."""

    rooms: tuple[RoomState, ...]
    any_room_free: bool
    next_free_at: datetime | None


@dataclass(frozen=True)
class BookingResult:
    """The outcome of attempting to book a room."""

    ok: bool
    message: str


def validate_room(room: str) -> str | None:
    """None if `room` is one of the three bookable rooms; otherwise the refusal message."""
    if room not in ROOMS:
        return "Unknown room."
    return None


def validate_name(name: str) -> str | None:
    """None if `name` is an acceptable booker name; otherwise the refusal message."""
    if not name.strip():
        return "Name required."
    if len(name) > MAX_NAME_LENGTH:
        return f"Name too long (max {MAX_NAME_LENGTH} characters)."
    return None


def _is_active(entry: dict[str, str], now: datetime) -> bool:
    """Whether a stored booking entry is still running at `now`."""
    return datetime.fromisoformat(entry["end"]) > now


def _without_expired(bookings: storage.Bookings, now: datetime) -> storage.Bookings:
    """`bookings` with any entry whose booking has ended by `now` dropped."""
    return {room: entry for room, entry in bookings.items() if _is_active(entry, now)}


def _minutes_remaining(entry: dict[str, str], now: datetime) -> int:
    """Whole minutes left on an active booking entry, rounded up, never less than one."""
    end = datetime.fromisoformat(entry["end"])
    return max(1, math.ceil((end - now).total_seconds() / 60))


def _current_bookings(now: datetime) -> storage.Bookings:
    """The bookings as of `now`, with expired ones dropped and the stored file self-cleaned.

    Must be called while holding `storage.locked()`.
    """
    bookings = storage.load_bookings()
    cleaned = _without_expired(bookings, now)
    if cleaned != bookings:
        storage.save_bookings(cleaned)
    return cleaned


def room_state(name: str, bookings: storage.Bookings, now: datetime) -> RoomState:
    """`name`'s current state, given an already-cleaned `bookings` mapping."""
    entry = bookings.get(name)
    if entry is None:
        return RoomState(name, "Free", None, None, None)
    end = datetime.fromisoformat(entry["end"])
    return RoomState(name, "Busy", entry["name"], _minutes_remaining(entry, now), end)


def board_state(now: datetime | None = None) -> BoardState:
    """The whole board's current state, self-cleaning expired bookings as it goes."""
    now = now or datetime.now()  # noqa: DTZ005
    with storage.locked():
        bookings = _current_bookings(now)
    rooms = tuple(room_state(name, bookings, now) for name in ROOMS)
    any_room_free = any(room.status == "Free" for room in rooms)
    busy_ends = [room.end for room in rooms if room.end is not None]
    next_free_at = None if any_room_free or not busy_ends else min(busy_ends)
    return BoardState(rooms=rooms, any_room_free=any_room_free, next_free_at=next_free_at)


def book_room(room: str, name: str, now: datetime | None = None) -> BookingResult:
    """Attempt to book `room` for `name` starting at `now`; the only writer of the bookings file."""
    now = now or datetime.now()  # noqa: DTZ005
    room_error = validate_room(room)
    if room_error is not None:
        return BookingResult(False, room_error)
    name_error = validate_name(name)
    if name_error is not None:
        return BookingResult(False, name_error)

    with storage.locked():
        bookings = _current_bookings(now)
        existing = bookings.get(room)
        if existing is not None:
            remaining = _minutes_remaining(existing, now)
            return BookingResult(
                False,
                f"{room} is taken by {existing['name']} for {remaining} more minute(s).",
            )
        end = now + timedelta(minutes=BOOKING_MINUTES)
        bookings[room] = {"name": name, "start": now.isoformat(), "end": end.isoformat()}
        storage.save_bookings(bookings)
        return BookingResult(True, f"Booked {room} for {name} until {end.strftime('%H:%M')}.")
