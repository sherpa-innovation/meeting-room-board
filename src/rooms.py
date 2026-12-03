"""Domain logic for the meeting room board: validation, room state, and booking."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import storage

ROOMS = ("Alder", "Birch", "Cedar")
BOOKING_MINUTES = 30
MAX_NAME_LENGTH = 40


@dataclass
class BookingResult:
    """The outcome of one booking attempt."""

    ok: bool
    message: str
    end: datetime | None = None
    """The new booking's end time (UTC, aware), if `ok`, else `None`; lets a page convert the
    time named in `message` to the visitor's own local time once its script has run."""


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


def board_status(now: datetime | None = None) -> dict[str, Any]:
    """The current state of all three rooms, self-cleaning any expired booking as it goes."""
    now = now or datetime.now(UTC)
    with storage.locked():
        stored = storage.load()
        active = _active(stored, now)
        if active != stored:
            storage.save(active)

    room_list = []
    ends = []
    for room in ROOMS:
        entry = active.get(room)
        if entry is None:
            room_list.append({"name": room, "status": "Free", "booked_by": None, "minutes_remaining": None})
        else:
            end = datetime.fromisoformat(entry["end"])
            ends.append(end)
            room_list.append(
                {
                    "name": room,
                    "status": "Busy",
                    "booked_by": entry["name"],
                    "minutes_remaining": _minutes_remaining(end, now),
                }
            )

    any_room_free = any(r["status"] == "Free" for r in room_list)
    next_free_at = min(ends).isoformat() if not any_room_free and ends else None
    return {"rooms": room_list, "any_room_free": any_room_free, "next_free_at": next_free_at}


def book(room: str, name: str, now: datetime | None = None) -> BookingResult:
    """Attempt to book `room` for `name` starting now, for exactly `BOOKING_MINUTES` minutes."""
    now = now or datetime.now(UTC)
    room_error = validate_room(room)
    if room_error:
        return BookingResult(False, room_error)
    name_error = validate_name(name)
    if name_error:
        return BookingResult(False, name_error)

    with storage.locked():
        stored = storage.load()
        active = _active(stored, now)
        existing = active.get(room)
        if existing is not None:
            end = datetime.fromisoformat(existing["end"])
            remaining = _minutes_remaining(end, now)
            message = f"{room} is taken by {existing['name']} for {remaining} more minute(s)"
            return BookingResult(False, message)

        end = now + timedelta(minutes=BOOKING_MINUTES)
        active[room] = {"name": name, "start": now.isoformat(), "end": end.isoformat()}
        storage.save(active)
        message = f"Booked {room} for {name} until {end.strftime('%H:%M')} UTC"
        return BookingResult(True, message, end=end)
